"""REST API (PLAN 7). OpenAPI docs are served at /docs."""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import asynccontextmanager
from datetime import date, datetime
from typing import Annotated, Any, Literal

import sqlalchemy as sa
from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, File, HTTPException, Query, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.auth import (
    Login, Me, Role, current_role, demo_visit, end_session, forbid_demo, require_developer, role_for_password, start_demo_session,
    start_session,
)
from app.api.schemas import ActivePage, ApproveCleanResult, CorrectionGroup, DocumentStatus, EvaluationOverview, PageStatus
from app.db import repo
from app.db.models import Document, Page
from app.db.session import get_session, init_db, is_initialized
from app.evaluation import EvaluationStore
from app.pipeline.process import process_document, process_page
from app.schemas import CommitmentRecord
from app.services.demo import visit_session
from app.services.documents import UploadRejected, register_upload
from app.services.export import to_csv, to_xlsx
from app.storage import get_storage
from app.validation.senders import all_senders


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not is_initialized():   # tests initialise their own database first
        init_db()
    yield


app = FastAPI(title="FormExtract", description="Commitment-form extraction for the central virology laboratory",
              lifespan=lifespan)
app.state.providers = None   # tests inject fake vision providers here
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Total-Count", "Content-Disposition"])


def request_db(role: Annotated[Role, Depends(current_role)], visit_id: Annotated[str | None, Depends(demo_visit)],
               ) -> Iterator[Session]:
    """The database this person works in: a demo visitor has a private one, everybody else shares the real one."""
    if role != "demo":
        yield from get_session()
        return
    try:
        db = visit_session(visit_id or "")
    except KeyError:   # it was dropped just now
        raise HTTPException(401, "יש להתחבר") from None
    with db:
        yield db


DB = Annotated[Session, Depends(request_db)]

protected = APIRouter(dependencies=[Depends(current_role)])   # every route but /health and /auth/*: logged in


def get_evaluation_store() -> EvaluationStore:
    return EvaluationStore()   # tests and the browser-test server override this dependency


class RecordFilters:
    """The filters of the records list, the export and the "approve clean" action: one definition."""

    def __init__(
        self,
        status: Annotated[str | None, Query(pattern="^(pending|approved)$")] = None,
        sender: str | None = None,
        date_from: Annotated[date | None, Query(alias="from")] = None,
        date_to: Annotated[date | None, Query(alias="to")] = None,
        q: str | None = None,
        needs_review: bool | None = None,
        document_id: Annotated[list[uuid.UUID] | None, Query()] = None,
    ):
        self.status, self.sender, self.date_from, self.date_to = status, sender, date_from, date_to
        self.q, self.needs_review, self.document_ids = q, needs_review, document_id

    def as_kwargs(self) -> dict:
        return {"status": self.status, "sender": self.sender, "date_from": self.date_from, "date_to": self.date_to,
                "q": self.q, "needs_review": self.needs_review, "document_ids": self.document_ids}


# ---- documents ----------------------------------------------------------------------------------

@protected.post("/documents", response_model=list[DocumentStatus], status_code=202, dependencies=[Depends(forbid_demo)])
async def upload(files: Annotated[list[UploadFile], File()], background: BackgroundTasks, db: DB):
    """Upload one or several files (PDF, JPG, PNG, HEIC). Returns at once; processing runs in the background."""
    storage, out = get_storage(), []
    for f in files:
        try:
            doc, duplicate = register_upload(db, storage, f.filename or "", await f.read())
        except UploadRejected as e:
            raise HTTPException(e.status, e.message) from None
        if not duplicate:
            background.add_task(process_document, doc.id, app.state.providers)
        out.append(DocumentStatus.of(doc, duplicate))
    return out


@protected.get("/documents/{document_id}", response_model=DocumentStatus)
def document_status(document_id: uuid.UUID, db: DB):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "המסמך לא נמצא")
    return DocumentStatus.of(doc)


@protected.get("/pages/active", response_model=list[ActivePage])
def active_pages(db: DB):
    """Pages still to become records, oldest first. The review screen shows them at once, with the image."""
    rows = db.execute(
        sa.select(Page, Document.filename).join(Document, Page.document_id == Document.id)
        .where(Page.record_id.is_(None), Page.status.in_(("pending", "processing", "error")))
        .order_by(Document.created_at, Page.page_number))
    return [ActivePage(id=p.id, document_id=p.document_id, filename=name, page_number=p.page_number,
                       status=p.status, error=p.error) for p, name in rows]


@protected.post("/pages/{page_id}/reprocess", response_model=PageStatus, status_code=202, dependencies=[Depends(forbid_demo)])
def reprocess(page_id: uuid.UUID, background: BackgroundTasks, db: DB):
    """Retry a page that failed (a crash or a rate limit). A page that already produced a record is refused:
    its saved model answer must stay what the record's corrections were made against."""
    page = db.get(Page, page_id)
    if page is None:
        raise HTTPException(404, "העמוד לא נמצא")
    if page.record_id is not None:
        raise HTTPException(409, "העמוד כבר עובד ויש לו רשומה, לא ניתן לעבד אותו מחדש")
    if page.status == "processing":
        raise HTTPException(409, "העמוד כבר בעיבוד")
    page.status, page.error = "pending", None
    db.commit()
    background.add_task(process_page, page_id, app.state.providers)
    return PageStatus(id=page.id, page_number=page.page_number, status=page.status)


@protected.get("/pages/{page_id}/image")
def page_image(page_id: uuid.UUID, db: DB, original: bool = False):
    page = db.get(Page, page_id)
    path = page and (page.original_path if original or not page.image_path else page.image_path)
    if not path:
        raise HTTPException(404, "התמונה לא נמצאה")
    # no-cache: the same URL shows the corrected image once the page has been turned or enhanced
    return FileResponse(get_storage().abspath(path), media_type="image/png", headers={"Cache-Control": "no-cache"})


# ---- records ------------------------------------------------------------------------------------

@protected.get("/records", response_model=list[CommitmentRecord])
def list_records(
    db: DB,
    response: Response,
    filters: Annotated[RecordFilters, Depends()],
    limit: Annotated[int, Query(le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """One page of the matching records. The header X-Total-Count says how many match in all."""
    response.headers["X-Total-Count"] = str(repo.count_records(db, **filters.as_kwargs()))
    return repo.list_records(db, **filters.as_kwargs(), limit=limit, offset=offset)


EXPORTS = {
    "csv": (to_csv, "text/csv; charset=utf-8"),
    "xlsx": (to_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
}


@protected.get("/export")
def export_records(db: DB, filters: Annotated[RecordFilters, Depends()], format: Literal["csv", "xlsx"] = "xlsx"):
    """The records matching the filters as an Excel file (for people) or CSV (for programs). Same filters as /records."""
    build, media_type = EXPORTS[format]
    records = repo.list_records(db, **filters.as_kwargs(), limit=100_000)
    filename = f"forms-{datetime.now():%Y%m%d-%H%M}.{format}"
    return Response(build(records), media_type=media_type,
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@protected.get("/evaluation", dependencies=[Depends(require_developer)], response_model=EvaluationOverview)
def evaluation(store: Annotated[EvaluationStore, Depends(get_evaluation_store)]):
    """Saved accuracy reports (written by scripts/evaluate.py) and how much verified data exists."""
    coverage = store.coverage()
    return EvaluationOverview(reports=store.reports(), pages=coverage.pages, dev_pages=coverage.dev, test_pages=coverage.test)


@protected.post("/records/approve-clean", response_model=ApproveCleanResult)
def approve_clean(db: DB, document_id: Annotated[list[uuid.UUID] | None, Query()] = None):
    """'Approve all clean rows': every pending record with nothing flagged for review."""
    approved, skipped = repo.approve_clean(db, document_id)
    return ApproveCleanResult(approved=approved, skipped_duplicates=skipped)


@protected.get("/records/{record_id}", response_model=CommitmentRecord)
def get_record(record_id: uuid.UUID, db: DB):
    try:
        return repo.get_record(db, record_id)
    except repo.NotFound:
        raise HTTPException(404, "הרשומה לא נמצאה") from None


@protected.patch("/records/{record_id}", response_model=CommitmentRecord)
def patch_record(record_id: uuid.UUID, changes: dict[str, Any], db: DB):
    """Body: {"field": "new value"} or {"central_numbers": ["939376", ...]}. An empty value clears the field."""
    try:
        return repo.patch_record(db, record_id, changes)
    except repo.NotFound:
        raise HTTPException(404, "הרשומה לא נמצאה") from None
    except repo.InvalidValue as e:
        raise HTTPException(422, str(e)) from None


@protected.post("/records/{record_id}/approve", response_model=CommitmentRecord)
def approve(record_id: uuid.UUID, db: DB):
    try:
        return repo.approve_record(db, record_id)
    except repo.NotFound:
        raise HTTPException(404, "הרשומה לא נמצאה") from None
    except repo.DuplicateCommitmentError as e:
        raise HTTPException(409, str(e)) from None


@protected.get("/corrections/summary", dependencies=[Depends(require_developer)], response_model=list[CorrectionGroup])
def corrections_summary(db: DB, min_count: Annotated[int, Query(ge=1)] = 1):
    """Repeated mistakes: what people had to fix, grouped by field, sender and form type."""
    return repo.correction_summary(db, min_count=min_count)


@protected.get("/senders", response_model=list[str])
def senders():
    """The closed sender list, for the correction dropdown."""
    return all_senders()


@app.get("/health")
def health():
    return {"ok": True}


# ---- who is logged in ----------------------------------------------------------------------------

@app.post("/auth/login", response_model=Me)
def login(body: Login, response: Response):
    """The password decides the role. Sets the session cookie."""
    role = role_for_password(body.password)
    if role is None:
        raise HTTPException(401, "סיסמה שגויה")
    start_session(response, role)
    return Me(role=role)


@app.post("/auth/demo", response_model=Me)
def demo_login(response: Response):
    """Enter without a password, into a private copy of the made-up demo forms."""
    start_demo_session(response)
    return Me(role="demo")


@app.post("/auth/logout", status_code=204)
def logout(response: Response, visit_id: Annotated[str | None, Depends(demo_visit)]):
    end_session(response, visit_id)


@app.get("/auth/me", response_model=Me)
def me(role: Annotated[str, Depends(current_role)]):
    return Me(role=role)


app.include_router(protected)   # after the routes above are registered on it
