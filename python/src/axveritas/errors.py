"""Errors raised by the Axveritas client. All inherit from AxveritasError."""
from __future__ import annotations

from typing import Any, Dict, Optional


class AxveritasError(Exception):
    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.status = status


class MissingKey(AxveritasError):
    def __init__(self) -> None:
        super().__init__(
            "No Axveritas key. Set AXVERITAS_API_KEY, pass api_key=..., or get a free one in code: "
            "axveritas.get_trial_key('you@company.com') (100 checks + 10 scrapes, no card)."
        )


class InvalidKey(AxveritasError):
    """The key is wrong or switched off."""


class PaymentRequired(AxveritasError):
    """No key and no x402 payment. `payment` holds the x402 payment details for wallet-enabled agents."""

    def __init__(self, message: str, status: Optional[int] = 402, payment: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message, status)
        self.payment = payment


class OutOfCredits(PaymentRequired):
    """The key has no credits left. The message includes upgrade links."""


class RateLimited(AxveritasError):
    def __init__(self, message: str, status: Optional[int] = 429, retry_after: Optional[int] = None) -> None:
        super().__init__(message, status)
        self.retry_after = retry_after


class ScrapeFailed(AxveritasError):
    """The page was blocked, unavailable, or missing a required field (nothing useful to read)."""


class BadRequest(AxveritasError):
    """The URL or input was rejected (for example a private or malformed link)."""


class DeadEndError(AxveritasError):
    """Raised by protect() when an agent tries to fetch a URL Axveritas reports as a dead end."""

    def __init__(self, url: str, category: str, reason: str) -> None:
        super().__init__(f"Axveritas: skipping dead end {url} ({category}: {reason})")
        self.url = url
        self.category = category
        self.reason = reason
