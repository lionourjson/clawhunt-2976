import os
import uuid
from datetime import datetime, timedelta, timezone
from enum import Enum
from io import BytesIO
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import Response
from openpyxl import Workbook
from pydantic import BaseModel, Field
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from sqlalchemy import DateTime, Integer, String, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://postgres@127.0.0.1:5432/clawhunt_2976_test")
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))


class Base(DeclarativeBase):
    pass


class State(str, Enum):
    draft = "draft"
    pending_confirmation = "pending_confirmation"
    confirmed = "confirmed"
    disputed = "disputed"
    approved = "approved"
    awaiting_invoice = "awaiting_invoice"
    paid = "paid"
    void = "void"


class Statement(Base):
    __tablename__ = "statements"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    org_id: Mapped[str] = mapped_column(String(100), default="test-org")
    site_id: Mapped[str] = mapped_column(String(100), default="test-site")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    created_by: Mapped[str] = mapped_column(String(100), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pending_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state: Mapped[str] = mapped_column(String(32), default=State.draft.value)
    payable_fen: Mapped[int] = mapped_column(Integer, default=0)
    withheld_tax_fen: Mapped[int] = mapped_column(Integer, default=0)
    net_fen: Mapped[int] = mapped_column(Integer, default=0)
    settlement_period: Mapped[str | None] = mapped_column(String(100), nullable=True)
    recipient: Mapped[str] = mapped_column(String(200), default="Test recipient")
    bank_account: Mapped[str] = mapped_column(String(200), default="0000000000000000")
    invoice_required: Mapped[bool] = mapped_column(default=False)
    details: Mapped[str] = mapped_column(String(4000), default="[]")
    dispute_note: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payment_reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    invoice_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payment_proof_path: Mapped[str | None] = mapped_column(String(500), nullable=True)


class Event(Base):
    __tablename__ = "statement_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    statement_id: Mapped[str] = mapped_column(String(36), index=True)
    org_id: Mapped[str] = mapped_column(String(100), default="test-org")
    site_id: Mapped[str] = mapped_column(String(100), default="test-site")
    created_by: Mapped[str] = mapped_column(String(100), default="system")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    action: Mapped[str] = mapped_column(String(100))
    actor: Mapped[str] = mapped_column(String(100))
    note: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


def get_db():
    with SessionLocal() as db:
        yield db


def actor(x_actor: str = Header(default="test-user"), x_role: str = Header(default="recipient")):
    return {"id": x_actor, "role": x_role}


def require(user, *roles):
    if user["role"] not in roles:
        raise HTTPException(403, "role not allowed")


def fetch(db, statement_id):
    item = db.get(Statement, statement_id)
    if not item or item.deleted_at:
        raise HTTPException(404, "statement not found")
    return item


def log(db, item, action, user, note=None):
    db.add(Event(statement_id=item.id, org_id=item.org_id, site_id=item.site_id, created_by=user["id"], action=action, actor=user["id"], note=note))


class CreateInput(BaseModel):
    payable_fen: int = Field(ge=0)
    withheld_tax_fen: int = Field(default=0, ge=0)
    recipient: str = "Test recipient"
    bank_account: str = "0000000000000000"
    invoice_required: bool = False
    details: str = "[]"
    settlement_period: str | None = Field(default=None, max_length=100)


class NoteInput(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class DetailUpdate(BaseModel):
    payable_fen: int | None = Field(default=None, ge=0)
    withheld_tax_fen: int | None = Field(default=None, ge=0)
    details: str | None = None


class PaidInput(BaseModel):
    paid_at: datetime
    payment_reference: str = Field(min_length=1, max_length=200)


app = FastAPI(title="Settlement workflow API")


@app.post("/api/admin/ref/statements", status_code=201)
def create_statement(data: CreateInput, db: Session = Depends(get_db), user=Depends(actor)):
    require(user, "employee", "finance")
    if data.withheld_tax_fen > data.payable_fen:
        raise HTTPException(422, "withheld tax exceeds payable amount")
    item = Statement(**data.model_dump(), net_fen=data.payable_fen-data.withheld_tax_fen)
    db.add(item); db.flush(); log(db, item, "created", user); db.commit(); db.refresh(item)
    return {"id": item.id, "state": item.state, "net_fen": item.net_fen}


@app.post("/api/admin/ref/statements/{statement_id}/send")
def send(statement_id: str, db: Session = Depends(get_db), user=Depends(actor)):
    require(user, "employee", "finance"); item=fetch(db, statement_id)
    if item.state != State.draft: raise HTTPException(409, "invalid transition")
    item.state=State.pending_confirmation.value; item.pending_since=datetime.now(timezone.utc); item.updated_at=item.pending_since; log(db,item,"sent",user,"recipient notification queued at integration seam"); db.commit()
    return {"state": item.state, "notification": "queued"}


@app.post("/api/admin/ref/statements/{statement_id}/awaiting-invoice")
def await_invoice(statement_id: str, db: Session=Depends(get_db), user=Depends(actor)):
    require(user, "finance"); item=fetch(db,statement_id)
    if item.state!=State.approved or not item.invoice_required: raise HTTPException(409,"invoice is not required")
    item.state=State.awaiting_invoice.value; log(db,item,"awaiting_invoice",user); db.commit(); return {"state":item.state}


@app.patch("/api/admin/ref/statements/{statement_id}")
def update_statement(statement_id: str, data: DetailUpdate, db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"employee","finance"); item=fetch(db,statement_id)
    if item.state not in (State.draft,State.pending_confirmation,State.disputed): raise HTTPException(409,"statement is locked")
    values=data.model_dump(exclude_unset=True)
    payable=values.get("payable_fen",item.payable_fen); withheld=values.get("withheld_tax_fen",item.withheld_tax_fen)
    if withheld>payable: raise HTTPException(422,"withheld tax exceeds payable amount")
    for key,value in values.items(): setattr(item,key,value)
    item.net_fen=payable-withheld; item.updated_at=datetime.now(timezone.utc); log(db,item,"updated",user); db.commit(); return {"state":item.state,"net_fen":item.net_fen}


@app.post("/api/admin/ref/statements/{statement_id}/confirm")
def confirm(statement_id: str, db: Session = Depends(get_db), user=Depends(actor)):
    require(user, "recipient"); item=fetch(db,statement_id)
    if item.state != State.pending_confirmation: raise HTTPException(409,"invalid transition")
    item.state=State.confirmed.value; item.confirmed_at=datetime.now(timezone.utc); log(db,item,"confirmed",user); db.commit(); return {"state":item.state}


@app.post("/api/admin/ref/statements/{statement_id}/dispute")
def dispute(statement_id: str, data: NoteInput, db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"recipient"); item=fetch(db,statement_id)
    if item.state != State.pending_confirmation: raise HTTPException(409,"invalid transition")
    item.state=State.disputed.value; item.dispute_note=data.note; log(db,item,"disputed",user,data.note); db.commit(); return {"state":item.state}


@app.post("/api/admin/ref/statements/{statement_id}/approve")
def approve(statement_id: str, db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"finance"); item=fetch(db,statement_id)
    if item.state not in (State.confirmed,State.disputed): raise HTTPException(409,"invalid transition")
    item.state=State.approved.value; log(db,item,"approved",user); db.commit(); return {"state":item.state}


@app.post("/api/admin/ref/statements/{statement_id}/awaiting-invoice")
def mark_awaiting_invoice(statement_id: str, db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"finance"); item=fetch(db,statement_id)
    if not item.invoice_required: raise HTTPException(409,"invoice not required")
    if item.state not in (State.approved, State.awaiting_invoice): raise HTTPException(409,"invalid transition")
    item.state=State.awaiting_invoice.value; log(db,item,"awaiting_invoice",user); db.commit(); return {"state":item.state}


@app.post("/api/admin/ref/statements/{statement_id}/void")
def void(statement_id: str, data: NoteInput, db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"finance"); item=fetch(db,statement_id)
    if item.state in (State.paid,State.void): raise HTTPException(409,"invalid transition")
    item.state=State.void.value; item.void_reason=data.note; log(db,item,"voided",user,data.note); db.commit(); return {"state":item.state,"reward_state":"pending"}


def save_upload(item, upload, kind):
    suffix=Path(upload.filename or "file").suffix[:12]
    folder=UPLOAD_DIR / item.id; folder.mkdir(parents=True,exist_ok=True)
    dest=folder / f"{kind}{suffix}"; dest.write_bytes(upload.file.read()); return str(dest)


@app.post("/api/admin/ref/statements/{statement_id}/invoice")
def invoice(statement_id: str, file: UploadFile=File(...), db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"recipient"); item=fetch(db,statement_id)
    if not item.invoice_required or item.state not in (State.awaiting_invoice, State.approved): raise HTTPException(409,"invoice not expected")
    item.invoice_path=save_upload(item,file,"invoice"); item.state=State.awaiting_invoice.value; log(db,item,"invoice_uploaded",user); db.commit(); return {"state":item.state}


@app.post("/api/admin/ref/statements/{statement_id}/paid")
def paid(statement_id: str, paid_at: datetime=Form(...), payment_reference: str=Form(...), file: UploadFile=File(...), db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"finance"); item=fetch(db,statement_id)
    if item.invoice_required:
        if item.state not in (State.awaiting_invoice, State.approved) or not item.invoice_path:
            raise HTTPException(409,"invoice required before payment")
    elif item.state != State.approved:
        raise HTTPException(409,"invalid transition")
    item.paid_at=paid_at; item.payment_reference=payment_reference; item.payment_proof_path=save_upload(item,file,"payment"); item.state=State.paid.value
    log(db,item,"paid",user,payment_reference); db.commit(); return {"state":item.state}


def export_rows(item):
    import json
    try:
        details = json.loads(item.details)
    except (TypeError, ValueError):
        details = [{"item": item.details, "basis": ""}]
    if not isinstance(details, list):
        details = [details]
    summary = [f"payable_fen={item.payable_fen}", f"withheld_tax_fen={item.withheld_tax_fen}", f"net_fen={item.net_fen} = payable_fen - withheld_tax_fen"]
    return [
        ["id", item.id], ["recipient", item.recipient], ["bank_account", "****"+item.bank_account[-4:]],
        ["state", item.state], ["payable_fen", item.payable_fen], ["withheld_tax_fen", item.withheld_tax_fen],
        ["net_fen", item.net_fen], ["settlement_period", item.settlement_period or ""],
        ["details", "item", "basis"],
        *[["", detail.get("item", "") if isinstance(detail, dict) else str(detail), detail.get("basis", "") if isinstance(detail, dict) else ""] for detail in details],
        ["calculation_basis_summary", *summary],
    ]


@app.get("/api/admin/ref/statements/{statement_id}/export")
def export_one(statement_id: str, format: str="pdf", db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"finance","employee"); item=fetch(db,statement_id); rows=export_rows(item)
    if format=="xlsx":
        wb=Workbook(); ws=wb.active
        for row in rows: ws.append(row)
        out=BytesIO(); wb.save(out); return Response(out.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f'attachment; filename="statement-{item.id}.xlsx"'})
    if format!="pdf": raise HTTPException(422,"format must be pdf or xlsx")
    import textwrap
    out=BytesIO(); pdf=canvas.Canvas(out,pagesize=letter,pageCompression=0); y=750
    for row in rows:
        line = " | ".join(map(str,row))
        for chunk in textwrap.wrap(line, width=85, break_long_words=False, break_on_hyphens=False) or [""]:
            pdf.drawString(40,y,chunk); y-=14
            if y < 50: pdf.showPage(); y=750
        y-=10
        if y < 50: pdf.showPage(); y=750
    pdf.save(); return Response(out.getvalue(),media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="statement-{item.id}.pdf"'})


@app.get("/api/admin/ref/statements/payment-list.xlsx")
def payment_list(settlement_period: str, db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"finance"); items=db.scalars(select(Statement).where(Statement.state==State.approved.value, Statement.settlement_period==settlement_period)).all()
    rows=[["id","recipient","bank_account","state","payable_fen","withheld_tax_fen","net_fen","settlement_period"], *[[x.id,x.recipient,"****"+x.bank_account[-4:],x.state,x.payable_fen,x.withheld_tax_fen,x.net_fen,x.settlement_period] for x in items]]
    wb=Workbook(); ws=wb.active
    for row in rows: ws.append(row)
    out=BytesIO(); wb.save(out); return Response(out.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def auto_confirm(db: Session, now: datetime):
    cutoff=now-timedelta(days=7); items=db.scalars(select(Statement).where(Statement.state==State.pending_confirmation,Statement.pending_since<=cutoff)).all()
    system={"id":"auto-confirm","role":"system"}
    for item in items:
        item.state=State.confirmed.value; item.confirmed_at=now; log(db,item,"auto_confirmed",system,"7 days without recipient action")
    db.commit(); return len(items)


@app.post("/api/admin/ref/statements/tasks/auto-confirm")
def run_auto_confirm(db: Session=Depends(get_db), user=Depends(actor)):
    require(user,"finance"); return {"confirmed":auto_confirm(db,datetime.now(timezone.utc))}
