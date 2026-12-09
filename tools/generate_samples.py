from datetime import datetime, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.main import SessionLocal, Statement, export_one

out = Path("samples")
out.mkdir(exist_ok=True)
sample_id = "sample-2976-0001"
with SessionLocal() as db:
    sample = Statement(
        id=sample_id,
        org_id="fictional-org",
        site_id="fictional-site",
        created_at=datetime.now(timezone.utc),
        created_by="sample-generator",
        updated_at=datetime.now(timezone.utc),
        state="approved",
        payable_fen=125000,
        withheld_tax_fen=5000,
        net_fen=120000,
        recipient="Fictional Sample Co",
        bank_account="1234567890123456",
        invoice_required=False,
        details='[{"item":"referral reward","basis":"fictional sample calculation"}]',
    )
    db.add(sample)
    db.flush()
    user = {"id": "sample-generator", "role": "finance"}
    for fmt, filename in (("pdf", "statement-sample.pdf"), ("xlsx", "statement-sample.xlsx")):
        response = export_one(sample_id, fmt, db, user)
        (out / filename).write_bytes(response.body)
    db.rollback()
