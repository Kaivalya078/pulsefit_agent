"""TwilioFrameSerializer subclass that auto-extracts stream_sid.

The stock TwilioFrameSerializer requires stream_sid at construction time,
which forces callers to manually consume the Twilio 'start' websocket
message before handing the connection to Pipecat's transport.  That breaks
the inbound audio path because the transport's receive loop never sees
the messages that were already consumed.

This serializer starts with stream_sid=None and captures it from the
first 'start' event it deserialises, so the transport receives the
complete Twilio message stream.
"""

import base64
import json

from loguru import logger

from pipecat.frames.frames import AudioRawFrame, Frame, StartInterruptionFrame
from pipecat.serializers.base_serializer import FrameSerializer
from pipecat.utils.audio import ulaw_to_pcm, pcm_to_ulaw


class AutoStreamSidTwilioFrameSerializer(FrameSerializer):
    """TwilioFrameSerializer that auto-extracts stream_sid from the 'start' event."""

    def __init__(self, twilio_sample_rate: int = 8000, sample_rate: int = 16000):
        self._stream_sid: str | None = None
        self._twilio_sample_rate = twilio_sample_rate
        self._sample_rate = sample_rate
        self._media_count = 0

    # ------------------------------------------------------------------
    # Outbound (audio → Twilio JSON)
    # ------------------------------------------------------------------

    def serialize(self, frame: Frame) -> str | bytes | None:
        if not self._stream_sid:
            logger.warning("serialize() called before stream_sid is known — dropping frame")
            return None

        if isinstance(frame, AudioRawFrame):
            data = frame.audio
            serialized_data = pcm_to_ulaw(data, frame.sample_rate, self._twilio_sample_rate)
            payload = base64.b64encode(serialized_data).decode("utf-8")
            answer = {
                "event": "media",
                "streamSid": self._stream_sid,
                "media": {"payload": payload},
            }
            return json.dumps(answer)

        if isinstance(frame, StartInterruptionFrame):
            answer = {"event": "clear", "streamSid": self._stream_sid}
            return json.dumps(answer)

        return None

    # ------------------------------------------------------------------
    # Inbound (Twilio JSON → audio frame)
    # ------------------------------------------------------------------

    def deserialize(self, data: str | bytes) -> Frame | None:
        message = json.loads(data)
        event = message.get("event", "unknown")

        if event == "connected":
            logger.info(f"Twilio WS event: connected | protocol={message.get('protocol')}")
            return None

        if event == "start":
            self._stream_sid = message["start"]["streamSid"]
            logger.info(f"Twilio WS event: start | streamSid={self._stream_sid}")
            return None

        if event == "media":
            self._media_count += 1
            if self._media_count <= 3 or self._media_count % 500 == 0:
                logger.debug(f"Twilio WS event: media #{self._media_count}")

            payload_base64 = message["media"]["payload"]
            payload = base64.b64decode(payload_base64)
            deserialized_data = ulaw_to_pcm(
                payload, self._twilio_sample_rate, self._sample_rate
            )
            return AudioRawFrame(
                audio=deserialized_data,
                num_channels=1,
                sample_rate=self._sample_rate,
            )

        if event == "mark":
            logger.debug(f"Twilio WS event: mark | name={message.get('mark', {}).get('name')}")
            return None

        if event == "stop":
            logger.info(
                f"Twilio WS event: stop | streamSid={message.get('stop', {}).get('streamSid')}"
            )
            return None

        logger.warning(f"Twilio WS event: unknown event={event}")
        return None
