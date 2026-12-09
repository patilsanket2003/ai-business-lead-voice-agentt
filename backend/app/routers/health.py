"""Health check endpoint."""

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
async def health_check(request: Request):
    """Return service health and configuration readiness (never exposes secrets)."""
    settings = request.app.state.settings
    return {
        "status": "ok",
        "service": "zodiac-bde-voice-caller",
        "supabase_configured": bool(settings.supabase_url and settings.supabase_service_key),
        "sarvam_configured": request.app.state.sarvam.is_configured(),
        "llm_configured": bool(settings.llm_api_key),
    }

