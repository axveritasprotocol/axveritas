"""Core Axveritas client: pre-flight checks, clean verified pages, usage, free trial keys, problem reports."""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import httpx

from .errors import (
    AxveritasError,
    BadRequest,
    InvalidKey,
    MissingKey,
    OutOfCredits,
    PaymentRequired,
    RateLimited,
    ScrapeFailed,
)

DEFAULT_BASE_URL = "https://axveritas.com"
USER_AGENT = "axveritas-python/0.1.0"


@dataclass
class Verdict:
    """Result of a pre-flight check: should your agent fetch this URL at all?"""

    url: str
    verdict: str  # "PASSABLE" or "DEAD_END"
    category: str  # ok, blocked, timeout, js_shell, soft_block, soft_404, ...
    reason: str
    http_status: int
    needs_javascript: bool = False
    from_shared_cache: bool = False
    credits_remaining: Optional[int] = None
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def passable(self) -> bool:
        return self.verdict == "PASSABLE"

    @property
    def dead_end(self) -> bool:
        return self.verdict == "DEAD_END"

    def __bool__(self) -> bool:  # `if axveritas.check(url):` reads naturally
        return self.passable


@dataclass
class Page:
    """A page cleaned for an LLM: title, description, headings, links and visible text."""

    url: str
    title: str
    description: str
    headings: List[str]
    links: List[str]
    text: str
    raw_chars: int = 0
    returned_chars: int = 0
    reduction_pct: float = 0.0
    credits_remaining: Optional[int] = None
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    def to_text(self) -> str:
        """Title, description, headings and text joined into one string, ready for a prompt."""
        parts = [self.title, self.description, " | ".join(self.headings), self.text]
        return "\n".join(p for p in parts if p)


class Axveritas:
    """Client for the Axveritas API.

    >>> from axveritas import Axveritas
    >>> ax = Axveritas()                      # reads AXVERITAS_API_KEY from the environment
    >>> ax.check("https://example.com").verdict
    'PASSABLE'
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: float = 30.0,
        agent_id: Optional[str] = None,
        http_client: Optional[httpx.Client] = None,
        max_retry_wait: float = 15.0,
    ) -> None:
        self.max_retry_wait = max_retry_wait  # wait out short rate limits once instead of failing
        self.api_key = (api_key or os.environ.get("AXVERITAS_API_KEY") or "").strip() or None
        self.base_url = (base_url or os.environ.get("AXVERITAS_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.agent_id = agent_id or os.environ.get("AXVERITAS_AGENT_ID") or "axveritas-python"
        self._http = http_client or httpx.Client(timeout=timeout, headers={"User-Agent": USER_AGENT})

    # ── helpers ──────────────────────────────────────────────────────────────
    def _headers(self, need_key: bool) -> Dict[str, str]:
        if self.api_key:
            return {"X-API-Key": self.api_key}
        if need_key:
            raise MissingKey()
        return {}

    def _send(self, method: str, path: str, need_key: bool, payload: Optional[Dict[str, Any]] = None) -> httpx.Response:
        headers = self._headers(need_key)
        resp = self._http.request(method, self.base_url + path, json=payload, headers=headers)
        retry = resp.headers.get("Retry-After", "")
        if resp.status_code == 429 and retry.isdigit() and 0 < int(retry) <= self.max_retry_wait:
            time.sleep(int(retry))
            resp = self._http.request(method, self.base_url + path, json=payload, headers=headers)
        return resp

    def _post(self, path: str, payload: Dict[str, Any], need_key: bool = True) -> Dict[str, Any]:
        return self._handle(self._send("POST", path, need_key, payload), path)

    def _get(self, path: str, need_key: bool = True) -> Dict[str, Any]:
        return self._handle(self._send("GET", path, need_key), path)

    @staticmethod
    def _detail(resp: httpx.Response) -> Any:
        try:
            body = resp.json()
        except ValueError:
            return resp.text[:300]
        return body.get("detail", body) if isinstance(body, dict) else body

    def _handle(self, resp: httpx.Response, path: str) -> Dict[str, Any]:
        if resp.status_code < 400:
            return resp.json()
        detail = self._detail(resp)
        text = detail if isinstance(detail, str) else str(detail)
        if resp.status_code == 401:
            raise InvalidKey(text, status=401)
        if resp.status_code == 402:
            if isinstance(detail, str) and "credits" in detail.lower():
                raise OutOfCredits(text, status=402)
            raise PaymentRequired(
                "This call needs an Axveritas key (free trial: axveritas.get_trial_key('you@company.com')) "
                "or an x402 USDC payment.", status=402, payment=detail if isinstance(detail, dict) else None)
        if resp.status_code == 429:
            retry = resp.headers.get("Retry-After")
            raise RateLimited(text, status=429, retry_after=int(retry) if retry and retry.isdigit() else None)
        if resp.status_code == 422 and path == "/v1/scrape":
            raise ScrapeFailed(text, status=422)
        if resp.status_code in (400, 403, 413, 422):
            raise BadRequest(text, status=resp.status_code)
        raise AxveritasError(f"HTTP {resp.status_code}: {text}", status=resp.status_code)

    # ── API ──────────────────────────────────────────────────────────────────
    def check(self, url: str, force_live: bool = False) -> Verdict:
        """Pre-flight check: PASSABLE or DEAD_END (blocked, timeout, JavaScript-only, CAPTCHA wall, soft 404...)."""
        d = self._post("/v1/preflight", {"target_url": url, "caller_agent_id": self.agent_id,
                                         "force_live_probe": bool(force_live)})
        return Verdict(
            url=d.get("target_url", url), verdict=d.get("verdict", ""), category=d.get("category", ""),
            reason=d.get("reason", ""), http_status=int(d.get("http_status") or 0),
            needs_javascript=bool(d.get("needs_javascript")),
            from_shared_cache=d.get("telemetry_source") == "WAZE_SHARED_TELEMETRY",
            credits_remaining=d.get("credits_remaining"), raw=d)

    def scrape(self, url: str, required_keys: Sequence[str] = ("title", "text")) -> Page:
        """Fetch a page as clean, verified data (~90%+ smaller than raw HTML). Raises ScrapeFailed if
        the page is blocked or a required field is missing."""
        d = self._post("/v1/scrape", {"target_url": url, "required_keys": list(required_keys),
                                      "caller_agent_id": self.agent_id})
        v = d.get("verified_data") or {}
        s = d.get("savings") or {}
        return Page(
            url=v.get("url", url), title=v.get("title", ""), description=v.get("description", ""),
            headings=list(v.get("headings") or []), links=list(v.get("links") or []), text=v.get("text", ""),
            raw_chars=int(s.get("raw_page_chars") or 0), returned_chars=int(s.get("returned_chars") or 0),
            reduction_pct=float(s.get("reduction_pct") or 0.0), credits_remaining=d.get("credits_remaining"), raw=d)

    def fetch_if_passable(self, url: str, required_keys: Sequence[str] = ("title", "text")) -> Optional[Page]:
        """Check first; return the clean page only if it's worth reading, else None (no scrape credit used)."""
        return self.scrape(url, required_keys) if self.check(url).passable else None

    def usage(self) -> Dict[str, Any]:
        """Credits left, dead ends avoided and tokens saved for this key."""
        return self._get("/v1/usage")

    def get_trial_key(self, email: str, use_it: bool = True) -> str:
        """Get a free trial key (100 pre-flight checks + 10 scrapes, no card). It is also emailed to you.
        With use_it=True this client starts using it right away."""
        d = self._post("/v1/trial-key", {"email": email}, need_key=False)
        key = d.get("api_key", "")
        if use_it and key:
            self.api_key = key
        return key

    def report_problem(self, message: str, url: Optional[str] = None, kind: str = "wrong_verdict",
                       verdict_seen: Optional[str] = None, contact: Optional[str] = None) -> str:
        """Report a wrong verdict, a bug or an idea. Free, no key needed. Returns the report id."""
        d = self._post("/v1/feedback", {"message": message, "kind": kind, "target_url": url,
                                        "verdict_seen": verdict_seen, "contact": contact}, need_key=False)
        return d.get("report_id", "")

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "Axveritas":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()
