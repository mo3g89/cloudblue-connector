# -*- coding: utf-8 -*-
#
# Copyright (c) 2025, Virtuozzo
# All rights reserved.
#
import os
import ntpath
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
import logging

from openpyxl import Workbook
from cnct import ConnectClient, R

from connect_processor.app.api_client import BackendClient
from connect_processor.app.api_client.utils import ApiUtils

logger = logging.getLogger("Connector_consumption")

# Constants
SUPPORTED_PPU_SCHEMAS = ["QT", "CR"]
MAX_SUBMIT_RETRIES = 10
RETRY_DELAY_SECONDS = 2
USAGE_FILE_STATUSES = ['ready', 'invalid', 'draft', 'pending', 'accepted']
CONTRACT_TYPES = ['distribution']
CONTRACT_STATUSES = ['active']
SUBSCRIPTION_STATUSES = ['active']
#SUBSCRIPTION_STATUSES = ['active', 'suspended', 'terminating']


@dataclass
class UsageData:
    """Represents usage data for a subscription."""
    record_description: str = ""
    item_mpn: str = ""
    quantity: Decimal = Decimal('1')
    amount: Decimal = Decimal('1')
    start_time_utc: Optional[datetime] = None
    end_time_utc: Optional[datetime] = None
    asset_recon_id: str = ""


@dataclass
class ExcelUsageRecord:
    """Represents a usage record in Excel format."""
    usage_record_id: Optional[str] = None
    usage_record_note: Optional[str] = None
    item_search_criteria: Optional[str] = None
    item_search_value: Optional[str] = None
    amount: Optional[float] = None
    quantity: Optional[int] = None
    start_time_utc: Optional[str] = None
    end_time_utc: Optional[str] = None
    asset_search_criteria: Optional[str] = None
    asset_search_value: Optional[str] = None
    item_name: Optional[str] = None
    item_npm: Optional[str] = None
    item_unit: Optional[str] = None
    item_precision: Optional[str] = None
    category_id: Optional[str] = None
    asset_recon_id: Optional[str] = None
    tier: Optional[str] = None


class UsageFileExcelCreator:
    """Handles creation of Excel usage files."""
    
    def __init__(self, report_dir: str):
        self.report_dir = report_dir

    def create_usage_excel(self, record_data: List[List[UsageData]]) -> str:
        """Creates an Excel file with usage records and returns the file path."""
        excel_records = self._load_records(record_data)
        workbook = self._create_usage_records_sheet(excel_records)
        
        file_path = self._get_file_path()
        self._ensure_directory_exists()
        workbook.save(file_path)
        
        return file_path

    def _get_file_path(self) -> str:
        """Generate a unique file path for the usage file."""
        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        return os.path.join(self.report_dir, f"usage_file{timestamp}.xlsx")

    def _ensure_directory_exists(self) -> None:
        """Ensure the report directory exists."""
        if not os.path.exists(self.report_dir):
            os.makedirs(self.report_dir, exist_ok=True)

    @staticmethod
    def _create_usage_records_sheet(records: List[ExcelUsageRecord]) -> Workbook:
        """Creates an Excel workbook with usage records."""
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = 'usage_records'
        
        # Set headers
        headers = [
            'record_id', 'record_note', 'item_search_criteria', 'item_search_value',
            'amount', 'quantity', 'start_time_utc', 'end_time_utc',
            'asset_search_criteria', 'asset_search_value', 'item_name', 'item_mpn',
            'item_precision', 'category_id', 'asset_recon_id', 'tier'
        ]
        
        for col, header in enumerate(headers, 1):
            sheet.cell(row=1, column=col, value=header)
        
        # Set data
        for row_idx, record in enumerate(records, 2):
            data = [
                record.usage_record_id, record.usage_record_note,
                record.item_search_criteria, record.item_search_value,
                record.amount, record.quantity, record.start_time_utc,
                record.end_time_utc, record.asset_search_criteria,
                record.asset_search_value, record.item_name, record.item_npm,
                record.item_precision, record.category_id, record.asset_recon_id,
                record.tier
            ]
            
            for col_idx, value in enumerate(data, 1):
                sheet.cell(row=row_idx, column=col_idx, value=value)
        
        return workbook

    @staticmethod
    def _load_records(record_data: List[List[UsageData]]) -> List[ExcelUsageRecord]:
        """Converts UsageData objects to ExcelUsageRecord objects."""
        excel_records = []
        
        for record_group in record_data:
            for record in record_group:
                timestamp = datetime.now().strftime('%Y%m%d%H%M%S')
                record_id = f"{timestamp}-{record.asset_recon_id}-{record.item_mpn}"
                
                # Convert datetime objects to naive datetime (remove timezone info)
                start_time = record.start_time_utc
                end_time = record.end_time_utc
                if hasattr(start_time, 'tzinfo') and start_time.tzinfo is not None:
                    start_time = start_time.replace(tzinfo=None)
                if hasattr(end_time, 'tzinfo') and end_time.tzinfo is not None:
                    end_time = end_time.replace(tzinfo=None)
                
                excel_record = ExcelUsageRecord(
                    usage_record_id=record_id,
                    usage_record_note=record.record_description,
                    item_search_criteria='item.mpn',
                    item_search_value=record.item_mpn,
                    quantity=int(record.quantity),
                    amount=float(record.amount),
                    start_time_utc=start_time,
                    end_time_utc=end_time,
                    asset_search_criteria='asset.id',
                    asset_search_value=record.asset_recon_id
                )
                excel_records.append(excel_record)
        
        return excel_records


class UsageProcessor:
    """Handles the processing and reporting of usage data."""
    
    def __init__(self, client: ConnectClient, backend_client: BackendClient):
        self.client = client
        self.backend = backend_client
        self.excel_creator = UsageFileExcelCreator(
            self.backend.config.get('appConfig', {}).get('rootPathUsage', '/var/lib/cloudblue-connector/')
        )

    @property
    def utils(self):
        return ApiUtils()

    def process_usage(self) -> None:
        """Main entry point for processing usage data."""
        self._resubmit_failed_reports()
        self._process_new_usage_data()
        self._clear_suspended_reports()

    def _clear_suspended_reports(self) -> None:
        """Clear suspended reports."""
        logger.info("Starting suspended reports clearing task")
        products = self.backend.config.get('appConfig', {}).get('products', {})
        for product_id in products:
            last_report = self.backend.db.reports.get_last(product_id)
            if last_report:
                last_report_end_time = self.utils.convert_to_datetime(last_report.end_report_time)
                reactivated_reports = self.backend.db.reports.suspended.list_reports(product_id=product_id, subscription_status='active')
                for rr in reactivated_reports:
                    rr_end_time = self.utils.convert_to_datetime(rr.end_report_time)
                    if rr_end_time.timestamp() < last_report_end_time.timestamp():
                        self.backend.db.reports.suspended.delete_report(rr.id)
                        logger.info(f"Cleared suspended report {rr.report_name} for product {product_id}, switch to general report scheme for subscription {rr.subscription_id}")
                    else:
                        logger.info(f"Skipping suspended report clearing for product {product_id} and subscription {rr.subscription_id} while reactivation report time {rr_end_time} is greater than last general report time {last_report_end_time}")
            else:
                logger.info(f"No suspended reports found for product {product_id}")

        logger.info("Suspended reports cleared task completed")

    def _resubmit_failed_reports(self) -> None:
        """Resubmit previously uploaded but not accepted reports."""
        non_accepted_reports = self.backend.get_uploaded_and_not_accepted_reports()
        
        for product_id, report_id in non_accepted_reports.items():
            logger.info(f"[{product_id}]: Resubmitting usage file {report_id}")
            self._submit_usage(report_id)

    def _process_new_usage_data(self) -> None:
        """Process new usage data for all products."""
        products_usage_data = self.backend.get_usage_records()
        
        for product_id, usage_data in products_usage_data.items():
            logger.info(f"Processing usage for product {product_id}")
            
            if self._count_usage_records(usage_data) == 0:
                logger.info(f"No usage data to report for product {product_id}")
                continue
            
            self._process_product_usage(product_id, usage_data)

    def _process_product_usage(self, product_id: str, usage_data: Dict[str, Any]) -> None:
        """Process usage data for a specific product."""
        contracts = self._get_contracts()
        processed_count = 0
        expected_count = self._count_usage_records(usage_data)
        
        for contract in contracts:
            processed_count += self._report_contract_usage(contract, usage_data)
        
        if processed_count != expected_count:
            logger.warning(
                f"Usage records count mismatch for product {product_id}. "
                f"Expected {expected_count} but processed {processed_count}"
            )

    def process_usage_for_suspended_subscription(self, product_id: str, subscription_id: str) -> bool:
        """Process usage for a suspended subscription."""
        logger.info(f"Processing usage for suspended subscription {subscription_id} of product {product_id}")
        
        try:         
            products_usage_data = self.backend.get_cancel_usage_records(product_id, subscription_id)
            if not products_usage_data:
                return False
            usage_data = products_usage_data.get(product_id, {})
            
            contracts = self._get_contracts()
            for contract in contracts:
                self._report_contract_usage(contract, usage_data)
            return True
        except Exception as e:
            logger.exception(f"Error processing suspended subscription {subscription_id}: {e}")
        return False

    def submit_suspended_report(self, product_id: str, subscription_id: str) -> None:
        try:
            report = self.backend.db.reports.suspended.get_last(product_id=product_id, subscription_id=subscription_id, check_valid=False)
            active_reports = self.backend.db.reports.suspended.list_reports(product_id=product_id, subscription_id=subscription_id, subscription_status='active')
            if report:
                self._wait_for_file_ready(report.report_name, suspend_report=True)
                self._submit_usage(report.report_name, suspend_report=True)
                logger.info(f"Submitted suspension report {report.report_name} for product {product_id} and subscription {subscription_id}")
                for r in active_reports:
                    self.backend.db.reports.suspended.delete_report(r.id)
                    logger.info(f"Deleted active suspension report {r.report_name} for product {product_id} and subscription {subscription_id}")
            else:
                logger.warning(f"No suspension report found for product {product_id} and subscription {subscription_id}")
        except Exception as e:
            logger.exception(f"Error submitting suspension report for product {product_id} and subscription {subscription_id}: {e}")

    def delete_suspension_report(self, product_id: str, subscription_id: str) -> None:
        try:
            r = self.backend.db.reports.suspended.get_last(product_id=product_id, subscription_id=subscription_id, check_valid=False)
            if r:
                # Try to delete from Connect platform first
                try:
                    self.client.ns('usage').files[r.report_name].action('delete').post()
                    logger.info(f"Deleted suspension report {r.report_name} from Connect platform for product {product_id} and subscription {subscription_id}")
                except Exception as connect_error:
                    logger.warning(f"Failed to delete suspension report {r.report_name} from Connect platform for product {product_id} and subscription {subscription_id}: {connect_error}")
                
                # Always delete from local database regardless of Connect API result
                self.backend.db.reports.suspended.delete_report(r.id)
                logger.info(f"Deleted suspension report {r.report_name} from local database for product {product_id} and subscription {subscription_id}")
        except Exception as e:
            logger.exception(f"Error deleting report for product {product_id} and subscription {subscription_id}: {e}")

    def _report_contract_usage(self, contract: Dict[str, Any], usage_data: Dict[str, Any]) -> int:
        """Report usage for a specific contract."""
        subscription_filter = self._get_subscription_filter(usage_data)
        subscriptions = self._get_subscriptions(contract, subscription_filter)
        
        product_usage_map = self._group_subscriptions_by_product(subscriptions, usage_data)
        
        processed_count = 0
        for product_id, subscription_records in product_usage_map.items():
            try:
                self._validate_ppu_schema(product_id)
                self._create_usage(contract, product_id, subscription_records, usage_data)
                processed_count += len(subscription_records)
            except Exception as e:
                logger.exception(f"Error creating usage file for product {product_id}: {e}")
                raise
        
        return processed_count

    def _group_subscriptions_by_product(
        self, 
        subscriptions: List[Dict[str, Any]], 
        usage_data: Dict[str, Any]
    ) -> Dict[str, List[List[UsageData]]]:
        """Group subscriptions by product and extract usage data."""
        product_usage_map = {}
        
        for subscription in subscriptions:
            if subscription['status'] == "terminated":
                logger.info(f"Subscription {subscription['id']} is terminated. Skipping...")
                continue
            
            product_id = subscription['product']['id']
            logger.info(f"[{product_id}]: Getting records for subscription {subscription['id']}")
            
            usage_records = self._get_usage_data(subscription, usage_data)
            
            if product_id not in product_usage_map:
                product_usage_map[product_id] = []
            product_usage_map[product_id].append(usage_records)
        
        return product_usage_map

    def _get_contracts(self) -> List[Dict[str, Any]]:
        """Get distribution contracts for usage reporting."""
        query = R()
        query &= R().type.oneof(CONTRACT_TYPES)
        query &= R().status.oneof(CONTRACT_STATUSES)
        
        configured_contracts = self.backend.config.get('appConfig', {}).get('contracts', [])
        if configured_contracts:
            query &= R().id.oneof(configured_contracts)
        
        return self.client.collection("contracts").filter(query)

    def _get_subscriptions(self, contract: Dict[str, Any], subscription_ids: List[str]) -> List[Dict[str, Any]]:
        """Get subscriptions for a contract and subscription filter."""
        query = R()
        query &= R().contract.id.oneof([contract['id']])
        query &= R().id.oneof(subscription_ids)
        query &= R().status.oneof(SUBSCRIPTION_STATUSES)
        
        subscriptions = self.client.collection("assets").filter(query)
        subscriptions.order_by('product.id')
        
        return subscriptions

    @staticmethod
    def _get_usage_data(subscription: Dict[str, Any], usage_data: Dict[str, Any]) -> List[UsageData]:
        """Extract usage data for a specific subscription."""
        sub_id = subscription['id']
        start_date = usage_data['start_date']
        end_date = usage_data['end_date']
        description = f"{subscription['product']['name']} Period: {start_date}-{end_date}"
        
        usage_records = []
        for sub_usage_data in usage_data['subscriptions'].get(sub_id, []):
            usage_record = UsageData(
                record_description=description,
                item_mpn=sub_usage_data['mpn'],
                quantity=Decimal(str(sub_usage_data['quantity'])),
                start_time_utc=start_date,
                end_time_utc=end_date,
                asset_recon_id=sub_id
            )
            usage_records.append(usage_record)
        
        logger.debug(f"Usage data for subscription {sub_id}: {usage_records}")
        return usage_records

    def _validate_ppu_schema(self, product_id: str) -> None:
        """Validate that the product uses a supported PPU schema."""
        try:
            product = self.client.collection('products')[product_id].get()
            schema = product['capabilities']['ppu']['schema']
            
            if schema not in SUPPORTED_PPU_SCHEMAS:
                raise NotImplementedError(f"PPU schema '{schema}' is not supported")
        except KeyError as e:
            raise ValueError(f"Product {product_id} missing required PPU capability: {e}")

    @staticmethod
    def _count_usage_records(usage_data: Dict[str, Any]) -> int:
        """Count the number of subscriptions with usage data."""
        if not usage_data or 'subscriptions' not in usage_data or not usage_data['subscriptions']:
            return 0
        return len(usage_data['subscriptions'])

    @staticmethod
    def _get_subscription_filter(usage_data: Dict[str, Any]) -> List[str]:
        """Get list of subscription IDs that have usage data."""
        return list(usage_data['subscriptions'].keys())

    def _create_usage(
        self, 
        contract: Dict[str, Any], 
        product_id: str, 
        record_data: List[List[UsageData]], 
        usage_data: Dict[str, Any]
    ) -> None:
        """Create and submit usage report for a product."""
        date_from = usage_data['start_date'].strftime("%Y-%m-%d %H:%M:%S")
        date_to = usage_data['end_date'].strftime("%Y-%m-%d %H:%M:%S")
        # Get suspend report flag from usage data
        suspend_report = usage_data.get('suspend_report', False)
        
        # Check for existing usage file
        usage_file_id, usage_file_status = self._get_existing_usage_file(product_id, usage_data)
        
        if self._should_skip_processing(usage_file_id, usage_file_status, product_id, date_from, date_to):
            return
        
        if not usage_file_id:
            usage_file_id = self._create_new_usage_file(contract, product_id, usage_data, record_data)

        if not suspend_report:
            self._submit_usage(usage_file_id)

    def _should_skip_processing(
        self, 
        usage_file_id: Optional[str], 
        usage_file_status: Optional[str], 
        product_id: str, 
        date_from: str, 
        date_to: str
    ) -> bool:
        """Determine if usage processing should be skipped based on existing file status."""
        if not usage_file_id:
            return False
        
        period_info = f"[{date_from} - {date_to}]"
        
        if usage_file_status in ['invalid', 'draft']:
            logger.error(
                f"[{product_id}]: Usage file {usage_file_id} for period {period_info} "
                f"exists with status {usage_file_status}. Cannot proceed."
            )
            return True
        
        if usage_file_status == 'ready':
            logger.warning(
                f"[{product_id}]: Usage file {usage_file_id} for period {period_info} "
                f"exists with status {usage_file_status}. Will try to submit it."
            )
            return False
        
        if usage_file_status in ['accepted', 'pending']:
            self._handle_accepted_or_pending_file(usage_file_id, product_id, date_from, date_to)
            return True
        
        return False

    def _handle_accepted_or_pending_file(
        self, 
        usage_file_id: str, 
        product_id: str, 
        date_from: str, 
        date_to: str
    ) -> None:
        """Handle usage files that are already accepted or pending."""
        if self.backend.db.reports.report_exists(usage_file_id):
            self.backend.db.reports.set_valid(usage_file_id)
            self.backend.db.reports.set_submitted(usage_file_id)
        else:
            self.backend.db.reports.create(
                product_id=product_id,
                report_name=usage_file_id,
                start_report_time=date_from,
                end_report_time=date_to,
                is_valid=True,
                is_submitted=True
            )

    def _create_new_usage_file(
        self, 
        contract: Dict[str, Any], 
        product_id: str, 
        usage_data: Dict[str, Any], 
        record_data: List[List[UsageData]]
    ) -> str:
        """Create a new usage file and upload it."""
        usage_file_id = self._create_usage_file(contract, product_id, usage_data)
        usage_excel_path = self.excel_creator.create_usage_excel(record_data)
        self._upload_usage(usage_file_id, usage_excel_path)
        
        # Store in database
        date_from = usage_data['start_date'].strftime("%Y-%m-%d %H:%M:%S")
        date_to = usage_data['end_date'].strftime("%Y-%m-%d %H:%M:%S")
        
        if usage_data.get('suspend_report', False):
            self.backend.db.reports.suspended.create(
                product_id=product_id,
                subscription_id=next(iter(usage_data['subscriptions'])),
                subscription_status="suspended",
                report_name=usage_file_id,
                start_report_time=date_from,
                end_report_time=date_to,
                report_path=usage_excel_path
            )
        else:
            self.backend.db.reports.create(
                product_id=product_id,
                report_name=usage_file_id,
                start_report_time=date_from,
                end_report_time=date_to,
                report_path=usage_excel_path
            )
        
        return usage_file_id

    def _get_existing_usage_file(
        self, 
        product_id: str, 
        usage_data: Dict[str, Any]
    ) -> Tuple[Optional[str], Optional[str]]:
        """Check if a usage file already exists for the given product and period."""
        date_from = usage_data['start_date'].strftime("%Y-%m-%d %H:%M:%S")
        date_to = usage_data['end_date'].strftime("%Y-%m-%d %H:%M:%S")
        
        name = f"Product {product_id} Usage Report {date_from} - {date_to}"
        
        query = R(name=name)
        query &= R().status.in_(USAGE_FILE_STATUSES)
        query &= R().product.id.oneof([product_id])
        
        results = self.client.ns('usage').files.filter(query)
        
        if results:
            # Get the most recent file by creation time
            most_recent = max(results, key=lambda r: datetime.fromisoformat(r['events']['created']['at']))
            return most_recent.get('id'), most_recent.get('status')
        
        return None, None

    def _create_usage_file(self, contract: Dict[str, Any], product_id: str, usage_data: Dict[str, Any]) -> str:
        """Create a usage file in Connect."""
        contract_id = contract['id']
        currency = self.client.collection('marketplaces')[contract['marketplace']['id']].get()['currency']
        
        date_from = usage_data['start_date'].strftime("%Y-%m-%d %H:%M:%S")
        date_to = usage_data['end_date'].strftime("%Y-%m-%d %H:%M:%S")
        
        name = f"Product {product_id} Usage Report {date_from} - {date_to}"
        if usage_data.get('suspend_report', False):
            sub_id = next(iter(usage_data['subscriptions']))
            name = f"Product {product_id} Subscription {sub_id} Suspension Report"
        
        payload = {
            "name": name,
            "description": f"Usage report for the period {date_from} - {date_to}",
            "period": {"from": date_from, "to": date_to},
            "currency": currency,
            "product": {"id": product_id},
            "contract": {"id": contract_id},
            "external_id": f"{contract_id} {product_id} {date_from} - {date_to}"
        }
        
        logger.debug(f"[{product_id}]: Creating usage file with payload: {payload}")
        file = self.client.ns('usage').files.create(payload=payload)
        return file['id']

    def _upload_usage(self, usage_file_id: str, usage_file_path: str) -> None:
        """Upload usage Excel file to Connect."""
        try:
            with open(usage_file_path, 'rb') as file:
                file_data = file.read()
                file_name = ntpath.basename(usage_file_path)
                payload = {"usage_file": (file_name, file_data)}
                
                logger.debug(f"Uploading usage file {usage_file_id}")
                self.client.ns('usage').files[usage_file_id].action('upload').post(files=payload)
        except Exception as e:
            logger.exception(f"Error uploading usage file {usage_file_id}: {e}")
            raise

    def _submit_usage(self, usage_file_id: str, suspend_report: bool = False) -> None:
        """Submit the usage report to the provider."""
        # Wait for file to be ready
        self._wait_for_file_ready(usage_file_id, suspend_report)
        
        try:
            self.client.ns('usage').files[usage_file_id].action('submit').post()
            if not suspend_report:
                self.backend.db.reports.set_submitted(usage_file_id)
            else:
                self.backend.db.reports.suspended.set_submitted(usage_file_id)
            logger.info(f"Usage file {usage_file_id} submitted successfully")
        except Exception as e:
            logger.exception(f"Error submitting usage file {usage_file_id}: {e}")
            raise

    def _wait_for_file_ready(self, usage_file_id: str, suspend_report: bool = False) -> None:
        """Wait for the usage file to be ready for submission."""
        last_error = None
        
        for attempt in range(1, MAX_SUBMIT_RETRIES):
            logger.info(f"Checking if file {usage_file_id} is ready. Attempt {attempt} of {MAX_SUBMIT_RETRIES}")
            
            try:
                uploaded_file = self.client.ns('usage').files[usage_file_id].get()
                
                if uploaded_file.get('status') == 'ready':
                    logger.info(f"File {usage_file_id} is ready")
                    if not suspend_report:
                        self.backend.db.reports.set_valid(usage_file_id)
                    else:
                        self.backend.db.reports.suspended.set_valid(usage_file_id)
                    return
                
                logger.info(f"File {usage_file_id} status: {uploaded_file.get('status')}. Waiting...")
                last_error = None  # Clear error since this attempt succeeded in getting status
                
            except Exception as e:
                last_error = e
                logger.warning(f"Error checking file {usage_file_id} status. Retrying...")
            
            if attempt < MAX_SUBMIT_RETRIES:
                time.sleep(RETRY_DELAY_SECONDS)
        
        # Always raise TimeoutError, but include last error details if available
        error_msg = f"File {usage_file_id} did not become ready within {MAX_SUBMIT_RETRIES} attempts"
        if last_error:
            error_msg += f". Last error: {last_error}"
        raise TimeoutError(error_msg)


# Maintain backward compatibility
class Usage(UsageProcessor):
    """Legacy class name for backward compatibility."""
    
    def __init__(self, client: ConnectClient, backend_client: BackendClient):
        super().__init__(client, backend_client)
        # Keep the nested class for compatibility
        self.UsageFileExcelCreator = UsageFileExcelCreator
