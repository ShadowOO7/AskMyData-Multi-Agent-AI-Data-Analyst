"""Bearer-authenticated sample analysis endpoint."""

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, ValidationError
from app.workspace import ask
from app.graph import build_graph
from app.security import Busy, admitted, authorized, login_attempts
from starlette.concurrency import run_in_threadpool

app = FastAPI(title="AskMyData", docs_url=None, redoc_url=None, openapi_url=None)
graph = build_graph()


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/ask")
async def analyze(request: Request):
    try:
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer ") or not authorized("API", auth[7:]):
            login_attempts.take()
            raise HTTPException(
                401, "Authentication required", headers={"WWW-Authenticate": "Bearer"}
            )
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 16384:
                raise HTTPException(413, "Request too large")
            body.extend(chunk)
        try:
            question = Question.model_validate_json(body).question.strip()
        except ValidationError:
            raise HTTPException(422, "Invalid question") from None
        if not question:
            raise HTTPException(422, "Invalid question")
        from app.runtime import settings

        if not settings.allow_remote_model and settings.llm_provider != "ollama":
            raise HTTPException(503, "Remote API models disabled")
        with admitted():
            try:
                state = await run_in_threadpool(ask, graph, question)
                return JSONResponse(
                    {
                        k: state.get(k)
                        for k in ("status", "final_answer", "sql_result", "chart_spec")
                    },
                    headers={"Cache-Control": "no-store"},
                )
            except Exception:
                raise HTTPException(503, "Analysis unavailable") from None
    except Busy:
        raise HTTPException(
            429, "Try again later", headers={"Retry-After": "60"}
        ) from None
