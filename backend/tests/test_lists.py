"""Lists: scrapers, storage, the engine and the /api/lists + published files."""
from __future__ import annotations

import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlmodel import select

from app.config import settings
from app.lists import custom, engine as lists_engine, scrapers, store
from app.models import (
    ConfigScope, DomainList, FilterKind, FilterList, ListSource, LocalEntry, Zone,
)
from tests.conftest import auth_headers, make_user


@pytest.fixture(autouse=True)
def _lists_dir():
    root = Path(settings.resolved_lists_dir)
    shutil.rmtree(root, ignore_errors=True)
    from app.routers import lists as lists_router

    lists_router._count_cache.clear()
    yield
    shutil.rmtree(root, ignore_errors=True)


SAMPLE_LISTS = {
    "fraude-nl": ("Netherlands", FilterKind.blocklist, ["politie", "afm"]),
    "fraude-benelux": ("Benelux", FilterKind.blocklist, ["politie", "afm", "fsma"]),
    "fraude-all": ("All sources", FilterKind.blocklist, ["politie", "afm", "fsma", "opgelicht"]),
    "fraude-allowlist": ("Managed allowlist", FilterKind.allowlist, []),
}


@pytest.fixture
def seeded(session):
    """The scraped sites added, and a few lists built from them. A fresh install
    has none of this; the app only creates what a person asks for."""
    for key, (_name, _url, on) in scrapers.BUILTIN_SOURCES.items():
        lists_engine.add_scraper(session, key, enabled=on)
    by_key = {s.key: s.id for s in session.exec(select(ListSource)).all()}
    for slug, (name, kind, keys) in SAMPLE_LISTS.items():
        session.add(DomainList(slug=slug, name=name, kind=kind, source_ids=[by_key[k] for k in keys],
                               include_local=(kind == FilterKind.allowlist)))
    session.commit()
    return session


@pytest.fixture
def editor_headers(client, session):
    make_user(session, "ed", password="pw-for-tests-123", role=__import__("app.models", fromlist=["Role"]).Role.editor)
    return auth_headers(client, "ed", "pw-for-tests-123")


# --------------------------------------------------------------------------- #
# Scrapers
# --------------------------------------------------------------------------- #
POLICE = (
    "<ul><li><h3>Rekeningnummers:</h3></li><li>NL01BANK</li><li><h3>URL's:</h3></li>"
    "<li>bad-shop.nl</li><li>http://scam.example.com/path</li><li>x@y.nl</li><li>google.com</li>"
    "<li><h3>E-mailadressen:</h3></li><li>a@b.nl</li></ul>"
)


def test_hostname_normalises_and_excludes():
    assert scrapers.hostname("https://Evil-Shop.NL/x") == "evil-shop.nl"
    assert scrapers.hostname("google.com") is None          # on the exclusion list
    assert scrapers.hostname("mail@host.nl") is None
    assert scrapers.hostname("not a host") is None


def test_police_collects_urls_only():
    assert scrapers.police(POLICE) == {"bad-shop.nl", "scam.example.com"}


def test_police_refuses_a_changed_layout():
    with pytest.raises(ValueError, match="structure changed"):
        scrapers.police("<ul><li>nothing useful</li></ul>")


def test_afm_detail_reads_domeinnaam_fields():
    page = "<p>Domeinnaam: foo-shop.nl, bar.be</p><p>Domeinnaam:</p><p>baz.nl</p>"
    assert scrapers.afm_detail(page) == {"foo-shop.nl", "bar.be", "baz.nl"}


def test_table_source_takes_recent_rows_of_the_right_type():
    today = date.today().strftime("%d/%m/%Y")
    old = (date.today() - timedelta(days=400)).strftime("%d/%m/%Y")
    page = (
        "<table><tr><th>Datum</th><th>Website</th><th>Type fraude</th></tr>"
        f"<tr><td>{today}</td><td>fraude-site.be</td><td>Boiler room</td></tr>"
        f"<tr><td>{today}</td><td>other.be</td><td>Something else</td></tr>"
        f"<tr><td>{old}</td><td>ancient.be</td><td>Boiler room</td></tr></table>"
    )
    assert scrapers.fsma(page) == {"fraude-site.be"}


def test_table_source_refuses_when_nothing_matches():
    with pytest.raises(ValueError):
        scrapers.fsma("<table><tr><th>Datum</th><th>Website</th></tr></table>")


def test_fetch_only_talks_to_known_source_hosts():
    with pytest.raises(scrapers.FetchError):
        scrapers.fetch("https://evil.example.com/page")
    with pytest.raises(scrapers.FetchError):
        scrapers.fetch("http://www.politie.nl/page")        # not https


# --------------------------------------------------------------------------- #
# Imported lists
# --------------------------------------------------------------------------- #
def test_custom_parser_formats():
    text = "||ads.example.com^\n0.0.0.0 tracker.example.net\n# c\nplain.example.org\n/regex/\n"
    assert custom.parse_text(text, "auto", limit=10) == {"ads.example.com", "tracker.example.net", "plain.example.org"}
    assert custom.parse_text("||a.example.com^\nb.example.com\n", "adguard", limit=10) == {"a.example.com"}
    assert custom.parse_text("@@||ok.example.com^\n@@||*.cdn.example.com^\n", "allow-adguard", limit=10) == {
        "ok.example.com", "*.cdn.example.com"}


def test_custom_parser_enforces_the_domain_limit():
    with pytest.raises(custom.ImportError_, match="more than"):
        custom.parse_text("a.example.com\nb.example.com\nc.example.com\n", "domains", limit=2)


def test_download_refuses_plain_http_and_private_addresses(monkeypatch):
    with pytest.raises(custom.ImportError_, match="https"):
        custom.download("http://example.com/list.txt")
    monkeypatch.setattr(custom.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.0.0.5", 443))])
    with pytest.raises(custom.ImportError_, match="non-public"):
        custom.download("https://internal.example.com/list.txt")


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #
def test_store_write_reports_what_changed():
    assert store.write("t1", ["b.nl", "a.nl", "a.nl"]) == (2, 2, 0)
    assert store.write("t1", ["a.nl", "c.nl", "d.nl"]) == (3, 2, 1)
    assert list(store.read("t1")) == ["a.nl", "c.nl", "d.nl"]
    assert list(store.read("never-written")) == []


def test_store_merges_sorted_sources_without_duplicates():
    store.write("m1", ["a.nl", "c.nl"])
    store.write("m2", ["b.nl", "c.nl"])
    assert list(store.merged(["m1", "m2"], extra=["a.nl", "z.nl"])) == ["a.nl", "b.nl", "c.nl", "z.nl"]


def test_store_rejects_path_tricks():
    with pytest.raises(ValueError):
        store.write("../evil", ["a.nl"])


# --------------------------------------------------------------------------- #
# Engine
# --------------------------------------------------------------------------- #
def test_a_fresh_install_has_no_sources_and_no_lists(client, session, editor_headers):
    assert client.get("/api/lists", headers=editor_headers).json() == []
    assert client.get("/api/lists/sources", headers=editor_headers).json() == []
    assert session.exec(select(FilterList)).all() == []


def test_scraped_sites_are_added_on_request(client, session, editor_headers):
    sites = client.get("/api/lists/scrapers", headers=editor_headers).json()
    assert {x["key"] for x in sites} >= {"politie", "afm", "fsma", "opgelicht"} and not any(x["added"] for x in sites)
    r = client.post("/api/lists/sources", json={"scraper": "politie"}, headers=editor_headers)
    assert r.status_code == 201 and r.json()["kind"] == "builtin" and r.json()["name"] == "Police Netherlands"
    assert client.post("/api/lists/sources", json={"scraper": "politie"}, headers=editor_headers).status_code == 409
    assert client.post("/api/lists/sources", json={"scraper": "nonsense"}, headers=editor_headers).status_code == 400
    added = {x["key"]: x["added"] for x in client.get("/api/lists/scrapers", headers=editor_headers).json()}
    assert added["politie"] and not added["afm"]
    assert client.delete(f"/api/lists/sources/{r.json()['id']}", headers=editor_headers).status_code == 204


def test_a_list_can_ask_for_its_own_address(client, session, editor_headers):
    r = client.post("/api/lists", json={"name": "Old address", "slug": "fraude-all"}, headers=editor_headers)
    assert r.status_code == 201 and r.json()["url"] == "http://testserver/lists/fraude-all.txt"
    assert client.post("/api/lists", json={"name": "Again", "slug": "fraude-all"}, headers=editor_headers).status_code == 409
    assert client.post("/api/lists", json={"name": "Bad", "slug": "Not Valid!"}, headers=editor_headers).status_code == 400


def test_refresh_stores_domains_and_logs_an_event(seeded, session, monkeypatch):
    monkeypatch.setattr(lists_engine, "_fetch_domains", lambda src: {"a.nl", "b.nl"})
    src = session.exec(select(ListSource).where(ListSource.key == "politie")).one()
    out = lists_engine.refresh_source(src.id)
    assert out["ok"] and out["total"] == 2 and out["added"] == 2
    session.expire_all()
    src = session.get(ListSource, src.id)
    assert src.domain_count == 2 and src.last_error is None and src.last_ok_at is not None
    assert list(store.read("politie")) == ["a.nl", "b.nl"]


def test_failed_refresh_keeps_the_previous_domains(seeded, session, monkeypatch):
    src = session.exec(select(ListSource).where(ListSource.key == "afm")).one()
    monkeypatch.setattr(lists_engine, "_fetch_domains", lambda s: {"keep.nl"})
    lists_engine.refresh_source(src.id)

    def boom(s):
        raise ValueError("AFM index unexpected")

    monkeypatch.setattr(lists_engine, "_fetch_domains", boom)
    out = lists_engine.refresh_source(src.id)
    assert not out["ok"]
    session.expire_all()
    assert session.get(ListSource, src.id).last_error == "AFM index unexpected"
    assert list(store.read("afm")) == ["keep.nl"]


def test_due_sources_follow_interval_and_retry(seeded, session):
    now = datetime.now(timezone.utc)
    src = session.exec(select(ListSource).where(ListSource.key == "politie")).one()
    assert src.id in lists_engine.due_sources(session, now)             # never tried
    src.last_attempt_at = now - timedelta(minutes=10)
    session.add(src)
    session.commit()
    assert src.id not in lists_engine.due_sources(session, now)         # fresh
    src.last_error = "boom"
    session.add(src)
    session.commit()
    assert src.id in lists_engine.due_sources(session, now)             # failed >5 min ago: retry
    src.last_error = None
    src.last_attempt_at = now - timedelta(hours=7)
    session.add(src)
    session.commit()
    assert src.id in lists_engine.due_sources(session, now)             # older than 6 h
    src.enabled = False
    session.add(src)
    session.commit()
    assert src.id not in lists_engine.due_sources(session, now)         # switched off


def test_render_block_and_allow_lists(seeded, session):
    store.write("politie", ["b.nl", "a.nl"])
    block = session.exec(select(DomainList).where(DomainList.slug == "fraude-nl")).one()
    text = "".join(lists_engine.render(session, block))
    assert text.startswith("! Title: Netherlands")
    assert "||a.nl^\n||b.nl^\n" in text

    allow = session.exec(select(DomainList).where(DomainList.slug == "fraude-allowlist")).one()
    session.add(LocalEntry(kind=FilterKind.allowlist, domain="safe.nl"))
    session.commit()
    assert "@@||safe.nl^\n" in "".join(lists_engine.render(session, allow))


# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
def test_viewers_cannot_change_lists(client, seeded, session, viewer_user):
    headers = auth_headers(client, viewer_user.username, "pw-for-tests-123")
    assert client.get("/api/lists", headers=headers).status_code == 200
    r = client.post("/api/lists", json={"name": "x"}, headers=headers)
    assert r.status_code == 403


def test_zone_choice_creates_and_updates_the_subscription(client, seeded, session, editor_headers):
    z1, z2 = Zone(name="IoT", slug="iot"), Zone(name="Home", slug="home")
    session.add(z1)
    session.add(z2)
    session.commit()
    session.refresh(z1)
    session.refresh(z2)
    dl = session.exec(select(DomainList).where(DomainList.slug == "fraude-nl")).one()

    r = client.patch(f"/api/lists/{dl.id}", json={"enabled": True, "scope": "zone", "zone_ids": [z1.id]},
                     headers=editor_headers)
    assert r.status_code == 200, r.text
    fl = session.exec(select(FilterList).where(FilterList.list_id == dl.id)).one()
    assert fl.url == "http://testserver/lists/fraude-nl.txt"
    assert fl.kind == FilterKind.blocklist and fl.scope == ConfigScope.zone and fl.zone_ids == [z1.id]

    client.patch(f"/api/lists/{dl.id}", json={"zone_ids": [z1.id, z2.id]}, headers=editor_headers)
    session.expire_all()
    assert sorted(session.exec(select(FilterList).where(FilterList.list_id == dl.id)).one().zone_ids) == sorted([z1.id, z2.id])

    client.patch(f"/api/lists/{dl.id}", json={"scope": "global"}, headers=editor_headers)
    session.expire_all()
    fl = session.exec(select(FilterList).where(FilterList.list_id == dl.id)).one()
    assert fl.scope == ConfigScope.global_ and fl.zone_ids == []

    client.patch(f"/api/lists/{dl.id}", json={"enabled": False}, headers=editor_headers)
    session.expire_all()
    assert session.exec(select(FilterList).where(FilterList.list_id == dl.id)).first() is None


def test_zone_scope_needs_a_zone(client, seeded, session, editor_headers):
    dl = session.exec(select(DomainList).where(DomainList.slug == "fraude-nl")).one()
    r = client.patch(f"/api/lists/{dl.id}", json={"enabled": True, "scope": "zone", "zone_ids": []}, headers=editor_headers)
    assert r.status_code == 400


def test_managed_subscription_cannot_be_edited_on_the_filtering_page(client, seeded, session, editor_headers):
    dl = session.exec(select(DomainList).where(DomainList.slug == "fraude-nl")).one()
    client.patch(f"/api/lists/{dl.id}", json={"enabled": True}, headers=editor_headers)
    fl = session.exec(select(FilterList).where(FilterList.list_id == dl.id)).one()
    assert client.patch(f"/api/filters/{fl.id}", json={"enabled": False}, headers=editor_headers).status_code == 409
    assert client.delete(f"/api/filters/{fl.id}", headers=editor_headers).status_code == 409


def test_create_and_delete_a_custom_list(client, seeded, session, editor_headers):
    src = client.post("/api/lists/sources", json={"name": "Mine", "url": "https://example.com/l.txt", "format": "domains"},
                      headers=editor_headers)
    assert src.status_code == 201, src.text
    r = client.post("/api/lists", json={"name": "My list", "source_ids": [src.json()["id"]], "enabled": True},
                    headers=editor_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["slug"] == "my-list" and body["url"] == "http://testserver/lists/my-list.txt"
    assert session.exec(select(FilterList).where(FilterList.list_id == body["id"])).one().enabled
    assert client.delete(f"/api/lists/{body['id']}", headers=editor_headers).status_code == 204
    session.expire_all()
    assert session.exec(select(FilterList).where(FilterList.list_id == body["id"])).first() is None


def test_a_list_cannot_mix_blocking_and_allowing_sources(client, seeded, session, editor_headers):
    allow_src = client.post("/api/lists/sources", json={"name": "Allow", "url": "https://example.com/a.txt",
                                                        "format": "allow-domains"}, headers=editor_headers).json()
    r = client.post("/api/lists", json={"name": "Bad mix", "kind": "blocklist", "source_ids": [allow_src["id"]]},
                    headers=editor_headers)
    assert r.status_code == 400 and "cannot mix" in r.json()["detail"]


def test_nothing_is_locked_in(client, seeded, session, editor_headers):
    dl = session.exec(select(DomainList).where(DomainList.slug == "fraude-all")).one()
    src = session.exec(select(ListSource).where(ListSource.key == "politie")).one()
    src_id = src.id
    assert client.patch(f"/api/lists/sources/{src.id}", json={"url": "https://x.example/"}, headers=editor_headers).status_code == 400
    assert client.patch(f"/api/lists/sources/{src.id}", json={"enabled": False}, headers=editor_headers).status_code == 200
    assert client.delete(f"/api/lists/{dl.id}", headers=editor_headers).status_code == 204
    assert client.delete(f"/api/lists/sources/{src.id}", headers=editor_headers).status_code == 204
    session.expire_all()
    for other in session.exec(select(DomainList)).all():
        assert src_id not in other.source_ids          # taken out of every list that used it


def test_source_validation(client, seeded, editor_headers):
    base = {"name": "S", "url": "https://example.com/l.txt"}
    assert client.post("/api/lists/sources", json={**base, "url": "http://example.com/l.txt"}, headers=editor_headers).status_code == 400
    assert client.post("/api/lists/sources", json={**base, "format": "nonsense"}, headers=editor_headers).status_code == 400
    assert client.post("/api/lists/sources", json={**base, "interval_hours": 0}, headers=editor_headers).status_code == 400


def test_local_entries(client, seeded, editor_headers):
    r = client.post("/api/lists/local", json={"kind": "allowlist", "domain": "Safe.Example.NL"}, headers=editor_headers)
    assert r.status_code == 201 and r.json()["domain"] == "safe.example.nl"
    assert client.post("/api/lists/local", json={"kind": "allowlist", "domain": "safe.example.nl"}, headers=editor_headers).status_code == 409
    assert client.post("/api/lists/local", json={"domain": "http://x.nl/path"}, headers=editor_headers).status_code == 400
    assert len(client.get("/api/lists/local", params={"kind": "allowlist"}, headers=editor_headers).json()) == 1
    assert client.delete(f"/api/lists/local/{r.json()['id']}", headers=editor_headers).status_code == 204


def test_published_files_need_no_login(client, seeded, session):
    store.write("politie", ["a.nl", "b.nl"])
    r = client.get("/lists/fraude-nl.txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "||a.nl^" in r.text and "||b.nl^" in r.text
    body = lambda t: [ln for ln in t.splitlines() if not ln.startswith("! Last modified")]  # noqa: E731
    assert body(client.get("/fraude-nl.txt").text) == body(r.text)      # the old dashboard's address
    assert client.get("/lists/nope.txt").status_code == 404
    assert client.get("/fraude-missing.txt").status_code == 404


def test_list_counts_are_exact_and_follow_the_sources(client, seeded, session, editor_headers):
    store.write("politie", ["a.nl", "b.nl"])
    store.write("afm", ["b.nl", "c.nl"])
    rows = {d["slug"]: d for d in client.get("/api/lists", headers=editor_headers).json()}
    assert rows["fraude-nl"]["domains"] == 3             # union, b.nl once
    store.write("afm", ["z.nl", "y.nl"])
    src = session.exec(select(ListSource).where(ListSource.key == "afm")).one()
    src.last_ok_at = datetime.now(timezone.utc)
    session.add(src)
    session.commit()
    rows = {d["slug"]: d for d in client.get("/api/lists", headers=editor_headers).json()}
    assert rows["fraude-nl"]["domains"] == 4            # a, b + y, z
