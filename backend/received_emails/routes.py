"""Received emails routes: what happened to the mail a person sent in.

GET  /api/received-emails        — the caller's latest mails and their address
GET  /api/received-emails/count  — mails that produced nothing, not yet seen
POST /api/received-emails/seen   — the list was looked at
"""

from fastapi import APIRouter, Depends

from ..auth import get_current_user
from .dto import CountDTO, ReceivedEmailListDTO
from .service import received_email_service

router = APIRouter(prefix="/api/received-emails", tags=["received-emails"])


@router.get("", response_model=ReceivedEmailListDTO)
def list_received(user: dict = Depends(get_current_user)):
    return {
        "items": received_email_service.list_recent(user["id"]),
        "forward_address": received_email_service.forward_address(user),
    }


@router.get("/count", response_model=CountDTO)
def count_problems(user: dict = Depends(get_current_user)):
    return {"count": received_email_service.count_unseen_problems(user["id"])}


@router.post("/seen", status_code=204)
def mark_seen(user: dict = Depends(get_current_user)):
    received_email_service.mark_all_seen(user["id"])
