import logging
from typing import List, Optional, Tuple, Dict

from connect_processor.app.api_client.db.base import BaseModel, DatabaseError
from connect_processor.app.api_client.db.pass_encryptor import (
    PasswordEncryptor,
    EncryptionError,
    DEFAULT_RSA_KEY_PATH
)

logger = logging.getLogger("Connector_main")

# Constants
PASSWORDS_TABLE_NAME = "passwords"


class PasswordNotFoundError(Exception):
    """Exception raised when a password is not found."""
    pass


class PasswordsModel(BaseModel):
    """Database model for managing encrypted passwords."""

    def __init__(self, db_path: str, rsa_private_key_path: Optional[str] = None):
        """
        Initialize the passwords model.

        Args:
            db_path: Path to the database file.
            rsa_private_key_path: Path to the RSA private key file.
        """
        super().__init__(db_path)
        logger.debug("Initializing PasswordsModel")

        # Initialize encryption
        key_path = rsa_private_key_path or DEFAULT_RSA_KEY_PATH
        self._encryptor = PasswordEncryptor(key_path)

        # Initialize database schema
        self.verify_or_init_db(self._get_table_schema())

    def _get_table_schema(self) -> Dict[str, str]:
        """Get the database schema for the passwords table."""
        return {
            PASSWORDS_TABLE_NAME: """
                CREATE TABLE IF NOT EXISTS passwords (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, 
                    service_name TEXT NOT NULL UNIQUE, 
                    service_password TEXT NOT NULL
                );
            """
        }

    def set_password(self, service: str, password: str) -> None:
        """
        Set (create or update) a password for a service.

        Args:
            service: The service name.
            password: The plain text password.

        Raises:
            DatabaseError: If the database operation fails.
            EncryptionError: If password encryption fails.
        """
        if not service or not service.strip():
            raise ValueError("Service name cannot be empty")

        if not password:
            raise ValueError("Password cannot be empty")

        service = service.strip()
        logger.debug(f"Setting password for service: {service}")

        try:
            encrypted_password = self._encryptor.encrypt_password(password)
            query = "INSERT OR REPLACE INTO passwords (service_name, service_password) VALUES (?, ?)"
            self.execute_query(query, (service, encrypted_password))
            logger.info(f"Password set successfully for service: {service}")

        except EncryptionError:
            logger.exception(f"Failed to encrypt password for service: {service}")
            raise
        except Exception as e:
            error_msg = f"Failed to set password for service '{service}': {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def get_password(self, service: str) -> str:
        """
        Get a decrypted password for a service.

        Args:
            service: The service name.

        Returns:
            The decrypted password.

        Raises:
            PasswordNotFoundError: If the password is not found.
            EncryptionError: If password decryption fails.
            DatabaseError: If the database operation fails.
        """
        if not service or not service.strip():
            raise ValueError("Service name cannot be empty")

        service = service.strip()
        logger.debug(f"Getting password for service: {service}")

        try:
            query = "SELECT service_password FROM passwords WHERE service_name = ?"
            row = self.execute_query(query, (service,), fetchone=True)

            if not row or row[0] is None:
                raise PasswordNotFoundError(f"Password not found for service: {service}")

            encrypted_password = row[0]
            password = self._encryptor.decrypt_password(encrypted_password)

            logger.debug(f"Password retrieved successfully for service: {service}")
            return password

        except PasswordNotFoundError:
            raise
        except EncryptionError:
            logger.exception(f"Failed to decrypt password for service: {service}")
            raise
        except Exception as e:
            error_msg = f"Failed to get password for service '{service}': {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def list_passwords(self, service: Optional[str] = None) -> List[Tuple[int, str]]:
        """
        List all services with passwords (without decrypting the passwords).

        Args:
            service: Optional service name filter.

        Returns:
            List of tuples containing (id, service_name).
        """
        logger.debug(f"Listing services with filter: {service}")

        try:
            if service and service.strip():
                query = """
                    SELECT id, service_name 
                    FROM passwords 
                    WHERE service_name LIKE ? 
                    ORDER BY service_name
                """
                params = (f"%{service.strip()}%",)
            else:
                query = """
                    SELECT id, service_name 
                    FROM passwords 
                    ORDER BY service_name
                """
                params = ()

            rows = self.execute_query(query, params, fetchall=True)
            return [(row[0], row[1]) for row in rows] if rows else []

        except Exception as e:
            error_msg = f"Failed to list services: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    def delete_password(self, service_id: int) -> bool:
        """
        Delete a password by service ID.

        Args:
            service_id: The service ID to delete.

        Returns:
            True if a password was deleted, False if not found.

        Raises:
            DatabaseError: If the database operation fails.
        """
        logger.debug(f"Deleting password by ID: {service_id}")

        try:
            # Check if the record exists before deletion
            count_query = "SELECT COUNT(*) FROM passwords WHERE id = ?"
            count_result = self.execute_query(count_query, (service_id,), fetchone=True)
            exists = count_result and count_result[0] > 0

            if exists:
                query = "DELETE FROM passwords WHERE id = ?"
                self.execute_query(query, (service_id,))
                logger.info(f"Password deleted successfully: {service_id}")
                return True
            else:
                logger.info(f"Password not found for deletion: {service_id}")
                return False

        except Exception as e:
            error_msg = f"Failed to delete password: {e}"
            logger.exception(error_msg)
            raise DatabaseError(error_msg) from e

    # Legacy methods for backward compatibility
    def decode_password(self, encrypted_password: bytes) -> str:
        """Legacy method for backward compatibility."""
        return self._encryptor.decrypt_password(encrypted_password)