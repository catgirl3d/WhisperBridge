"""
Logger configuration for WhisperBridge.
"""

import sys
from pathlib import Path

from loguru import logger

from ..services.config_service import ConfigService
from .config import ensure_config_dir


def get_log_path() -> Path:
    """Get the log directory path."""
    return ensure_config_dir() / "logs"


def setup_logging(config_service: ConfigService):
    """Configure Loguru logger based on application settings."""
    # The first read loads settings.json: hold its warnings until the sinks below exist
    early_messages = []
    logger.remove()
    logger.add(early_messages.append, level="WARNING")

    # Read settings with safe fallbacks
    log_level = (config_service.get_setting("log_level") or "INFO").upper()
    log_to_file = bool(config_service.get_setting("log_to_file") or False)
    max_log_size = int(config_service.get_setting("max_log_size") or 10)
    logger.remove()

    # Check if console is available (not None in windowed builds)
    console_available = sys.stderr is not None

    # Console logger (only if available)
    if console_available:
        logger.add(
            sys.stderr,
            level=log_level,
            format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - <level>{message}</level>",
            colorize=True,
            diagnose=False,  # True would print local variables, API keys among them
        )

    # File logger (always enabled for frozen builds or if configured)
    if log_to_file or getattr(sys, 'frozen', False):
        try:
            log_path = get_log_path()
            log_path.mkdir(parents=True, exist_ok=True)
            log_file = log_path / "whisperbridge.log"

            logger.add(
                log_file,
                level=log_level,
                rotation=f"{max_log_size} MB",
                retention="10 days",
                compression="zip",
                encoding="utf-8",
                format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level: <8} | {name}:{function}:{line} - {message}",
                enqueue=True,  # Make logging non-blocking
                backtrace=True,
                diagnose=False,
            )
        except Exception:
            # Fallback: log to null sink if file logging fails
            logger.add(lambda msg: None, level=log_level)

    logger.info("Logger initialized")
    for message in early_messages:
        logger.log(message.record["level"].name, message.record["message"])
