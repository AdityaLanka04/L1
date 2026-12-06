"""Authenticated, stateless support-ticket classification."""
from fastapi import APIRouter, Depends, HTTPException

from deps import get_current_user
from services.support_ticket_classifier import (
    ClassificationError,
    SupportTicket,
    TicketClassification,
    classify_ticket,
)

router = APIRouter(prefix="/api/support", tags=["support"])


@router.post("/classify", response_model=TicketClassification)
async def classify_support_ticket(ticket: SupportTicket, user=Depends(get_current_user)):
    """Return suggested department, urgency and frustration; does not route or store tickets."""
    try:
        return await classify_ticket(ticket)
    except ClassificationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from None
