"""LangChain integration: tools for agents and a drop-in document loader.

    pip install "axveritas[langchain]"

    from axveritas.langchain import AxveritasLoader, get_tools
    docs = AxveritasLoader(urls).load()     # swap in for WebBaseLoader: dead ends skipped, pages ~90% smaller
    tools = get_tools()                      # pre-flight + clean scrape tools for any LangChain agent
"""
from __future__ import annotations

import logging
from typing import Any, Iterator, List, Optional, Sequence, Type

try:
    from langchain_core.document_loaders import BaseLoader
    from langchain_core.documents import Document
    from langchain_core.tools import BaseTool
    from pydantic import BaseModel, Field
except ImportError as e:  # pragma: no cover
    raise ImportError('LangChain support needs langchain-core: pip install "axveritas[langchain]"') from e

from .client import Axveritas
from .errors import AxveritasError, ScrapeFailed

log = logging.getLogger("axveritas")


class _UrlInput(BaseModel):
    url: str = Field(description="Full URL to check, e.g. https://example.com/page")


class AxveritasPreflightTool(BaseTool):
    """Tells the agent if a URL is worth fetching before it spends time and tokens on it."""

    name: str = "axveritas_preflight_check"
    description: str = (
        "Check a URL before fetching it. Returns PASSABLE or DEAD_END with the reason (blocked by a bot wall, "
        "timeout, JavaScript-only page, CAPTCHA wall, soft 404). Skip any URL that is a DEAD_END."
    )
    args_schema: Type[BaseModel] = _UrlInput
    client: Any = None

    def _run(self, url: str, **_: Any) -> str:
        v = (self.client or Axveritas()).check(url)
        return f"{v.verdict} ({v.category}): {v.reason}"


class AxveritasScrapeTool(BaseTool):
    """Returns a page as clean text, usually ~90% smaller than raw HTML."""

    name: str = "axveritas_scrape"
    description: str = (
        "Get a web page as clean, verified text (title, headings, main text), much smaller than raw HTML. "
        "Use it instead of a raw fetch. Fails clearly if the page is blocked or empty."
    )
    args_schema: Type[BaseModel] = _UrlInput
    client: Any = None

    def _run(self, url: str, **_: Any) -> str:
        try:
            return (self.client or Axveritas()).scrape(url).to_text()
        except ScrapeFailed as e:
            return f"Could not read {url}: {e}"


def get_tools(client: Optional[Axveritas] = None) -> List[BaseTool]:
    """Both Axveritas tools, ready to hand to a LangChain agent."""
    c = client or Axveritas()
    return [AxveritasPreflightTool(client=c), AxveritasScrapeTool(client=c)]


class AxveritasLoader(BaseLoader):
    """Drop-in replacement for WebBaseLoader: checks each URL first, skips dead ends, returns clean pages.

    Each Document carries metadata: source, title, description, reduction_pct.
    Skipped URLs are listed in `loader.skipped` as (url, reason).
    """

    def __init__(self, urls: Sequence[str] | str, client: Optional[Axveritas] = None,
                 check_first: bool = True, required_keys: Sequence[str] = ("title", "text")) -> None:
        self.urls = [urls] if isinstance(urls, str) else list(urls)
        self.client = client or Axveritas()
        self.check_first = check_first
        self.required_keys = tuple(required_keys)
        self.skipped: List[tuple] = []

    def lazy_load(self) -> Iterator[Document]:
        for url in self.urls:
            try:
                if self.check_first:
                    v = self.client.check(url)
                    if v.dead_end:
                        self.skipped.append((url, f"{v.category}: {v.reason}"))
                        continue
                page = self.client.scrape(url, self.required_keys)
            except ScrapeFailed as e:
                self.skipped.append((url, str(e)))
                continue
            except AxveritasError:
                raise
            yield Document(
                page_content=page.to_text(),
                metadata={"source": page.url, "title": page.title, "description": page.description,
                          "reduction_pct": page.reduction_pct},
            )
