import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

logger = logging.getLogger("Connector_consumption")

# Constants
SQLITE_TIMEOUT = 30.0  # seconds
PRAGMA_SETTINGS = [
    "PRAGMA foreign_keys = ON",
    "PRAGMA journal_mode = WAL",
    "PRAGMA synchronous = NORMAL",
    "PRAGMA temp_store = MEMORY",
    "PRAGMA mmap_size = 268435456",  # 256MB
]


class DatabaseError(Exception):
    """Custom exception for database-related errors."""
    pass


class BaseModel:
    """Base database model providing common database operations."""
    
    def __init__(self, db_path: str):
        """
        Initialize the base model.
        
        Args:
            db_path: Path to the SQLite database file.
        """
        self._db_path = str(Path(db_path).resolve())
        logger.debug(f"BaseModel initialized with database: {self._db_path}")
        self._ensure_database_directory()
    
    def _ensure_database_directory(self) -> None:
        """Ensure the database directory exists."""
        db_path = Path(self._db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
    
    @contextmanager
    def _get_connection(self):
        """
        Get a database connection with proper error handling and cleanup.
        
        Yields:
            sqlite3.Connection: Database connection.
        """
        conn = None
        try:
            conn = sqlite3.connect(self._db_path, timeout=SQLITE_TIMEOUT)
            conn.row_factory = sqlite3.Row  # Enable dict-like access
            
            # Apply pragma settings for better performance
            for pragma in PRAGMA_SETTINGS:
                conn.execute(pragma)
            
            yield conn
            
        except sqlite3.Error as e:
            if conn:
                conn.rollback()
            logger.exception(f"Database error: {e}")
            raise DatabaseError(f"Database operation failed: {e}") from e
        except Exception as e:
            if conn:
                conn.rollback()
            logger.exception(f"Unexpected error in database operation: {e}")
            raise
        finally:
            if conn:
                conn.close()
                logger.debug("Database connection closed")
    
    def execute_query(
        self,
        query: str,
        params: Tuple[Any, ...] = (),
        fetchone: bool = False,
        fetchall: bool = False,
        return_lastrowid: bool = False
    ) -> Optional[Union[sqlite3.Row, List[sqlite3.Row], int]]:
        """
        Execute a database query with parameters.
        
        Args:
            query: SQL query string.
            params: Query parameters tuple.
            fetchone: If True, return a single row.
            fetchall: If True, return all rows.
            return_lastrowid: If True, return the last inserted row ID.
            
        Returns:
            Query result based on fetch parameters.
            
        Raises:
            DatabaseError: If the query execution fails.
        """
        logger.debug(f"Executing query: {query}")
        logger.debug(f"Query parameters: {params}")
        
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            conn.commit()
            
            result = self._process_query_result(cursor, fetchone, fetchall, return_lastrowid)
            logger.debug(f"Query executed successfully, result type: {type(result)}")
            
            return result
    
    def execute_many(self, query: str, params_list: List[Tuple[Any, ...]]) -> None:
        """
        Execute a query multiple times with different parameters.
        
        Args:
            query: SQL query string.
            params_list: List of parameter tuples.
            
        Raises:
            DatabaseError: If the query execution fails.
        """
        logger.debug(f"Executing query {len(params_list)} times: {query[:100]}...")
        
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.executemany(query, params_list)
            conn.commit()
            
        logger.debug(f"Batch query executed successfully")
    
    def _process_query_result(
        self,
        cursor: sqlite3.Cursor,
        fetchone: bool,
        fetchall: bool,
        return_lastrowid: bool
    ) -> Optional[Union[sqlite3.Row, List[sqlite3.Row], int]]:
        """Process the result of a query execution."""
        if return_lastrowid:
            result = cursor.lastrowid
            logger.debug(f"Returning lastrowid: {result}")
        elif fetchone:
            result = cursor.fetchone()
            logger.debug(f"Fetched one row: {bool(result)}")
        elif fetchall:
            result = cursor.fetchall()
            logger.debug(f"Fetched {len(result) if result else 0} rows")
        else:
            result = None
        
        return result
    
    def verify_or_init_db(self, schema: Dict[str, str]) -> None:
        """
        Verify database schema exists or initialize it.
        
        Args:
            schema: Dictionary mapping table names to CREATE TABLE SQL statements.
            
        Raises:
            DatabaseError: If schema initialization fails.
        """
        logger.debug("Verifying or initializing database schema")
        
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            for table_name, create_sql in schema.items():
                if self._table_exists(cursor, table_name):
                    logger.debug(f"Table '{table_name}' already exists")
                else:
                    logger.debug(f"Creating table '{table_name}'")
                    cursor.execute(create_sql)
            
            conn.commit()
        
        logger.debug("Database schema verification/initialization completed")
    
    def _table_exists(self, cursor: sqlite3.Cursor, table_name: str) -> bool:
        """Check if a table exists in the database."""
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,)
        )
        return cursor.fetchone() is not None
    
    def get_table_info(self, table_name: str) -> List[sqlite3.Row]:
        """
        Get information about a table's columns.
        
        Args:
            table_name: Name of the table.
            
        Returns:
            List of column information rows.
        """
        query = f"PRAGMA table_info({table_name})"
        return self.execute_query(query, fetchall=True) or []
    
    def vacuum_database(self) -> None:
        """Optimize the database by running VACUUM."""
        logger.info("Running database VACUUM operation")
        with self._get_connection() as conn:
            conn.execute("VACUUM")
        logger.info("Database VACUUM completed")
    
    def get_database_size(self) -> int:
        """
        Get the database file size in bytes.
        
        Returns:
            Database file size in bytes.
        """
        try:
            return Path(self._db_path).stat().st_size
        except FileNotFoundError:
            return 0
