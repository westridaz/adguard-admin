"""Syncing settings, clients and DHCP: what is written, what is left alone."""
from __future__ import annotations

import pytest

from app import sync as sync_mod
from app.adguard_client import AdGuardClient, AdGuardError
from app.models import ConfigScope, ManagedClient, Server, SettingsProfile, SyncStatus, Zone
from app.sync import reconcile_server


class Box:
    """An in-memory AdGuard Home with the settings endpoints, like a real box."""

    def __init__(self):
        self.calls: list[str] = []
        self.refuse: dict[str, AdGuardError] = {}
        self.missing: set[str] = set()          # endpoints an old AdGuard does not have
        self.dns = {"upstream_dns": ["9.9.9.9"], "blocking_mode": "default", "ratelimit": 20,
                    "cache_size": 4194304, "dnssec_enabled": False, "ratelimit_whitelist": []}
        self.access = {"allowed_clients": [], "disallowed_clients": [], "blocked_hosts": []}
        self.safety = {"safebrowsing": False, "parental": False, "safesearch": False}
        self.querylog = {"enabled": True, "interval_days": 90.0, "anonymize_client_ip": False}
        self.stats = {"enabled": True, "interval_days": 1.0}
        self.filtering = {"enabled": True, "interval": 24, "filters": [], "whitelist_filters": [], "user_rules": []}
        self.profile = {"name": "admin", "language": "en", "theme": "auto"}
        self.clients: list[dict] = []
        self.dhcp = {"enabled": False, "interface_name": "eth0",
                     "v4": {"gateway_ip": "", "subnet_mask": "", "range_start": "", "range_end": "", "lease_duration": 86400},
                     "v6": {"range_start": "", "lease_duration": 86400}, "static_leases": []}
        self.rewrites = []

    def client(self, *a, **k):
        return _Client(self)


class _Client:
    def __init__(self, box: Box):
        self.b = box

    def _call(self, name, *, missing_ok=False):
        self.b.calls.append(name)
        if name in self.b.refuse:
            raise self.b.refuse[name]
        if name in self.b.missing:
            raise AdGuardError(f"{name} -> HTTP 404", status_code=404)

    async def status(self):
        return {"version": "v0.107.70"}

    async def version_check(self, recheck=False):
        return {"new_version": ""}

    async def list_rewrites(self):
        return list(self.b.rewrites)

    async def aclose(self):
        pass

    # --- dns / access / safety ---
    async def dns_info(self):
        self._call("dns_info")
        return dict(self.b.dns)

    async def set_dns_config(self, payload):
        self._call("set_dns_config")
        self.b.dns.update(payload)

    async def access_list(self):
        self._call("access_list")
        return {k: list(v) for k, v in self.b.access.items()}

    async def access_set(self, allowed, disallowed, blocked):
        self._call("access_set")
        self.b.access = {"allowed_clients": allowed, "disallowed_clients": disallowed, "blocked_hosts": blocked}

    async def safety_status(self, service):
        self._call("safety_status")
        return {"enabled": self.b.safety[service]}

    async def set_safety(self, service, enabled):
        self._call(f"set_safety {service}")
        self.b.safety[service] = enabled

    # --- query log / stats ---
    async def querylog_settings(self):
        self._call("querylog_settings")
        return {**self.b.querylog, "_raw": {}}

    async def set_querylog_settings(self, current, changes):
        self._call("set_querylog_settings")
        self.b.querylog.update(changes)

    async def stats_settings(self):
        self._call("stats_settings")
        return {**self.b.stats, "_raw": {}}

    async def set_stats_settings(self, current, changes):
        self._call("set_stats_settings")
        self.b.stats.update(changes)

    # --- filtering / profile ---
    async def filtering_status(self):
        return {k: (list(v) if isinstance(v, list) else v) for k, v in self.b.filtering.items()}

    async def filtering_config(self, enabled, interval):
        self._call("filtering_config")
        self.b.filtering.update(enabled=enabled, interval=interval)

    async def filtering_set_rules(self, rules):
        self._call("filtering_set_rules")
        self.b.filtering["user_rules"] = list(rules)

    async def filtering_add_url(self, name, url, whitelist=False):
        self.b.filtering["filters"].append({"url": url, "name": name, "enabled": True})

    async def blocked_services_get(self):
        return {"ids": [], "schedule": None}

    async def profile(self):
        self._call("profile")
        return dict(self.b.profile)

    async def set_profile(self, profile):
        self._call("set_profile")
        self.b.profile = dict(profile)

    # --- clients ---
    async def clients_list(self):
        self._call("clients_list")
        return [dict(c) for c in self.b.clients]

    async def client_add(self, c):
        self._call(f"client_add {c['name']}")
        self.b.clients.append(dict(c))

    async def client_update(self, name, c):
        self._call(f"client_update {name}")
        self.b.clients = [dict(c) if x["name"] == name else x for x in self.b.clients]

    async def client_delete(self, name):
        self._call(f"client_delete {name}")
        self.b.clients = [x for x in self.b.clients if x["name"] != name]

    # --- dhcp ---
    async def dhcp_status(self):
        self._call("dhcp_status")
        d = self.b.dhcp
        return {**d, "v4": dict(d["v4"]), "v6": dict(d["v6"]), "static_leases": [dict(x) for x in d["static_leases"]]}

    async def dhcp_set_config(self, cfg):
        self._call("dhcp_set_config")
        self.b.dhcp.update(enabled=cfg["enabled"], interface_name=cfg["interface_name"], v4=cfg["v4"], v6=cfg["v6"])

    async def dhcp_add_static_lease(self, lease):
        self._call(f"lease_add {lease['mac']}")
        self.b.dhcp["static_leases"].append(dict(lease))

    async def dhcp_update_static_lease(self, lease):
        self._call(f"lease_update {lease['mac']}")
        self.b.dhcp["static_leases"] = [dict(lease) if x["mac"] == lease["mac"] else x for x in self.b.dhcp["static_leases"]]

    async def dhcp_remove_static_lease(self, lease):
        self._call(f"lease_remove {lease['mac']}")
        self.b.dhcp["static_leases"] = [x for x in self.b.dhcp["static_leases"] if x["mac"] != lease["mac"]]


@pytest.fixture
def box(monkeypatch):
    b = Box()
    monkeypatch.setattr(sync_mod, "AdGuardClient", b.client)
    return b


def _server(session, **kw) -> Server:
    s = Server(name=kw.pop("name", "agh-1"), url="http://10.0.0.2:3000", **kw)
    session.add(s)
    session.commit()
    session.refresh(s)
    return s


def _profile(session, scope=ConfigScope.global_, **values) -> SettingsProfile:
    zone_id = values.pop("zone_id", None)
    server_id = values.pop("server_id", None)
    row = SettingsProfile(scope=scope, zone_id=zone_id, server_id=server_id, values=values)
    session.add(row)
    session.commit()
    return row


async def _pass(session, server_id, **kw):
    session.expire_all()
    return await reconcile_server(session, session.get(Server, server_id), **kw)


WRITES = ("set_dns_config", "access_set", "set_safety", "set_querylog_settings", "set_stats_settings",
          "filtering_config", "filtering_set_rules", "set_profile", "client_", "dhcp_set_config", "lease_")


def _writes(box: Box) -> list[str]:
    return [c for c in box.calls if c.startswith(WRITES)]


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
@pytest.mark.anyio
async def test_nothing_is_touched_without_the_switch(session, box):
    server = _server(session, manage_settings=False)
    _profile(session, ratelimit=99, safebrowsing=True, theme="dark")
    await _pass(session, server.id)
    assert _writes(box) == [] and box.dns["ratelimit"] == 20 and box.profile["theme"] == "auto"
    assert "dns_info" not in box.calls


@pytest.mark.anyio
async def test_every_settings_area_is_applied(session, box):
    server = _server(session, manage_settings=True)
    _profile(
        session, blocking_mode="nxdomain", ratelimit=50, ratelimit_whitelist=["10.0.0.1"], dnssec_enabled=True,
        access_blocked_hosts=["ads.example"], access_disallowed_clients=["10.9.9.9"],
        safebrowsing=True, parental=True, safesearch=True,
        querylog_enabled=False, querylog_interval_days=7, querylog_anonymize_client_ip=True,
        stats_interval_days=30, filtering_interval_hours=12, user_rules=["||x.example^"], theme="dark",
    )
    result = await _pass(session, server.id)

    assert result.status == SyncStatus.online and not result.errors
    assert result.settings_changed is True
    assert box.dns["blocking_mode"] == "nxdomain" and box.dns["ratelimit"] == 50 and box.dns["dnssec_enabled"] is True
    assert box.dns["ratelimit_whitelist"] == ["10.0.0.1"]
    assert box.dns["upstream_dns"] == ["9.9.9.9"], "settings never touch the upstream lists"
    assert box.access == {"allowed_clients": [], "disallowed_clients": ["10.9.9.9"], "blocked_hosts": ["ads.example"]}
    assert box.safety == {"safebrowsing": True, "parental": True, "safesearch": True}
    assert box.querylog == {"enabled": False, "interval_days": 7, "anonymize_client_ip": True}
    assert box.stats == {"enabled": True, "interval_days": 30}
    assert box.filtering["interval"] == 12 and box.filtering["user_rules"] == ["||x.example^"]
    assert box.profile == {"name": "admin", "language": "en", "theme": "dark"}


@pytest.mark.anyio
async def test_second_pass_changes_nothing(session, box):
    server = _server(session, manage_settings=True)
    _profile(session, ratelimit=50, safebrowsing=True, querylog_interval_days=7, user_rules=["a"], theme="dark",
             access_blocked_hosts=["x.example"], stats_enabled=True)
    await _pass(session, server.id)
    box.calls.clear()
    result = await _pass(session, server.id)
    assert _writes(box) == []
    assert result.settings_changed is False


@pytest.mark.anyio
async def test_only_what_differs_is_written(session, box):
    server = _server(session, manage_settings=True)
    _profile(session, ratelimit=20, blocking_mode="refused")  # ratelimit already 20
    await _pass(session, server.id)
    assert box.dns["blocking_mode"] == "refused"
    assert box.calls.count("set_dns_config") == 1


@pytest.mark.anyio
async def test_zone_override_beats_global_and_server_beats_zone(session, box):
    zone = Zone(name="home", slug="home")
    session.add(zone)
    session.commit()
    server = _server(session, manage_settings=True, zone_id=zone.id)
    _profile(session, ratelimit=10, theme="dark")
    _profile(session, ConfigScope.zone, zone_id=zone.id, ratelimit=30)
    _profile(session, ConfigScope.server, server_id=server.id, ratelimit=0)
    await _pass(session, server.id)
    assert box.dns["ratelimit"] == 0 and box.profile["theme"] == "dark"


@pytest.mark.anyio
async def test_a_key_the_server_does_not_report_is_skipped(session, box):
    server = _server(session, manage_settings=True)
    _profile(session, cache_optimistic=True, ratelimit=60)  # an older AdGuard has no cache_optimistic
    result = await _pass(session, server.id)
    assert "cache_optimistic" not in box.dns and box.dns["ratelimit"] == 60
    assert not result.errors


@pytest.mark.anyio
async def test_old_adguard_without_an_endpoint_is_skipped_quietly(session, box):
    server = _server(session, manage_settings=True)
    box.missing = {"profile", "stats_settings"}
    _profile(session, theme="dark", stats_interval_days=7, ratelimit=60)
    result = await _pass(session, server.id)
    assert box.dns["ratelimit"] == 60
    assert not result.errors and result.status == SyncStatus.online


@pytest.mark.anyio
async def test_a_refused_area_does_not_stop_the_others(session, box):
    server = _server(session, manage_settings=True)
    box.refuse["set_dns_config"] = AdGuardError("POST /control/dns_config -> HTTP 400: bad cache", status_code=400)
    _profile(session, cache_size=1, theme="dark", safebrowsing=True)
    result = await _pass(session, server.id)
    assert box.profile["theme"] == "dark" and box.safety["safebrowsing"] is True
    assert any("apply DNS config" in e and "HTTP 400" in e for e in result.errors)
    session.expire_all()
    assert session.get(Server, server.id).in_sync is False


@pytest.mark.anyio
async def test_dry_run_writes_nothing_but_reports_the_difference(session, box):
    server = _server(session, manage_settings=True)
    _profile(session, ratelimit=99)
    result = await _pass(session, server.id, dry_run=True)
    assert box.dns["ratelimit"] == 20 and result.settings_changed is True


@pytest.mark.anyio
async def test_filtering_switch_in_the_profile_is_not_flipped_back_by_blocklists(session, box):
    from app.models import FilterKind, FilterList
    server = _server(session, manage_settings=True, manage_filtering=True)
    session.add(FilterList(name="l", url="https://l.example/x.txt", kind=FilterKind.blocklist,
                           scope=ConfigScope.global_, enabled=True))
    session.commit()
    _profile(session, filtering_enabled=False)
    await _pass(session, server.id)
    await _pass(session, server.id)
    assert box.filtering["enabled"] is False
    assert box.calls.count("filtering_config") == 1


# --------------------------------------------------------------------------- #
# Clients
# --------------------------------------------------------------------------- #
def _client_row(session, name, **kw) -> ManagedClient:
    c = ManagedClient(name=name, ids=kw.pop("ids", ["10.0.0.9"]), **kw)
    session.add(c)
    session.commit()
    session.refresh(c)
    return c


@pytest.mark.anyio
async def test_clients_are_added_updated_and_removed_by_name(session, box):
    server = _server(session, manage_clients=True)
    box.clients = [{"name": "by-hand", "ids": ["10.1.1.1"]}]
    row = _client_row(session, "tv", parental_enabled=True, use_global_settings=False, blocked_services=["tiktok"])

    result = await _pass(session, server.id)
    assert result.clients_changed is True
    tv = next(c for c in box.clients if c["name"] == "tv")
    assert tv["ids"] == ["10.0.0.9"] and tv["parental_enabled"] is True and tv["use_global_settings"] is False
    assert tv["blocked_services"] == ["tiktok"] and tv["safe_search"]["enabled"] is False
    assert any(c["name"] == "by-hand" for c in box.clients), "hand-made clients are left alone"

    box.calls.clear()
    await _pass(session, server.id)
    assert _writes(box) == [], "an unchanged client is not rewritten"

    row = session.get(ManagedClient, row.id)
    row.ids = ["10.0.0.9", "10.0.0.10"]
    row.safesearch_enabled = True
    session.add(row)
    session.commit()
    await _pass(session, server.id)
    tv = next(c for c in box.clients if c["name"] == "tv")
    assert tv["ids"] == ["10.0.0.9", "10.0.0.10"]
    assert tv["safe_search"]["enabled"] is True and tv["safe_search"]["google"] is True

    session.delete(session.get(ManagedClient, row.id))
    session.commit()
    await _pass(session, server.id)
    assert [c["name"] for c in box.clients] == ["by-hand"]


@pytest.mark.anyio
async def test_client_update_keeps_fields_the_app_does_not_manage(session, box):
    server = _server(session, manage_clients=True)
    box.clients = [{"name": "tv", "ids": ["10.0.0.9"], "blocked_services_schedule": {"time_zone": "Local"},
                    "use_global_settings": True, "filtering_enabled": True}]
    _client_row(session, "tv", filtering_enabled=False)
    await _pass(session, server.id)
    assert box.clients[0]["filtering_enabled"] is False
    assert box.clients[0]["blocked_services_schedule"] == {"time_zone": "Local"}


@pytest.mark.anyio
async def test_clients_follow_their_scope_and_narrow_wins(session, box):
    zone = Zone(name="home", slug="home")
    other = Zone(name="away", slug="away")
    session.add_all([zone, other])
    session.commit()
    server = _server(session, manage_clients=True, zone_id=zone.id)
    _client_row(session, "everyone", ids=["10.0.0.1"])
    _client_row(session, "here", ids=["10.0.0.2"], scope=ConfigScope.zone, zone_ids=[zone.id])
    _client_row(session, "elsewhere", ids=["10.0.0.3"], scope=ConfigScope.zone, zone_ids=[other.id])
    _client_row(session, "tv", ids=["10.0.0.4"], parental_enabled=False)
    _client_row(session, "tv", ids=["10.0.0.4"], parental_enabled=True, scope=ConfigScope.zone, zone_ids=[zone.id])
    _client_row(session, "off", ids=["10.0.0.5"], enabled=False)
    await _pass(session, server.id)
    assert sorted(c["name"] for c in box.clients) == ["everyone", "here", "tv"]
    assert next(c for c in box.clients if c["name"] == "tv")["parental_enabled"] is True


@pytest.mark.anyio
async def test_clients_untouched_without_the_switch(session, box):
    server = _server(session, manage_clients=False)
    _client_row(session, "tv")
    await _pass(session, server.id)
    assert box.clients == [] and "clients_list" not in box.calls


# --------------------------------------------------------------------------- #
# DHCP
# --------------------------------------------------------------------------- #
@pytest.mark.anyio
async def test_dhcp_needs_its_own_switch(session, box):
    server = _server(session, manage_settings=True, manage_dhcp=False)
    _profile(session, dhcp_enabled=True, dhcp_v4_gateway_ip="10.0.0.1", ratelimit=40)
    await _pass(session, server.id)
    assert box.dhcp["enabled"] is False and "dhcp_status" not in box.calls
    assert box.dns["ratelimit"] == 40, "the settings switch still works on its own"


@pytest.mark.anyio
async def test_dhcp_config_and_static_leases_are_mirrored(session, box):
    server = _server(session, manage_dhcp=True)
    box.dhcp["static_leases"] = [
        {"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.5", "hostname": "old-name"},
        {"mac": "aa:bb:cc:dd:ee:02", "ip": "10.0.0.6", "hostname": "gone"},
    ]
    _profile(
        session, dhcp_enabled=True, dhcp_v4_gateway_ip="10.0.0.1", dhcp_v4_subnet_mask="255.255.255.0",
        dhcp_v4_range_start="10.0.0.100", dhcp_v4_range_end="10.0.0.200", dhcp_v4_lease_duration=3600,
        dhcp_static_leases=[
            {"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.5", "hostname": "printer"},
            {"mac": "aa:bb:cc:dd:ee:03", "ip": "10.0.0.7", "hostname": "nas"},
        ])
    result = await _pass(session, server.id)
    assert result.dhcp_changed is True and not result.errors
    assert box.dhcp["enabled"] is True and box.dhcp["interface_name"] == "eth0"
    assert box.dhcp["v4"] == {"gateway_ip": "10.0.0.1", "subnet_mask": "255.255.255.0",
                              "range_start": "10.0.0.100", "range_end": "10.0.0.200", "lease_duration": 3600}
    assert box.dhcp["v6"]["lease_duration"] == 86400, "what the profile does not set is kept"
    assert sorted((x["mac"], x["hostname"]) for x in box.dhcp["static_leases"]) == [
        ("aa:bb:cc:dd:ee:01", "printer"), ("aa:bb:cc:dd:ee:03", "nas")]
    # Removals go before additions so a freed address can be reused.
    order = [c for c in box.calls if c.startswith("lease_")]
    assert order.index("lease_remove aa:bb:cc:dd:ee:02") < order.index("lease_add aa:bb:cc:dd:ee:03")

    box.calls.clear()
    await _pass(session, server.id)
    assert _writes(box) == []


@pytest.mark.anyio
async def test_lease_update_falls_back_to_remove_and_add_on_old_adguard(session, box):
    server = _server(session, manage_dhcp=True)
    box.dhcp["static_leases"] = [{"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.5", "hostname": "x"}]
    box.missing = {"lease_update aa:bb:cc:dd:ee:01"}
    _profile(session, dhcp_static_leases=[{"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.8", "hostname": "x"}])
    result = await _pass(session, server.id)
    assert not result.errors
    assert box.dhcp["static_leases"] == [{"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.8", "hostname": "x"}]


@pytest.mark.anyio
async def test_dhcp_not_available_is_reported(session, box):
    server = _server(session, manage_dhcp=True)
    box.refuse["dhcp_status"] = AdGuardError("GET /control/dhcp/status -> HTTP 501: not implemented", status_code=501)
    _profile(session, dhcp_enabled=True)
    result = await _pass(session, server.id)
    assert any("read DHCP" in e for e in result.errors)


# --------------------------------------------------------------------------- #
# The client wrapper: both generations of AdGuard's API
# --------------------------------------------------------------------------- #
class _Resp:
    def __init__(self, data):
        self._d = data

    def json(self):
        return self._d


def _stub(monkeypatch, routes: dict):
    """An AdGuardClient whose HTTP layer is a dict of 'METHOD path' -> JSON or error."""
    seen: list[tuple[str, str, dict | None]] = []
    c = AdGuardClient("http://x")

    async def request(method, path, **kw):
        seen.append((method, path, kw.get("json")))
        out = routes.get(f"{method} {path}")
        if isinstance(out, AdGuardError):
            raise out
        if out is None:
            raise AdGuardError(f"{method} {path} -> HTTP 404", status_code=404)
        return _Resp(out)

    monkeypatch.setattr(c, "_request", request)
    return c, seen


@pytest.mark.anyio
async def test_querylog_new_api_uses_milliseconds_and_keeps_ignored_hosts(monkeypatch):
    c, seen = _stub(monkeypatch, {
        "GET /control/querylog/config": {"enabled": True, "interval": 86_400_000, "anonymize_client_ip": False,
                                         "ignored": ["a.example"], "ignored_enabled": True},
        "PUT /control/querylog/config/update": {},
    })
    cur = await c.querylog_settings()
    assert cur["interval_days"] == 1
    await c.set_querylog_settings(cur, {"interval_days": 7})
    body = seen[-1][2]
    assert body["interval"] == 7 * 86_400_000 and body["ignored"] == ["a.example"] and body["ignored_enabled"] is True


@pytest.mark.anyio
async def test_querylog_old_api_uses_days(monkeypatch):
    c, seen = _stub(monkeypatch, {
        "GET /control/querylog_info": {"enabled": True, "interval": 90, "anonymize_client_ip": False},
        "POST /control/querylog_config": {},
    })
    cur = await c.querylog_settings()
    assert cur["interval_days"] == 90
    await c.set_querylog_settings(cur, {"interval_days": 7})
    assert seen[-1][:2] == ("POST", "/control/querylog_config") and seen[-1][2]["interval"] == 7


@pytest.mark.anyio
async def test_safesearch_new_api_selects_every_engine_when_none_are_chosen(monkeypatch):
    engines = {e: False for e in AdGuardClient._SEARCH_ENGINES}
    c, seen = _stub(monkeypatch, {
        "GET /control/safesearch/status": {"enabled": False, **engines},
        "PUT /control/safesearch/settings": {},
    })
    await c.set_safety("safesearch", True)
    method, path, body = seen[-1]
    assert (method, path) == ("PUT", "/control/safesearch/settings")
    assert body["enabled"] is True and all(body[e] for e in AdGuardClient._SEARCH_ENGINES)


@pytest.mark.anyio
async def test_safesearch_keeps_chosen_engines_and_old_api_falls_back(monkeypatch):
    c, seen = _stub(monkeypatch, {
        "GET /control/safesearch/status": {"enabled": False, "google": True, "bing": False, "duckduckgo": False,
                                           "ecosia": False, "pixabay": False, "yandex": False, "youtube": False},
        "PUT /control/safesearch/settings": {},
    })
    await c.set_safety("safesearch", True)
    assert seen[-1][2]["google"] is True and seen[-1][2]["bing"] is False

    old, seen = _stub(monkeypatch, {"GET /control/safesearch/status": {"enabled": False},
                                    "POST /control/safesearch/enable": {}})
    await old.set_safety("safesearch", True)
    assert seen[-1][:2] == ("POST", "/control/safesearch/enable")
