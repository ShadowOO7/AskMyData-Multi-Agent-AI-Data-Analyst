"""
Thin MCP client.

Two things changed from the first version:
  * the tool subprocess gets a MINIMAL environment (MCP's safe defaults + DATAPILOT_* only),
    so OPENAI_API_KEY / NVIDIA_API_KEY are never handed to a tool process;
  * the dataset is chosen per call and passed to the server through DATAPILOT_DATASET
    (MCP's stdio transport does not inherit arbitrary env vars on its own).
Schemas are cached per (server, dataset): a dataset's schema is static and every
question otherwise paid for an extra subprocess spawn.

`mcp` is imported lazily so modules that only need the pure logic do not require it.
"""

import asyncio
import json
import os
import sys

_FALLBACK_ENV_KEYS = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP")
_PASS_THROUGH = ("DATAPILOT_DATA_DIR", "DATAPILOT_CACHE_DIR", "DATAPILOT_QUERY_TIMEOUT", "DATAPILOT_MAX_ROWS")
_SCHEMA_CACHE: dict = {}


def _server_env(dataset):
    try:
        from mcp.client.stdio import get_default_environment
        env = dict(get_default_environment())
    except Exception:
        env = {k: os.environ[k] for k in _FALLBACK_ENV_KEYS if k in os.environ}
    env["DATAPILOT_DATASET"] = dataset or os.environ.get("DATAPILOT_DATASET", "sales")
    for key in _PASS_THROUGH:
        if key in os.environ:
            env[key] = os.environ[key]
    from app.datasets import UPLOADS
    spec = UPLOADS.get(dataset) if dataset else None
    if spec is not None:                                   # uploaded file: per-call path, never process-global
        env["DATAPILOT_DATASET"] = spec.name
        env["DATAPILOT_DATA_PATH"] = spec.abs_path
        env["DATAPILOT_TABLE"] = spec.table
        env["DATAPILOT_CACHE_DIR"] = str(os.path.dirname(spec.abs_path))
    else:
        env.pop("DATAPILOT_DATA_PATH", None)
    return env


async def _call_tool_async(server_script, tool_name, arguments, env):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command=sys.executable, args=[server_script], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool_name, arguments=arguments)
            parsed = []
            for block in result.content:
                if hasattr(block, "text"):
                    try:
                        parsed.append(json.loads(block.text))
                    except (json.JSONDecodeError, TypeError):
                        parsed.append(block.text)
            return parsed


def call_mcp_tool(server_script, tool_name, arguments, dataset=None):
    """Returns the first parsed content block, or {"error": ...} if the call itself failed."""
    try:
        results = asyncio.run(asyncio.wait_for(_call_tool_async(server_script, tool_name, arguments, _server_env(dataset)),timeout=45))
        return results[0] if results and isinstance(results[0],dict) else {"error": "[MCP_EMPTY_RESULT]"}
    except Exception as e:
        return {"error": f"[MCP_CLIENT_ERROR] {type(e).__name__}: {e}"}


def get_schema_cached(server_script, dataset):
    key = (server_script, dataset)
    if key not in _SCHEMA_CACHE:
        schema = call_mcp_tool(server_script, "get_schema", {}, dataset=dataset)
        if isinstance(schema, dict) and not schema.get("error") and schema.get("columns"):
            _SCHEMA_CACHE[key] = schema
        else:
            return schema
    return _SCHEMA_CACHE[key]


def clear_schema_cache():
    _SCHEMA_CACHE.clear()


def forget_dataset(dataset):
    """Drop cached schemas for a dataset (called when an upload is deleted)."""
    for key in [k for k in _SCHEMA_CACHE if k[1] == dataset]:
        _SCHEMA_CACHE.pop(key, None)
