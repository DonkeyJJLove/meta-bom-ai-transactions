"""Append observer assessments to a separate local database, with no access to the ledger."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import time
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import auth
from .witness import canonical, digest


class Assessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    method: str = Field(min_length=1, max_length=100)
    verdict: Literal["CONFIRMED", "BLOCKED", "VIOLATION", "UNKNOWN"]
    fields: list[str] = Field(max_length=40)
    evidence_ids: list[str] = Field(max_length=100)
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator("fields", "evidence_ids")
    @classmethod
    def short_values(cls, values):
        if any(not (0 < len(v) <= 200) for v in values):
            raise ValueError("invalid reference")
        return values


class Acknowledgement(BaseModel):
    id: str
    case_id: str
    received_ns: int


def create_app(db_path=None, auth_path=None):
    app = FastAPI(title="Meta-BOM AI — odbiór ocen świadka", version="1.0")
    bearer = HTTPBearer(auto_error=False)

    @app.post("/v1/cases/{op}/assessments",response_model=Acknowledgement)
    def submit(op: str, body: Assessment, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        try:
            who = auth.authenticate(auth_path or auth.auth_path(),credentials.credentials if credentials else "",
                                    "observer",case_id=op)
        except auth.AuthError as exc:
            raise HTTPException(exc.status,exc.detail) from exc
        if not op or len(op) > 128:
            raise HTTPException(422,"invalid case ID")
        directory = Path(os.environ.get("MB_TX_STATE","tx-state"))
        path = Path(db_path or os.environ.get("MB_TX_COLLECTOR_DB",directory / "assessments.sqlite"))
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.resolve() in {auth.ledger_path().resolve(), Path(auth_path or auth.auth_path()).resolve()}:
            raise HTTPException(503, "collector requires its own storage")
        data = body.model_dump()
        key = digest([who.org,who.subject,op,data])
        with closing(sqlite3.connect(path,timeout=8)) as conn, conn:
            conn.execute("CREATE TABLE IF NOT EXISTS assessments(id TEXT PRIMARY KEY, org TEXT NOT NULL,"
                         "op TEXT NOT NULL, author TEXT NOT NULL, body TEXT NOT NULL, received_ns INTEGER NOT NULL)")
            conn.execute("INSERT INTO assessments VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING",
                         (key,who.org,op,who.subject,canonical(data).decode(),time.time_ns()))
            confirmation = conn.execute("SELECT received_ns FROM assessments WHERE id=?",(key,)).fetchone()[0]
        return {"id":key,"case_id":op,"received_ns":confirmation}
    return app


app = create_app()
