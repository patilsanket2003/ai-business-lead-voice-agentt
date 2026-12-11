"""Per-user isolated WhatsApp service proxy endpoints for dashboard QR & connection status."""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.auth import AuthenticatedUser, get_current_user, get_supabase
from app.services.lead_parser import normalize_indian_phone
from app.supabase_client import SupabaseClient

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])


class TestSendRequest(BaseModel):
    phone: str
    message: str = Field(min_length=1, max_length=2000)


class PairingCodeRequest(BaseModel):
    phone: str


@router.get("/status")
async def whatsapp_status(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    return await request.app.state.whatsapp.get_status(current_user.id)


@router.get("/qr")
async def whatsapp_qr(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    return await request.app.state.whatsapp.get_qr(current_user.id)


@router.post("/pairing-code")
async def whatsapp_pairing_code(
    body: PairingCodeRequest,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    norm = normalize_indian_phone(body.phone) or body.phone
    try:
        return await request.app.state.whatsapp.request_pairing_code(current_user.id, norm)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/reset")
async def whatsapp_reset(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    return await request.app.state.whatsapp.reset_session(current_user.id)


@router.post("/test-send")
async def whatsapp_test_send(
    body: TestSendRequest,
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
    sb: SupabaseClient = Depends(get_supabase),
):
    """Send a test WhatsApp message using ONLY the logged-in user's own WhatsApp session."""
    norm = normalize_indian_phone(body.phone) or body.phone
    dnc = await sb.select("do_not_call", filters={"phone": f"eq.{norm}"}, limit=1)
    if dnc:
        raise HTTPException(status_code=400, detail="Cannot send WhatsApp to a Do Not Call number")

    ok, attempts, err = await request.app.state.whatsapp.send_with_retry(
        norm, body.message, user_id=current_user.id
    )
    if not ok:
        raise HTTPException(status_code=502, detail=err or "Failed sending WhatsApp message")
    return {"success": True, "attempts": attempts, "phone": norm}
