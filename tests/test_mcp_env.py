from app import mcp_client


def test_api_keys_are_never_forwarded_to_tool_subprocesses(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-secret")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "lf-secret")
    env = mcp_client._server_env("hr")
    assert not any("KEY" in k or "SECRET" in k or "TOKEN" in k for k in env)
    assert env["DATAPILOT_DATASET"] == "hr"


def test_dataset_defaults_and_passthrough(monkeypatch):
    monkeypatch.setenv("DATAPILOT_DATASET", "hr")
    monkeypatch.setenv("DATAPILOT_QUERY_TIMEOUT", "3")
    env = mcp_client._server_env(None)
    assert env["DATAPILOT_DATASET"] == "hr" and env["DATAPILOT_QUERY_TIMEOUT"] == "3"


def test_uploaded_files_reach_the_tool_process_per_call_not_globally(monkeypatch, tmp_path):
    from app.datasets import UPLOADS, DatasetSpec, register_upload, spec_from_env
    csv = tmp_path / "data.csv"
    csv.write_text("a,b\n1,2\n")
    register_upload(DatasetSpec(name="up_abc", filename="data.csv", table="data", description="x", abs_path=str(csv)))
    try:
        env = mcp_client._server_env("up_abc")
        assert env["DATAPILOT_DATA_PATH"] == str(csv) and env["DATAPILOT_TABLE"] == "data" and env["DATAPILOT_CACHE_DIR"] == str(tmp_path)
        assert not any("KEY" in k or "SECRET" in k for k in env)
        assert "DATAPILOT_DATA_PATH" not in mcp_client._server_env("sales")          # another user's file never leaks into a sample run
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        spec = spec_from_env()
        assert spec.name == "up_abc" and spec.path == csv and spec.table == "data"
    finally:
        UPLOADS.pop("up_abc", None)
