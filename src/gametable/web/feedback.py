"""Bewertungsbogen (ARCHITECTURE.md 7.6): Seite /bewerten, Speichern je Handy, Auswertung für den Admin.

- GET  /bewerten                  Seite
- GET  /api/feedback/form         die Fragen
- GET  /api/feedback/{id}         eigene bisherige Antworten (oder null)
- PUT  /api/feedback/{id}         speichern (überschreibt)
- GET  /api/admin/feedback        alle Bögen samt Fragen (X-Admin-Token)
- GET  /api/admin/feedback.csv    dasselbe als CSV für Excel (X-Admin-Token)
- POST /api/admin/feedback/clear  alle Bögen löschen, z. B. vor dem nächsten Testabend (X-Admin-Token)
"""

from __future__ import annotations

import time

from fastapi import APIRouter, Header
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from gametable.core import feedback


class AnswersBody(BaseModel):
    answers: dict


def create_router(store: feedback.FeedbackStore, games: list[tuple[str, str]], sessions, page) -> APIRouter:
    router = APIRouter()
    sections = feedback.form(games)

    def denied() -> dict:
        return {"ok": False, "code": "auth", "error": "Bitte mit der PIN anmelden."}

    @router.get("/bewerten", include_in_schema=False)
    async def feedback_page() -> FileResponse:
        return FileResponse(page, headers={"Cache-Control": "no-cache"})

    @router.get("/api/feedback/form")
    async def get_form() -> dict:
        return {"ok": True, "sections": sections}

    @router.get("/api/feedback/{fid}")
    async def get_answers(fid: str) -> dict:
        if not feedback.ID_RE.match(fid):
            return {"ok": False, "error": "Ungültige Bogen-ID."}
        return {"ok": True, "answers": store.get(fid)}

    @router.put("/api/feedback/{fid}")
    async def put_answers(fid: str, body: AnswersBody) -> dict:
        answers = feedback.clean(sections, body.answers)
        if not store.put(fid, answers):
            return {"ok": False, "error": "Der Bogen konnte nicht gespeichert werden."}
        return {"ok": True, "saved": len(answers)}

    @router.get("/api/admin/feedback")
    async def admin_list(x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        return {"ok": True, "sections": sections, "entries": store.listing()}

    @router.get("/api/admin/feedback.csv")
    async def admin_csv(x_admin_token: str | None = Header(None)):
        if not sessions.valid(x_admin_token):
            return denied()
        name = time.strftime("gametable-bewertungen-%Y-%m-%d.csv")
        return Response(feedback.to_csv(sections, store.listing()), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @router.post("/api/admin/feedback/clear")
    async def admin_clear(x_admin_token: str | None = Header(None)) -> dict:
        if not sessions.valid(x_admin_token):
            return denied()
        return {"ok": True, "deleted": store.clear()}

    return router
