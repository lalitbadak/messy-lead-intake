import asyncio
import ipaddress
import re
import socket
import unicodedata
from dataclasses import dataclass
from html import unescape

import aiohttp
from aiohttp.resolver import ThreadedResolver
from yarl import URL

from email_check import DOMAIN_LABEL, NON_PUBLIC_SUFFIXES

WEBSITE_TIMEOUT_SECONDS = 5
HTTPS_ATTEMPT_SECONDS = 3
TITLE_TIMEOUT_SECONDS = 1
MAX_REDIRECTS = 3
MAX_HTML_BYTES = 64 * 1024
MAX_TITLE_LENGTH = 200

REDIRECT_STATUSES = {301, 302, 303, 307, 308}
TITLE_PATTERN = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.I | re.S)
CLOSING_TITLE = re.compile(rb"</title\s*>", re.I)
MARKDOWN_LINK = re.compile(r"\[[^\]\r\n]*\]\((?:<([^<>\r\n]+)>|([^\s()<>]+))\)")

BLOCKED_IP_NETWORKS = (
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
    ipaddress.ip_network("2001::/32"),
    ipaddress.ip_network("2002::/16"),
)


class UnsafeWebsiteTarget(ValueError):
    pass


@dataclass
class WebsiteCheck:
    website_live: bool
    status_code: int | None = None
    title: str | None = None
    error: str | None = None
    note: str | None = None


def require_public_ip(host: str) -> None:
    if "%" in host:
        raise UnsafeWebsiteTarget("Scoped IP addresses are not allowed")

    address = ipaddress.ip_address(host)
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        elif address.is_site_local:
            raise UnsafeWebsiteTarget("Website address is not public")

    if (
        not address.is_global
        or address.is_multicast
        or address.is_reserved
        or any(address in network for network in BLOCKED_IP_NETWORKS)
    ):
        raise UnsafeWebsiteTarget("Website address is not public")


def validate_public_url(url: URL) -> URL:
    if url.scheme not in {"http", "https"} or not url.raw_host:
        raise UnsafeWebsiteTarget("Website URL must use HTTP or HTTPS")
    if "@" in url.raw_authority:
        raise UnsafeWebsiteTarget("Website URL must not include credentials")
    if url.port not in {80, 443}:
        raise UnsafeWebsiteTarget("Website port is not allowed")

    host = url.raw_host.lower().removesuffix(".")
    if "%" in host:
        raise UnsafeWebsiteTarget("Scoped IP addresses are not allowed")

    try:
        ipaddress.ip_address(host)
    except ValueError:
        labels = host.split(".")
        if (
            len(host) > 253
            or len(labels) < 2
            or not labels[-1]
            or not labels[-1][0].isalpha()
            or host.endswith(NON_PUBLIC_SUFFIXES)
            or not all(DOMAIN_LABEL.fullmatch(label) for label in labels)
        ):
            raise UnsafeWebsiteTarget(
                "Website hostname is not public or valid"
            ) from None
    else:
        require_public_ip(host)

    return url.with_host(host)


def normalize_company_domain(value: str) -> str:
    candidate = value.strip()
    markdown = MARKDOWN_LINK.fullmatch(candidate)
    if markdown:
        candidate = markdown.group(1) or markdown.group(2)

    if "\\" in candidate or any(ord(char) < 32 for char in candidate):
        raise UnsafeWebsiteTarget("Website URL contains invalid characters")

    if candidate.startswith("//"):
        candidate = f"https:{candidate}"
    elif "://" not in candidate:
        candidate = f"https://{candidate}"

    url = validate_public_url(URL(candidate))
    return url.raw_host


class PublicResolver(ThreadedResolver):
    async def resolve(self, host, port=0, family=socket.AF_UNSPEC):
        answers = await super().resolve(host, port, family)
        for answer in answers:
            require_public_ip(answer["host"])
        return answers


async def read_title(response: aiohttp.ClientResponse) -> str | None:
    encoding = (response.headers.get("Content-Encoding") or "").strip().lower()
    if response.content_type != "text/html" or encoding not in {"", "identity"}:
        return None

    data = bytearray()
    try:
        async with asyncio.timeout(TITLE_TIMEOUT_SECONDS):
            while len(data) < MAX_HTML_BYTES:
                chunk = await response.content.read(
                    min(4096, MAX_HTML_BYTES - len(data))
                )
                if not chunk:
                    break
                data.extend(chunk)
                if CLOSING_TITLE.search(data):
                    break
    except (TimeoutError, aiohttp.ClientError):
        return None

    try:
        page = data.decode(response.charset or "utf-8", errors="replace")
    except (LookupError, UnicodeError):
        page = data.decode("utf-8", errors="replace")

    match = TITLE_PATTERN.search(page)
    if not match:
        return None

    title = " ".join(unescape(match.group(1)).split())
    title = "".join(
        char for char in title if unicodedata.category(char) not in {"Cc", "Cs"}
    )
    return title[:MAX_TITLE_LENGTH] or None


async def fetch_website(session: aiohttp.ClientSession, url: URL) -> WebsiteCheck:
    for redirects in range(MAX_REDIRECTS + 1):
        url = validate_public_url(url)
        async with session.get(url, allow_redirects=False) as response:
            status = response.status

            if status in REDIRECT_STATUSES:
                location = (response.headers.get("Location") or "").strip()
                if not location:
                    return WebsiteCheck(
                        False, status, error="Website redirect had no location"
                    )
                if "\\" in location or any(ord(char) < 32 for char in location):
                    raise UnsafeWebsiteTarget(
                        "Website redirect URL contains invalid characters"
                    )
                if redirects == MAX_REDIRECTS:
                    return WebsiteCheck(
                        False, status, error="Website redirect limit reached"
                    )
                url = url.join(URL(location))
                continue

            if status >= 400:
                error = (
                    f"Website reachable but blocked (HTTP {status})"
                    if status in {401, 403, 429}
                    else f"Website returned HTTP {status}"
                )
                return WebsiteCheck(False, status, error=error)

            return WebsiteCheck(True, status, await read_title(response))

    return WebsiteCheck(False, error="Website redirect limit reached")


async def check_website(domain: str | None) -> WebsiteCheck:
    if not domain or not domain.strip():
        return WebsiteCheck(False, note="Website check skipped: no company domain")

    try:
        host = normalize_company_domain(domain)
        async with asyncio.timeout(WEBSITE_TIMEOUT_SECONDS):
            connector = aiohttp.TCPConnector(
                resolver=PublicResolver(),
                use_dns_cache=False,
                force_close=True,
            )
            async with aiohttp.ClientSession(
                connector=connector,
                trust_env=False,
                auto_decompress=False,
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; LeadIntakeDemo/1.0)",
                    "Accept": "text/html",
                    "Accept-Encoding": "identity",
                },
            ) as session:
                try:
                    async with asyncio.timeout(HTTPS_ATTEMPT_SECONDS):
                        return await fetch_website(
                            session, URL.build(scheme="https", host=host)
                        )
                except aiohttp.ClientConnectorDNSError:
                    raise
                except (aiohttp.ClientConnectionError, TimeoutError):
                    return await fetch_website(
                        session, URL.build(scheme="http", host=host)
                    )
    except UnsafeWebsiteTarget as error:
        return WebsiteCheck(False, error=str(error))
    except aiohttp.ClientConnectorDNSError:
        return WebsiteCheck(False, error="Website domain could not be resolved")
    except TimeoutError:
        return WebsiteCheck(False, error="Website check timed out")
    except aiohttp.ClientError:
        return WebsiteCheck(False, error="Website request failed")
    except ValueError:
        return WebsiteCheck(False, error="Website URL is invalid")