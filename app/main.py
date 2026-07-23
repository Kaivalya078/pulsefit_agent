import os

from fastapi import FastAPI, WebSocket
from fastapi.responses import Response
from dotenv import load_dotenv
from loguru import logger

from app.db import init_db
from app.pipeline import run_pipeline

load_dotenv(override=True)

app = FastAPI(title="PulseFit Voice Support Agent")

init_db()


@app.post("/voice")
async def voice():
    """Twilio webhook: return TwiML that opens a media stream to our WebSocket."""
    base_url = "wss://showoff-immature-president.ngrok-free.dev"  # TEMP HARDCODE FOR DEBUG
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Connect>
        <Stream url="{base_url}/ws" />
    </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """Accept Twilio Media Stream and run the Pipecat pipeline.

    Do NOT manually consume websocket messages here — the transport's
    receive loop and AutoStreamSidTwilioFrameSerializer handle all
    Twilio events (connected, start, media, mark, stop) internally.
    """
    await ws.accept()
    logger.info("Twilio WebSocket accepted — handing to pipeline")
    await run_pipeline(ws)

