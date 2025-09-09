import logging
from pathlib import Path
from typing import Optional

from connect_processor.app.api_client.db.consumption import ConsumptionReportsModel
from connect_processor.app.api_client.db.passwords import PasswordsModel

logger = logging.getLogger("Connector_consumption")

# Constants
DEFAULT_DB_PATH = "/var/lib/cloudblue-connector/connector_db.sqlite3"


class ConnectorDb:
    """Main database connector that manages all database models."""
    
    def __init__(self, db_path: Optional[str] = None):
        """
        Initialize the connector database.
        
        Args:
            db_path: Path to the SQLite database file. If None, uses default path.
        """
        self._db_path = db_path or DEFAULT_DB_PATH
        logger.debug(f"Initializing ConnectorDb with database: {self._db_path}")
        
        self._ensure_db_directory()
        self._initialize_models()
    
    def _ensure_db_directory(self) -> None:
        """Ensure the database directory exists."""
        db_path = Path(self._db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
    
    def _initialize_models(self) -> None:
        """Initialize all database models."""
        try:
            self.passwords = PasswordsModel(self._db_path)
            self.reports = ConsumptionReportsModel(self._db_path)
            logger.debug("Successfully initialized all database models")
        except Exception as e:
            logger.exception(f"Failed to initialize database models: {e}")
            raise
    
    @property
    def db_path(self) -> str:
        """Get the database file path."""
        return self._db_path
    
    def close(self) -> None:
        """Close database connections and cleanup resources."""
        # Future: Add cleanup logic if needed
        logger.debug("Database connections closed")
    
    def __enter__(self):
        """Context manager entry."""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit with cleanup."""
        self.close()


