import pytest
from app.security import Busy, Window, authorized
from app.workspace import read_files
from fastapi.testclient import TestClient
from app.api import app
from streamlit.testing.v1 import AppTest


def test_roles(monkeypatch):
    monkeypatch.delenv("ASKMYDATA_UI_TOKEN", raising=False)
    assert not authorized("UI", "")
    monkeypatch.setenv("ASKMYDATA_POSTGRES_TOKEN", "p" * 40)
    monkeypatch.setenv("ASKMYDATA_UI_TOKEN", "u" * 40)
    assert authorized("UI", "u" * 40)
    assert not authorized("POSTGRES", "u" * 40)
    assert not authorized("UI", "p" * 40)


def test_quota(monkeypatch):
    import app.security as security

    clock = [100]
    monkeypatch.setattr(security, "monotonic", lambda: clock[0])
    limiter = Window(1)
    limiter.take()
    with pytest.raises(Busy):
        limiter.take()
    clock[0] += 61
    limiter.take()


def test_api_access(monkeypatch):
    monkeypatch.setenv("ASKMYDATA_API_TOKEN", "a" * 40)
    client = TestClient(app)
    client.headers["Authorization"] = "Bearer " + "u" * 40
    assert client.post("/ask", json={"question": "hello"}).status_code == 401
    client.headers["Authorization"] = "Bearer " + "a" * 40
    assert client.post("/ask", content=b" " * 17000).status_code == 413
    monkeypatch.setattr(
        "app.api.ask", lambda *args: dict(status="done", trace=["private"])
    )
    response = client.post("/ask", json={"question": "example"})
    assert response.status_code == 200 and "trace" not in response.json()


@pytest.mark.parametrize(
    "name,data", [("a.xlsx", b"not excel"), ("a.csv", b"\0"), ("a.exe", b"abc")]
)
def test_invalid_files(name, data):
    with pytest.raises(ValueError):
        read_files([(name, data)])


def test_public_demo(monkeypatch):
    monkeypatch.delenv("ASKMYDATA_PRIVATE", raising=False)
    monkeypatch.setattr("app.runtime.settings.postgres_dsn", "test")
    monkeypatch.setattr("app.runtime.settings.postgres_table", "test")
    ui = AppTest.from_file("../streamlit_app.py", default_timeout=20).run()
    assert ui.chat_input and not ui.exception
    assert all(x.label != "Access token" for x in ui.text_input)
    assert "PostgreSQL" not in ui.radio[0].options


def test_login_and_signout(monkeypatch):
    monkeypatch.setenv("ASKMYDATA_PRIVATE", "true")
    monkeypatch.setenv("ASKMYDATA_UI_TOKEN", "u" * 40)
    monkeypatch.setattr("app.runtime.settings.postgres_dsn", "test")
    monkeypatch.setattr("app.runtime.settings.postgres_table", "test")
    ui = AppTest.from_file("../streamlit_app.py", default_timeout=20).run()
    assert not ui.chat_input
    ui.text_input[0].set_value("wrong")
    ui.button[0].click().run()
    assert ui.error and not ui.chat_input
    ui.text_input[0].set_value("u" * 40)
    ui.button[0].click().run()
    assert ui.chat_input and "PostgreSQL" not in ui.radio[0].options
    ui.sidebar.button[0].click().run()
    assert not ui.chat_input and not ui.exception and "history" not in ui.session_state


def test_personal_required(monkeypatch):
    from app import llm
    from app.providers import using, Selection

    monkeypatch.setenv("DATAPILOT_REQUIRE_USER_KEY", "1")
    with using(Selection("nvidia", "model", "key")), pytest.raises(RuntimeError):
        llm.get_llm()
