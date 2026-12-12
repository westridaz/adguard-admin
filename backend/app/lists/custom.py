"""Importing a list from a URL (a "custom" source).

Accepts plain domain lists, AdGuard syntax (`||example.com^`), hosts files, and
the exceptions form of the first two for allowlists. Anything that is not a
plain domain rule (regexes, cosmetic rules, wildcards in a block list, IP
addresses) is skipped rather than guessed at.
"""
from __future__ import annotations

import ipaddress
import re
import socket
import time
from urllib.parse import urljoin, urlsplit

import httpx

from ..config import settings
from .domains import DOMAIN, EXCLUDE

FORMATS = ("auto", "domains", "adguard", "hosts", "allow-auto", "allow-adguard", "allow-domains")
MAX_REDIRECTS = 3

_ADGUARD = re.compile(r"^\|\|([a-z0-9._-]+)\^(?:\$important)?$", re.I)
_ALLOW_ADGUARD = re.compile(r"^@@\|\|([a-z0-9.*_-]+)\^$", re.I)
_HOSTS = re.compile(r"^(?:0\.0\.0\.0|127\.0\.0\.1|::1?|::)\s+(\S+)(?:\s+#.*)?$")


class ImportError_(ValueError):
    """The list could not be downloaded or did not look like a list."""


def is_allow_format(fmt: str) -> bool:
    return fmt.startswith("allow-")


def _clean(candidate: str, *, allow: bool) -> str | None:
    host = candidate.strip().rstrip(".").lower()
    if not host or len(host) > 253:
        return None
    probe = host.replace("*", "a") if allow else host
    if allow and host.count("*") > 8:
        return None
    if not DOMAIN.fullmatch(probe):
        return None
    if not allow and any(host == x or host.endswith("." + x) for x in EXCLUDE):
        return None
    return host


def parse_line(line: str, fmt: str) -> str | None:
    """One line of a list in `fmt`; the domain it names, or None."""
    line = line.strip()
    if not line or line[0] in "#!;[":
        return None
    if fmt == "domains":
        return _clean(line.split()[0].split("#")[0], allow=False)
    if fmt == "adguard":
        m = _ADGUARD.match(line)
        return _clean(m[1], allow=False) if m else None
    if fmt == "hosts":
        m = _HOSTS.match(line)
        return _clean(m[1], allow=False) if m else None
    if fmt == "allow-adguard":
        m = _ALLOW_ADGUARD.match(line)
        return _clean(m[1], allow=True) if m else None
    if fmt == "allow-domains":
        return _clean(line.split()[0].split("#")[0], allow=True)
    if fmt == "allow-auto":
        for sub in ("allow-adguard", "allow-domains"):
            got = parse_line(line, sub)
            if got:
                return got
        return None
    # auto: decide per line
    for sub in ("adguard", "hosts", "domains"):
        got = parse_line(line, sub)
        if got:
            return got
    return None


def parse_text(text: str, fmt: str, *, limit: int) -> set[str]:
    out: set[str] = set()
    for raw in text.splitlines():
        d = parse_line(raw, fmt)
        if d:
            out.add(d)
            if len(out) > limit:
                raise ImportError_(f"list has more than {limit:,} domains")
    return out


def _check_public(host: str) -> None:
    """Refuse addresses on this machine or its private network (SSRF guard).

    The name is resolved here and again by the HTTP client, so a hostile DNS
    server could answer differently the second time; sources are added by
    signed-in editors only, which is the trust this relies on."""
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ImportError_(f"cannot resolve {host}") from exc
    if not infos:
        raise ImportError_(f"cannot resolve {host}")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if settings.lists_allow_private_sources:
            if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
                raise ImportError_(f"{host} resolves to a loopback or link-local address; refusing to fetch it")
        elif not ip.is_global:
            raise ImportError_(
                f"{host} resolves to a non-public address; refusing to fetch it "
                "(set LISTS_ALLOW_PRIVATE_SOURCES=true to import from your own network)"
            )


def url_problem(url: str) -> str | None:
    """Why a source URL is not acceptable, or None."""
    low = (url or "").strip().lower()
    if len(url) > 500:
        return "the URL is too long"
    if low.startswith("https://"):
        return None
    if low.startswith("http://") and settings.lists_allow_private_sources:
        return None
    if low.startswith("http://"):
        return "the URL must start with https:// (set LISTS_ALLOW_PRIVATE_SOURCES=true to allow http from your own network)"
    return "the URL must start with https://"


def download(url: str) -> str:
    """Fetch a list over HTTPS: public hosts only (unless private sources are allowed), a few redirects, size and time capped."""
    max_bytes = settings.lists_custom_max_mib * 1024 * 1024
    deadline = time.monotonic() + settings.lists_custom_timeout_seconds
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(current)
        scheme_ok = parts.scheme == "https" or (parts.scheme == "http" and settings.lists_allow_private_sources)
        if not scheme_ok or not parts.hostname or parts.username or parts.password:
            raise ImportError_("only plain https:// URLs without credentials are supported")
        _check_public(parts.hostname)
        try:
            with httpx.stream(
                "GET", current, follow_redirects=False,
                timeout=httpx.Timeout(30.0, connect=10.0),
                headers={"User-Agent": "adguard-admin-lists/1.0", "Accept-Encoding": "identity"},
            ) as r:
                if r.status_code in (301, 302, 303, 307, 308):
                    loc = r.headers.get("location")
                    if not loc:
                        raise ImportError_("redirect without a location")
                    current = urljoin(current, loc)
                    continue
                if r.status_code != 200:
                    raise ImportError_(f"download failed: HTTP {r.status_code}")
                data = bytearray()
                for chunk in r.iter_bytes():
                    data += chunk
                    if len(data) > max_bytes:
                        raise ImportError_(f"list is larger than {settings.lists_custom_max_mib} MiB")
                    if time.monotonic() > deadline:
                        raise ImportError_("download took too long")
                return data.decode("utf-8", errors="replace")
        except httpx.HTTPError as exc:
            raise ImportError_(f"download failed: {exc.__class__.__name__}") from exc
    raise ImportError_("too many redirects")
