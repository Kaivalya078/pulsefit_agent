# Demo → Production: What Breaks and What I'd Fix First

## Latency

The current pipeline adds ~1–2 seconds between the user finishing a sentence and hearing the bot's first word. This comes from three sequential REST calls: STT (Sarvam, ~200ms), LLM (Gemini, ~400–800ms), and TTS (Sarvam, ~300–500ms). In a real phone conversation, anything beyond ~500ms feels unnatural.

**Fix first:** Switch STT and TTS to streaming/WebSocket-based providers (Deepgram for STT, Cartesia or ElevenLabs for TTS). Streaming lets audio start playing while the LLM is still generating — the caller hears the first word within ~300ms of the LLM starting, rather than waiting for the full response to synthesise. The Pipecat pipeline already supports this architecture; only the service adapters need to change.

## Interruptions / Barge-in

Pipecat's `allow_interruptions=True` cancels the current TTS output when the user speaks. This works, but with REST-based STT there's a ~600ms delay before the interruption registers (the VAD needs a silence gap to segment and send the buffer). During that window, the bot keeps talking over the user.

**Fix:** Silero VAD running locally in the pipeline (Pipecat has a built-in `SileroVADAnalyzer`) would give frame-level voice activity detection (~30ms granularity). Combined with streaming TTS, barge-in would feel instant.

## Silence Handling

The RMS-based VAD with `min_volume=0.015` works well in quiet environments but struggles with ambient noise (rain, traffic, TV). Sarvam occasionally hallucinates short transcripts on noise, and the LLM responds to phantom input.

**Fix:** Per-word ASR confidence scores (available from Deepgram and Sarvam) would let us reject low-confidence transcripts instead of using the empty-string proxy. A "didn't catch that — could you repeat?" recovery loop with a confidence threshold would be more robust than volume-only filtering.

## Cost

Current per-call costs (assuming ~3-minute call, 15 turns):
- **Gemini 2.0 Flash:** ~$0.003/call (free tier covers ~1,500 calls/day)
- **Sarvam STT + TTS:** ~$0.05/call (REST, per-request billing)
- **Twilio:** ~$0.02/min = ~$0.06/call

At scale (~10,000 calls/day), Sarvam becomes the bottleneck at ~$500/day. Switching to a self-hosted Whisper model for STT and a batched TTS provider would cut this to near-zero for the speech leg, leaving only LLM and Twilio costs.

## Monitoring & Observability

The demo logs per-call transcripts and tool calls to stdout. There's no persistent logging, no latency dashboards, and no alerting on STT/TTS/LLM failures.

**Fix first:** Structured JSON logging per call (turn count, per-service latency, tool calls, escalation events) piped to a log aggregator. A simple dashboard tracking: escalation rate (how often the bot can't answer), average response latency, STT error rate (empty/low-confidence transcripts), and KB miss rate (queries that hit no FAQ entry) would surface coverage gaps within days.

## Authentication Security

The current fuzzy-match threshold (token_sort_ratio ≥ 85) prevents typos from blocking legitimate members, but it also means "Raj Patel" vs "Raj Patil" would pass. There's no rate limiting on auth attempts (beyond the 2-retry prompt instruction), and membership IDs are short 4-digit numbers that could be brute-forced.

**Fix:** Add a secondary verification factor (last 4 digits of phone, DOB), rate-limit auth attempts per calling number, and log failed attempts for abuse detection.

## Concurrency

The pipeline uses a module-level `_current_task` global, meaning only one active call is tracked at a time. Multiple simultaneous calls would overwrite each other's reference, causing the `end_call` handler and `EndCallFilter` to target the wrong pipeline.

**Fix:** Scope the task reference per-WebSocket-connection (pass it through the pipeline context or use a connection-keyed dictionary) instead of a global.

---

**What I'd fix first:** Streaming STT + TTS (latency is the single biggest UX issue on a phone call), then structured per-call logging (you can't improve what you can't measure).
