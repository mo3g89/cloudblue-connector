import importlib
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple, Union
from dataclasses import dataclass
from enum import Enum

from dateutil.relativedelta import relativedelta

from connect_processor.app.api_client.utils import ApiUtils

try:
    from datetime import UTC
except ImportError:
    from datetime import timezone
    UTC = timezone.utc

from connect_processor.app.api_client.db import ConnectorDb

# Get process logger for fulfillment operations and usage logger for usage-related events.
logger_process = logging.getLogger("Connector_main")
logger_usage = logging.getLogger("Connector_consumption")

# Constants
CLIENT_TYPES = {
    "vhi": "connect_processor.app.api_client.vhi.client.VHIClient",
    "onapp": "connect_processor.app.api_client.onapp.client.OnAppClient",
    "vap": None  # No client for "vap"
}

DATETIME_FORMAT = "%Y-%m-%d %H:%M:%S"
SUPPORTED_REPORT_SCHEMES = ["hourly", "daily", "monthly"]


class ReportScheme(Enum):
    """Enumeration of supported report schemes."""
    HOURLY = "hourly"
    DAILY = "daily"
    MONTHLY = "monthly"
    CUSTOM = "custom"
    UNKNOWN = "unknown"


@dataclass
class ReportPeriod:
    """Represents a reporting period with start and end times."""
    start_time: datetime
    end_time: datetime
    scheme: ReportScheme


@dataclass
class UsageReportData:
    """Represents usage report data for a product."""
    product_id: str
    start_date: datetime
    end_date: datetime
    subscriptions: Dict[str, Any]
    suspend_report: bool = False


class ClientManager:
    """Manages different types of API clients."""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self._clients_cache = {}
    
    def get_client(self, client_type: str, config: Dict[str, Any]) -> Any:
        """Get or create a client instance of the specified type."""
        if client_type not in CLIENT_TYPES:
            raise ValueError(f"Unknown client type: {client_type}")
        
        client_class_path = CLIENT_TYPES[client_type]
        if client_class_path is None:
            return None
        
        # Cache clients to avoid repeated instantiation
        if client_type not in self._clients_cache:
            module_path, class_name = client_class_path.rsplit(".", 1)
            module = importlib.import_module(module_path)
            client_class = getattr(module, class_name)
            self._clients_cache[client_type] = client_class(config)
        
        return self._clients_cache[client_type]


class ReportPeriodCalculator:
    """Handles calculation of report periods based on configuration and history."""
    
    def __init__(self, db: ConnectorDb):
        self.db = db
    
    def calculate_report_period(
        self, 
        product_id: str, 
        config_scheme: str, 
        suspend_request: bool = False
    ) -> Optional[ReportPeriod]:
        """Calculate the next report period for a product."""
        logger_usage.debug(f"[{product_id}]: Calculating report period")
        
        if config_scheme.lower() not in SUPPORTED_REPORT_SCHEMES:
            raise ValueError(f"Unknown report period '{config_scheme}' for product ID: {product_id}")
        
        now = datetime.now(UTC)
        last_report = self.db.reports.get_last(product_id)
        
        if last_report:
            return self._calculate_next_period(product_id, last_report, config_scheme, now, suspend_request)
        else:
            return self._calculate_initial_period(product_id, config_scheme, now, suspend_request)
    
    def _calculate_next_period(
        self, 
        product_id: str, 
        last_report: Any, 
        config_scheme: str, 
        now: datetime, 
        suspend_request: bool
    ) -> Optional[ReportPeriod]:
        """Calculate the next report period based on the last report."""
        if not last_report.is_valid or not last_report.is_submitted:
            logger_usage.warning(
                f"[{product_id}]: Last report for period {last_report.start_report_time} - "
                f"{last_report.end_report_time} is invalid or not submitted."
            )
            return None
        
        last_start = datetime.strptime(last_report.start_report_time, DATETIME_FORMAT)
        last_end = datetime.strptime(last_report.end_report_time, DATETIME_FORMAT)
        
        # Choose appropriate scheme based on last report
        actual_scheme = self._choose_report_scheme(config_scheme, last_start, last_end)
        new_start = last_end
        new_end = self._calculate_end_time(new_start, actual_scheme)
        
        return self._finalize_period(product_id, new_start, new_end, actual_scheme, now, suspend_request)
    
    def _calculate_initial_period(
        self, 
        product_id: str, 
        config_scheme: str, 
        now: datetime, 
        suspend_request: bool
    ) -> Optional[ReportPeriod]:
        """Calculate the initial report period when no previous reports exist."""
        scheme = ReportScheme(config_scheme.lower())
        
        if scheme == ReportScheme.HOURLY:
            new_end = now.replace(minute=0, second=0, microsecond=0)
            new_start = new_end - timedelta(hours=1)
        elif scheme == ReportScheme.DAILY:
            new_end = now.replace(hour=0, minute=0, second=0, microsecond=0)
            new_start = new_end - timedelta(days=1)
        elif scheme == ReportScheme.MONTHLY:
            new_end = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            new_start = new_end - relativedelta(months=1)
        else:
            raise ValueError(f"Unsupported report scheme: {scheme}")
        
        return self._finalize_period(product_id, new_start, new_end, scheme, now, suspend_request)
    
    def _calculate_end_time(self, start_time: datetime, scheme: ReportScheme) -> datetime:
        """Calculate end time based on start time and scheme."""
        if scheme == ReportScheme.HOURLY:
            return start_time + timedelta(hours=1)
        elif scheme == ReportScheme.DAILY:
            start_time = start_time.replace(hour=0)
            return start_time + timedelta(days=1)
        elif scheme == ReportScheme.MONTHLY:
            start_time = start_time.replace(day=1, hour=0)
            return start_time + relativedelta(months=1)
        else:
            raise ValueError(f"Unsupported report scheme: {scheme}")
    
    def _finalize_period(
        self, 
        product_id: str, 
        start_time: datetime, 
        end_time: datetime, 
        scheme: ReportScheme, 
        now: datetime, 
        suspend_request: bool
    ) -> Optional[ReportPeriod]:
        """Finalize the report period with proper timezone handling."""
        if suspend_request:
            end_time = now.replace(microsecond=0)
        
        if end_time.tzinfo is None:
            end_time = end_time.replace(tzinfo=UTC)
        
        if end_time > now:
            logger_usage.debug(
                f"Report period ({start_time}, {end_time}) for product_id {product_id} is in the future. Skipping..."
            )
            return None
        
        # Remove timezone info for consistency
        end_time = end_time.replace(tzinfo=None)
        
        logger_usage.debug(f"Report period for product_id {product_id}: ({start_time}, {end_time})")
        return ReportPeriod(start_time, end_time, scheme)
    
    def _choose_report_scheme(self, config_scheme: str, last_start: datetime, last_end: datetime) -> ReportScheme:
        """Choose the appropriate report scheme based on configuration and last report."""
        logger_usage.debug(
            f"Choosing report scheme: config={config_scheme}, last_start={last_start}, last_end={last_end}"
        )
        
        # If the last report ended at the beginning of the month, use config scheme
        if last_end.day == 1 and last_end.hour == 0:
            return ReportScheme(config_scheme.lower())
        
        return self._detect_current_report_scheme(last_start, last_end)
    
    @staticmethod
    def _detect_current_report_scheme(last_start: datetime, last_end: datetime) -> ReportScheme:
        """Detect the report scheme based on the time difference between reports."""
        logger_usage.debug(f"Detecting report scheme between {last_start} and {last_end}")
        
        diff = relativedelta(last_end, last_start)
        
        if diff.years == 0 and diff.months == 0 and diff.days == 0 and diff.hours == 1:
            return ReportScheme.HOURLY
        elif diff.years == 0 and diff.months == 0 and diff.days == 1 and diff.hours == 0:
            return ReportScheme.DAILY
        elif diff.years == 0 and diff.months == 1:
            return ReportScheme.MONTHLY
        else:
            return ReportScheme.UNKNOWN


class BackendClient:
    """Main backend client for managing API operations and usage reporting."""
    
    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self._client = None
        self._subscription_id: Optional[str] = None
        self._client_manager = ClientManager(config)
        self._report_calculator = ReportPeriodCalculator(self.db)
    
    @property
    def client(self) -> Any:
        """Get the current client instance."""
        return self._client
    
    @client.setter
    def client(self, client_type: str) -> None:
        """Set the client type and initialize the appropriate client."""
        log_prefix = f"[{self._subscription_id}:] " if self._subscription_id else ""
        logger_process.debug(f"{log_prefix}Setting client to {client_type}.")
        
        try:
            self._client = self._client_manager.get_client(client_type, self.config)
        except ValueError as e:
            logger_process.error(f"{log_prefix}Error setting client: {e}")
            raise
    
    @property
    def db(self) -> ConnectorDb:
        """Get the connector database instance."""
        connector_db_path = self.config.get('appConfig', {}).get('connectorDbPath')
        if not connector_db_path:
            logger_process.error("Connector DB path missing in configuration.")
            raise ValueError("Connector database path is missing or empty in the configuration.")
        
        logger_process.debug(f"Initializing ConnectorDb with path: {connector_db_path}")
        return ConnectorDb(connector_db_path)
    
    @property
    def utils(self):
        return ApiUtils()
    
    def _set_client_from_data(self, data: Dict[str, Any]) -> None:
        """Set client based on asset data from request."""
        self._subscription_id = data.get('asset', {}).get('id')
        product_id = data.get('asset', {}).get('product', {}).get('id')
        
        log_prefix = f"[{self._subscription_id}:] " if self._subscription_id else ""
        logger_process.debug(f"{log_prefix}Setting client from data for product_id: {product_id}")
        
        client_type = self._get_client_type(product_id)
        if not client_type:
            error_msg = f"Client type not found in configuration for product ID: {product_id}"
            logger_process.error(f"{log_prefix}{error_msg}")
            raise ValueError(error_msg)
        
        self.client = client_type
    
    def _set_client_from_product_id(self, product_id: str) -> None:
        """Set client based on product ID."""
        logger_process.debug(f"Setting client from product_id: {product_id}")
        
        client_type = self._get_client_type(product_id)
        if not client_type:
            error_msg = f"Client type not found in configuration for product ID: {product_id}"
            logger_process.error(error_msg)
            raise ValueError(error_msg)
        
        self.client = client_type
    
    def _get_client_type(self, product_id: str) -> Optional[str]:
        """Get the client type for a given product ID."""
        log_prefix = f"[{self._subscription_id}:] " if self._subscription_id else ""
        logger_process.debug(f"{log_prefix}Retrieving client type for product_id: {product_id}")
        
        products = self.config.get('appConfig', {}).get('products', {})
        if not products:
            logger_process.warning("No products found in configuration")
            return None
        
        product_config = products.get(product_id, {})
        client_type = product_config.get("type")
        
        logger_process.debug(f"{log_prefix}Client type for product_id {product_id}: {client_type}")
        return client_type
    
    # Subscription lifecycle operations
    def create_subscription(self, data: Dict[str, Any]) -> Any:
        """Create a new subscription."""
        self._set_client_from_data(data)
        return self.client.create_subscription(data)
    
    def change_subscription(self, data: Dict[str, Any]) -> Any:
        """Change an existing subscription."""
        self._set_client_from_data(data)
        return self.client.change_subscription(data)
    
    def cancel_subscription(self, data: Dict[str, Any]) -> Any:
        """Cancel a subscription.""" 
        self._set_client_from_data(data)
        return self.client.cancel_subscription(data)
    
    def suspend_subscription(self, data: Dict[str, Any]) -> Any:
        """Suspend a subscription."""
        self._set_client_from_data(data)
        return self.client.suspend_subscription(data)
    
    def resume_subscription(self, data: Dict[str, Any]) -> Any:
        """Resume a suspended subscription."""
        self._set_client_from_data(data)
        return self.client.resume_subscription(data)
    
    def process_cleanup(self) -> None:
        """Process cleanup operations for all configured products."""
        products = self.config.get('appConfig', {}).get('products', {})
        
        for product_id in products:
            logger_process.info(f"[{product_id}]: Processing cleanup.")
            try:
                self._set_client_from_product_id(product_id)
                if self.client:
                    self.client.process_cleanup()
            except Exception as e:
                logger_process.exception(f"[{product_id}]: Error during cleanup: {e}")
        
        logger_process.info("Cleanup completed.")
    
    # Usage reporting operations
    def get_usage_records(self) -> Dict[str, Dict[str, Any]]:
        """Retrieve usage records for all configured products."""
        logger_usage.info("Retrieving usage report for products.")
        
        products = self.config.get('appConfig', {}).get('products', {})
        if not products:
            logger_usage.warning("No products found in reporting configuration.")
            return {}
        
        usage_data = {}
        for product_id in products:
            try:
                logger_usage.debug(f"[{product_id}]: Processing usage records")
                product_usage = self._get_product_usage_records(product_id)
                
                if product_usage:
                    usage_data[product_id] = product_usage
            except Exception as e:
                logger_usage.exception(f"[{product_id}]: Error getting subscriptions report: {e}")
        
        return usage_data
    
    def _get_product_usage_records(self, product_id: str) -> Optional[Dict[str, Any]]:
        """Get usage records for a specific product."""
        self._set_client_from_product_id(product_id)
        
        report_period = self._get_report_period(product_id)
        if not report_period:
            logger_usage.debug(f"[{product_id}]: Report period is not ready yet. Nothing to do.")
            return None
        
        reactivated_subscriptions = {}
        for report in self.db.reports.suspended.list_reports(product_id=product_id, subscription_status="active"):
            if report.subscription_status == "active":
                reactivated_subscriptions[report.subscription_id] = report

        subscriptions = self.client.get_subscriptions_report(
            product_id=product_id, 
            start_report_time=report_period.start_time, 
            end_report_time=report_period.end_time,
            reactivated_subscriptions=reactivated_subscriptions
        )
        
        usage_data = {
            "start_date": report_period.start_time,
            "end_date": report_period.end_time,
            "subscriptions": subscriptions,
            "suspend_report": False
        }
        
        logger_usage.debug(f"[{product_id}]: Usage data: %s", usage_data)
        logger_usage.info(f"[{product_id}]: Usage records obtained")
        
        return usage_data
    
    def get_cancel_usage_records(self, product_id: str, subscription_id: str) -> Optional[Dict[str, Dict[str, Any]]]:
        """Get usage records for a cancelled subscription."""
        logger_usage.debug(f"[{product_id}]: Processing usage records for canceled subscription {subscription_id}")
        
        try:
            self._set_client_from_product_id(product_id)
            suspension_report = self.db.reports.suspended.get_last(product_id=product_id, subscription_id=subscription_id)
            if suspension_report and suspension_report.subscription_status == 'active':
                start_time = self.utils.convert_to_datetime(suspension_report.end_report_time)
                end_time = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
                scheme = ReportScheme.CUSTOM
                report_period = ReportPeriod(start_time, end_time, scheme)
            else:
                report_period = self._get_report_period(product_id, suspend_request=True)
            # ReportPeriod(start_time, end_time, scheme)
            if not report_period:
                logger_usage.debug(f"[{product_id}]: Report period is not ready yet. Nothing to do.")
                return None
            
            subscriptions = self.client.get_subscriptions_report(
                product_id=product_id, 
                start_report_time=report_period.start_time, 
                end_report_time=report_period.end_time, 
                suspended_subscription_id=subscription_id
            )
            
            logger_usage.debug(f"[{product_id}]: Cancel usage data: %s", subscriptions)
            
            return {
                product_id: {
                    "start_date": report_period.start_time,
                    "end_date": report_period.end_time,
                    "subscriptions": subscriptions,
                    "suspend_report": True
                }
            }
        except Exception as e:
            logger_usage.exception(
                f"[{product_id}]: Error getting cancel usage report for subscription {subscription_id}: {e}"
            )
            return None
    
    def get_uploaded_and_not_accepted_reports(self) -> Dict[str, str]:
        """Get reports that have been uploaded but not yet accepted."""
        logger_usage.info("Retrieving uploaded and not accepted usage reports.")
        
        products = self.config.get('appConfig', {}).get('products', {})
        if not products:
            logger_usage.warning("No products found in configuration.")
            return {}
        
        non_accepted_reports = {}
        for product_id in products:
            try:
                logger_usage.debug(f"[{product_id}]: Processing uploaded and not accepted reports")
                
                report = self.db.reports.get_last(product_id)
                if not report:
                    logger_usage.info(f"[{product_id}]: No reports found.")
                    continue
                
                if report.is_valid and not report.is_submitted:
                    logger_usage.info(
                        f"[{product_id}]: Report {report.report_name} is valid and not submitted."
                    )
                    non_accepted_reports[product_id] = report.report_name
                    
            except Exception as e:
                logger_usage.exception(f"[{product_id}]: Error getting last report: {e}")
        
        return non_accepted_reports
    
    def _get_report_period(self, product_id: str, suspend_request: bool = False) -> Optional[ReportPeriod]:
        """
        Get the report period for a product.
        
        Args:
            product_id: The product ID.
            suspend_request: If True, indicates this is for a suspension request.
            
        Returns:
            The report period configuration.
        """
        products = self.config.get('appConfig', {}).get('products', {})
        if not products:
            raise ValueError("No products configuration found")
        
        product_config = products.get(product_id, {})
        config_scheme = product_config.get('reportPeriod')
        
        if not config_scheme:
            error_msg = f"Report period not defined in configuration file for product ID: {product_id}"
            logger_usage.error(f"[{product_id}]: {error_msg}")
            raise ValueError(error_msg)
        
        return self._report_calculator.calculate_report_period(product_id, config_scheme, suspend_request)


