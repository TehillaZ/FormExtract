"""The public demo: a visitor without a password gets a private database with a few made-up forms (data/demo).

Each visit has its own small SQLite file, so a visitor never sees uploaded forms or another visitor's changes, and
nothing they do touches the real database. The random id in the cookie is the key to that database. Visits live only
as long as the process, and the least recently used one is dropped when there are too many. The readings were
prepared in advance (no model is called); each field's confidence is decided by the real rules.
"""
from __future__ import annotations

import json
import logging
import secrets
import shutil
import tempfile
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import cv2
import sqlalchemy as sa
from sqlalchemy.orm import Session, sessionmaker

from app.config import ROOT
from app.db import repo
from app.db.models import Base, Document, Page
from app.pipeline.extract import build_record
from app.schemas import RawExtraction
from app.storage import get_storage

log = logging.getLogger(__name__)

DEMO_DIR = ROOT / "data" / "demo"
PROVIDER = "demo (prepared reading)"
MAX_VISITS = 40


@dataclass(frozen=True)
class _Visit:
    folder: Path
    engine: sa.Engine
    factory: sessionmaker[Session]


_visits: OrderedDict[str, _Visit] = OrderedDict()   # least recently used first
_lock = threading.Lock()


def start_visit() -> str:
    """Create and fill a new private database. Returns the visit's id."""
    folder = Path(tempfile.mkdtemp(prefix="formextract-demo-"))
    engine = sa.create_engine(f"sqlite:///{(folder / 'demo.db').as_posix()}",
                              connect_args={"check_same_thread": False, "timeout": 30})
    visit = _Visit(folder, engine, sessionmaker(engine, expire_on_commit=False))
    try:
        Base.metadata.create_all(engine)
        with visit.factory() as db:
            _fill(db)
    except Exception:
        log.exception("could not prepare a demo visit")
        _drop(visit)
        raise

    visit_id = secrets.token_urlsafe(24)
    with _lock:
        _visits[visit_id] = visit
        dropped = [_visits.popitem(last=False)[1] for _ in range(len(_visits) - MAX_VISITS)]
    for old in dropped:
        _drop(old)
    return visit_id


def visit_exists(visit_id: str) -> bool:
    with _lock:
        if visit_id not in _visits:
            return False
        _visits.move_to_end(visit_id)
        return True


def end_visit(visit_id: str) -> None:
    with _lock:
        visit = _visits.pop(visit_id, None)
    if visit:
        _drop(visit)


def visit_session(visit_id: str) -> Session:
    """A new session on this visit's own database (the caller closes it). KeyError when the visit is over."""
    with _lock:
        visit = _visits[visit_id]
    return visit.factory()


def _drop(visit: _Visit) -> None:
    visit.engine.dispose()
    shutil.rmtree(visit.folder, ignore_errors=True)


def _stored_image(name: str) -> str:
    """All visits share the same form images, which are copied into the storage once."""
    key = f"demo/{name}"
    storage = get_storage()
    if not storage.abspath(key).is_file():
        storage.save_image(key, cv2.imread(str(DEMO_DIR / name)))
    return key


def _fill(db: Session) -> None:
    for form in json.loads((DEMO_DIR / "answers.json").read_text(encoding="utf-8")):
        raw = RawExtraction.model_validate(form["raw"])
        image = _stored_image(form["image"])
        doc = Document(filename=form["image"], file_hash=form["image"])
        page = Page(page_number=1, status="ready", image_path=image, original_path=image,
                    raw_extraction=raw.model_dump(mode="json"), barcodes=form["barcodes"])
        doc.pages.append(page)
        db.add(doc)
        db.commit()

        rec = build_record(raw, form["barcodes"], provider=PROVIDER, page_number=1)
        rec.document_id, rec.page_ids = doc.id, [page.id]
        repo.save_record(db, rec)
        page.record_id = rec.id
        db.commit()
        if form["corrected_sender"]:   # an earlier form, already fixed and approved: smart memory learns from these
            repo.patch_record(db, rec.id, {"sender": form["corrected_sender"]})
            repo.approve_record(db, rec.id)
