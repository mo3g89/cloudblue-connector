"""
Database module for CloudBlue connector.

This module provides database models and utilities for managing:
- Connector database connection and configuration
- Password encryption and secure storage
- Consumption reports and usage tracking
"""

from .base import BaseModel, DatabaseError
from .connector_db import ConnectorDb
from .consumption import (
    ConsumptionReportsModel,
    ConsumptionReport,
    ConsumptionReportNotFoundError,
)
from .consumption_suspended import ConsumptionSuspendReport, SuspendedReportsModel
from .pass_encryptor import PasswordEncryptor, EncryptionError, ConnectorPasswords
from .passwords import PasswordsModel, PasswordNotFoundError

# Legacy aliases for backward compatibility
Consumption = ConsumptionReportsModel
Passwords = PasswordsModel

__all__ = [
    # Core database components
    'BaseModel',
    'ConnectorDb',
    'DatabaseError',
    
    # Consumption reports
    'ConsumptionReportsModel',
    'ConsumptionReport', 
    'ConsumptionReportNotFoundError',
    'ConsumptionSuspendReport',
    'SuspendedReportsModel',
    'Consumption',  # Legacy alias
    
    # Password management
    'PasswordsModel',
    'PasswordNotFoundError',
    'Passwords',  # Legacy alias
    
    # Encryption utilities
    'PasswordEncryptor',
    'EncryptionError',
    'ConnectorPasswords',  # Legacy alias
]

__version__ = "2.0.0"

