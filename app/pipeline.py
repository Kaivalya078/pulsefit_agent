import asyncio
import os
from typing import cast

from loguru import logger

from pipecat.frames.frames import EndFrame, Frame, LLMMessagesFrame, TextFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.aggregators.openai_llm_context import OpenAILLMContext
from app.sarvam_stt import SarvamSTTService
from app.sarvam_tts import SarvamTTSService
from pipecat.services.openai import OpenAILLMService
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolParam
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.network.fastapi_websocket import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from app.twilio_serializer import AutoStreamSidTwilioFrameSerializer

from app.auth import authenticate_member
from app.db import create_callback_request, get_member, get_booked_classes
from app.kb import search_kb
from app.prompts import SYSTEM_PROMPT

import re


# ── Safety net: catches "[end_call]" text emitted by LLMs that don't ──
# ── make a proper function call and instead type the tool name.      ──

_END_CALL_PATTERN = re.compile(r'\[?end_call\]?', re.IGNORECASE)
_GOODBYE_PATTERN = re.compile(r'\bGoodbye\b[.!]?', re.IGNORECASE)


class EndCallFilter(FrameProcessor):
    """Strips [end_call] from LLM text output and triggers actual EndFrame.

    Some LLMs (especially Gemini via OpenAI-compat endpoint) sometimes emit
    tool names as literal text instead of making function calls. This filter
    catches that, removes it from the text before TTS speaks it, and fires
    the real pipeline shutdown.

    Also detects farewell patterns (Thank you + Goodbye) as a last-resort
    fallback when the LLM says goodbye but doesn't call end_call.
    """

    def __init__(self, **kwargs):
        super().__init__(name="EndCallFilter", **kwargs)
        self._end_triggered = False
        self._accumulated_text = ""  # Accumulates text within one LLM turn

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TextFrame) and not self._end_triggered:
            self._accumulated_text += frame.text

            # Catch literal [end_call] text — highest priority
            if _END_CALL_PATTERN.search(frame.text):
                cleaned = _END_CALL_PATTERN.sub('', frame.text).strip()
                logger.info(f"EndCallFilter: caught '[end_call]' in text, triggering EndFrame")
                self._end_triggered = True
                if cleaned:
                    frame.text = cleaned
                    await self.push_frame(frame, direction)
                self._schedule_end()
                return

            # Catch farewell pattern: "Goodbye" only triggers if we also saw
            # "thank you" or "wonderful day" in the same response — prevents
            # false positives on casual mentions
            if _GOODBYE_PATTERN.search(frame.text):
                lower = self._accumulated_text.lower()
                if "thank you" in lower or "wonderful day" in lower:
                    logger.info(f"EndCallFilter: detected farewell pattern, scheduling EndFrame")
                    self._end_triggered = True
                    await self.push_frame(frame, direction)
                    self._schedule_end()
                    return

        await self.push_frame(frame, direction)

    def _schedule_end(self):
        """Schedule EndFrame after delay to let TTS finish playing."""
        async def _delayed_end():
            await asyncio.sleep(4.0)
            global _current_task
            if _current_task:
                logger.info("EndCallFilter: sending EndFrame")
                await _current_task.queue_frame(EndFrame())
        asyncio.create_task(_delayed_end())


# ── Tool definitions (OpenAI function-calling format) ─────────────────

AUTH_TOOL = {
    "type": "function",
    "function": {
        "name": "authenticate_member",
        "description": "Verify a caller's identity by membership ID and full name.",
        "parameters": {
            "type": "object",
            "properties": {
                "membership_id": {
                    "type": "string",
                    "description": "The member's 4-digit membership ID (e.g. 1001).",
                },
                "full_name": {
                    "type": "string",
                    "description": "The member's full name as they provide it.",
                },
            },
            "required": ["membership_id", "full_name"],
        },
    },
}

CALLBACK_TOOL = {
    "type": "function",
    "function": {
        "name": "create_callback_request",
        "description": "Book a callback from a PulseFit staff member. For verified members, pass their membership_id and the name/phone will be auto-filled from their record. For unverified callers, pass caller_name and phone_number instead.",
        "parameters": {
            "type": "object",
            "properties": {
                "membership_id": {
                    "type": "string",
                    "description": "The verified member's membership ID. If provided, name and phone are auto-filled from the database.",
                },
                "caller_name": {
                    "type": "string",
                    "description": "The caller's name. Only needed if membership_id is not provided.",
                },
                "phone_number": {
                    "type": "string",
                    "description": "Phone number for the callback. Only needed if membership_id is not provided.",
                },
                "preferred_time": {
                    "type": "string",
                    "description": "When the caller wants to be called back (e.g. 'tomorrow morning', 'today evening').",
                },
                "reason": {
                    "type": "string",
                    "description": "Reason for the callback, derived from conversation context.",
                },
            },
            "required": ["preferred_time"],
        },
    },
}

GYM_INFO_TOOL = {
    "type": "function",
    "function": {
        "name": "get_gym_information",
        "description": "Look up PulseFit gym information such as hours, plans, pricing, classes, policies, location, parking, etc. Always call this before answering gym-related questions.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The question to look up (e.g. 'What are your opening hours?').",
                },
            },
            "required": ["query"],
        },
    },
}

MEMBER_DETAILS_TOOL = {
    "type": "function",
    "function": {
        "name": "get_member_details",
        "description": "Get account details for a verified member: plan, renewal date, guest passes remaining, and booked classes. Use this when a verified member asks about their own account.",
        "parameters": {
            "type": "object",
            "properties": {
                "membership_id": {
                    "type": "string",
                    "description": "The member's 4-digit membership ID.",
                },
            },
            "required": ["membership_id"],
        },
    },
}

END_CALL_TOOL = {
    "type": "function",
    "function": {
        "name": "end_call",
        "description": "End the phone call gracefully. Call this ONLY after saying goodbye and confirming the caller has no more questions.",
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
}


def _get_llm_service() -> OpenAILLMService:
    """Create an OpenAILLMService configured by LLM_PROVIDER env var."""
    provider = os.getenv("LLM_PROVIDER", "gemini").lower()

    if provider == "openai":
        return OpenAILLMService(
            api_key=os.getenv("OPENAI_API_KEY"),
            model="gpt-4o-mini",
        )

    # Default: Gemini via OpenAI-compatible endpoint
    return OpenAILLMService(
        api_key=os.getenv("GEMINI_API_KEY"),
        model="gemini-2.0-flash",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
    )


# ── Tool handlers ─────────────────────────────────────────────────────

async def _handle_authenticate(
    function_name, tool_call_id, arguments, llm, context, result_callback
):
    result = authenticate_member(
        membership_id=arguments["membership_id"],
        full_name=arguments["full_name"],
    )
    logger.info(f"authenticate_member({arguments}) → {result}")
    await result_callback(result)


async def _handle_callback(
    function_name, tool_call_id, arguments, llm, context, result_callback
):
    # If membership_id provided, auto-fill name and phone from DB
    membership_id = arguments.get("membership_id")
    if membership_id:
        member = get_member(membership_id)
        if member:
            caller_name = member["full_name"]
            phone_number = member["phone"]
        else:
            caller_name = arguments.get("caller_name", "Unknown")
            phone_number = arguments.get("phone_number", "Unknown")
    else:
        caller_name = arguments.get("caller_name", "Unknown")
        phone_number = arguments.get("phone_number", "Unknown")

    result = create_callback_request(
        caller_name=caller_name,
        phone_number=phone_number,
        preferred_time=arguments["preferred_time"],
        reason=arguments.get("reason", ""),
    )
    logger.info(f"create_callback_request(name={caller_name}, phone={phone_number}, time={arguments['preferred_time']}) → {result}")
    await result_callback(result)


async def _handle_gym_info(
    function_name, tool_call_id, arguments, llm, context, result_callback
):
    query = arguments["query"]
    result = search_kb(query)
    if result:
        logger.info(f"get_gym_information('{query}') → score={result['score']}")
        await result_callback({"found": True, "answer": result["answer"]})
    else:
        logger.info(f"get_gym_information('{query}') → no match")
        await result_callback({"found": False, "answer": "No information found for this question."})


async def _handle_member_details(
    function_name, tool_call_id, arguments, llm, context, result_callback
):
    membership_id = arguments["membership_id"]
    member = get_member(membership_id)
    if not member:
        await result_callback({"found": False, "message": "Member not found."})
        return
    classes = get_booked_classes(membership_id)
    result = {
        "found": True,
        "plan": member["plan"],
        "renewal_date": member["renewal_date"],
        "guest_passes_remaining": member["guest_passes_remaining"],
        "phone": member["phone"],
        "booked_classes": classes if classes else "No classes booked",
    }
    logger.info(f"get_member_details({membership_id}) → {result}")
    await result_callback(result)


# Global reference to the current task so end_call can queue an EndFrame
_current_task: PipelineTask | None = None


async def _handle_end_call(
    function_name, tool_call_id, arguments, llm, context, result_callback
):
    global _current_task
    logger.info("end_call triggered — scheduling graceful pipeline shutdown")
    await result_callback({"status": "ending"})
    if _current_task:
        # Queue EndFrame — pipeline will drain (finish TTS) then close
        await _current_task.queue_frame(EndFrame())


# ── Pipeline ──────────────────────────────────────────────────────────

async def run_pipeline(websocket):
    """Build and run the full Pipecat voice pipeline for one call."""
    global _current_task

    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            audio_in_sample_rate=16000,
            audio_out_sample_rate=16000,
            audio_out_channels=1,
            serializer=AutoStreamSidTwilioFrameSerializer(),
        ),
    )

    stt = SarvamSTTService(
        api_key=os.getenv("SARVAM_API_KEY", ""),
        model="saaras:v3",
        language_code=os.getenv("SARVAM_LANGUAGE", "en-IN"),
    )

    llm = _get_llm_service()

    tts = SarvamTTSService(
        api_key=os.getenv("SARVAM_API_KEY", ""),
        voice=os.getenv("SARVAM_VOICE", "ishita"),
        model=os.getenv("SARVAM_MODEL", "bulbul:v3"),
        language_code=os.getenv("SARVAM_LANGUAGE", "en-IN"),
    )

    messages = cast(list[ChatCompletionMessageParam], [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": "Hello"},
    ])
    tools = cast(list[ChatCompletionToolParam], [AUTH_TOOL, CALLBACK_TOOL, GYM_INFO_TOOL, MEMBER_DETAILS_TOOL, END_CALL_TOOL])
    context = OpenAILLMContext(messages=messages, tools=tools)
    context_aggregator = llm.create_context_aggregator(context)

    # Register all tool handlers
    llm.register_function("authenticate_member", _handle_authenticate)
    llm.register_function("create_callback_request", _handle_callback)
    llm.register_function("get_gym_information", _handle_gym_info)
    llm.register_function("get_member_details", _handle_member_details)
    llm.register_function("end_call", _handle_end_call)

    # EndCallFilter sits between LLM and TTS to catch "[end_call]" text
    end_call_filter = EndCallFilter()

    pipeline = Pipeline([
        transport.input(),
        stt,
        context_aggregator.user(),
        llm,
        end_call_filter,
        tts,
        transport.output(),
        context_aggregator.assistant(),
    ])

    task = PipelineTask(pipeline, params=PipelineParams(allow_interruptions=True))
    _current_task = task

    # Kick off the LLM so the bot greets the caller immediately
    await task.queue_frames([LLMMessagesFrame(messages=cast(list[dict], messages))])

    runner = PipelineRunner(handle_sigint=False)
    await runner.run(task)

    # Reset after call ends (conversation reset — Feature 9)
    _current_task = None
    logger.info("Pipeline finished — conversation state reset for next call")
