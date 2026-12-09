from datetime import datetime, timedelta, timezone
from io import BytesIO
from openpyxl import load_workbook
from sqlalchemy import select
from app.main import Event, SessionLocal, Statement
from conftest import headers


def test_all_legal_transitions(client, make_statement):
    sid=make_statement(invoice_required=True)
    assert client.post(f"/api/admin/ref/statements/{sid}/send",headers=headers()).json()["state"]=="pending_confirmation"
    assert client.post(f"/api/admin/ref/statements/{sid}/confirm",headers=headers("recipient")).json()["state"]=="confirmed"
    assert client.post(f"/api/admin/ref/statements/{sid}/approve",headers=headers()).json()["state"]=="awaiting_invoice"
    assert client.post(f"/api/admin/ref/statements/{sid}/invoice",files={"file":("invoice.pdf",b"fake-pdf","application/pdf")},headers=headers("recipient")).json()["state"]=="approved"
    assert client.post(f"/api/admin/ref/statements/{sid}/paid",data={"paid_at":"2026-12-01T12:00:00Z","payment_reference":"TEST-123"},files={"file":("proof.pdf",b"receipt","application/pdf")},headers=headers()).json()["state"]=="paid"
    other=make_statement(); client.post(f"/api/admin/ref/statements/{other}/send",headers=headers())
    assert client.post(f"/api/admin/ref/statements/{other}/dispute",json={"note":"sample discrepancy"},headers=headers("recipient")).json()["state"]=="disputed"
    assert client.post(f"/api/admin/ref/statements/{other}/approve",headers=headers()).json()["state"]=="approved"
    voidable=make_statement(); client.post(f"/api/admin/ref/statements/{voidable}/void",json={"note":"sample cancellation"},headers=headers())
    assert client.get(f"/api/admin/ref/statements/{voidable}/export?format=xlsx",headers=headers()).status_code==200


def test_direct_approval_when_invoice_not_required(client, make_statement):
    sid=make_statement(); client.post(f"/api/admin/ref/statements/{sid}/send",headers=headers())
    client.post(f"/api/admin/ref/statements/{sid}/confirm",headers=headers("recipient"))
    assert client.post(f"/api/admin/ref/statements/{sid}/approve",headers=headers()).json()["state"]=="approved"


def test_void_is_legal_from_every_prepaid_state(client, make_statement):
    for state in ("draft","pending_confirmation","confirmed","disputed","approved","awaiting_invoice"):
        sid=make_statement(invoice_required=(state=="awaiting_invoice"))
        if state!="draft": client.post(f"/api/admin/ref/statements/{sid}/send",headers=headers())
        if state in ("confirmed","approved","awaiting_invoice"):
            client.post(f"/api/admin/ref/statements/{sid}/confirm",headers=headers("recipient"))
        if state=="disputed":
            client.post(f"/api/admin/ref/statements/{sid}/dispute",json={"note":"sample"},headers=headers("recipient"))
        if state in ("approved","awaiting_invoice"):
            client.post(f"/api/admin/ref/statements/{sid}/approve",headers=headers())
        response=client.post(f"/api/admin/ref/statements/{sid}/void",json={"note":"sample cancellation"},headers=headers())
        assert response.json()=={"state":"void","reward_state":"pending"}


def test_three_invalid_transitions_return_409(client, make_statement):
    sid=make_statement()
    assert client.post(f"/api/admin/ref/statements/{sid}/confirm",headers=headers("recipient")).status_code==409
    assert client.post(f"/api/admin/ref/statements/{sid}/approve",headers=headers()).status_code==409
    assert client.post(f"/api/admin/ref/statements/{sid}/paid",data={"paid_at":"2026-12-01T12:00:00Z","payment_reference":"x"},files={"file":("x.pdf",b"x")},headers=headers()).status_code==409


def test_seven_day_auto_confirm_creates_event(client, make_statement):
    sid=make_statement(); client.post(f"/api/admin/ref/statements/{sid}/send",headers=headers())
    with SessionLocal.begin() as db:
        item=db.get(Statement,sid); item.pending_since=datetime.now(timezone.utc)-timedelta(days=8)
    response=client.post("/api/admin/ref/statements/tasks/auto-confirm",headers=headers())
    assert response.json()["confirmed"]==1
    with SessionLocal() as db:
        assert db.get(Statement,sid).state=="confirmed"
        assert db.scalar(select(Event).where(Event.statement_id==sid,Event.action=="auto_confirmed")) is not None


def test_confirmed_statement_is_locked(client, make_statement):
    sid=make_statement(); client.post(f"/api/admin/ref/statements/{sid}/send",headers=headers()); client.post(f"/api/admin/ref/statements/{sid}/confirm",headers=headers("recipient"))
    assert client.patch(f"/api/admin/ref/statements/{sid}",json={"details":"edited"},headers=headers()).status_code==409
    assert client.patch(f"/api/admin/ref/statements/{sid}",json={"payable_fen":1},headers=headers()).status_code==409


def test_pdf_and_xlsx_mask_bank_account(client, make_statement):
    sid=make_statement()
    pdf=client.get(f"/api/admin/ref/statements/{sid}/export?format=pdf",headers=headers())
    xlsx=client.get(f"/api/admin/ref/statements/{sid}/export?format=xlsx",headers=headers())
    assert pdf.status_code==xlsx.status_code==200
    assert b"****3456" in pdf.content and b"1234567890123456" not in pdf.content
    ws=load_workbook(BytesIO(xlsx.content)).active
    assert ws.cell(2,3).value=="****3456"
    assert ws.cell(2,8).value.startswith("[")
