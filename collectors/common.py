"""Synchronous polling with one shared request budget per service."""

import logging
import os
import random
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from email.utils import parsedate_to_datetime

USER_AGENT = "SettlementAuditor/0.1 (https://github.com/Rushi1000/settlement-auditor)"


def error_message(exc):
    """Keep public API diagnostics, suppress database connection details."""
    name = type(exc).__name__
    if any(cls.__module__.split(".")[0] == "psycopg" for cls in type(exc).__mro__):
        state = getattr(exc, "sqlstate", None)
        return f"{name} (SQLSTATE {state})" if state else name
    message = str(exc)
    dsn = os.environ.get("AUDITOR_DB_URL")
    if dsn:
        message = message.replace(dsn, "[redacted]")
    if re.search(r"postgres(?:ql)?://|(?:password|passfile|dsn)\s*=", message, re.I):
        return f"{name}: [redacted connection details]"
    return f"{name}: {message}"


def utc(value):
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("missing time zone")
    return stamp.astimezone(UTC)


def number(value):
    if value is None:
        return None
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("non-finite number")
    return result


def retry_after(value):
    if not value:
        return 0
    try:
        if value.isdecimal():
            return int(value)
        return (parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds()
    except (ValueError, TypeError, OverflowError):
        return 0


class PublicAPI:
    def __init__(self, client, spacing, transport_error=TimeoutError):
        self.client = client
        self.spacing = spacing
        self.transport_error = transport_error
        self.next_start = 0.0
        self.failures = 0

    def get(self, path, *, as_text=False, **params):
        for _ in range(3):
            time.sleep(max(0, self.next_start - time.monotonic()))
            self.next_start = time.monotonic() + self.spacing
            retry = 0
            try:
                response = self.client.get(path, params=params)
                received = datetime.now(UTC)
                limits = {k: v for k, v in response.headers.items()
                          if "ratelimit" in k.lower().replace("-", "")
                          or k.lower() == "retry-after"}
                if limits:
                    logging.info("%s rate headers %s", path, limits)
                code = response.status_code
                if code == 200:
                    data = response.text if as_text else response.json()
                    self.failures = 0
                    return data, received
                if code != 429 and code < 500:
                    raise ValueError(f"unexpected HTTP {code}")
                reason = f"HTTP {code}"
                retry = retry_after(response.headers.get("retry-after"))
            except self.transport_error as exc:
                reason = error_message(exc)

            # Carry the cooldown across pages, stations and exhausted retries.
            delay = self.spacing * 2 ** min(self.failures, 5)
            self.failures += 1
            wait = max(retry, delay + random.uniform(0, delay / 2))
            self.next_start = time.monotonic() + wait
            logging.warning("%s %s, waiting %.2fs", path, reason, wait)
        raise RuntimeError("retry budget exhausted")


def poll(api, db, targets, interval, collect):
    while True:
        start = time.monotonic()
        for target in targets:
            try:
                collect(api, db, target)
            except Exception as exc:
                # Isolate a bad response and keep connection details out of logs.
                logging.warning("Skipping %s (%s)", target, error_message(exc))
                if db.closed:
                    raise SystemExit("Database disconnected")
        time.sleep(max(0, start + interval - time.monotonic()))


def run(url, spacing, targets, interval, collect):
    logging.basicConfig(level=logging.INFO)
    dsn = os.environ.get("AUDITOR_DB_URL")
    if not dsn:
        raise SystemExit("Set AUDITOR_DB_URL before starting the collector")

    import httpx
    import psycopg

    try:
        with psycopg.connect(dsn, autocommit=True) as db, httpx.Client(
            base_url=url, headers={"User-Agent": USER_AGENT}, timeout=10
        ) as client:
            poll(PublicAPI(client, spacing, httpx.RequestError),
                 db, targets, interval, collect)
    except KeyboardInterrupt:
        logging.info("Collector stopped")
    except psycopg.Error as exc:
        raise SystemExit(f"Database connection failed ({error_message(exc)})") from None
