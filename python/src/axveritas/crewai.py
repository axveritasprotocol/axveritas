"""CrewAI integration: Axveritas tools for your crews.

    pip install "axveritas[crewai]"

    from axveritas.crewai import get_tools
    researcher = Agent(role="Researcher", tools=get_tools(), ...)
"""
from __future__ import annotations

from typing import Any, List, Optional, Type

try:
    from crewai.tools import BaseTool
    from pydantic import BaseModel, Field
except ImportError as e:  # pragma: no cover
    raise ImportError('CrewAI support needs crewai: pip install "axveritas[crewai]"') from e

from .client import Axveritas
from .errors import ScrapeFailed


class _UrlInput(BaseModel):
    url: str = Field(..., description="Full URL, e.g. https://example.com/page")


class AxveritasPreflightTool(BaseTool):
    name: str = "Axveritas pre-flight check"
    description: str = (
        "Check a URL before fetching it. Returns PASSABLE or DEAD_END with the reason (bot wall, timeout, "
        "JavaScript-only page, CAPTCHA wall, soft 404). Don't fetch DEAD_END URLs."
    )
    args_schema: Type[BaseModel] = _UrlInput
    client: Any = None

    def _run(self, url: str) -> str:
        v = (self.client or Axveritas()).check(url)
        return f"{v.verdict} ({v.category}): {v.reason}"


class AxveritasScrapeTool(BaseTool):
    name: str = "Axveritas clean page"
    description: str = (
        "Read a web page as clean, verified text, much smaller than raw HTML. Fails clearly if the page "
        "is blocked or empty."
    )
    args_schema: Type[BaseModel] = _UrlInput
    client: Any = None

    def _run(self, url: str) -> str:
        try:
            return (self.client or Axveritas()).scrape(url).to_text()
        except ScrapeFailed as e:
            return f"Could not read {url}: {e}"


def get_tools(client: Optional[Axveritas] = None) -> List[BaseTool]:
    c = client or Axveritas()
    return [AxveritasPreflightTool(client=c), AxveritasScrapeTool(client=c)]
