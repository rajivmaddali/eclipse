"""Append-only audit log -- the thing the login footer's "access is logged" claim
actually refers to. One line per event, plain text so it's greppable without tooling.
Rotates at 5MB/5 backups so an internal tool left running for months doesn't fill disk."""
import logging
import os
from logging.handlers import RotatingFileHandler

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "logs")
os.makedirs(LOG_DIR, exist_ok=True)

_logger = logging.getLogger("eclipse.audit")
_logger.setLevel(logging.INFO)
_handler = RotatingFileHandler(os.path.join(LOG_DIR, "audit.log"), maxBytes=5_000_000, backupCount=5)
_handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", datefmt="%Y-%m-%dT%H:%M:%SZ"))
_logger.addHandler(_handler)
_logger.propagate = False


def log(event, username=None, ip=None, **fields):
    parts = [f"event={event}", f"user={username or '-'}", f"ip={ip or '-'}"]
    for key, value in fields.items():
        parts.append(f"{key}={value}")
    _logger.info(" ".join(parts))
