import asyncio
import json
from dataclasses import dataclass
from time import monotonic
from uuid import UUID

import aiohttp
from yarl import URL

from website_check import PublicResolver, UnsafeWebsiteTarget, validate_public_url

WEBHOOK_TIMEOUT_SECONDS = 5


@dataclass(frozen=True)
class WebhookResult:
    status_code: int | None
    error: str | None
    duration_ms: int


async def send_webhook(destination: str, payload: dict) -> WebhookResult:
    started = monotonic()

    def result(status_code=None, error=None):
        elapsed_ms = round((monotonic() - started) * 1000)
        return WebhookResult(status_code, error, elapsed_ms)

    try:
        if not isinstance(destination, str) or "\\" in destination or any(
            ord(char) <= 32 or ord(char) == 127 for char in destination
        ):
            return result(error="Webhook destination contains invalid characters.")

        target = validate_public_url(URL(destination))
    except (TypeError, ValueError):
        return result(error="Webhook destination is invalid or blocked.")

    try:
        body = json.dumps(
            payload,
            default=str,
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError):
        return result(error="Webhook payload could not be converted to JSON.")

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "LeadTriage/1.0",
    }

    lead_id = payload.get("lead_id")
    if lead_id is not None:
        try:
            headers["Idempotency-Key"] = str(UUID(str(lead_id)))
        except ValueError:
            pass

    try:
        connector = aiohttp.TCPConnector(
            resolver=PublicResolver(),
            use_dns_cache=False,
        )

        async with aiohttp.ClientSession(
            connector=connector,
            trust_env=False,
            auto_decompress=False,
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as session:
            async with asyncio.timeout(WEBHOOK_TIMEOUT_SECONDS):
                async with session.post(
                    target,
                    data=body,
                    headers=headers,
                    allow_redirects=False,
                ) as response:
                    status = response.status

        if 200 <= status < 300:
            return result(status)

        if 300 <= status < 400:
            return result(status, "Webhook redirects are disabled.")

        return result(status, f"Webhook returned HTTP {status}.")

    except UnsafeWebsiteTarget:
        return result(error="Webhook destination resolved to a blocked address.")
    except aiohttp.ClientConnectorDNSError:
        return result(error="Webhook hostname could not be resolved.")
    except TimeoutError:
        return result(error="Webhook delivery timed out.")
    except (aiohttp.ClientError, OSError):
        return result(error="Could not connect to the webhook destination.")