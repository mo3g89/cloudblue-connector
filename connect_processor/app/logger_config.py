import os
import json
import gzip
import logging
import logging.config
from logging.handlers import TimedRotatingFileHandler


class CompressedTimedRotatingFileHandler(TimedRotatingFileHandler):
    """
    A custom rotating file handler that compresses old log files using gzip.
    It rotates at a configured time interval, then gzips the old log.
    """

    def doRollover(self):
        super().doRollover()
        # After the normal rollover, compress the old log files
        if self.backupCount > 0:
            for s in self.getFilesToDelete():
                # Compress the file s -> s.gz, then remove s
                with open(s, 'rb') as f_in, gzip.open(s + '.gz', 'wb') as f_out:
                    f_out.writelines(f_in)
                os.remove(s)


class LoggerConfigurator:
    """
    Loads logging configuration from a JSON file and applies it
    to the Python logging system.
    """

    def __init__(self, config_path: str):
        self.config_path = config_path

    def configure(self):
        """
        Reads the config file from disk and applies it via dictConfig.
        """
        if not os.path.exists(self.config_path):
            raise FileNotFoundError(f"Logging config file not found: {self.config_path}")

        with open(self.config_path, 'r', encoding='utf-8') as f:
            config_data = json.load(f)

        # Apply the logging configuration
        logging.config.dictConfig(config_data)