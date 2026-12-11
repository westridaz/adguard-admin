"""Refreshing sources, rendering lists, and subscribing them on servers."""
from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Iterator

from sqlmodel import Session, select

from ..config import settings
from ..database import engine as db_engine
from ..models import (
    ConfigScope, DomainList, FilterKind, FilterList, ListEvent, ListSource, LocalEntry, SourceKind,
)
from . import custom, scrapers, store

logger = logging.getLogger("adguard_admin.lists")

RETRY_AFTER = timedelta(minutes=5)

def _now() -> datetime:
    return datetime.now(timezone.utc)


def extra_exclusions() -> None:
    scrapers.set_extra_exclusions(settings.exclude_domains.split(","))


# --------------------------------------------------------------------------- #
# Scraped sources
# --------------------------------------------------------------------------- #
def available_scrapers(session: Session) -> list[dict]:
    """The sites this app knows how to read, and whether one was added already."""
    have = {x.key for x in session.exec(select(ListSource).where(ListSource.kind == SourceKind.builtin)).all()}
    return [
        {"key": key, "name": name, "url": url, "added": key in have}
        for key, (name, url, _on) in scrapers.BUILTIN_SOURCES.items()
    ]


def add_scraper(session: Session, key: str, *, name: str | None = None, enabled: bool = True) -> ListSource:
    """Add a scraped site as a source. Nothing is added unless someone asks."""
    if key not in scrapers.BUILTIN_SOURCES:
        raise ValueError(f"unknown site {key!r}")
    if session.exec(select(ListSource).where(ListSource.key == key)).first():
        raise ValueError("this site is already added")
    label, url, _on = scrapers.BUILTIN_SOURCES[key]
    src = ListSource(key=key, name=name or label, kind=SourceKind.builtin, url=url, enabled=enabled)
    session.add(src)
    session.commit()
    session.refresh(src)
    return src


# --------------------------------------------------------------------------- #
# Refreshing a source
# --------------------------------------------------------------------------- #
def _fetch_domains(src: ListSource) -> set[str]:
    if src.kind == SourceKind.builtin:
        parser = scrapers.PARSERS.get(src.key)
        if parser is None:
            raise ValueError(f"no parser for source {src.key!r}")
        return set(parser(scrapers.fetch(src.url)))
    text = custom.download(src.url)
    domains = custom.parse_text(text, src.format, limit=settings.lists_custom_max_domains)
    if not domains:
        raise custom.ImportError_("no domains found; the list is empty or in another format")
    return domains


def refresh_source(source_id: int) -> dict:
    """Download and store one source now. Never raises: the outcome is recorded
    on the source and returned. A failed refresh keeps the previous domains."""
    extra_exclusions()
    with Session(db_engine) as session:
        src = session.get(ListSource, source_id)
        if src is None:
            return {"ok": False, "message": "source not found"}
        src.last_attempt_at = _now()
        session.add(src)
        session.commit()
        try:
            domains = _fetch_domains(src)
            if not domains:
                raise ValueError("no domains found")
            total, added, removed = store.write(src.key, domains)
            src.domain_count = total
            src.last_ok_at = _now()
            src.last_error = None
            message = f"{total:,} domains (+{added:,} / -{removed:,})"
            session.add(ListEvent(source_id=src.id, ok=True, message=message, added=added, removed=removed, total=total))
            result = {"ok": True, "message": message, "total": total, "added": added, "removed": removed}
        except (ValueError, OSError) as exc:
            src.last_error = str(exc)[:300]
            session.add(ListEvent(source_id=src.id, ok=False, message=src.last_error))
            result = {"ok": False, "message": src.last_error}
            logger.warning("list source %s refresh failed: %s", src.key, src.last_error)
        session.add(src)
        session.commit()
        _trim_events(session, src.id)
        return result


def _trim_events(session: Session, source_id: int, keep: int = 200) -> None:
    rows = session.exec(
        select(ListEvent).where(ListEvent.source_id == source_id).order_by(ListEvent.at.desc()).offset(keep)
    ).all()
    for r in rows:
        session.delete(r)
    if rows:
        session.commit()


def due_sources(session: Session, now: datetime | None = None) -> list[int]:
    now = now or _now()
    due = []
    for s in session.exec(select(ListSource).where(ListSource.enabled == True)).all():  # noqa: E712
        attempt = s.last_attempt_at
        if attempt is not None and attempt.tzinfo is None:
            attempt = attempt.replace(tzinfo=timezone.utc)
        if attempt is None:
            due.append(s.id)
        elif s.last_error and now - attempt >= RETRY_AFTER:
            due.append(s.id)
        elif now - attempt >= timedelta(hours=max(1, s.interval_hours)):
            due.append(s.id)
    return due


async def refresh_loop() -> None:
    """Background task: refresh what is due, one source at a time."""
    await asyncio.sleep(20)
    while True:
        try:
            if settings.lists_refresh_enabled:
                with Session(db_engine) as session:
                    ids = due_sources(session)
                for sid in ids:
                    await asyncio.to_thread(refresh_source, sid)
        except asyncio.CancelledError:
            raise
        except Exception:  # keep the loop alive whatever one pass hits
            logger.exception("list refresh pass failed")
        await asyncio.sleep(60)


# --------------------------------------------------------------------------- #
# Rendering a list
# --------------------------------------------------------------------------- #
def list_paths(slug: str) -> str:
    return f"/lists/{slug}.txt"


def public_url(slug: str) -> str:
    return settings.public_base_url.rstrip("/") + list_paths(slug)


def _source_keys(session: Session, dl: DomainList) -> list[str]:
    rows = session.exec(select(ListSource).where(ListSource.id.in_(dl.source_ids or [0]))).all()
    keys = []
    for s in rows:
        if not s.enabled:
            continue
        if (s.role == FilterKind.allowlist) != (dl.kind == FilterKind.allowlist):
            continue    # a list never mixes rule types
        keys.append(s.key)
    return keys


def render(session: Session, dl: DomainList) -> Iterator[str]:
    """The list as text in AdGuard filter syntax, line by line."""
    allow = dl.kind == FilterKind.allowlist
    keys = _source_keys(session, dl)
    local = []
    if dl.include_local:
        local = [e.domain for e in session.exec(select(LocalEntry).where(LocalEntry.kind == dl.kind)).all()]
    yield f"! Title: {dl.name}\n"
    if dl.description:
        yield f"! Description: {' '.join(dl.description.split())}\n"
    yield f"! Last modified: {_now().strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
    yield f"! Sources: {len(keys)}{' + local entries' if local else ''}\n"
    prefix, suffix = ("@@||", "^") if allow else ("||", "^")
    for d in store.merged(keys, local):
        yield f"{prefix}{d}{suffix}\n"


def count_domains(session: Session, dl: DomainList) -> int:
    keys = _source_keys(session, dl)
    local = []
    if dl.include_local:
        local = [e.domain for e in session.exec(select(LocalEntry).where(LocalEntry.kind == dl.kind)).all()]
    return sum(1 for _ in store.merged(keys, local))


# --------------------------------------------------------------------------- #
# Subscribing a list on servers (the zone picker)
# --------------------------------------------------------------------------- #
def sync_subscription(session: Session, dl: DomainList) -> None:
    """Keep the FilterList row of `dl` in step with its scope. The sync engine
    then pushes that row to the matching servers like any other list."""
    row = session.exec(select(FilterList).where(FilterList.list_id == dl.id)).first()
    if not dl.enabled:
        if row is not None:
            session.delete(row)
            session.commit()
        return
    if row is None:
        row = FilterList(name=dl.name, url=public_url(dl.slug), kind=dl.kind, list_id=dl.id)
    row.name = dl.name
    row.url = public_url(dl.slug)
    row.kind = dl.kind
    row.scope = dl.scope
    row.zone_ids = list(dl.zone_ids or []) if dl.scope == ConfigScope.zone else []
    row.server_id = dl.server_id if dl.scope == ConfigScope.server else None
    row.enabled = True
    row.description = dl.description or None
    session.add(row)
    session.commit()


def new_custom_key() -> str:
    return "custom-" + secrets.token_hex(4)
