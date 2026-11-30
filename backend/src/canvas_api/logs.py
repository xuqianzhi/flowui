"""The app's own log lines: failures and payment events, without anyone's
email or phone number. One JSON object a line on Cloud Run (so each has its
severity there), plain text elsewhere."""

from __future__ import annotations

import json
import logging
import os
import re
import sys

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"\+\d[\d ()-]{7,}\d")


def scrub(text: str) -> str:
    return _PHONE.sub("[phone]", _EMAIL.sub("[email]", text))


class _Formatter(logging.Formatter):
    def __init__(self, as_json: bool) -> None:
        super().__init__("%(levelname)s %(name)s: %(message)s")
        self._json = as_json

    def format(self, record: logging.LogRecord) -> str:
        if not self._json:
            return scrub(super().format(record))
        message = f"{record.name}: {record.getMessage()}"
        if record.exc_info:  # the traceback, for Error Reporting
            message += "\n" + self.formatException(record.exc_info)
        return json.dumps({"severity": record.levelname, "message": scrub(message)})


def setup() -> None:
    """Send this package's log lines (info and up) to stderr, once."""
    package = logging.getLogger(__package__)
    if package.handlers:
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_Formatter(as_json=bool(os.environ.get("K_SERVICE"))))
    package.addHandler(handler)
    package.setLevel(logging.INFO)
