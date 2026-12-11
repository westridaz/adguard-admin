"""Settings that can be synced to every server, and how they are chosen.

AdGuard Home has dozens of settings that are the same on every box in a fleet:
the safety services, the query log, the DNS options, the access lists, the
custom filtering rules, the theme, the DHCP server. This module is the single
list of the ones the app can enforce (FIELDS). The API validates against it,
the sync engine reads it, and the web UI draws its forms from it.

A *profile* is a dict of {key: value} holding only the keys someone chose to
enforce. A server's effective settings are the global profile, then its zone's,
then its own, merged key by key, so a zone can override one setting and
inherit the rest. A key that is absent is left alone on the server.
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass

from sqlmodel import Session, select

from .models import ConfigScope, Server, SettingsProfile


@dataclass(frozen=True)
class Field:
    key: str
    section: str
    label: str
    kind: str  # bool | int | enum | text | ipv4 | ipv6 | ip | ips | lines | leases
    hint: str = ""
    choices: tuple[tuple[object, str], ...] = ()
    min: int | None = None
    max: int | None = None
    # Which per-server switch turns this on: "settings" or "dhcp".
    flag: str = "settings"


SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("general", "General settings", "Safety services, the query log and statistics."),
    ("filtering", "Filtering", "The filtering switch, how often lists refresh, and your own rules. Blocklists, allowlists and blocked services are on the Filtering page."),
    ("dns", "DNS config", "How each server answers, caches and limits queries. Upstream servers are on the Upstreams page."),
    ("access", "Access", "Which clients may use the server and which hosts are refused."),
    ("appearance", "Appearance", "The look of AdGuard Home's own web interface."),
    ("dhcp", "DHCP", "The built-in DHCP server. A DHCP server belongs to one network, so only turn this on for servers that should all serve the same one."),
)

_ENABLED = (("default", "Default"), ("refused", "REFUSED"), ("nxdomain", "NXDOMAIN"), ("null_ip", "Null IP"), ("custom_ip", "Custom IP"))

FIELDS: tuple[Field, ...] = (
    # --- General ----------------------------------------------------------
    Field("safebrowsing", "general", "Safe Browsing", "bool", "Block sites AdGuard's browsing-security service flags as malicious."),
    Field("parental", "general", "Parental control", "bool", "Block adult content."),
    Field("safesearch", "general", "Safe Search", "bool", "Force safe search on the major search engines."),
    Field("querylog_enabled", "general", "Query log", "bool"),
    Field("querylog_interval_days", "general", "Keep the query log for", "enum", choices=(
        (0.25, "6 hours"), (1, "1 day"), (7, "7 days"), (30, "30 days"), (90, "90 days"))),
    Field("querylog_anonymize_client_ip", "general", "Anonymize client IPs in the log", "bool"),
    Field("stats_enabled", "general", "Statistics", "bool"),
    Field("stats_interval_days", "general", "Keep statistics for", "enum", choices=(
        (1, "1 day"), (7, "7 days"), (30, "30 days"), (90, "90 days"))),
    # --- Filtering --------------------------------------------------------
    Field("filtering_enabled", "filtering", "DNS filtering", "bool", "The master switch for blocklists and rules."),
    Field("filtering_interval_hours", "filtering", "Refresh lists every", "enum", choices=(
        (0, "Never"), (1, "1 hour"), (12, "12 hours"), (24, "1 day"), (72, "3 days"), (168, "7 days"))),
    Field("user_rules", "filtering", "Custom filtering rules", "lines", "One rule per line, in AdGuard syntax. Replaces the rules on the server."),
    # --- DNS config -------------------------------------------------------
    Field("protection_enabled", "dns", "Protection", "bool", "Turn filtering off without losing the lists."),
    Field("blocking_mode", "dns", "Blocking mode", "enum", choices=_ENABLED),
    Field("blocking_ipv4", "dns", "Blocking IPv4 address", "ipv4", "Used by the Custom IP blocking mode."),
    Field("blocking_ipv6", "dns", "Blocking IPv6 address", "ipv6", "Used by the Custom IP blocking mode."),
    Field("blocked_response_ttl", "dns", "TTL of blocked responses", "int", "Seconds.", min=0, max=86400),
    Field("upstream_mode", "dns", "Upstream mode", "enum", choices=(
        ("load_balance", "Load balancing"), ("parallel", "Parallel requests"), ("fastest_addr", "Fastest IP address"))),
    Field("upstream_timeout", "dns", "Upstream timeout", "int", "Seconds.", min=1, max=120),
    Field("ratelimit", "dns", "Rate limit", "int", "Queries per second per client. 0 means unlimited.", min=0, max=1000000),
    Field("ratelimit_subnet_len_ipv4", "dns", "Rate limit subnet length (IPv4)", "int", min=0, max=32),
    Field("ratelimit_subnet_len_ipv6", "dns", "Rate limit subnet length (IPv6)", "int", min=0, max=128),
    Field("ratelimit_whitelist", "dns", "Rate limit exceptions", "ips", "One IP address per line."),
    Field("cache_size", "dns", "Cache size", "int", "Bytes. 0 turns the cache off.", min=0, max=1073741824),
    Field("cache_ttl_min", "dns", "Minimum cache TTL", "int", "Seconds.", min=0, max=86400),
    Field("cache_ttl_max", "dns", "Maximum cache TTL", "int", "Seconds.", min=0, max=86400),
    Field("cache_optimistic", "dns", "Optimistic caching", "bool", "Answer from an expired cache entry while refreshing it."),
    Field("edns_cs_enabled", "dns", "EDNS client subnet", "bool"),
    Field("edns_cs_use_custom", "dns", "Use a custom EDNS client subnet", "bool"),
    Field("edns_cs_custom_ip", "dns", "Custom EDNS client subnet IP", "ip"),
    Field("dnssec_enabled", "dns", "DNSSEC", "bool"),
    Field("disable_ipv6", "dns", "Disable IPv6 answers", "bool", "Answer AAAA queries with an empty response."),
    Field("resolve_clients", "dns", "Resolve client host names", "bool"),
    Field("use_private_ptr_resolvers", "dns", "Use private reverse DNS resolvers", "bool"),
    # --- Access -----------------------------------------------------------
    Field("access_allowed_clients", "access", "Allowed clients", "lines", "IP addresses, CIDR ranges or ClientIDs, one per line. When set, only these may query."),
    Field("access_disallowed_clients", "access", "Disallowed clients", "lines", "IP addresses, CIDR ranges or ClientIDs, one per line."),
    Field("access_blocked_hosts", "access", "Blocked hosts", "lines", "Domains the server refuses to resolve, one per line."),
    # --- Appearance -------------------------------------------------------
    Field("theme", "appearance", "AdGuard interface theme", "enum", choices=(("auto", "Automatic"), ("light", "Light"), ("dark", "Dark"))),
    # --- DHCP -------------------------------------------------------------
    Field("dhcp_enabled", "dhcp", "DHCP server", "bool", flag="dhcp"),
    Field("dhcp_interface_name", "dhcp", "Network interface", "text", "For example eth0.", flag="dhcp"),
    Field("dhcp_v4_gateway_ip", "dhcp", "IPv4 gateway", "ipv4", flag="dhcp"),
    Field("dhcp_v4_subnet_mask", "dhcp", "IPv4 subnet mask", "ipv4", flag="dhcp"),
    Field("dhcp_v4_range_start", "dhcp", "IPv4 range start", "ipv4", flag="dhcp"),
    Field("dhcp_v4_range_end", "dhcp", "IPv4 range end", "ipv4", flag="dhcp"),
    Field("dhcp_v4_lease_duration", "dhcp", "IPv4 lease time", "int", "Seconds.", min=1, max=31536000, flag="dhcp"),
    Field("dhcp_v6_range_start", "dhcp", "IPv6 range start", "ipv6", flag="dhcp"),
    Field("dhcp_v6_lease_duration", "dhcp", "IPv6 lease time", "int", "Seconds.", min=1, max=31536000, flag="dhcp"),
    Field("dhcp_static_leases", "dhcp", "Static leases", "leases", "One per line: MAC address, IP address, host name. Replaces the static leases on the server.", flag="dhcp"),
)

FIELD_BY_KEY: dict[str, Field] = {f.key: f for f in FIELDS}
DNS_KEYS: tuple[str, ...] = tuple(f.key for f in FIELDS if f.section == "dns")
ACCESS_KEYS = ("access_allowed_clients", "access_disallowed_clients", "access_blocked_hosts")
DHCP_KEYS: tuple[str, ...] = tuple(f.key for f in FIELDS if f.flag == "dhcp")

_MAC = re.compile(r"^[0-9a-fA-F]{2}([:-][0-9a-fA-F]{2}){5}$")
_MAX_LINES = 5000
_MAX_LINE = 2048


def schema() -> list[dict]:
    """The field catalogue as the web UI wants it, grouped into sections."""
    out = []
    for sid, title, blurb in SECTIONS:
        out.append({
            "id": sid, "title": title, "hint": blurb,
            "fields": [
                {"key": f.key, "label": f.label, "kind": f.kind, "hint": f.hint, "flag": f.flag,
                 "min": f.min, "max": f.max,
                 "choices": [{"value": v, "label": lab} for v, lab in f.choices]}
                for f in FIELDS if f.section == sid
            ],
        })
    return out


def _lines(key: str, value, *, ips: bool = False) -> list[str]:
    if isinstance(value, str):
        value = value.splitlines()
    if not isinstance(value, list):
        raise ValueError(f"{key}: expected a list")
    if len(value) > _MAX_LINES:
        raise ValueError(f"{key}: too many entries (limit {_MAX_LINES})")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"{key}: entries must be text")
        item = item.strip()
        if not item:
            continue
        if len(item) > _MAX_LINE or "\x00" in item:
            raise ValueError(f"{key}: an entry is too long or contains a NUL byte")
        if ips:
            try:
                ipaddress.ip_address(item)
            except ValueError:
                raise ValueError(f"{key}: {item!r} is not an IP address") from None
        out.append(item)
    return out


def _check(f: Field, value):
    key = f.key
    if f.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{key}: expected true or false")
        return value
    if f.kind == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"{key}: expected a whole number")
        if f.min is not None and value < f.min or f.max is not None and value > f.max:
            raise ValueError(f"{key}: must be between {f.min} and {f.max}")
        return value
    if f.kind == "enum":
        allowed = [v for v, _ in f.choices]
        if isinstance(value, bool) or value not in allowed:
            raise ValueError(f"{key}: must be one of {', '.join(str(a) for a in allowed)}")
        return value
    if f.kind == "text":
        if not isinstance(value, str) or not value.strip() or len(value) > 255 or "\x00" in value:
            raise ValueError(f"{key}: expected text")
        return value.strip()
    if f.kind in ("ipv4", "ipv6", "ip"):
        if not isinstance(value, str):
            raise ValueError(f"{key}: expected an IP address")
        value = value.strip()
        if not value:
            return ""  # clearing the address is a real setting (blocking_ipv4 etc.)
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            raise ValueError(f"{key}: {value!r} is not an IP address") from None
        if f.kind == "ipv4" and ip.version != 4:
            raise ValueError(f"{key}: {value!r} is not an IPv4 address")
        if f.kind == "ipv6" and ip.version != 6:
            raise ValueError(f"{key}: {value!r} is not an IPv6 address")
        return str(ip)
    if f.kind == "lines":
        return _lines(key, value)
    if f.kind == "ips":
        return _lines(key, value, ips=True)
    if f.kind == "leases":
        return _leases(key, value)
    raise ValueError(f"{key}: unsupported field")  # pragma: no cover


def _leases(key: str, value) -> list[dict]:
    if isinstance(value, str):
        rows = []
        for line in value.splitlines():
            parts = line.replace(",", " ").split()
            if not parts:
                continue
            if len(parts) < 2:
                raise ValueError(f"{key}: each line needs a MAC address and an IP address")
            rows.append({"mac": parts[0], "ip": parts[1], "hostname": parts[2] if len(parts) > 2 else ""})
        value = rows
    if not isinstance(value, list) or len(value) > _MAX_LINES:
        raise ValueError(f"{key}: expected a list of leases")
    out, seen_mac, seen_ip = [], set(), set()
    for row in value:
        if not isinstance(row, dict):
            raise ValueError(f"{key}: each lease needs a MAC address, an IP address and a host name")
        mac = str(row.get("mac", "")).strip()
        if not _MAC.match(mac):
            raise ValueError(f"{key}: {mac!r} is not a MAC address")
        try:
            ip = str(ipaddress.ip_address(str(row.get("ip", "")).strip()))
        except ValueError:
            raise ValueError(f"{key}: {row.get('ip')!r} is not an IP address") from None
        host = str(row.get("hostname", "") or "").strip()
        if len(host) > 253 or any(c.isspace() for c in host):
            raise ValueError(f"{key}: {host!r} is not a host name")
        mac = mac.lower().replace("-", ":")
        if mac in seen_mac or ip in seen_ip:
            raise ValueError(f"{key}: {mac if mac in seen_mac else ip} appears twice")
        seen_mac.add(mac)
        seen_ip.add(ip)
        out.append({"mac": mac, "ip": ip, "hostname": host})
    return out


def validate_values(values) -> dict:
    """Check and normalise a profile. Raises ValueError with a message for the
    operator; unknown keys are refused rather than silently stored."""
    if not isinstance(values, dict):
        raise ValueError("values must be an object")
    out: dict = {}
    for key, value in values.items():
        f = FIELD_BY_KEY.get(key)
        if f is None:
            raise ValueError(f"unknown setting {key!r}")
        out[key] = _check(f, value)
    return out


# --------------------------------------------------------------------------- #
# Merging
# --------------------------------------------------------------------------- #
def merge(*layers: dict | None) -> dict:
    """Later layers win, key by key. A key set in a zone replaces the global one
    entirely (lists included); keys it does not set are inherited."""
    out: dict = {}
    for layer in layers:
        if layer:
            out.update(layer)
    return out


def _profile_values(session: Session, scope: ConfigScope, **where) -> dict:
    stmt = select(SettingsProfile).where(SettingsProfile.scope == scope)
    for col, val in where.items():
        stmt = stmt.where(getattr(SettingsProfile, col) == val)
    row = session.exec(stmt).first()
    return dict(row.values or {}) if row else {}


def layers_for_server(session: Session, server: Server) -> list[tuple[str, dict]]:
    """[(source, values)] lowest priority first: global, zone, server."""
    layers = [("global", _profile_values(session, ConfigScope.global_))]
    if server.zone_id is not None:
        layers.append(("zone", _profile_values(session, ConfigScope.zone, zone_id=server.zone_id)))
    layers.append(("server", _profile_values(session, ConfigScope.server, server_id=server.id)))
    return layers


def effective_for_server(session: Session, server: Server) -> dict:
    return merge(*(v for _, v in layers_for_server(session, server)))


def effective_with_sources(session: Session, server: Server) -> dict[str, dict]:
    """{key: {"value": ..., "source": "global"|"zone"|"server"}} for the UI."""
    out: dict[str, dict] = {}
    for source, values in layers_for_server(session, server):
        for key, value in values.items():
            out[key] = {"value": value, "source": source}
    return out


def split_by_flag(values: dict) -> tuple[dict, dict]:
    """(settings part, dhcp part) of an effective profile."""
    settings_part = {k: v for k, v in values.items() if k in FIELD_BY_KEY and FIELD_BY_KEY[k].flag == "settings"}
    dhcp_part = {k: v for k, v in values.items() if k in FIELD_BY_KEY and FIELD_BY_KEY[k].flag == "dhcp"}
    return settings_part, dhcp_part
