"""The public demo: no password, made-up forms only, and nothing shared with the real database or other visitors."""
import pytest
from fastapi.testclient import TestClient

import app.db.session as session_mod
from app.api.main import app
from app.auth import current_role
from app.db import repo
from app.pipeline.extract import build_record
from app.schemas import RawExtraction, RawValue
from app.services import demo
from app.storage import LocalStorage, set_storage


@pytest.fixture()
def clients(tmp_path):
    app.dependency_overrides.pop(current_role, None)   # these tests are about who is logged in
    session_mod.init_db("sqlite://")
    set_storage(LocalStorage(tmp_path))
    with TestClient(app) as one, TestClient(app) as two:
        yield one, two
    for visit_id in list(demo._visits):
        demo.end_visit(visit_id)
    set_storage(None)


def enter(client):
    assert client.post("/auth/demo").json() == {"role": "demo"}
    return client.get("/records").json()


def by_name(records, first_name):
    return next(r for r in records if r["first_name"]["value"] == first_name)


def test_the_demo_opens_with_forms_and_their_images(clients):
    records = enter(clients[0])
    assert len(records) == 8
    assert clients[0].get("/auth/me").json() == {"role": "demo"}
    for r in records:
        image = clients[0].get(f"/pages/{r['page_ids'][0]}/image")
        assert image.status_code == 200 and image.content.startswith(b"\x89PNG")


def test_the_forms_show_what_the_rules_catch(clients):
    records = enter(clients[0])
    assert by_name(records, "אורי")["id_number"]["confidence"] == "high"
    assert by_name(records, "אורי")["commitment_numbers"][0]["source"] == "barcode"
    assert by_name(records, "אורי")["central_numbers"][0]["confidence"] == "high"
    assert by_name(records, "מיכל")["first_name"]["confidence"] == "low"          # handwriting
    assert by_name(records, "נועם")["id_number"]["confidence"] == "low"           # wrong check digit
    assert len(by_name(records, "תמר")["commitment_numbers"]) == 2                # two candidates
    suggestion = by_name(records, "רונית")["suggestions"][0]
    assert (suggestion["field"], suggestion["suggested"], suggestion["times"]) == ("sender", "מאוחדת", 3)


def test_a_visitor_never_sees_the_real_forms(clients):
    with session_mod.session_scope() as db:
        real = repo.save_record(db, build_record(RawExtraction(first_name=RawValue(value="אמיתי")), []))
    assert all(r["first_name"]["value"] != "אמיתי" for r in enter(clients[0]))
    assert clients[0].get(f"/records/{real.id}").status_code == 404
    with session_mod.session_scope() as db:
        assert len(repo.list_records(db)) == 1   # and the demo forms did not reach the real database


def test_visitors_do_not_see_each_others_changes(clients):
    one, two = clients
    target = by_name(enter(one), "אורי")
    enter(two)
    assert one.patch(f"/records/{target['id']}", json={"first_name": "שונה"}).status_code == 200
    assert one.post(f"/records/{target['id']}/approve").json()["status"] == "approved"
    assert by_name(one.get("/records").json(), "שונה")
    assert by_name(two.get("/records").json(), "אורי")["status"] == "pending"
    assert two.get(f"/records/{target['id']}").status_code == 404


def test_a_visitor_cannot_upload_reread_or_open_developer_screens(clients):
    client = clients[0]
    page_id = enter(client)[0]["page_ids"][0]
    assert client.post("/documents", files={"files": ("a.png", b"x")}).status_code == 403
    assert client.post(f"/pages/{page_id}/reprocess").status_code == 403
    assert client.get("/evaluation").status_code == 403
    assert client.get("/corrections/summary").status_code == 403
    assert client.get("/export").status_code == 200


def test_leaving_ends_the_visit(clients):
    client = clients[0]
    enter(client)
    cookie = client.cookies["session"]
    folder = next(iter(demo._visits.values())).folder
    assert client.post("/auth/logout").status_code == 204
    assert not folder.exists()
    client.cookies.set("session", cookie)
    assert client.get("/records").status_code == 401


def test_an_unknown_visit_is_refused(clients):
    for value in ("demo.", "demo.guess", "demo"):
        clients[0].cookies.set("session", value)
        assert clients[0].get("/records").status_code == 401


def test_the_oldest_visit_is_dropped_when_there_are_too_many(clients, monkeypatch):
    monkeypatch.setattr(demo, "MAX_VISITS", 1)
    enter(clients[0])
    enter(clients[1])
    assert len(demo._visits) == 1
    assert clients[0].get("/records").status_code == 401
    assert clients[1].get("/records").status_code == 200
