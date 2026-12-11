"""Looking inside lists: find a domain, browse what a source or list holds,
export it, and ask the servers what they do with a name."""
from __future__ import annotations

import asyncio
import csv
import heapq
import io
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlmodel import select

from ..adguard_client import AdGuardClient, AdGuardError
from ..certs import verify_for
from ..deps import CurrentUser, SessionDep
from ..lists import store
from ..models import DomainList, ListSource, LocalEntry, Server
from ..security import decrypt_secret
from ..validators import ValidationError, validate_domain

router = APIRouter(prefix="/api/lists/domains", tags=["lists"])


def _host(text: str) -> str:
    """A domain from whatever was pasted: a URL, a rule such as ||example.com^, or a bare name."""
    t = (text or "").strip()
    if "://" in t:
        t = urlsplit(t).hostname or ""
    t = re.sub(r"^(@@)?\|\|", "", t).rstrip("^|/").split("/")[0].split("^")[0]
    try:
        return validate_domain(t)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _candidates(domain: str) -> list[str]:
    """The name itself and its parents down to two labels: listing example.com covers www.example.com."""
    parts = domain.split(".")
    return [".".join(parts[i:]) for i in range(len(parts) - 1)] or [domain]


@router.get("/lookup")
def lookup(_: CurrentUser, session: SessionDep, q: str = Query(min_length=1, max_length=300)):
    domain = _host(q)
    cands = _candidates(domain)
    sources = session.exec(select(ListSource).order_by(ListSource.name)).all()
    hits: dict[int, dict] = {}
    for s in sources:
        found = store.contains(s.key, cands)
        if found:
            best = domain if domain in found else max(found, key=len)
            hits[s.id] = {
                "id": s.id, "name": s.name, "role": s.role, "enabled": s.enabled,
                "match": "exact" if best == domain else "parent", "matched": best,
            }
    local = []
    for e in session.exec(select(LocalEntry)).all():
        if e.domain in cands:
            local.append({"id": e.id, "kind": e.kind, "domain": e.domain, "match": "exact" if e.domain == domain else "parent"})
    local_kinds = {e["kind"] for e in local}
    lists = []
    for dl in session.exec(select(DomainList).order_by(DomainList.builtin.desc(), DomainList.name)).all():
        via = [hits[i]["name"] for i in (dl.source_ids or []) if i in hits]
        own = dl.include_local and dl.kind in local_kinds
        if via or own:
            lists.append({
                "id": dl.id, "name": dl.name, "kind": dl.kind, "slug": dl.slug, "enabled": dl.enabled,
                "scope": dl.scope, "via": via, "own": own,
            })
    return {"domain": domain, "sources": list(hits.values()), "local": local, "lists": lists}


def _domains_of(session, source_id: int | None, list_id: int | None):
    if source_id is not None:
        s = session.get(ListSource, source_id)
        if s is None:
            raise HTTPException(status_code=404, detail="source not found")
        return s.name, store.read(s.key), s
    dl = session.get(DomainList, list_id) if list_id is not None else None
    if dl is None:
        raise HTTPException(status_code=404, detail="list not found")
    keys = [s.key for s in session.exec(select(ListSource).where(ListSource.id.in_(dl.source_ids or [0]))).all()]
    local = []
    if dl.include_local:
        local = [e.domain for e in session.exec(select(LocalEntry).where(LocalEntry.kind == dl.kind)).all()]
    return dl.name, store.merged(keys, local), dl


@router.get("/browse")
def browse(
    _: CurrentUser, session: SessionDep,
    source_id: int | None = None, list_id: int | None = None,
    q: str = Query(default="", max_length=200),
    offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=500),
):
    if (source_id is None) == (list_id is None):
        raise HTTPException(status_code=400, detail="give either source_id or list_id")
    _, stream, _o = _domains_of(session, source_id, list_id)
    needle = q.strip().lower()
    total, page = 0, []
    for d in stream:
        if needle and needle not in d:
            continue
        if offset <= total < offset + limit:
            page.append(d)
        total += 1
    return {"total": total, "offset": offset, "domains": page}


def _csv_stream(session, source_id: int | None, list_id: int | None):
    name, stream, obj = _domains_of(session, source_id, list_id)
    if source_id is not None:
        rows = ((d, obj.name) for d in stream)
        header = ["domain", "source"]
    else:
        srcs = session.exec(select(ListSource).where(ListSource.id.in_(obj.source_ids or [0]))).all()
        local = sorted({e.domain for e in session.exec(select(LocalEntry).where(LocalEntry.kind == obj.kind)).all()}) if obj.include_local else []

        def tagged(name, it):
            return ((d, name) for d in it)

        streams = [tagged(sx.name, store.read(sx.key)) for sx in srcs]
        if local:
            streams.append(tagged("my domains", iter(local)))

        def rows_gen():
            # Sorted streams merged on the fly: memory stays flat however big the lists are.
            cur, names = None, []
            for d, n in heapq.merge(*streams):
                if d != cur:
                    if cur is not None:
                        yield cur, "; ".join(names)
                    cur, names = d, []
                if n not in names:
                    names.append(n)
            if cur is not None:
                yield cur, "; ".join(names)
        rows = rows_gen()
        header = ["domain", "sources"]

    def gen():
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(header)
        for i, row in enumerate(rows, 1):
            w.writerow(row)
            if i % 2000 == 0:
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate()
        yield buf.getvalue()

    return name, gen()


@router.get("/export")
def export(_: CurrentUser, session: SessionDep, source_id: int | None = None, list_id: int | None = None):
    if (source_id is None) == (list_id is None):
        raise HTTPException(status_code=400, detail="give either source_id or list_id")
    name, gen = _csv_stream(session, source_id, list_id)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-") or "domains"
    return StreamingResponse(gen, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{safe}.csv"'})


class CheckBody(BaseModel):
    domain: str


@router.post("/check")
async def check(body: CheckBody, _: CurrentUser, session: SessionDep):
    """Ask each enabled server what it does with this name right now."""
    domain = _host(body.domain)
    servers = session.exec(select(Server).where(Server.enabled == True).order_by(Server.name)).all()  # noqa: E712
    jobs = [
        (s.id, s.name, s.url, s.username, decrypt_secret(s.password_enc) if s.password_enc else None, verify_for(s.tls_cert))
        for s in servers
    ]

    async def one(sid, name, url, user, pw, verify):
        client = AdGuardClient(url, user, pw, verify=verify)
        try:
            r = await asyncio.wait_for(client.check_host(domain), timeout=10)
            rules = r.get("rules") or []
            return {
                "id": sid, "name": name, "reason": r.get("reason", ""),
                "rule": (rules[0].get("text") if rules else r.get("rule")) or "",
                "list_id": (rules[0].get("filter_list_id") if rules else r.get("filter_id")),
            }
        except (AdGuardError, asyncio.TimeoutError) as exc:
            return {"id": sid, "name": name, "error": str(exc) or "timed out"}
        finally:
            await client.aclose()

    results = await asyncio.gather(*(one(*j) for j in jobs))
    return {"domain": domain, "servers": results}
