"""Retry logic for failed translations and API errors.

Two retry layers:

1. **API level** (``call_with_retries``): wraps a provider call; retries on
   transient errors (rate limits, timeouts, 5xx) with exponential backoff
   and honours a cancel flag between attempts. Never retries on
   authentication/configuration errors.

2. **Item level** (``retry_failed_items``): after a batch is validated,
   segments whose placeholders were dropped/garbled are re-requested alone
   (small batches give the model the best chance to behave).
"""

import time

from core.utils.exceptions import (
    ProviderCancelledError,
    ProviderError,
    ProviderNotConfiguredError,
)

# Errors that are worth retrying (message substrings, lower-case).
_TRANSIENT_MARKERS = (
    "rate limit",
    "ratelimit",
    "429",
    "timeout",
    "timed out",
    "connection",
    "502",
    "503",
    "504",
    "overloaded",
    "temporarily",
    "server error",
    "500",
)


class RetryManager:

    def __init__(self, max_retries: int = 2, backoff_base: float = 1.5):
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        self.max_retries = max_retries
        self.backoff_base = backoff_base

    @staticmethod
    def is_transient(error) -> bool:
        """Decide whether *error* (exception or message) is retryable."""
        if isinstance(error, ProviderNotConfiguredError):
            return False
        message = str(error).lower()
        return any(marker in message for marker in _TRANSIENT_MARKERS)

    def call_with_retries(self, fn, cancel_check=None, on_retry=None):
        """Call ``fn()`` retrying transient failures.

        ``on_retry(attempt, error, wait_seconds)`` is reported so the UI can
        show live status. Raises the last error when retries are exhausted.
        """
        last_error = None
        for attempt in range(self.max_retries + 1):
            if cancel_check and cancel_check():
                raise ProviderCancelledError("عملیات توسط کاربر لغو شد.", "Cancelled by user.")
            try:
                return fn()
            except ProviderCancelledError:
                raise
            except (ProviderError, Exception) as error:  # noqa: BLE001 - deliberate
                last_error = error
                if attempt >= self.max_retries or not self.is_transient(error):
                    raise
                wait = self.backoff_base ** attempt
                if on_retry:
                    on_retry(attempt + 1, error, wait)
                time.sleep(wait)
        raise last_error

    def plan_item_retries(self, failed_ids, max_rounds: int = 2):
        """Yield rounds of failed ids to re-request (all of them each round;
        the caller removes the ones that succeed)."""
        current = list(failed_ids)
        for _ in range(max_rounds):
            if not current:
                return
            yield list(current)
            # caller mutates `current` through the returned rounds list


def retry_failed_items(failed_map, single_fn, max_rounds=2, cancel_check=None, on_progress=None):
    """Retry failed segments one-by-one (or in tiny groups).

    *failed_map*: {segment_id: error}
    *single_fn*: callable(segment_id) → str translation  (raises on failure)
    Returns {segment_id: translation} for the ones that recovered; the rest
    stay failed.
    """
    recovered = {}
    pending = dict(failed_map)

    for _ in range(max_rounds):
        if not pending:
            break
        still_failed = {}
        for segment_id, error in list(pending.items()):
            if cancel_check and cancel_check():
                return recovered, pending
            try:
                recovered[segment_id] = single_fn(segment_id)
            except Exception as retry_error:  # noqa: BLE001
                still_failed[segment_id] = str(retry_error) or str(error)
            if on_progress:
                on_progress(segment_id)
        pending = still_failed

    return recovered, pending
