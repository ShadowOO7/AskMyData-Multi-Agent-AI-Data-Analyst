from app import memory
from app.datasets import UPLOADS, DatasetSpec, register_upload


def test_keyword_fallback_finds_the_profit_note(monkeypatch):
    monkeypatch.setenv("DATAPILOT_MEMORY_BACKEND", "keyword")
    notes = memory.retrieve_business_context("What is our profit margin?", dataset="sales")
    assert notes and "Profit CANNOT be computed" in notes[0]


def test_keyword_fallback_finds_revenue_and_hr_notes(monkeypatch):
    monkeypatch.setenv("DATAPILOT_MEMORY_BACKEND", "keyword")
    assert any("Revenue" in n for n in memory.retrieve_business_context("total revenue by region", dataset="sales"))
    assert any("attrition" in n.lower() for n in memory.retrieve_business_context("What is our employee attrition rate?", dataset="hr"))


def test_unrelated_questions_get_no_notes(monkeypatch):
    monkeypatch.setenv("DATAPILOT_MEMORY_BACKEND", "keyword")
    assert memory.retrieve_business_context("hello there", dataset="sales") == []


def test_chromadb_failures_degrade_to_keywords_not_to_an_error(monkeypatch):
    monkeypatch.delenv("DATAPILOT_MEMORY_BACKEND", raising=False)

    def boom(dataset):
        raise ImportError("chromadb is not installed")
    monkeypatch.setattr(memory, "_get_collection", boom)
    assert "Profit CANNOT be computed" in memory.retrieve_business_context("profit margin?", dataset="sales")[0]


def test_uploads_and_unknown_datasets_have_no_notes(monkeypatch):
    monkeypatch.setenv("DATAPILOT_MEMORY_BACKEND", "keyword")
    register_upload(DatasetSpec(name="up_test123", filename="data.csv", table="data", description="x", abs_path="/tmp/none.csv"))
    try:
        assert memory.retrieve_business_context("profit margin", dataset="up_test123") == []
    finally:
        UPLOADS.pop("up_test123", None)
    assert memory.retrieve_business_context("profit", dataset="nope") == []
