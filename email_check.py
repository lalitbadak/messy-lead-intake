import asyncio
import re
from dataclasses import dataclass
from functools import lru_cache

import dns.asyncresolver
import dns.exception
import dns.name
import dns.resolver

DNS_TIMEOUT_SECONDS = 3.0
DNS_CACHE_MAX_SIZE = 512

FREE_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.in", "yahoo.co.in",
    "yahoo.co.uk", "ymail.com", "rocketmail.com", "outlook.com", "outlook.in",
    "hotmail.com", "hotmail.in", "hotmail.co.uk", "live.com", "live.in",
    "msn.com", "aol.com", "aim.com", "icloud.com", "me.com", "mac.com",
    "proton.me", "protonmail.com", "pm.me", "gmx.com", "gmx.de", "gmx.net",
    "mail.com", "yandex.com", "yandex.ru", "rediffmail.com", "zoho.com",
    "zohomail.in", "qq.com", "163.com", "126.com", "tutanota.com", "tuta.com",
    "fastmail.com",
}

DISPOSABLE_EMAIL_DOMAINS = {
    "mailinator.com", "guerrillamail.com", "10minutemail.com",
    "yopmail.com", "tempmail.com", "trashmail.com",
}

NON_PUBLIC_SUFFIXES = (
    ".localhost", ".local", ".internal", ".lan", ".test", ".example", ".invalid",
)

DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


@dataclass
class EmailCheck:
    domain: str | None
    domain_valid: bool
    is_free_email: bool
    error: str | None = None


@lru_cache(maxsize=1)
def _get_resolver() -> dns.asyncresolver.Resolver:
    resolver = dns.asyncresolver.Resolver()
    resolver.timeout = 2.0
    resolver.lifetime = DNS_TIMEOUT_SECONDS
    resolver.cache = dns.resolver.LRUCache(max_size=DNS_CACHE_MAX_SIZE)
    return resolver


def is_free_email_domain(domain: str) -> bool:
    domain = domain.lower().removesuffix(".")
    return domain in FREE_EMAIL_DOMAINS or domain in DISPOSABLE_EMAIL_DOMAINS


def _is_valid_domain_syntax(domain: str) -> bool:
    return (
        len(domain) <= 253
        and "." in domain
        and all(DOMAIN_LABEL.fullmatch(label) for label in domain.split("."))
    )


async def check_email_domain(email: str | None) -> EmailCheck:
    if email is None or isinstance(email, str) and not email.strip():
        return EmailCheck(None, False, False, "Email check skipped: no email")
    if not isinstance(email, str):
        return EmailCheck(None, False, False, "Invalid email format")

    local, separator, domain = email.strip().rpartition("@")
    domain = domain.lower().removesuffix(".")
    if not separator or not local or "@" in local or not _is_valid_domain_syntax(domain):
        return EmailCheck(None, False, False, "Invalid email format or domain")

    free_email = is_free_email_domain(domain)
    if domain.endswith(NON_PUBLIC_SUFFIXES):
        return EmailCheck(domain, False, free_email, "Email domain is not public")

    valid, error = await _resolve_mail_domain(domain)
    return EmailCheck(domain, valid, free_email, error)


async def _resolve_mail_domain(domain: str) -> tuple[bool, str | None]:
    try:
        resolver = _get_resolver()
        async with asyncio.timeout(DNS_TIMEOUT_SECONDS):
            mx = await resolver.resolve(
                domain, "MX", search=False, raise_on_no_answer=False
            )
            if mx.rrset is not None:
                if any(record.exchange == dns.name.root for record in mx):
                    return False, "Email domain publishes a null MX"
                return True, None

            answers = await asyncio.gather(
                resolver.resolve(domain, "A", search=False, raise_on_no_answer=False),
                resolver.resolve(domain, "AAAA", search=False, raise_on_no_answer=False),
                return_exceptions=True,
            )
            for answer in answers:
                if isinstance(answer, dns.resolver.Answer) and answer.rrset is not None:
                    return True, None

            for answer in answers:
                if isinstance(answer, Exception):
                    raise answer

            return False, "Email domain has no MX, A, or AAAA records"

    except dns.resolver.NXDOMAIN:
        return False, "Email domain does not exist"
    except (TimeoutError, dns.exception.Timeout):
        return False, "Email DNS check timed out"
    except (dns.exception.DNSException, ValueError):
        return False, "Email DNS check failed"