"""Sarvam AI Bulbul TTS adapter for Pipecat 0.0.43.

Uses the Sarvam REST API (POST https://api.sarvam.ai/text-to-speech) to
synthesise speech.  Returns raw PCM audio as TTSAudioRawFrame so it plugs
straight into the existing Pipecat pipeline.
"""

import audioop
import io
import re
import wave
from typing import AsyncGenerator

import httpx
from loguru import logger

from pipecat.frames.frames import (
    EndFrame,
    Frame,
    StartFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
)
from pipecat.services.ai_services import TTSService

# Sarvam REST endpoint
_SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"




def _decode_wav_to_pcm16(wav_bytes: bytes) -> tuple[bytes, int]:
    """Decode a WAV container to 16-bit signed LE mono PCM.

    Returns (pcm_bytes, actual_sample_rate) so the caller can pass the true
    sample rate to TTSAudioRawFrame and let Pipecat resample if needed.
    """
    with io.BytesIO(wav_bytes) as buf:
        with wave.open(buf, "rb") as wf:
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            n_frames = wf.getnframes()
            comp_type = wf.getcomptype()
            comp_name = wf.getcompname()
            raw = wf.readframes(n_frames)

    logger.info(
        f"Sarvam WAV metadata: channels={n_channels} sample_width={sampwidth} "
        f"sample_rate={framerate} frames={n_frames} compression={comp_type}/{comp_name} "
        f"raw_bytes={len(raw)}"
    )

    pcm = raw

    # Convert to 16-bit (2 bytes) if needed — audioop/Pipecat expect 16-bit
    if sampwidth != 2:
        logger.warning(f"Sarvam returned {sampwidth * 8}-bit audio, converting to 16-bit")
        pcm = audioop.lin2lin(pcm, sampwidth, 2)

    # Convert to mono if needed
    if n_channels != 1:
        logger.warning(f"Sarvam returned {n_channels}-channel audio, converting to mono")
        pcm = audioop.tomono(pcm, 2, 1, 1)

    return pcm, framerate


class SarvamTTSService(TTSService):
    """Pipecat TTS service backed by Sarvam AI Bulbul (REST API)."""

    def __init__(
        self,
        *,
        api_key: str,
        voice: str = "ishita",
        model: str = "bulbul:v3",
        language_code: str = "en-IN",
        sample_rate: int = 16000,
        **kwargs,
    ):
        super().__init__(
            aggregate_sentences=True,
            push_text_frames=True,
            push_stop_frames=False,
            sample_rate=sample_rate,
            **kwargs,
        )
        self._api_key = api_key
        self._language_code = language_code
        self._sample_rate = sample_rate
        self.set_model_name(model)
        self.set_voice(voice)

        self._client: httpx.AsyncClient | None = None

    # -- Abstract method overrides -------------------------------------------

    async def set_model(self, model: str):
        self.set_model_name(model)

    def set_voice(self, voice: str):
        self._voice_id = voice

    async def flush_audio(self):
        # REST is stateless — nothing to flush.
        pass

    async def run_tts(self, text: str) -> AsyncGenerator[Frame, None]:
        """Call Sarvam TTS and yield Pipecat audio frames."""
        # Sanitize text for TTS — prevent letter-by-letter spelling
        text = re.sub(r'(\d)-(\w)', r'\1 \2', text)   # 4-session → 4 session
        text = re.sub(r'(\w)-(\d)', r'\1 \2', text)   # session-4 → session 4
        text = text.replace('"', '').replace("'", '')  # Remove quotes
        text = text.replace('*', '')                   # Remove markdown bold
        text = text.replace('#', '')                   # Remove markdown headers

        logger.debug(f"Sarvam TTS: synthesising [{text}]")

        await self.start_ttfb_metrics()

        payload = {
            "text": text,
            "target_language_code": self._language_code,
            "model": self.model_name,
            "speaker": self._voice_id,
            "speech_sample_rate": self._sample_rate,
        }
        headers = {
            "api-subscription-key": self._api_key,
            "Content-Type": "application/json",
        }

        try:
            if self._client is None:
                self._client = httpx.AsyncClient(timeout=30.0)

            response = await self._client.post(
                _SARVAM_TTS_URL, json=payload, headers=headers
            )
            response.raise_for_status()

            await self.stop_ttfb_metrics()

            data = response.json()
            audios = data.get("audios", [])

            if not audios:
                logger.warning("Sarvam TTS returned empty audios array")
                return

            import base64

            wav_bytes = base64.b64decode(audios[0])
            pcm_bytes, actual_rate = _decode_wav_to_pcm16(wav_bytes)

            logger.info(
                f"Sarvam TTS frame: requested_rate={self._sample_rate} "
                f"actual_rate={actual_rate} pcm_bytes={len(pcm_bytes)} "
                f"channels=1 sample_width=2"
            )

            yield TTSStartedFrame()
            yield TTSAudioRawFrame(
                audio=pcm_bytes,
                sample_rate=actual_rate,
                num_channels=1,
            )
            yield TTSStoppedFrame()

            await self.start_tts_usage_metrics(text)

        except httpx.HTTPStatusError as e:
            logger.error(f"Sarvam TTS HTTP error: {e.response.status_code} — {e.response.text}")
        except Exception as e:
            logger.error(f"Sarvam TTS error: {e}")

    # -- Lifecycle -----------------------------------------------------------

    async def start(self, frame: StartFrame):
        await super().start(frame)
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)

    async def stop(self, frame: EndFrame):
        await super().stop(frame)
        if self._client:
            await self._client.aclose()
            self._client = None
