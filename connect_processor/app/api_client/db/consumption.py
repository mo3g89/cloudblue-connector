import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Union

from connect_processor.app.api_client.db.base import BaseModel, DatabaseError
from connect_processor.app.api_client.db.consumption_suspended import SuspendedReportsModel

logger = logging.getLogger("Connector_consumption")

# Constants
CONSUMPTION_REPORTS_TABLE_NAME = "consumption_reports"


class ConsumptionReportNotFoundError(Exception):
    """Exception raised when a consumption report is not found."""
    pass


@dataclass
class ConsumptionReport:
    """Data class representing a consumption report."""
    id: int
    product_id: str
    report_name: str
    start_report_time: str
    end_report_time: str
    is_valid: bool
    is_submitted: bool
    report_path: Optional[str] = None
    
    @classmethod
    def from_row(cls, row: Union[tuple, list]) -> 'ConsumptionReport':
        """
        Create a ConsumptionReport instance from a database row.
        
        Args:
            row: Database row as tuple or list.
            
        Returns:
            ConsumptionReport instance.
        """
        return cls(
            id=row[0],
            product_id=row[1],
            report_name=row[2],
            start_report_time=row[3],
            end_report_time=row[4],
            is_valid=bool(row[5]),
            is_submitted=bool(row[6]),
            report_path=row[7] if len(row) > 7 else None,
        )


class ConsumptionReportsModel(BaseModel):
    """Database model for managing consumption reports."""
    
    def __init__(self, db_path: str):
        """
        Initialize the consumption reports model.
        
        Args:
            db_path: Path to the database file.
        """
        super().__init__(db_path)
        logger.debug("Initializing ConsumptionReportsModel")
        self._db_path = db_path
        self._suspended = None
        self.verify_or_init_db(self._get_table_schema())
    
    @property
    def suspended(self) -> SuspendedReportsModel:
        """Get the suspended reports model."""
        if self._suspended is None:
            self._suspended = SuspendedReportsModel(self._db_path)
        return self._suspended
    
    def _get_table_schema(self) -> Dict[str, str]:
        """Get the database schema for the consumption reports table."""
        return {
            CONSUMPTION_REPORTS_TABLE_NAME: """
                CREATE TABLE IF NOT EXISTS consumption_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id TEXT NOT NULL,
                    report_name TEXT NOT NULL UNIQUE,
                    start_report_time TEXT NOT NULL,
                    end_report_time TEXT NOT NULL,
                    is_valid INTEGER NOT NULL DEFAULT 0,
                    is_submitted INTEGER NOT NULL DEFAULT 0,
                    report_path TEXT
                );
            """
        }
    
    def get_last(self, product_id: str, check_valid: bool = True) -> Optional[ConsumptionReport]:
        """
        Get the last consumption report for a product.
        
        Args:
            product_id: The product ID.
            check_valid: If True, only return valid reports. If False, return any report.
            
        Returns:
            The last consumption report or None if not found.
            
        Raises:
            DatabaseError: If the database operation fails.
        """
        if not product_id or not product_id.strip():
            raise ValueError("Product ID cannot be empty")
        
        logger.debug(f"Getting last consumption report for product_id: {product_id} (check_valid={check_valid})")
        
        try:
            # Build query conditionally based on check_valid parameter
            if check_valid:
                query = """
                    SELECT id, product_id, report_name, start_report_time, end_report_time,
                           is_valid, is_submitted, report_path
                    FROM consumption_reports
                    WHERE product_id = ? AND is_valid = 1
                    ORDER BY id DESC
                    LIMIT 1
                """
            else:
                query = """
                    SELECT id, product_id, report_name, start_report_time, end_report_time,
                           is_valid, is_submitted, report_path
                    FROM consumption_reports
                    WHERE product_id = ?
                    ORDER BY id DESC
                    LIMIT 1
                """
            
            row = self.execute_query(query, (product_id.strip(),), fetchone=True)
            
            if not row:
                logger.debug(f"No consumption report found for product_id: {product_id}")
                return None
            
            logger.debug(f"Found consumption report for product_id: {product_id}")
            return ConsumptionReport.from_row(row)
            
        except Exception as e:
            error_msg = f"Failed to get last report for product '{product_id}': {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def create(
        self,
        product_id: str,
        report_name: str,
        start_report_time: str,
        end_report_time: str,
        is_valid: bool = False,
        is_submitted: bool = False,
        report_path: Optional[str] = None
    ) -> int:
        """
        Create a new consumption report.
        
        Args:
            product_id: The product ID.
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
        
        logger.debug(f"Creating consumption report for product_id: {product_id}")
        
        try:
            query = """
                INSERT INTO consumption_reports (
                    product_id, report_name, start_report_time, end_report_time,
                    is_valid, is_submitted, report_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """
            new_id = self.execute_query(
                query,
                (product_id, report_name, start_report_time, end_report_time,
                 int(is_valid), int(is_submitted), report_path),
                return_lastrowid=True
            )
            
            logger.info(f"Created consumption report with id: {new_id}")
            return new_id
            
        except Exception as e:
            error_msg = f"Failed to create consumption report: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def report_exists(self, report_name: str) -> bool:
        """
        Check if a report exists by name.
        
        Args:
            report_name: The report name.
            
        Returns:
            True if the report exists, False otherwise.
        """
        if not report_name or not report_name.strip():
            return False
        
        logger.debug(f"Checking existence of report with name: {report_name}")
        
        try:
            query = "SELECT 1 FROM consumption_reports WHERE report_name = ? LIMIT 1"
            row = self.execute_query(query, (report_name.strip(),), fetchone=True)
            exists = row is not None
            
            logger.debug(f"Report {report_name} exists: {exists}")
            return exists
            
        except Exception as e:
            logger.exception(f"Error checking report existence for '{report_name}': {e}")
            return False

    def list_reports(
        self,
        product_id: Optional[str] = None,
        is_valid: Optional[bool] = None,
        is_submitted: Optional[bool] = None
    ) -> List[ConsumptionReport]:
        """
        List consumption reports with optional filters.
        
        Args:
            product_id: Optional product ID filter.
            is_valid: Optional validity filter.
            is_submitted: Optional submission filter.
            
        Returns:
            List of consumption reports.
            
        Raises:
            DatabaseError: If the database operation fails.
        """
        logger.debug(
            f"Listing reports with filters - product_id: {product_id}, "
            f"is_valid: {is_valid}, is_submitted: {is_submitted}"
        )
        
        try:
            query = """
                SELECT id, product_id, report_name, start_report_time, end_report_time,
                       is_valid, is_submitted, report_path
                FROM consumption_reports
            """
            
            filters = []
            params = []
            
            if product_id is not None and product_id.strip():
                filters.append("product_id = ?")
                params.append(product_id.strip())
            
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
            reports = [ConsumptionReport.from_row(row) for row in rows] if rows else []
            
            logger.debug(f"Found {len(reports)} reports")
            return reports
            
        except Exception as e:
            error_msg = f"Failed to list reports: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def set_valid(self, report_name: str) -> bool:
        """Set a report as valid."""
        logger.debug(f"Setting report {report_name} as valid")
        return self._update_validity(report_name, is_valid=True)

    def set_invalid(self, report_name: str) -> bool:
        """Set a report as invalid."""
        logger.debug(f"Setting report {report_name} as invalid")
        return self._update_validity(report_name, is_valid=False)

    def set_submitted(self, report_name: str) -> bool:
        """Set a report as submitted."""
        logger.debug(f"Setting report {report_name} as submitted")
        return self._update_submission(report_name, is_submitted=True)

    def set_unsubmitted(self, report_name: str) -> bool:
        """Set a report as unsubmitted."""
        logger.debug(f"Setting report {report_name} as unsubmitted")
        return self._update_submission(report_name, is_submitted=False)

    def edit_report(
        self,
        report_id: int,
        product_id: Optional[str] = None,
        report_name: Optional[str] = None,
        start_report_time: Optional[str] = None,
        end_report_time: Optional[str] = None,
        is_valid: Optional[bool] = None,
        is_submitted: Optional[bool] = None,
        report_path: Optional[str] = None
    ) -> bool:
        """
        Edit a report by its ID.
        
        Args:
            report_id: The report ID.
            product_id: Optional new product ID.
            report_name: Optional new report name.
            start_report_time: Optional new start time.
            end_report_time: Optional new end time.
            is_valid: Optional new validity status.
            is_submitted: Optional new submission status.
            report_path: Optional new report path.
            
        Returns:
            True if the report was updated, False if not found.
            
        Raises:
            ValueError: If no updates are provided.
            DatabaseError: If the database operation fails.
        """
        logger.debug(f"Editing report with id: {report_id}")
        
        updates = []
        params = []
        
        if product_id is not None:
            if not product_id.strip():
                raise ValueError("Product ID cannot be empty")
            updates.append("product_id = ?")
            params.append(product_id.strip())
        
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
            query = f"UPDATE consumption_reports SET {', '.join(updates)} WHERE id = ?"
            
            # Check if any rows were affected
            rows_before = self._get_report_count_by_id(report_id)
            if rows_before == 0:
                logger.warning(f"Report not found for edit: {report_id}")
                return False
            
            self.execute_query(query, tuple(params))
            logger.info(f"Edited report with id: {report_id}. Updated fields: {len(updates)}")
            return True
            
        except Exception as e:
            error_msg = f"Failed to edit report {report_id}: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def delete_report(self, report_id: int) -> bool:
        """
        Delete a report by its ID.
        
        Args:
            report_id: The report ID.
            
        Returns:
            True if the report was deleted, False if not found.
            
        Raises:
            DatabaseError: If the database operation fails.
        """
        logger.debug(f"Deleting report with id: {report_id}")
        
        try:
            # Check if report exists
            if self._get_report_count_by_id(report_id) == 0:
                logger.warning(f"Report not found for deletion: {report_id}")
                return False
            
            query = "DELETE FROM consumption_reports WHERE id = ?"
            self.execute_query(query, (report_id,))
            
            logger.info(f"Deleted report with id: {report_id}")
            return True
            
        except Exception as e:
            error_msg = f"Failed to delete report {report_id}: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def clear_reports(self, product_id: Optional[str] = None) -> int:
        """
        Clear all reports for a product except the last (latest) report.
        
        Args:
            product_id: Optional product ID. If None, clears for all products.
            
        Returns:
            The number of reports cleared.
            
        Raises:
            DatabaseError: If the database operation fails.
        """
        logger.info(f"Clearing reports for product: {product_id or 'all'}")
        
        try:
            if product_id and product_id.strip():
                return self._clear_reports_for_product(product_id.strip())
            else:
                return self._clear_reports_for_all_products()
                
        except Exception as e:
            error_msg = f"Failed to clear reports: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def _clear_reports_for_product(self, product_id: str) -> int:
        """Clear reports for a specific product."""
        last_report = self.get_last(product_id)
        if not last_report:
            logger.info(f"No reports found for product_id: {product_id}. Nothing to clear.")
            return 0
        
        # Count reports before deletion
        count_query = "SELECT COUNT(*) FROM consumption_reports WHERE product_id = ? AND id != ?"
        count_result = self.execute_query(count_query, (product_id, last_report.id), fetchone=True)
        count = count_result[0] if count_result else 0
        
        if count > 0:
            delete_query = "DELETE FROM consumption_reports WHERE product_id = ? AND id != ?"
            self.execute_query(delete_query, (product_id, last_report.id))
            logger.info(f"Cleared {count} reports for product {product_id} except the last report (id: {last_report.id})")
        
        return count

    def _clear_reports_for_all_products(self) -> int:
        """Clear reports for all products."""
        # Get the latest report ID for each product
        query = "SELECT product_id, MAX(id) as last_id FROM consumption_reports GROUP BY product_id"
        rows = self.execute_query(query, fetchall=True)
        
        total_cleared = 0
        
        if rows:
            for product_id, last_id in rows:
                # Count reports before deletion
                count_query = "SELECT COUNT(*) FROM consumption_reports WHERE product_id = ? AND id != ?"
                count_result = self.execute_query(count_query, (product_id, last_id), fetchone=True)
                count = count_result[0] if count_result else 0
                
                if count > 0:
                    delete_query = "DELETE FROM consumption_reports WHERE product_id = ? AND id != ?"
                    self.execute_query(delete_query, (product_id, last_id))
                    logger.info(f"Cleared {count} reports for product {product_id} except the last report (id: {last_id})")
                    total_cleared += count
        
        if total_cleared == 0:
            logger.info("No reports found to clear")
        
        return total_cleared

    def _get_report_count_by_id(self, report_id: int) -> int:
        """Get the count of reports with the given ID (0 or 1)."""
        try:
            query = "SELECT COUNT(*) FROM consumption_reports WHERE id = ?"
            result = self.execute_query(query, (report_id,), fetchone=True)
            return result[0] if result else 0
        except Exception as e:
            logger.exception(f"Failed to get report count by id: {e}")
            return 0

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

    def _update_validity(self, report_name: str, is_valid: bool) -> bool:
        """Update the validity status of a report."""
        try:
            query = "UPDATE consumption_reports SET is_valid = ? WHERE report_name = ?"
            self.execute_query(query, (int(is_valid), report_name))
            logger.info(f"Updated validity for report {report_name} to {is_valid}")
            return True
        except Exception as e:
            logger.exception(f"Failed to update validity for report {report_name}: {e}")
            raise DatabaseError(f"Failed to update report validity: {e}") from e

    def _update_submission(self, report_name: str, is_submitted: bool) -> bool:
        """Update the submission status of a report."""
        try:
            query = "UPDATE consumption_reports SET is_submitted = ? WHERE report_name = ?"
            self.execute_query(query, (int(is_submitted), report_name))
            logger.info(f"Updated submission for report {report_name} to {is_submitted}")
            return True
        except Exception as e:
            logger.exception(f"Failed to update submission for report {report_name}: {e}")
            raise DatabaseError(f"Failed to update report submission: {e}") from e
