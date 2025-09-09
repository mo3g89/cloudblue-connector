import logging
import os
from pathlib import Path
from typing import Union

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import (
    Encoding, NoEncryption, PrivateFormat, PublicFormat
)

logger = logging.getLogger("Connector_consumption")

# Constants
DEFAULT_RSA_KEY_PATH = "/etc/cloudblue-connector/connector.pem"
RSA_KEY_SIZE = 4096
RSA_PUBLIC_EXPONENT = 65537


class EncryptionError(Exception):
    """Custom exception for encryption-related errors."""
    pass


class PasswordEncryptor:
    """Handles RSA encryption and decryption of passwords."""
    
    def __init__(self, rsa_key_path: str = DEFAULT_RSA_KEY_PATH):
        """
        Initialize the password encryptor.
        
        Args:
            rsa_key_path: Path to the RSA private key file.
        """
        self.rsa_key_path = Path(rsa_key_path)
        logger.debug(f"Initializing PasswordEncryptor with key path: {self.rsa_key_path}")
        
        # Ensure private key exists and has proper permissions
        self._ensure_private_key_exists()
        
        # Load the private key
        self._private_key = self._load_private_key()
        self._public_key = self._private_key.public_key()
    
    def _ensure_private_key_exists(self) -> None:
        """Ensure that a private key file exists, creating it if necessary."""
        if not self.rsa_key_path.exists():
            logger.info(f"RSA private key not found at {self.rsa_key_path}. Generating new key pair.")
            self._generate_key_pair()
        else:
            # Ensure proper permissions on existing key file
            self._set_secure_permissions()
            logger.debug("Existing RSA private key found and verified")
    
    def _generate_key_pair(self) -> None:
        """
        Generate a new RSA key pair and save it to the specified path.
        
        Raises:
            EncryptionError: If key generation or saving fails.
        """
        try:
            logger.info("Generating new RSA key pair...")
            
            # Generate private key
            private_key = rsa.generate_private_key(
                public_exponent=RSA_PUBLIC_EXPONENT,
                key_size=RSA_KEY_SIZE,
                backend=default_backend()
            )
            
            # Serialize private key
            private_key_pem = private_key.private_bytes(
                encoding=Encoding.PEM,
                format=PrivateFormat.PKCS8,
                encryption_algorithm=NoEncryption()
            )
            
            # Ensure directory exists
            self.rsa_key_path.parent.mkdir(parents=True, exist_ok=True)
            
            # Write private key to file
            with open(self.rsa_key_path, 'wb') as f:
                f.write(private_key_pem)
            
            # Set secure permissions (owner read/write only)
            self._set_secure_permissions()
            
            logger.info(f"RSA key pair generated and saved to {self.rsa_key_path}")
            
        except Exception as e:
            error_msg = f"Failed to generate RSA key pair: {e}"
            logger.exception(error_msg)
            raise EncryptionError(error_msg) from e
    
    def _set_secure_permissions(self) -> None:
        """Set secure file permissions (600) for the private key file."""
        try:
            # Set permissions to 600 (owner read/write only)
            os.chmod(self.rsa_key_path, 0o600)
            logger.debug(f"Set secure permissions on {self.rsa_key_path}")
        except OSError as e:
            logger.warning(f"Could not set secure permissions on {self.rsa_key_path}: {e}")
    
    def _load_private_key(self) -> rsa.RSAPrivateKey:
        """
        Load the RSA private key from file.
        
        Returns:
            The loaded RSA private key.
            
        Raises:
            EncryptionError: If the key cannot be loaded.
        """
        try:
            with open(self.rsa_key_path, 'rb') as f:
                private_key_data = f.read()
            
            private_key = serialization.load_pem_private_key(
                private_key_data,
                password=None,
                backend=default_backend()
            )
            
            if not isinstance(private_key, rsa.RSAPrivateKey):
                raise EncryptionError("Loaded key is not an RSA private key")
            
            logger.debug("RSA private key loaded successfully")
            return private_key
            
        except Exception as e:
            error_msg = f"Failed to load RSA private key from {self.rsa_key_path}: {e}"
            logger.exception(error_msg)
            raise EncryptionError(error_msg) from e
    
    def encrypt_password(self, password: str) -> bytes:
        """
        Encrypt a password using RSA public key encryption.
        
        Args:
            password: The plain text password to encrypt.
        
        Returns:
            The encrypted password as bytes.
            
        Raises:
            EncryptionError: If encryption fails.
        """
        if not password:
            raise ValueError("Password cannot be empty")
        
        try:
            password_bytes = password.encode('utf-8')
            
            # Encrypt using OAEP padding with SHA-256
            encrypted_password = self._public_key.encrypt(
                password_bytes,
                padding.OAEP(
                    mgf=padding.MGF1(algorithm=hashes.SHA256()),
                    algorithm=hashes.SHA256(),
                    label=None
                )
            )
            
            logger.debug("Password encrypted successfully")
            return encrypted_password
            
        except Exception as e:
            error_msg = f"Failed to encrypt password: {e}"
            logger.exception(error_msg)
            raise EncryptionError(error_msg) from e
    
    def decrypt_password(self, encrypted_password: Union[bytes, str]) -> str:
        """
        Decrypt a password using RSA private key decryption.
        
        Args:
            encrypted_password: The encrypted password as bytes or base64 string.
        
        Returns:
            The decrypted password as a plain text string.
            
        Raises:
            EncryptionError: If decryption fails.
        """
        if not encrypted_password:
            raise ValueError("Encrypted password cannot be empty")
        
        try:
            # Handle both bytes and string input
            if isinstance(encrypted_password, str):
                import base64
                encrypted_bytes = base64.b64decode(encrypted_password)
            else:
                encrypted_bytes = encrypted_password
            
            # Decrypt using OAEP padding with SHA-256
            decrypted_bytes = self._private_key.decrypt(
                encrypted_bytes,
                padding.OAEP(
                    mgf=padding.MGF1(algorithm=hashes.SHA256()),
                    algorithm=hashes.SHA256(),
                    label=None
                )
            )
            
            password = decrypted_bytes.decode('utf-8')
            logger.debug("Password decrypted successfully")
            return password
            
        except Exception as e:
            error_msg = f"Failed to decrypt password: {e}"
            logger.exception(error_msg)
            raise EncryptionError(error_msg) from e


# Legacy class for backward compatibility
class ConnectorPasswords(PasswordEncryptor):
    """
    Legacy class for backward compatibility.
    
    This class maintains the old interface while using the new PasswordEncryptor
    implementation internally.
    """
    
    def __init__(self, rsa_key_path: str = DEFAULT_RSA_KEY_PATH):
        """Initialize with legacy interface."""
        super().__init__(rsa_key_path)
        logger.debug("ConnectorPasswords initialized (legacy mode)")
    
    def encode_password(self, password: str) -> bytes:
        """Legacy method name for encrypt_password."""
        return self.encrypt_password(password)
    
    def decode_password(self, encrypted_password: bytes) -> str:
        """Legacy method name for decrypt_password."""
        return self.decrypt_password(encrypted_password)