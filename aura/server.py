"""FastAPI app: serves the page and one endpoint that runs a turn of the workflow."""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from .graph import Aura
from .questions import load_questions

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")

app = FastAPI(title="Aura", docs_url=None, redoc_url=None)
aura = Aura()  # loads the documents and CSVs once, at startup
PAGE = Path(__file__).parent / "static" / "index.html"


class AskRequest(BaseModel):
    question: str | None = Field(default=None, max_length=2000)
    reply: str | None = Field(default=None, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=64)


@app.get("/")
def page() -> FileResponse:
    return FileResponse(PAGE, headers={"Cache-Control": "no-store"})


@app.get("/api/questions")
def questions() -> list[dict]:
    return load_questions()


@app.post("/api/ask")
def ask(body: AskRequest, x_openai_api_key: str = Header(default="")) -> JSONResponse:
    """The key arrives in a request header for this call only. It is handed to the OpenAI
    client and is not stored, logged or placed in the workflow state."""
    result = aura.ask(api_key=x_openai_api_key, question=body.question, reply=body.reply,
                      conversation_id=body.conversation_id)
    status = result["error"]["http_status"] if "error" in result else 200
    return JSONResponse(result, status_code=status, headers={"Cache-Control": "no-store"})


@app.exception_handler(RequestValidationError)
def invalid_request(_request: Request, _error: RequestValidationError) -> JSONResponse:
    # The default handler echoes the request back; keep the reply generic instead.
    message = "The request was not valid. Questions and replies may be at most 2000 characters."
    return JSONResponse({"error": {"code": "invalid_request", "message": message, "stage": "request", "http_status": 422}}, status_code=422)
