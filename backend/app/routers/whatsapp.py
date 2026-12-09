"""Internal WhatsApp service proxy endpoints for dashboard QR & connection status."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import AuthenticatedUser, get_current_user, get_supabase
from app.services.lead_parser import normalize_indian_phone
from app.supabase_client import SupabaseClient

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])


class TestSendRequest(BaseModel):
    phone: str
    message: str = Field(min_length=1, max_length=2000)


@router.get("/status")
async def whatsapp_status(
    request: Request,
    _: AuthenticatedUser = Depends(get_current_user),
):
    return await request.app.state.whatsapp.get_status()


@router.get("/qr")
async def whatsapp_qr(
    request: Request,
    _: AuthenticatedUser = Depends(get_current_user),
):
    return await request.app.state.whatsapp.get_qr()


@router.post("/test-send")
async def whatsapp_test_send(
    body: TestSendRequest,
    request: Request,
    _: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Send a test WhatsApp message while still enforcing the DNC guard."""
    norm = normalize_indian_phone(body.phone) or body.phone
    dnc = await sb.select("do_not_call", filters={"phone": f"eq.{norm}"}, limit=1)
    if dnc:
        raise HTTPException(status_code=400, detail="Cannot send WhatsApp to a Do Not Call number")

    ok, attempts, err = await request.app.state.whatsapp.send_with_retry(norm, body.message)
    if not ok:
        raise HTTPException(status_code=502, detail=err or "Failed sending WhatsApp message")
    return {"success": True, "attempts": attempts, "phone": norm}

