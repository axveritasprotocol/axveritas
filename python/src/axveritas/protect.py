"""protect(): add Axveritas to existing agents with one line.

    import axveritas
    axveritas.protect()          # every GET your agent makes with requests or httpx is checked first

Dead ends (blocked pages, timeouts, JavaScript-only shells, CAPTCHA walls, soft 404s) raise DeadEndError
before any bytes are fetched, so the agent's normal error handling skips them. Verdicts are cached per site
for 6 hours, so a crawl of one site costs one check, not one per page.

It fails open: if Axveritas can't answer (no key, out of credits, network trouble), the request goes ahead
exactly as before and a single warning is logged. It never makes an agent worse.
"""
from __future__ import annotations

import ipaddress
import logging
import threading
import time
from typing import Callable, Dict, Iterable, Optional, Tuple
from urllib.parse import urlparse

from .errors import AxveritasError, DeadEndError

log = logging.getLogger("axveritas")

PAGE_LEVEL = {"broken", "soft_404"}  # these verdicts are about one page, not the whole site
_CACHE_SECONDS = 6 * 3600

_state = {"on": False, "client": None, "mode": "raise", "on_dead_end": None, "skip": (), "warned": False}
_cache: Dict[str, Tuple[float, object]] = {}
_lock = threading.Lock()
_local = threading.local()
_originals: Dict[str, Callable] = {}


def _should_check(method: str, url: str) -> bool:
    if (method or "").upper() != "GET":
        return False
    try:
        u = urlparse(str(url))
    except Exception:
        return False
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host:
        return False
    client = _state["client"]
    if client is not None and host == (urlparse(client.base_url).hostname or "").lower():
        return False  # never check calls to Axveritas itself
    if host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local:
            return False
    except ValueError:
        pass
    return not any(host == s or host.endswith("." + s) for s in _state["skip"])


def _cached(url: str):
    host = (urlparse(url).hostname or "").lower()
    now = time.time()
    with _lock:
        for key in (url, host):
            hit = _cache.get(key)
            if hit and now - hit[0] < _CACHE_SECONDS:
                return hit[1]
    return None


def _remember(url: str, verdict) -> None:
    key = url if verdict.category in PAGE_LEVEL else (urlparse(url).hostname or "").lower()
    with _lock:
        _cache[key] = (time.time(), verdict)
        if len(_cache) > 5000:
            _cache.pop(next(iter(_cache)))


def _guard(method: str, url: str) -> None:
    """Runs before an outgoing request. Raises DeadEndError, or returns to let the request proceed."""
    if not _state["on"] or getattr(_local, "busy", False) or not _should_check(method, url):
        return
    url = str(url)
    verdict = _cached(url)
    if verdict is None:
        _local.busy = True
        try:
            verdict = _state["client"].check(url)
        except AxveritasError as e:
            if not _state["warned"]:
                log.warning("axveritas.protect(): check skipped, request allowed (%s)", e)
                _state["warned"] = True
            return
        except Exception as e:  # network trouble etc.: fail open
            log.debug("axveritas.protect(): check failed, request allowed (%s)", e)
            return
        finally:
            _local.busy = False
        _remember(url, verdict)
    if verdict.dead_end:
        if _state["on_dead_end"] is not None:
            _state["on_dead_end"](verdict)
        if _state["mode"] == "warn":
            log.warning("axveritas: %s is a dead end (%s: %s)", url, verdict.category, verdict.reason)
            return
        raise DeadEndError(url, verdict.category, verdict.reason)


def _patch_requests() -> None:
    try:
        import requests
    except ImportError:
        return
    original = requests.Session.request
    _originals["requests"] = original

    def request(self, method, url, *args, **kwargs):
        _guard(method, url)
        return original(self, method, url, *args, **kwargs)

    requests.Session.request = request


def _patch_httpx() -> None:
    try:
        import httpx
    except ImportError:
        return
    sync_send, async_send = httpx.Client.send, httpx.AsyncClient.send
    _originals["httpx.Client.send"], _originals["httpx.AsyncClient.send"] = sync_send, async_send

    def send(self, request, *args, **kwargs):
        _guard(request.method, str(request.url))
        return sync_send(self, request, *args, **kwargs)

    async def asend(self, request, *args, **kwargs):
        import asyncio
        await asyncio.to_thread(_guard, request.method, str(request.url))
        return await async_send(self, request, *args, **kwargs)

    httpx.Client.send = send
    httpx.AsyncClient.send = asend


def protect(
    api_key: Optional[str] = None,
    mode: str = "raise",
    on_dead_end: Optional[Callable] = None,
    skip_domains: Iterable[str] = (),
    client=None,
) -> None:
    """Check every GET made with `requests` or `httpx` before it goes out.

    mode="raise" (default): dead ends raise axveritas.DeadEndError, so the agent skips them.
    mode="warn": dead ends are only logged and the request still goes out.
    on_dead_end: optional callback(verdict) for your own logging or metrics.
    skip_domains: sites you never want checked (e.g. your own APIs).
    """
    from .client import Axveritas

    if mode not in ("raise", "warn"):
        raise ValueError("mode must be 'raise' or 'warn'")
    _state.update(client=client or Axveritas(api_key=api_key), mode=mode, on_dead_end=on_dead_end,
                  skip=tuple(s.lower().lstrip(".") for s in skip_domains), warned=False)
    if not _state["on"]:
        _patch_requests()
        _patch_httpx()
        _state["on"] = True


def unprotect() -> None:
    """Undo protect(): requests and httpx go back to normal."""
    if not _state["on"]:
        return
    try:
        import requests
        if "requests" in _originals:
            requests.Session.request = _originals["requests"]
    except ImportError:
        pass
    try:
        import httpx
        if "httpx.Client.send" in _originals:
            httpx.Client.send = _originals["httpx.Client.send"]
            httpx.AsyncClient.send = _originals["httpx.AsyncClient.send"]
    except ImportError:
        pass
    _state["on"] = False
    with _lock:
        _cache.clear()
