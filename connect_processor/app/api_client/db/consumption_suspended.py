import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Union

from connect_processor.app.api_client.db.base import BaseModel, DatabaseError

logger = logging.getLogger("Connector_consumption")

# Constants
CONSUMPTION_SUSPEND_REPORTS_TABLE_NAME = "consumption_suspend_reports"


@dataclass
class ConsumptionSuspendReport:
    """Data class representing a consumption suspend report."""
    id: int
    product_id: str
    subscription_id: str
    subscription_status: str
    report_name: str
    start_report_time: str
    end_report_time: str
    is_valid: bool
    is_submitted: bool
    report_path: Optional[str] = None
    
    @classmethod
    def from_row(cls, row: Union[tuple, list]) -> 'ConsumptionSuspendReport':
        """
        Create a ConsumptionSuspendReport instance from a database row.
        
        Args:
            row: Database row as tuple or list.
            
        Returns:
            ConsumptionSuspendReport instance.
        """
        return cls(
            id=row[0],
            product_id=row[1],
            subscription_id=row[2],
            subscription_status=row[3],
            report_name=row[4],
            start_report_time=row[5],
            end_report_time=row[6],
            is_valid=bool(row[7]),
            is_submitted=bool(row[8]),
            report_path=row[9] if len(row) > 9 else None,
        )


class SuspendedReportsModel(BaseModel):
    """Database model for managing suspended consumption reports."""
    
    def __init__(self, db_path: str):
        """
        Initialize the suspended reports model.
        
        Args:
            db_path: Path to the database file.
        """
        super().__init__(db_path)
        logger.debug("Initializing SuspendedReportsModel")
        self.verify_or_init_db(self._get_table_schema())
    
    def _get_table_schema(self) -> Dict[str, str]:
        """Get the database schema for the suspended reports table."""
        return {
            CONSUMPTION_SUSPEND_REPORTS_TABLE_NAME: """
                CREATE TABLE IF NOT EXISTS consumption_suspend_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id TEXT NOT NULL,
                    subscription_id TEXT NOT NULL,
                    subscription_status TEXT NOT NULL CHECK(subscription_status IN ('active', 'suspended', 'deleted')),
                    report_name TEXT NOT NULL UNIQUE,
                    start_report_time TEXT NOT NULL,
                    end_report_time TEXT NOT NULL,
                    is_valid INTEGER NOT NULL DEFAULT 0,
                    is_submitted INTEGER NOT NULL DEFAULT 0,
                    report_path TEXT
                );
            """
        }

    def create(
        self,
        product_id: str,
        subscription_id: str,
        subscription_status: str,
        report_name: str,
        start_report_time: str,
        end_report_time: str,
        is_valid: bool = False,
        is_submitted: bool = False,
        report_path: Optional[str] = None
    ) -> int:
        """
        Create a new suspended consumption report.
        
        Args:
            product_id: The product ID.
            subscription_id: The subscription ID.
            subscription_status: The subscription status ('active', 'suspended', or 'deleted').
            report_name: The report name.
            start_report_time: Start time of the report period.
            end_report_time: End time of the report period.
            is_valid: Whether the report is valid.
            is_submitted: Whether the report is submitted.
            report_path: Optional path to the report file.
            
        Returns:
            The ID of the created report.
            
        Raises:
            ValueError: If required parameters are invalid.
            DatabaseError: If the database operation fails.
        """
        self._validate_report_data(product_id, report_name, start_report_time, end_report_time)
        if not subscription_id or not subscription_id.strip():
            raise ValueError("Subscription ID cannot be empty")
        if subscription_status not in ('active', 'suspended', 'deleted'):
            raise ValueError("Invalid subscription status. Must be one of: active, suspended, deleted")
        
        logger.debug(f"Creating suspended consumption report for product_id: {product_id}, subscription_id: {subscription_id}")
        
        try:
            query = """
                INSERT INTO consumption_suspend_reports (
                    product_id, subscription_id, subscription_status, report_name,
                    start_report_time, end_report_time, is_valid, is_submitted, report_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
            new_id = self.execute_query(
                query,
                (product_id, subscription_id, subscription_status, report_name,
                 start_report_time, end_report_time, int(is_valid), int(is_submitted), report_path),
                return_lastrowid=True
            )
            
            logger.info(f"Created suspended consumption report with id: {new_id}")
            return new_id
            
        except Exception as e:
            error_msg = f"Failed to create suspended consumption report: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def list_reports(
        self,
        product_id: Optional[str] = None,
        subscription_id: Optional[str] = None,
        subscription_status: Optional[str] = None,
        is_valid: Optional[bool] = None,
        is_submitted: Optional[bool] = None
    ) -> List[ConsumptionSuspendReport]:
        """
        List suspended consumption reports with optional filters.
        
        Args:
            product_id: Optional product ID filter.
            subscription_id: Optional subscription ID filter.
            subscription_status: Optional subscription status filter ('active', 'suspended', or 'deleted').
            is_valid: Optional validity filter.
            is_submitted: Optional submission filter.
            
        Returns:
            List of suspended consumption reports.
            
        Raises:
            DatabaseError: If the database operation fails.
            ValueError: If an invalid subscription status is provided.
        """
        logger.debug(
            f"Listing suspended reports with filters - product_id: {product_id}, "
            f"subscription_id: {subscription_id}, subscription_status: {subscription_status}, "
            f"is_valid: {is_valid}, is_submitted: {is_submitted}"
        )
        
        try:
            query = """
                SELECT id, product_id, subscription_id, subscription_status, report_name,
                       start_report_time, end_report_time, is_valid, is_submitted, report_path
                FROM consumption_suspend_reports
            """
            
            filters = []
            params = []
            
            if product_id is not None and product_id.strip():
                filters.append("product_id = ?")
                params.append(product_id.strip())
            
            if subscription_id is not None and subscription_id.strip():
                filters.append("subscription_id = ?")
                params.append(subscription_id.strip())

            if subscription_status is not None:
                if subscription_status not in ('active', 'suspended', 'deleted'):
                    raise ValueError("Invalid subscription status. Must be one of: active, suspended, deleted")
                filters.append("subscription_status = ?")
                params.append(subscription_status)
            
            if is_valid is not None:
                filters.append("is_valid = ?")
                params.append(int(is_valid))
            
            if is_submitted is not None:
                filters.append("is_submitted = ?")
                params.append(int(is_submitted))
            
            if filters:
                query += " WHERE " + " AND ".join(filters)
            
            query += " ORDER BY id DESC"
            
            logger.debug(f"Executing query: {query} with params: {params}")
            
            rows = self.execute_query(query, tuple(params), fetchall=True)
            reports = [ConsumptionSuspendReport.from_row(row) for row in rows] if rows else []
            
            logger.debug(f"Found {len(reports)} suspended reports")
            return reports
            
        except Exception as e:
            error_msg = f"Failed to list suspended reports: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def delete_report(self, report_id: int) -> bool:
        """
        Delete a suspended report by its ID.
        
        Args:
            report_id: The report ID.
            
        Returns:
            True if the report was deleted, False if not found.
            
        Raises:
            DatabaseError: If the database operation fails.
        """
        logger.debug(f"Deleting suspended report with id: {report_id}")
        
        try:
            # Check if report exists
            query = "SELECT COUNT(*) FROM consumption_suspend_reports WHERE id = ?"
            result = self.execute_query(query, (report_id,), fetchone=True)
            if result[0] == 0:
                logger.warning(f"Suspended report not found for deletion: {report_id}")
                return False
            
            query = "DELETE FROM consumption_suspend_reports WHERE id = ?"
            self.execute_query(query, (report_id,))
            
            logger.debug(f"Deleted suspended report with id: {report_id}")
            return True
            
        except Exception as e:
            error_msg = f"Failed to delete suspended report {report_id}: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def _validate_report_data(
        self,
        product_id: str,
        report_name: str,
        start_report_time: str,
        end_report_time: str
    ) -> None:
        """Validate report data before creation."""
        if not product_id or not product_id.strip():
            raise ValueError("Product ID cannot be empty")
        
        if not report_name or not report_name.strip():
            raise ValueError("Report name cannot be empty")
        
        if not start_report_time or not start_report_time.strip():
            raise ValueError("Start report time cannot be empty")
        
        if not end_report_time or not end_report_time.strip():
            raise ValueError("End report time cannot be empty")

    def get_last(self, product_id: str, subscription_id: Optional[str] = None, check_valid: bool = True) -> Optional[ConsumptionSuspendReport]:
        """
        Get the last suspended consumption report for a product and optionally a subscription.
        
        Args:
            product_id: The product ID.
            subscription_id: Optional subscription ID filter.
            check_valid: If True, only return valid reports. If False, return any report.
            
        Returns:
            The last suspended consumption report or None if not found.
            
        Raises:
            DatabaseError: If the database operation fails.
        """
        if not product_id or not product_id.strip():
            raise ValueError("Product ID cannot be empty")
        
        logger.debug(f"Getting last suspended report for product_id: {product_id}, subscription_id: {subscription_id} (check_valid={check_valid})")
        
        try:
            filters = ["product_id = ?"]
            params = [product_id.strip()]
            
            if subscription_id:
                filters.append("subscription_id = ?")
                params.append(subscription_id.strip())
            
            if check_valid:
                filters.append("is_valid = 1")
            
            query = f"""
                SELECT id, product_id, subscription_id, subscription_status, report_name,
                       start_report_time, end_report_time, is_valid, is_submitted, report_path
                FROM consumption_suspend_reports
                WHERE {' AND '.join(filters)}
                ORDER BY id DESC
                LIMIT 1
            """
            
            row = self.execute_query(query, tuple(params), fetchone=True)
            
            if not row:
                logger.debug(f"No suspended report found for product_id: {product_id}, subscription_id: {subscription_id}")
                return None
            
            logger.debug(f"Found suspended report for product_id: {product_id}, subscription_id: {subscription_id}")
            return ConsumptionSuspendReport.from_row(row)
            
        except Exception as e:
            error_msg = f"Failed to get last suspended report for product '{product_id}': {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def report_exists(self, report_name: str) -> bool:
        """
        Check if a suspended report exists by name.
        
        Args:
            report_name: The report name.
            
        Returns:
            True if the report exists, False otherwise.
        """
        if not report_name or not report_name.strip():
            return False
        
        logger.debug(f"Checking existence of suspended report with name: {report_name}")
        
        try:
            query = "SELECT 1 FROM consumption_suspend_reports WHERE report_name = ? LIMIT 1"
            row = self.execute_query(query, (report_name.strip(),), fetchone=True)
            exists = row is not None
            
            logger.debug(f"Suspended report {report_name} exists: {exists}")
            return exists
            
        except Exception as e:
            logger.exception(f"Error checking suspended report existence for '{report_name}': {e}")
            return False

    def set_valid(self, report_name: str) -> bool:
        """Set a suspended report as valid."""
        logger.debug(f"Setting suspended report {report_name} as valid")
        return self._update_validity(report_name, is_valid=True)

    def set_invalid(self, report_name: str) -> bool:
        """Set a suspended report as invalid."""
        logger.debug(f"Setting suspended report {report_name} as invalid")
        return self._update_validity(report_name, is_valid=False)

    def set_submitted(self, report_name: str) -> bool:
        """Set a suspended report as submitted."""
        logger.debug(f"Setting suspended report {report_name} as submitted")
        return self._update_submission(report_name, is_submitted=True)

    def set_unsubmitted(self, report_name: str) -> bool:
        """Set a suspended report as unsubmitted."""
        logger.debug(f"Setting suspended report {report_name} as unsubmitted")
        return self._update_submission(report_name, is_submitted=False)

    def edit_report(
        self,
        report_id: int,
        product_id: Optional[str] = None,
        subscription_id: Optional[str] = None,
        subscription_status: Optional[str] = None,
        report_name: Optional[str] = None,
        start_report_time: Optional[str] = None,
        end_report_time: Optional[str] = None,
        is_valid: Optional[bool] = None,
        is_submitted: Optional[bool] = None,
        report_path: Optional[str] = None
    ) -> bool:
        """
        Edit a suspended report by its ID.
        
        Args:
            report_id: The report ID.
            product_id: Optional new product ID.
            subscription_id: Optional new subscription ID.
            subscription_status: Optional new subscription status.
            report_name: Optional new report name.
            start_report_time: Optional new start time.
            end_report_time: Optional new end time.
            is_valid: Optional new validity status.
            is_submitted: Optional new submission status.
            report_path: Optional new report path.
            
        Returns:
            True if the report was updated, False if not found.
            
        Raises:
            ValueError: If no updates are provided or if subscription_status is invalid.
            DatabaseError: If the database operation fails.
        """
        logger.debug(f"Editing suspended report with id: {report_id}")
        
        updates = []
        params = []
        
        if product_id is not None:
            if not product_id.strip():
                raise ValueError("Product ID cannot be empty")
            updates.append("product_id = ?")
            params.append(product_id.strip())
        
        if subscription_id is not None:
            if not subscription_id.strip():
                raise ValueError("Subscription ID cannot be empty")
            updates.append("subscription_id = ?")
            params.append(subscription_id.strip())
        
        if subscription_status is not None:
            if subscription_status not in ('active', 'suspended', 'deleted'):
                raise ValueError("Invalid subscription status. Must be one of: active, suspended, deleted")
            updates.append("subscription_status = ?")
            params.append(subscription_status)
        
        if report_name is not None:
            if not report_name.strip():
                raise ValueError("Report name cannot be empty")
            updates.append("report_name = ?")
            params.append(report_name.strip())
        
        if start_report_time is not None:
            updates.append("start_report_time = ?")
            params.append(start_report_time)
        
        if end_report_time is not None:
            updates.append("end_report_time = ?")
            params.append(end_report_time)
        
        if is_valid is not None:
            updates.append("is_valid = ?")
            params.append(int(is_valid))
        
        if is_submitted is not None:
            updates.append("is_submitted = ?")
            params.append(int(is_submitted))
        
        if report_path is not None:
            updates.append("report_path = ?")
            params.append(report_path)
        
        if not updates:
            raise ValueError("No fields provided to update")
        
        try:
            params.append(report_id)
            query = f"UPDATE consumption_suspend_reports SET {', '.join(updates)} WHERE id = ?"
            
            # Check if any rows were affected
            rows_before = self._get_report_count_by_id(report_id)
            if rows_before == 0:
                logger.warning(f"Suspended report not found for edit: {report_id}")
                return False
            
            self.execute_query(query, tuple(params))
            logger.debug(f"Edited suspended report with id: {report_id}. Updated fields: {len(updates)}")
            return True
            
        except Exception as e:
            error_msg = f"Failed to edit suspended report {report_id}: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def clear_reports(self, product_id: str, subscription_status: str = 'active', subscription_id: str = None) -> int:
        """
        Clear all suspended reports for a product with specified subscription status.
        
        Args:
            product_id: The product ID to clear reports for.
            subscription_status: The subscription status ('active', 'suspended', or 'deleted'). Defaults to 'active'.
            subscription_id: Optional subscription ID to filter reports. If provided, only clears reports for this specific subscription.
            
        Returns:
            The number of reports cleared.
            
        Raises:
            DatabaseError: If the database operation fails.
            ValueError: If product_id is empty or subscription_status is invalid.
        """
        if not product_id or not product_id.strip():
            raise ValueError("Product ID cannot be empty")
        
        if subscription_status not in ('active', 'suspended', 'deleted'):
            raise ValueError("Invalid subscription status. Must be one of: active, suspended, deleted")
        
        product_id = product_id.strip()
        logger.debug(f"Clearing suspended reports for product: {product_id}, status: {subscription_status}")
        
        try:
            delete_query = """
                DELETE FROM consumption_suspend_reports 
                WHERE product_id = ? AND subscription_status = ?
            """
            params = [product_id, subscription_status]
            
            if subscription_id:
                delete_query += " AND subscription_id = ?"
                params.append(subscription_id)
                logger.debug(f"Cleared reports for product {product_id}, status {subscription_status}, subscription {subscription_id}")
            else:
                logger.debug(f"Cleared reports for product {product_id}, status {subscription_status}")
            
            self.execute_query(delete_query, tuple(params))
            return True
                
        except Exception as e:
            error_msg = f"Failed to clear suspended reports: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def _get_report_count_by_id(self, report_id: int) -> int:
        """Get the count of reports with the given ID (0 or 1)."""
        try:
            query = "SELECT COUNT(*) FROM consumption_suspend_reports WHERE id = ?"
            result = self.execute_query(query, (report_id,), fetchone=True)
            return result[0] if result else 0
        except Exception as e:
            logger.exception(f"Failed to get suspended report count by id: {e}")
            return 0

    def _update_validity(self, report_name: str, is_valid: bool) -> bool:
        """Update the validity status of a suspended report."""
        try:
            query = "UPDATE consumption_suspend_reports SET is_valid = ? WHERE report_name = ?"
            self.execute_query(query, (int(is_valid), report_name))
            logger.debug(f"Updated validity for suspended report {report_name} to {is_valid}")
            return True
        except Exception as e:
            logger.exception(f"Failed to update validity for suspended report {report_name}: {e}")
            raise DatabaseError(f"Failed to update suspended report validity: {e}") from e

    def _update_submission(self, report_name: str, is_submitted: bool) -> bool:
        """Update the submission status of a suspended report."""
        try:
            query = "UPDATE consumption_suspend_reports SET is_submitted = ? WHERE report_name = ?"
            self.execute_query(query, (int(is_submitted), report_name))
            logger.debug(f"Updated submission for suspended report {report_name} to {is_submitted}")
            return True
        except Exception as e:
            logger.exception(f"Failed to update submission for suspended report {report_name}: {e}")
            raise DatabaseError(f"Failed to update suspended report submission: {e}") from e

    def set_subscription_status(self, subscription_id: str, new_status: str) -> bool:
        """
        Update the subscription status for a given subscription ID.
        
        Args:
            subscription_id: The subscription ID to update.
            new_status: The new status ('active', 'suspended', or 'deleted').
            
        Returns:
            True if the status was updated, False if subscription not found.
            
        Raises:
            ValueError: If subscription_id is empty or new_status is invalid.
            DatabaseError: If the database operation fails.
        """
        if not subscription_id or not subscription_id.strip():
            raise ValueError("Subscription ID cannot be empty")
            
        if new_status not in ('active', 'suspended', 'deleted'):
            raise ValueError("Invalid subscription status. Must be one of: active, suspended, deleted")
            
        logger.debug(f"Setting subscription status to {new_status} for subscription: {subscription_id}")
        
        try:
            # Check if subscription exists
            check_query = "SELECT COUNT(*) FROM consumption_suspend_reports WHERE subscription_id = ?"
            result = self.execute_query(check_query, (subscription_id.strip(),), fetchone=True)
            if result[0] == 0:
                logger.warning(f"No suspended report found for subscription: {subscription_id}")
                return False
            
            # Update the status
            update_query = "UPDATE consumption_suspend_reports SET subscription_status = ? WHERE subscription_id = ?"
            self.execute_query(update_query, (new_status, subscription_id.strip()))
            
            logger.debug(f"Updated subscription status to {new_status} for subscription: {subscription_id}")
            return True
            
        except Exception as e:
            error_msg = f"Failed to update subscription status for {subscription_id}: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e 