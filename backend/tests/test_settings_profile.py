"""Settings profiles: validation, layering, and the API around them."""
from __future__ import annotations

import pytest

from app.models import ConfigScope, ManagedClient, Server, SettingsProfile, Zone
from app.settings_profile import effective_for_server, effective_with_sources, merge, schema, validate_values
from conftest import auth_headers


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def test_valid_values_are_normalised():
    out = validate_values({
        "safebrowsing": True, "cache_size": 4194304, "blocking_ipv4": " 10.0.0.1 ",
        "user_rules": "||ads.example^\n\n@@||ok.example^\n", "theme": "dark",
        "querylog_interval_days": 7, "access_blocked_hosts": ["a.example", "  b.example "],
    })
    assert out["blocking_ipv4"] == "10.0.0.1"
    assert out["user_rules"] == ["||ads.example^", "@@||ok.example^"]
    assert out["access_blocked_hosts"] == ["a.example", "b.example"]


@pytest.mark.parametrize("values, fragment", [
    ({"nonsense": 1}, "unknown setting"),
    ({"safebrowsing": "yes"}, "true or false"),
    ({"cache_size": -1}, "between"),
    ({"cache_size": True}, "whole number"),
    ({"theme": "neon"}, "one of"),
    ({"blocking_ipv4": "::1"}, "IPv4"),
    ({"blocking_ipv6": "10.0.0.1"}, "IPv6"),
    ({"ratelimit_whitelist": ["not-an-ip"]}, "not an IP"),
    ({"querylog_interval_days": 2}, "one of"),
    ({"dhcp_static_leases": [{"mac": "zz", "ip": "10.0.0.2", "hostname": "x"}]}, "MAC"),
    ({"dhcp_static_leases": [
        {"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.2", "hostname": "a"},
        {"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.3", "hostname": "b"}]}, "twice"),
    ({"user_rules": ["x" * 5000]}, "too long"),
])
def test_invalid_values_are_refused(values, fragment):
    with pytest.raises(ValueError, match=fragment):
        validate_values(values)


def test_lease_text_form_is_parsed():
    out = validate_values({"dhcp_static_leases": "AA-BB-CC-DD-EE-01 10.0.0.5 printer\naa:bb:cc:dd:ee:02, 10.0.0.6"})
    assert out["dhcp_static_leases"] == [
        {"mac": "aa:bb:cc:dd:ee:01", "ip": "10.0.0.5", "hostname": "printer"},
        {"mac": "aa:bb:cc:dd:ee:02", "ip": "10.0.0.6", "hostname": ""},
    ]


def test_clearing_an_address_is_allowed():
    assert validate_values({"blocking_ipv4": ""}) == {"blocking_ipv4": ""}


def test_schema_covers_every_field_once():
    keys = [f["key"] for sec in schema() for f in sec["fields"]]
    assert len(keys) == len(set(keys)) > 30
    assert {"dhcp"} == {f["flag"] for sec in schema() for f in sec["fields"] if f["key"].startswith("dhcp_")}


# --------------------------------------------------------------------------- #
# Layering
# --------------------------------------------------------------------------- #
def test_merge_is_key_by_key_and_later_wins():
    assert merge({"a": 1, "b": 2}, None, {"b": 3, "c": 4}) == {"a": 1, "b": 3, "c": 4}


def test_zone_overrides_global_and_server_overrides_zone(session):
    zone = Zone(name="home", slug="home")
    session.add(zone)
    session.commit()
    server = Server(name="s", url="http://10.0.0.2:3000", zone_id=zone.id)
    session.add(server)
    session.commit()
    session.add_all([
        SettingsProfile(scope=ConfigScope.global_, values={"theme": "dark", "safebrowsing": True, "ratelimit": 20}),
        SettingsProfile(scope=ConfigScope.zone, zone_id=zone.id, values={"theme": "light", "ratelimit": 50}),
        SettingsProfile(scope=ConfigScope.server, server_id=server.id, values={"ratelimit": 0}),
    ])
    session.commit()

    assert effective_for_server(session, server) == {"theme": "light", "safebrowsing": True, "ratelimit": 0}
    src = effective_with_sources(session, server)
    assert {k: v["source"] for k, v in src.items()} == {"theme": "zone", "safebrowsing": "global", "ratelimit": "server"}


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
@pytest.fixture
def editor(client, editor_user):
    return auth_headers(client, "editor-user", "pw-for-tests-123")


@pytest.fixture
def viewer(client, viewer_user):
    return auth_headers(client, "viewer-user", "pw-for-tests-123")


def test_profile_roundtrip_and_empty_removes(client, editor, session):
    r = client.put("/api/settings/profiles", headers=editor,
                   json={"scope": "global", "values": {"safebrowsing": True}})
    assert r.status_code == 200 and r.json()["values"] == {"safebrowsing": True}
    # Saving again replaces rather than duplicating.
    client.put("/api/settings/profiles", headers=editor, json={"scope": "global", "values": {"parental": True}})
    rows = client.get("/api/settings/profiles", headers=editor).json()
    assert [r["values"] for r in rows] == [{"parental": True}]

    r = client.put("/api/settings/profiles", headers=editor, json={"scope": "global", "values": {}})
    assert r.status_code == 200 and r.json()["id"] is None
    assert client.get("/api/settings/profiles", headers=editor).json() == []


def test_profile_rejects_bad_input(client, editor):
    assert client.put("/api/settings/profiles", headers=editor,
                      json={"scope": "global", "values": {"theme": "neon"}}).status_code == 400
    assert client.put("/api/settings/profiles", headers=editor,
                      json={"scope": "zone", "zone_id": 999, "values": {"theme": "dark"}}).status_code == 400
    assert client.put("/api/settings/profiles", headers=editor,
                      json={"scope": "server", "values": {"theme": "dark"}}).status_code == 400


def test_viewer_can_read_but_not_write(client, viewer):
    assert client.get("/api/settings/schema", headers=viewer).status_code == 200
    assert client.get("/api/settings/profiles", headers=viewer).status_code == 200
    assert client.put("/api/settings/profiles", headers=viewer,
                      json={"scope": "global", "values": {"theme": "dark"}}).status_code == 403


def test_unauthenticated_is_refused(client):
    assert client.get("/api/settings/schema").status_code == 401
    assert client.get("/api/clients").status_code == 401


def test_zone_with_settings_or_clients_cannot_be_deleted(client, editor, session):
    zone = Zone(name="home", slug="home")
    session.add(zone)
    session.commit()
    client.put("/api/settings/profiles", headers=editor,
               json={"scope": "zone", "zone_id": zone.id, "values": {"theme": "dark"}})
    r = client.delete(f"/api/zones/{zone.id}", headers=editor)
    assert r.status_code == 400 and "settings" in r.json()["detail"]
    client.put("/api/settings/profiles", headers=editor,
               json={"scope": "zone", "zone_id": zone.id, "values": {}})
    session.add(ManagedClient(name="tv", ids=["10.0.0.9"], scope=ConfigScope.zone, zone_ids=[zone.id]))
    session.commit()
    r = client.delete(f"/api/zones/{zone.id}", headers=editor)
    assert r.status_code == 400 and "clients" in r.json()["detail"]


def test_deleting_a_server_removes_its_own_settings_and_clients(client, editor, session):
    server = Server(name="s", url="http://10.0.0.2:3000")
    session.add(server)
    session.commit()
    client.put("/api/settings/profiles", headers=editor,
               json={"scope": "server", "server_id": server.id, "values": {"theme": "dark"}})
    client.post("/api/clients", headers=editor, json={
        "name": "tv", "ids": ["10.0.0.9"], "scope": "server", "server_id": server.id})
    assert client.delete(f"/api/servers/{server.id}", headers=editor).status_code == 204
    session.expire_all()
    assert session.query(SettingsProfile).count() == 0
    assert session.query(ManagedClient).count() == 0


def test_client_api_validates_and_refuses_duplicates(client, editor):
    ok = {"name": "Living room TV", "ids": ["10.0.0.9", "AA-BB-CC-DD-EE-FF", "192.168.1.0/24", "kids-phone"]}
    r = client.post("/api/clients", headers=editor, json=ok)
    assert r.status_code == 201, r.text
    assert r.json()["ids"] == ["10.0.0.9", "aa:bb:cc:dd:ee:ff", "192.168.1.0/24", "kids-phone"]
    assert client.post("/api/clients", headers=editor, json=ok).status_code == 409
    assert client.post("/api/clients", headers=editor, json={"name": "x", "ids": []}).status_code == 422
    assert client.post("/api/clients", headers=editor, json={"name": "x", "ids": ["not valid!"]}).status_code == 422
    assert client.post("/api/clients", headers=editor, json={
        "name": "z", "ids": ["10.0.0.1"], "scope": "zone", "zone_ids": []}).status_code == 400


# --------------------------------------------------------------------------- #
# Saving a profile or client pushes to the servers it reaches, and no others
# --------------------------------------------------------------------------- #
@pytest.fixture
def captured(monkeypatch):
    from app.sync import PushRequest, sync_manager
    seen: list[PushRequest] = []
    monkeypatch.setattr(sync_manager, "request", lambda req: seen.append(req) or True)
    return seen


def test_saving_a_profile_queues_a_push_for_its_reach(client, editor, session, captured):
    zone = Zone(name="home", slug="home")
    session.add(zone)
    session.commit()
    server = Server(name="s", url="http://10.0.0.2:3000", zone_id=zone.id)
    session.add(server)
    session.commit()

    client.put("/api/settings/profiles", headers=editor, json={"scope": "global", "values": {"theme": "dark"}})
    assert captured[-1].all_servers is True

    client.put("/api/settings/profiles", headers=editor,
               json={"scope": "zone", "zone_id": zone.id, "values": {"theme": "dark"}})
    assert captured[-1].all_servers is False and captured[-1].zone_ids == {zone.id}

    client.put("/api/settings/profiles", headers=editor,
               json={"scope": "server", "server_id": server.id, "values": {"theme": "dark"}})
    assert captured[-1].server_ids == {server.id}

    # Removing a profile also has to reach the servers it was on.
    client.put("/api/settings/profiles", headers=editor,
               json={"scope": "server", "server_id": server.id, "values": {}})
    assert captured[-1].server_ids == {server.id}


def test_saving_a_client_or_flipping_a_switch_queues_a_push(client, editor, session, captured):
    server = Server(name="s", url="http://10.0.0.2:3000")
    session.add(server)
    session.commit()
    client.post("/api/clients", headers=editor, json={"name": "tv", "ids": ["10.0.0.9"]})
    assert captured[-1].all_servers is True

    captured.clear()
    r = client.patch(f"/api/servers/{server.id}", headers=editor, json={"manage_settings": True})
    assert r.status_code == 200 and r.json()["manage_settings"] is True
    assert captured and server.id in captured[-1].server_ids
