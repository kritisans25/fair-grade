"""HTTP API."""
from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .config import settings
from .grader.pipeline import grade
from .grader.sandbox import SandboxError, sandbox_mode
from .problems import PROBLEMS, public_view

app = FastAPI(title="FairGrade", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                   allow_methods=["GET", "POST"], allow_headers=["*"])


class GradeRequest(BaseModel):
    problem_id: str
    code: str = Field(max_length=20_000)


@app.get("/api/health")
def health():
    return {"status": "ok", "sandbox": sandbox_mode(),
            "llm": bool(settings.openai_api_key), "model": settings.openai_model}


@app.get("/api/problems")
def problems():
    return [public_view(p) for p in PROBLEMS.values()]


@app.post("/api/grade")
def grade_submission(req: GradeRequest):  # sync: FastAPI runs it in a worker thread
    problem = PROBLEMS.get(req.problem_id)
    if problem is None:
        raise HTTPException(404, "Unknown problem")
    if not req.code.strip():
        raise HTTPException(400, "Submission is empty")
    try:
        return grade(problem, req.code)
    except SandboxError as e:
        raise HTTPException(503, str(e))
