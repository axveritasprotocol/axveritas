"""Axveritas: know if a website will block your AI agent before it fetches, and get clean pages ~90% smaller.

Quick start:
    import axveritas
    axveritas.get_trial_key("you@company.com")      # free: 100 checks + 10 scrapes, no card
    axveritas.check("https://example.com")           # Verdict(verdict='PASSABLE', ...)
    axveritas.scrape("https://example.com").text     # clean page text

Retrofit existing agents in one line:
    axveritas.protect()

Docs: https://axveritas.com/docs
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

from .client import Axveritas, Page, Verdict
from .errors import (
    AxveritasError,
    BadRequest,
    DeadEndError,
    InvalidKey,
    MissingKey,
    OutOfCredits,
    PaymentRequired,
    RateLimited,
    ScrapeFailed,
)
from .protect import protect, unprotect

__version__ = "0.1.0"
__all__ = [
    "Axveritas", "Verdict", "Page", "check", "scrape", "fetch_if_passable", "usage", "get_trial_key",
    "report_problem", "protect", "unprotect", "AxveritasError", "MissingKey", "InvalidKey", "PaymentRequired",
    "OutOfCredits", "RateLimited", "ScrapeFailed", "BadRequest", "DeadEndError",
]

_default: Optional[Axveritas] = None


def _client() -> Axveritas:
    global _default
    if _default is None:
        _default = Axveritas()
    return _default


def check(url: str, force_live: bool = False) -> Verdict:
    """Pre-flight check: PASSABLE or DEAD_END with the reason."""
    return _client().check(url, force_live=force_live)


def scrape(url: str, required_keys: Sequence[str] = ("title", "text")) -> Page:
    """The page as clean, verified data."""
    return _client().scrape(url, required_keys)


def fetch_if_passable(url: str, required_keys: Sequence[str] = ("title", "text")) -> Optional[Page]:
    """Check first; return the clean page only if it's worth reading, else None."""
    return _client().fetch_if_passable(url, required_keys)


def usage() -> Dict[str, Any]:
    """Credits left and savings for your key."""
    return _client().usage()


def get_trial_key(email: str) -> str:
    """Free trial key by email (also emailed to you). The module starts using it right away."""
    return _client().get_trial_key(email, use_it=True)


def report_problem(message: str, url: Optional[str] = None, kind: str = "wrong_verdict", **kw: Any) -> str:
    """Report a wrong verdict, bug or idea (free)."""
    return _client().report_problem(message, url=url, kind=kind, **kw)
