"""FastAPI application entrypoint for Zodiac BDE Voice Caller."""

from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.logging_config import setup_logging
from app.routers import (
    auth_users,
    calls_history,
    followups,
    health,
    leads_batches,
    sarvam_webhook,
    settings as settings_router,
    whatsapp,
)
from app.services.call_queue import BatchCallQueueManager
from app.services.followup_graph import build_followup_graph
from app.services.sarvam_client import SarvamClient
from app.services.whatsapp_client import WhatsAppClient
from app.supabase_client import SupabaseClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    cfg = get_settings()
    setup_logging(cfg.log_level)

    sb = SupabaseClient(cfg)
    sarvam = SarvamClient(cfg)
    wa = WhatsAppClient(cfg)
    queue = BatchCallQueueManager(sb=sb, sarvam=sarvam)
    graph = build_followup_graph(sb=sb, settings=cfg, wa_client=wa)

    app.state.settings = cfg
    app.state.supabase = sb
    app.state.sarvam = sarvam
    app.state.whatsapp = wa
    app.state.call_queue = queue
    app.state.followup_graph = graph

    try:
        yield
    finally:
        await sb.close()
        await sarvam.close()
        await wa.close()


def create_app() -> FastAPI:
    cfg = get_settings()
    app = FastAPI(
        title="Zodiac BDE Voice Caller API",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health.router)
    app.include_router(auth_users.router)
    app.include_router(settings_router.router)
    app.include_router(leads_batches.router)
    app.include_router(calls_history.router)
    app.include_router(sarvam_webhook.router)
    app.include_router(followups.router)
    app.include_router(whatsapp.router)
    return app


app = create_app()

