import pytest
import asyncio
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.main import app
from app.db import get_session
from app.core.llm import llm_client
from app.rag.rag_engine import rag_engine

from app.db import init_db

@pytest.fixture(name="client")
def client_fixture():
    init_db()
    with TestClient(app) as c:
        yield c


def test_auto_detect_fields():
    """Verify zero-config field detection for smartphones, ecommerce, and docs."""
    samsung_fields = llm_client.auto_detect_fields_from_page("https://www.samsung.com/in/smartphones/galaxy-s25/")
    assert "product_name" in samsung_fields or "storage_and_ram_variants" in samsung_fields
    assert len(samsung_fields) >= 5

    ecommerce_fields = llm_client.auto_detect_fields_from_page("https://selkirk.com/products/vanguard-power-air-invikta")
    assert "product_title" in ecommerce_fields or "price" in ecommerce_fields


def test_zero_config_scrape_and_page_summary(client):
    """Test running scrape with 0 fields auto-detects fields, extracts real data, and generates summary."""
    res = client.post("/api/scrape/run", json={
        "url": "https://www.samsung.com/in/smartphones/galaxy-s25/",
        "fields": []  # Empty fields -> triggers auto-discovery
    })
    assert res.status_code == 200
    data = res.json()
    assert "job_id" in data
    job_id = data["job_id"]

    # Poll job to completion
    for _ in range(40):
        job_res = client.get(f"/api/scrape/jobs/{job_id}")
        assert job_res.status_code == 200
        job_data = job_res.json()
        if job_data["status"] == "completed":
            break
        import time; time.sleep(0.5)

    assert job_data["status"] == "completed"
    assert len(job_data["rows"]) > 0
    
    first_row = job_data["rows"][0]
    # Verify no dummy values
    for k, v in first_row.items():
        if isinstance(v, str):
            assert "Sample " not in v, f"Field '{k}' contains dummy placeholder: {v}"

    # Verify Executive Page Summary
    summary = job_data.get("page_summary")
    assert summary is not None
    assert "brief_overview" in summary
    assert "key_highlights" in summary
    assert len(summary["key_highlights"]) >= 3


def test_rag_knowledge_base_qa(client):
    """Test asking questions to RAG returns direct, accurate answers with citations."""
    # First scrape and index Samsung page
    res = client.post("/api/scrape/run", json={
        "url": "https://www.samsung.com/in/smartphones/galaxy-s25/",
        "fields": ["product_name", "price", "storage_and_ram", "camera_specifications"]
    })
    job_id = res.json()["job_id"]

    import time
    for _ in range(40):
        j = client.get(f"/api/scrape/jobs/{job_id}").json()
        if j["status"] == "completed":
            break
        time.sleep(0.5)

    # Test Q&A: Storage of phone
    rag_res1 = client.post("/api/rag/ask", json={
        "question": "tell me storage of the phone",
        "job_id": job_id
    })
    assert rag_res1.status_code == 200
    ans1 = rag_res1.json()
    ans1_lower = ans1["answer"].lower()
    assert ("256" in ans1_lower or "512" in ans1_lower or "12" in ans1_lower) and "storage" in ans1_lower
    assert len(ans1["citations"]) > 0

    # Test Q&A: Camera specs
    rag_res2 = client.post("/api/rag/ask", json={
        "question": "what are the camera specifications?",
        "job_id": job_id
    })
    assert rag_res2.status_code == 200
    ans2 = rag_res2.json()
    ans2_lower = ans2["answer"].lower()
    assert "50" in ans2_lower or "camera" in ans2_lower or "sensor" in ans2_lower
