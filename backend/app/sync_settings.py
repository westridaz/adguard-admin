"""Reconcilers for the settings areas: one function per area of AdGuard Home.

Each takes the desired values for its area, reads the same area from the
server, and applies only what differs, so a pass that finds nothing to change
makes no write at all. They return True when something differed.

Errors follow the engine's rules (see app.sync): `p.attempt` records a change
the server refused and carries on; an AdGuardError raised by a *read* goes up
to the runner, which decides whether it ends the pass, is an old AdGuard that
lacks the endpoint (skipped), or is worth reporting.
"""
from __future__ import annotations

from .adguard_client import AdGuardClient, AdGuardError
from .settings_profile import ACCESS_KEYS, DNS_KEYS


def _same_set(a, b) -> bool:
    return sorted(str(x) for x in (a or [])) == sorted(str(x) for x in (b or []))


def _close(a, b) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) < 1e-6


# --------------------------------------------------------------------------- #
# General settings, DNS config, access, filtering extras, theme
# --------------------------------------------------------------------------- #
async def sync_dns_config(s: dict, client: AdGuardClient, p) -> bool:
    if not any(k in s for k in DNS_KEYS):
        return False
    info = await client.dns_info()
    payload: dict = {}
    for key in DNS_KEYS:
        # A key the server does not report belongs to a newer AdGuard than this
        # one; leave it, rather than failing the whole write.
        if key not in s or key not in info:
            continue
        want, have = s[key], info[key]
        differs = not _same_set(want, have) if key == "ratelimit_whitelist" else want != have
        if differs:
            payload[key] = want
    if payload:
        await p.attempt("apply DNS config", lambda: client.set_dns_config(payload))
    return bool(payload)


async def sync_access(s: dict, client: AdGuardClient, p) -> bool:
    if not any(k in s for k in ACCESS_KEYS):
        return False
    cur = await client.access_list()
    have = {
        "access_allowed_clients": list(cur.get("allowed_clients") or []),
        "access_disallowed_clients": list(cur.get("disallowed_clients") or []),
        "access_blocked_hosts": list(cur.get("blocked_hosts") or []),
    }
    want = {k: s.get(k, have[k]) for k in ACCESS_KEYS}
    if all(_same_set(want[k], have[k]) for k in ACCESS_KEYS):
        return False
    await p.attempt("apply access lists", lambda: client.access_set(
        want["access_allowed_clients"], want["access_disallowed_clients"], want["access_blocked_hosts"]))
    return True


async def sync_safety(s: dict, client: AdGuardClient, p) -> bool:
    changed = False
    for key in ("safebrowsing", "parental", "safesearch"):
        if key not in s:
            continue
        cur = await client.safety_status(key)
        if bool(cur.get("enabled")) != s[key]:
            changed = True
            await p.attempt(f"set {key}", lambda key=key: client.set_safety(key, s[key]))
    return changed


async def sync_querylog(s: dict, client: AdGuardClient, p) -> bool:
    mapping = {"querylog_enabled": "enabled", "querylog_interval_days": "interval_days",
               "querylog_anonymize_client_ip": "anonymize_client_ip"}
    if not any(k in s for k in mapping):
        return False
    cur = await client.querylog_settings()
    changes = {}
    for key, field in mapping.items():
        if key not in s:
            continue
        same = _close(s[key], cur.get(field)) if field == "interval_days" else bool(cur.get(field)) == s[key]
        if not same:
            changes[field] = s[key]
    if changes:
        await p.attempt("apply query log settings", lambda: client.set_querylog_settings(cur, changes))
    return bool(changes)


async def sync_stats(s: dict, client: AdGuardClient, p) -> bool:
    mapping = {"stats_enabled": "enabled", "stats_interval_days": "interval_days"}
    if not any(k in s for k in mapping):
        return False
    cur = await client.stats_settings()
    legacy = bool((cur.get("_raw") or {}).get("_legacy"))
    changes = {}
    for key, field in mapping.items():
        if key not in s:
            continue
        if legacy and field == "enabled":
            continue  # older AdGuard has no switch for statistics
        same = _close(s[key], cur.get(field)) if field == "interval_days" else bool(cur.get(field)) == s[key]
        if not same:
            changes[field] = s[key]
    if changes:
        await p.attempt("apply statistics settings", lambda: client.set_stats_settings(cur, changes))
    return bool(changes)


async def sync_filtering_extras(s: dict, client: AdGuardClient, p) -> bool:
    keys = ("filtering_enabled", "filtering_interval_hours", "user_rules")
    if not any(k in s for k in keys):
        return False
    status = await client.filtering_status()
    changed = False
    have_enabled = bool(status.get("enabled"))
    have_interval = int(status.get("interval") or 0)
    want_enabled = s.get("filtering_enabled", have_enabled)
    want_interval = s.get("filtering_interval_hours", have_interval)
    if want_enabled != have_enabled or want_interval != have_interval:
        changed = True
        await p.attempt("apply filtering settings", lambda: client.filtering_config(want_enabled, want_interval))
    if "user_rules" in s:
        have_rules = [r for r in (status.get("user_rules") or []) if str(r).strip()]
        if have_rules != s["user_rules"]:
            changed = True
            await p.attempt("apply custom filtering rules", lambda: client.filtering_set_rules(s["user_rules"]))
    return changed


async def sync_theme(s: dict, client: AdGuardClient, p) -> bool:
    if "theme" not in s:
        return False
    prof = await client.profile()
    if prof.get("theme") == s["theme"]:
        return False
    await p.attempt("set theme", lambda: client.set_profile({
        "name": prof.get("name") or "", "language": prof.get("language") or "en", "theme": s["theme"]}))
    return True


# Run in this order; the label is what an error says it was doing.
SETTINGS_AREAS = (
    ("DNS config", sync_dns_config),
    ("access lists", sync_access),
    ("safety services", sync_safety),
    ("query log", sync_querylog),
    ("statistics", sync_stats),
    ("filtering settings", sync_filtering_extras),
    ("theme", sync_theme),
)


# --------------------------------------------------------------------------- #
# Persistent clients
# --------------------------------------------------------------------------- #
_ENGINES = ("bing", "duckduckgo", "ecosia", "google", "pixabay", "yandex", "youtube")
_CLIENT_BOOLS = (
    ("use_global_settings", True), ("filtering_enabled", True), ("parental_enabled", False),
    ("safebrowsing_enabled", False), ("use_global_blocked_services", True),
    ("ignore_querylog", False), ("ignore_statistics", False),
)
_CLIENT_SETS = ("ids", "tags", "blocked_services", "upstreams")


def _safesearch_of(client: dict) -> bool:
    ss = client.get("safe_search")
    return bool(ss.get("enabled")) if isinstance(ss, dict) else bool(client.get("safesearch_enabled"))


def client_differs(cur: dict, want: dict) -> bool:
    if any(not _same_set(cur.get(k), want[k]) for k in _CLIENT_SETS):
        return True
    if any(bool(cur.get(k, default)) != want[k] for k, default in _CLIENT_BOOLS):
        return True
    return _safesearch_of(cur) != want["safesearch_enabled"]


def client_payload(want: dict, cur: dict | None) -> dict:
    """What to send: what is already on the server, with our fields on top, so
    settings this app does not manage (a blocked-services schedule, say) survive."""
    out = dict(cur or {})
    out.update({"name": want["name"], **{k: want[k] for k in _CLIENT_SETS},
                **{k: want[k] for k, _ in _CLIENT_BOOLS}})
    engines = dict((cur or {}).get("safe_search") or {})
    enabled = want["safesearch_enabled"]
    if enabled and not any(engines.get(e) for e in _ENGINES):
        engines = {e: True for e in _ENGINES}
    out["safe_search"] = {**{e: bool(engines.get(e)) for e in _ENGINES}, "enabled": enabled}
    out["safesearch_enabled"] = enabled  # the older API's spelling
    return out


async def sync_clients(
    desired: list[dict], managed: set[str], client: AdGuardClient, p
) -> tuple[bool, set[str]]:
    """Add, update and remove persistent clients by name.

    Only clients this app added are ever removed; ones made on the server by
    hand are left alone, as with rewrites. Returns (changed, names we now manage).
    """
    cur = {c["name"]: c for c in await client.clients_list() if c.get("name")}
    want = {d["name"]: d for d in desired}
    on_server = set(cur)
    changed = False
    for name in sorted(want):
        d = want[name]
        if name not in cur:
            changed = True
            if await p.attempt(f"add client {name}", lambda d=d: client.client_add(client_payload(d, None))):
                on_server.add(name)
        elif client_differs(cur[name], d):
            changed = True
            await p.attempt(f"update client {name}",
                            lambda d=d, c=cur[name]: client.client_update(c["name"], client_payload(d, c)))
    for name in sorted(cur):
        if name not in want and name in managed:
            changed = True
            if await p.attempt(f"remove client {name}", lambda name=name: client.client_delete(name)):
                on_server.discard(name)
    return changed, (set(want) | managed) & on_server


# --------------------------------------------------------------------------- #
# DHCP
# --------------------------------------------------------------------------- #
_DHCP_PATHS = {
    "dhcp_enabled": ("enabled",),
    "dhcp_interface_name": ("interface_name",),
    "dhcp_v4_gateway_ip": ("v4", "gateway_ip"),
    "dhcp_v4_subnet_mask": ("v4", "subnet_mask"),
    "dhcp_v4_range_start": ("v4", "range_start"),
    "dhcp_v4_range_end": ("v4", "range_end"),
    "dhcp_v4_lease_duration": ("v4", "lease_duration"),
    "dhcp_v6_range_start": ("v6", "range_start"),
    "dhcp_v6_lease_duration": ("v6", "lease_duration"),
}


async def sync_dhcp(d: dict, client: AdGuardClient, p) -> bool:
    st = await client.dhcp_status()
    changed = False

    # The set_config call replaces the whole block, so start from what is there.
    want = {"enabled": bool(st.get("enabled")), "interface_name": st.get("interface_name") or "",
            "v4": dict(st.get("v4") or {}), "v6": dict(st.get("v6") or {})}
    differs = False
    for key, path in _DHCP_PATHS.items():
        if key not in d:
            continue
        node = want
        for step in path[:-1]:
            node = node[step]
        if node.get(path[-1]) != d[key]:
            node[path[-1]] = d[key]
            differs = True
    if differs:
        changed = True
        await p.attempt("apply DHCP config", lambda: client.dhcp_set_config(want))

    if "dhcp_static_leases" in d:
        have = {str(x.get("mac", "")).lower(): x for x in st.get("static_leases") or []}
        wanted = {x["mac"]: x for x in d["dhcp_static_leases"]}
        # Removals first, so an address changing hands is free when it is wanted.
        for mac in sorted(set(have) - set(wanted)):
            changed = True
            await p.attempt(f"remove static lease {mac}", lambda x=have[mac]: client.dhcp_remove_static_lease(x))
        for mac, lease in sorted(wanted.items()):
            cur = have.get(mac)
            if cur is None:
                changed = True
                await p.attempt(f"add static lease {mac}", lambda lease=lease: client.dhcp_add_static_lease(lease))
            elif cur.get("ip") != lease["ip"] or (cur.get("hostname") or "") != lease["hostname"]:
                changed = True
                await p.attempt(f"update static lease {mac}", lambda lease=lease, cur=cur: _replace_lease(client, lease, cur))
    return changed


async def _replace_lease(client: AdGuardClient, lease: dict, old: dict) -> None:
    try:
        await client.dhcp_update_static_lease(lease)
    except AdGuardError as exc:
        if exc.status_code not in (404, 405):
            raise
        # An AdGuard from before the update endpoint: remove and add instead.
        await client.dhcp_remove_static_lease(old)
        await client.dhcp_add_static_lease(lease)


# --------------------------------------------------------------------------- #
# Reading a server's settings back (to start a profile from a server that is
# already set up the way you want)
# --------------------------------------------------------------------------- #
async def read_settings(client: AdGuardClient, *, include_dhcp: bool = False) -> tuple[dict, list[str]]:
    """The syncable settings a server has now, as a profile, plus what could not be read."""
    from .settings_profile import validate_values

    raw: dict = {}
    problems: list[str] = []

    async def part(label: str, read) -> None:
        try:
            await read()
        except AdGuardError as exc:
            if exc.status_code not in (404, 405):  # 404/405: too old to have it
                problems.append(f"{label}: {exc}")

    async def dns() -> None:
        info = await client.dns_info()
        raw.update({k: info[k] for k in DNS_KEYS if k in info})

    async def access() -> None:
        a = await client.access_list()
        raw["access_allowed_clients"] = a.get("allowed_clients") or []
        raw["access_disallowed_clients"] = a.get("disallowed_clients") or []
        raw["access_blocked_hosts"] = a.get("blocked_hosts") or []

    async def safety() -> None:
        for key in ("safebrowsing", "parental", "safesearch"):
            raw[key] = bool((await client.safety_status(key)).get("enabled"))

    async def querylog() -> None:
        q = await client.querylog_settings()
        raw["querylog_enabled"] = q["enabled"]
        raw["querylog_anonymize_client_ip"] = q["anonymize_client_ip"]
        if q["interval_days"] is not None:
            raw["querylog_interval_days"] = round(q["interval_days"], 2)

    async def stats() -> None:
        st = await client.stats_settings()
        raw["stats_enabled"] = st["enabled"]
        if st["interval_days"] is not None:
            raw["stats_interval_days"] = round(st["interval_days"], 2)

    async def filtering() -> None:
        f = await client.filtering_status()
        raw["filtering_enabled"] = bool(f.get("enabled"))
        raw["filtering_interval_hours"] = int(f.get("interval") or 0)
        raw["user_rules"] = [r for r in (f.get("user_rules") or []) if str(r).strip()]

    async def theme() -> None:
        raw["theme"] = (await client.profile()).get("theme")

    async def dhcp() -> None:
        st = await client.dhcp_status()
        raw["dhcp_enabled"] = bool(st.get("enabled"))
        raw["dhcp_interface_name"] = st.get("interface_name")
        for ver in ("v4", "v6"):
            for k, v in (st.get(ver) or {}).items():
                raw[f"dhcp_{ver}_{k}"] = v
        raw["dhcp_static_leases"] = [
            {"mac": x.get("mac", ""), "ip": x.get("ip", ""), "hostname": x.get("hostname", "")}
            for x in st.get("static_leases") or []]

    reads = [("DNS config", dns), ("access lists", access), ("safety services", safety),
             ("query log", querylog), ("statistics", stats), ("filtering", filtering), ("theme", theme)]
    if include_dhcp:
        reads.append(("DHCP", dhcp))
    for label, read in reads:
        await part(label, read)

    values: dict = {}
    for key, value in raw.items():
        try:
            values.update(validate_values({key: value}))
        except ValueError:
            continue  # a value this app has no field for (an odd interval, say)
    return values, problems
