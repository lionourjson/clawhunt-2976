import os
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from app import main
from app.main import app, engine


@pytest.fixture(autouse=True)
def clean_tables():
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM statement_events"))
        conn.execute(text("DELETE FROM statements"))
    yield


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_path)
    with TestClient(app) as c:
        yield c


def headers(role="finance"):
    return {"X-Actor":"test-user","X-Role":role}


@pytest.fixture
def make_statement(client):
    def make(**overrides):
        payload={"payable_fen":12000,"withheld_tax_fen":1000,"recipient":"Fictional Co","bank_account":"1234567890123456","invoice_required":False,"details":"[{\"item\":\"referral\",\"basis\":\"sample\"}]"}
        payload.update(overrides)
        response=client.post("/api/admin/ref/statements",json=payload,headers=headers())
        assert response.status_code==201, response.text
        return response.json()["id"]
    return make
