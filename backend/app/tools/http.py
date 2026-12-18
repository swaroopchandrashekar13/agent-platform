"""Safe outbound HTTP for read-only tools: public addresses only, size and time limits."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

from app.tools.base import ToolError

MAX_REDIRECTS = 3
USER_AGENT = "TraceForgeAI/0.4 (+research tool; respects robots and rate limits)"


def _is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


async def _resolve(host: str) -> list[str]:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ToolError(f"Can't resolve host '{host}'") from exc
    return sorted({i[4][0] for i in infos})


async def check_url(url: str, *, resolver=_resolve) -> str:
    """Reject non-HTTP schemes and hosts that resolve to private networks (SSRF guard)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ToolError("Only http and https URLs are allowed")
    if parsed.username or parsed.password:
        raise ToolError("URLs with credentials are not allowed")
    host = parsed.hostname
    try:
        ips = [str(ipaddress.ip_address(host))]
    except ValueError:
        ips = await resolver(host)
    if not ips or not all(_is_public(ip) for ip in ips):
        raise ToolError("That address is on a private or local network and can't be fetched")
    return url


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "template"}
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    parser = _TextExtractor()
    parser.feed(html)
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    return " ".join(parser.title.split()), "\n".join(line for line in lines if line)


async def safe_get(
    url: str,
    *,
    max_bytes: int,
    request_timeout: float,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver=_resolve,
    params: dict | None = None,
    headers: dict | None = None,
) -> httpx.Response:
    """GET with manual redirects so every hop is checked against the SSRF guard."""
    async with httpx.AsyncClient(
        timeout=request_timeout,
        transport=transport,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT, **(headers or {})},
    ) as client:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            await check_url(current, resolver=resolver)
            try:
                async with client.stream("GET", current, params=params) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise ToolError("Redirect without a location")
                        current = urljoin(current, location)
                        params = None
                        continue
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > max_bytes:
                            raise ToolError(f"Response is larger than {max_bytes} bytes")
                    return httpx.Response(
                        response.status_code,
                        headers=response.headers,
                        content=bytes(body),
                        request=response.request,
                    )
            except httpx.HTTPError as exc:
                raise ToolError(f"Request failed: {exc.__class__.__name__}") from exc
        raise ToolError("Too many redirects")
