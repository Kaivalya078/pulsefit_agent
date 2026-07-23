"""Sarvam AI Saaras STT adapter for Pipecat 0.0.43.

Uses the Sarvam REST API (POST https://api.sarvam.ai/speech-to-text) for
speech-to-text.  Because the REST API is not streaming, we use Pipecat's
SegmentedSTTService which buffers audio until a silence gap is detected,
then sends the segment for transcription.

Volume detection uses audioop.rms() instead of pyloudnorm because
pyloudnorm normalises telephony audio to ~0.0 (below -20 LUFS floor).
RMS works correctly for μ-law→PCM16 telephony audio.
"""

import audioop
import io
import wave
from typing import AsyncGenerator

import httpx
from loguru import logger

from pipecat.frames.frames import (
    AudioRawFrame,
    Frame,
    TranscriptionFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.services.ai_services import SegmentedSTTService
from pipecat.transcriptions.language import Language
from pipecat.utils.audio import exp_smoothing
from pipecat.utils.time import time_now_iso8601

# Sarvam REST endpoint
_SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"


class SarvamSTTService(SegmentedSTTService):
    """Pipecat STT service backed by Sarvam AI Saaras (REST API).

    Volume detection: overrides _get_smoothed_volume() to use
    audioop.rms() normalised to 0.0–1.0 instead of pyloudnorm.
    For 16-bit PCM telephony audio:
      - Silence:    RMS ~0.003
      - Background: RMS ~0.01
      - Speech:     RMS ~0.03–0.15
      - Loud:       RMS ~0.15–0.5

    min_volume=0.01 catches all speech while rejecting silence.
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "saaras:v3",
        language_code: str = "en-IN",
        # RMS-normalised threshold: 0.015 filters ambient noise (rain, hum) while passing speech
        min_volume: float = 0.015,
        # Send after 0.6s of silence (natural utterance boundary)
        max_silence_secs: float = 0.6,
        # Hard cap: send every 3 seconds even without silence
        max_buffer_secs: float = 3.0,
        sample_rate: int = 16000,
        num_channels: int = 1,
        **kwargs,
    ):
        super().__init__(
            min_volume=min_volume,
            max_silence_secs=max_silence_secs,
            max_buffer_secs=max_buffer_secs,
            sample_rate=sample_rate,
            num_channels=num_channels,
            **kwargs,
        )
        self._api_key = api_key
        self._model = model
        self._language_code = language_code
        self._stt_sample_rate = sample_rate
        self._stt_num_channels = num_channels

        self._client: httpx.AsyncClient | None = None
        self._call_count = 0
        self._frame_count = 0  # for diagnostic logging

    # -- Volume detection override -------------------------------------------

    def _get_smoothed_volume(self, frame: AudioRawFrame) -> float:
        """RMS-based volume, normalised to 0.0–1.0.

        Replaces the default pyloudnorm-based calculation which produces
        0.0 for all telephony audio (below -20 LUFS floor).
        """
        rms = audioop.rms(frame.audio, 2)  # 2 = sample width in bytes (16-bit)
        volume = rms / 32768.0  # normalise to 0.0–1.0
        smoothed = exp_smoothing(volume, self._prev_volume, self._smoothing_factor)

        # Log first few frames to confirm the range
        self._frame_count += 1
        if self._frame_count <= 5 or self._frame_count % 1000 == 0:
            logger.info(
                f"[VAD] frame #{self._frame_count}: "
                f"rms={rms} volume={volume:.4f} smoothed={smoothed:.4f} "
                f"min_volume={self._min_volume}"
            )

        return smoothed

    # -- Abstract method overrides -------------------------------------------

    async def set_model(self, model: str):
        self.set_model_name(model)
        self._model = model

    async def set_language(self, language: Language):
        logger.debug(f"Sarvam STT: switching language to {language}")
        self._language_code = str(language)

    async def run_stt(self, audio: bytes) -> AsyncGenerator[Frame, None]:
        """Send buffered WAV audio to Sarvam for transcription.

        The `audio` parameter from SegmentedSTTService is already a
        complete WAV file (written by the parent class's wave.open).

        Yields UserStartedSpeakingFrame + TranscriptionFrame +
        UserStoppedSpeakingFrame so that LLMUserContextAggregator fires
        correctly (it requires start→transcript→end sequence).
        """
        self._call_count += 1

        if len(audio) < 100:
            logger.debug(f"Sarvam STT: audio too short ({len(audio)} bytes), skipping")
            return

        logger.info(f"Sarvam STT #{self._call_count}: sending {len(audio)} bytes for transcription")

        try:
            if self._client is None:
                self._client = httpx.AsyncClient(timeout=30.0)

            # Sarvam expects multipart form-data with a 'file' field
            files = {"file": ("audio.wav", audio, "audio/wav")}
            data = {
                "model": self._model,
                "language_code": self._language_code,
            }
            headers = {
                "api-subscription-key": self._api_key,
            }

            response = await self._client.post(
                _SARVAM_STT_URL,
                files=files,
                data=data,
                headers=headers,
            )
            response.raise_for_status()

            result = response.json()
            transcript = result.get("transcript", "").strip()

            logger.info(f"Sarvam STT #{self._call_count}: transcript='{transcript}'")

            if transcript:
                # LLMUserContextAggregator requires: start → transcript → end
                yield UserStartedSpeakingFrame()
                yield TranscriptionFrame(transcript, "", time_now_iso8601(), None)
                yield UserStoppedSpeakingFrame()

        except httpx.HTTPStatusError as e:
            logger.error(
                f"Sarvam STT HTTP error: {e.response.status_code} — {e.response.text}"
            )
        except Exception as e:
            logger.error(f"Sarvam STT error: {e}")

    # -- Lifecycle -----------------------------------------------------------

    async def start(self, frame):
        await super().start(frame)
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30.0)
        logger.info("Sarvam STT service started")

    async def stop(self, frame):
        await super().stop(frame)
        if self._client:
            await self._client.aclose()
            self._client = None
        logger.info("Sarvam STT service stopped")

    async def cancel(self, frame):
        await super().cancel(frame)
        if self._client:
            await self._client.aclose()
            self._client = None
