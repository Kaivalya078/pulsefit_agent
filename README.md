# PulseFit Voice AI Agent

A voice agent that holds a real phone conversation for a fictional fitness-studio chain ("PulseFit Studios"), authenticates the caller, answers questions from member data and a local knowledge base, gracefully handles what it doesn't know, escalates to a human when needed, and ends the call cleanly.

Built for the Good4Scale take-home: Twilio → speech-to-text → LLM (with function calling + semantic KB search) → text-to-speech → back to the caller.

---

## Demo

📹 **[Demo video — click here](https://drive.google.com/file/d/1YLToZZiJYyYb_LA69FtZKpYbJJF7T554/view?usp=sharing)**

---

## Architecture

```
Caller ⇄ Twilio Voice (Media Streams, μ-law 8kHz)
          → FastAPI  (POST /voice → TwiML <Connect><Stream>;  WS /ws → pipeline)
          → Pipecat pipeline:
                Sarvam STT (Saaras v3, REST, RMS-based VAD)
              → LLM Context Aggregator (multi-turn history)
              → Gemini 2.0 Flash / GPT-4o-mini (function calling)
              → EndCallFilter (triple safety net for reliable call ending)
              → Sarvam TTS (Bulbul v3, REST + text sanitizer)
          → back to the caller
```

A cascaded pipeline (not speech-to-speech), matching the brief's explicit shape. The LLM has five registered tools — `authenticate_member`, `get_member_details`, `get_gym_information`, `create_callback_request`, and `end_call` — and all conversation logic lives in the system prompt, not in Python branching, making the flow easy to modify without touching code.

### Tools chosen, and why

- **Pipecat** — first-class Twilio Media Streams support (`FastAPIWebsocketTransport` + frame serializer), no SFU/SIP infra to run (unlike LiveKit), and it doesn't hide the pipeline behind a hosted platform (unlike Vapi) — which matters for a task evaluating pipeline design.
- **LLM: Gemini 2.0 Flash / GPT-4o-mini** — swappable via one env var (`LLM_PROVIDER`). Both are low-latency and follow the authentication + callback flow reliably; Gemini's AI Studio free tier makes a zero-cost run possible.
- **Sarvam AI (Saaras STT / Bulbul TTS)** — low-latency REST API, strong on Indian-accented English. Sarvam's own LLM is not used — Sarvam is only in the STT/TTS legs.
- **SQLite** — member data, booked classes, and callback requests stored locally. Auto-seeded with 20 realistic members on first run.
- **sentence-transformers + cosine similarity** — semantic FAQ search over 22 gym knowledge-base entries, fully local, no external embedding API.

---

## What it handles in a call

- **Member authentication** — membership number + name, fuzzy-matched via `rapidfuzz` (token_sort_ratio ≥ 85). Handles misspellings like "Raaj" for "Raj". Two retries before graceful fallback.
- **Account-specific queries** — renewal date, plan type, guest passes, booked classes. Answers _only_ the specific question asked (doesn't dump all account data).
- **General gym Q&A** — pricing, hours, classes, parking, personal training, etc. Semantic search over a curated FAQ (22 entries). If no match → offers human callback.
- **Smart callback booking** — for verified members, name and phone are auto-filled from the database (the LLM only asks for preferred time). For unverified callers, collects name, phone, time conversationally. Reason is auto-derived from conversation context — never asked.
- **Reliable call ending** — triple safety net: (1) `end_call` tool call, (2) `[end_call]` text filter, (3) farewell pattern detector ("Thank you...Goodbye!"). The call always ends cleanly.
- **STT noise resilience** — RMS-based VAD with tuned threshold filters rain/ambient noise. Prompt handles garbled short utterances (e.g., "Yes" → "Give") by asking once more instead of assuming.
- **TTS text sanitizer** — strips hyphens, quotes, markdown before Sarvam TTS to prevent letter-by-letter spelling.
- **Barge-in** — callers can interrupt the bot mid-speech (`allow_interruptions=True`).
- **Conversation reset** — each call gets a fresh pipeline. No state leaks between callers.

---

## Project Structure

```
pulsefit_voice_agent/
├── app/
│   ├── main.py              # FastAPI app: /voice webhook, /ws WebSocket endpoint
│   ├── pipeline.py          # Pipecat pipeline, EndCallFilter, tool definitions + handlers
│   ├── prompts.py           # System prompt (auth flow, callback, KB, goodbye, speech rules)
│   ├── sarvam_stt.py        # Sarvam STT service (SegmentedSTTService + RMS-based VAD)
│   ├── sarvam_tts.py        # Sarvam TTS service (Bulbul v3 REST + text sanitizer)
│   ├── twilio_serializer.py # Auto stream-sid Twilio frame serializer
│   ├── auth.py              # Member authentication with fuzzy name matching (rapidfuzz)
│   ├── db.py                # SQLite: members, booked_classes, callback_requests
│   └── kb.py                # Semantic FAQ search (sentence-transformers, all-MiniLM-L6-v2)
├── scripts/
│   └── test_auth.py         # Quick auth test script
├── data/
│   └── members.db           # Sample SQLite database (20 seeded members + booked classes)
├── .env.example             # Template for required environment variables
├── requirements.txt         # Python dependencies
├── PRODUCTION_NOTES.md      # What breaks between demo and production
└── README.md                # This file
```

---

## Setup & Run

**Prerequisites:** Python 3.11 (not 3.12+ — Pipecat's audio deps need `audioop`), ngrok, and accounts for Sarvam AI, Gemini or OpenAI, and Twilio.

```bash
# 1. Environment + dependencies
python -m venv venv
.\venv\Scripts\Activate.ps1          # Windows
pip install -r requirements.txt

# 2. Configure keys
cp .env.example .env                 # then fill it in (see table below)

# 3. Run the server + a public tunnel (two terminals)
uvicorn app.main:app --reload --port 8000
ngrok http 8000
```

**Where to get each key** (all have free tiers): Gemini → [aistudio.google.com/apikey](https://aistudio.google.com/apikey); Sarvam → [dashboard.sarvam.ai](https://dashboard.sarvam.ai); Twilio → [twilio.com/try-twilio](https://www.twilio.com/try-twilio).

**Place the call:** In the Twilio Console, point your number's voice webhook at `https://<ngrok-subdomain>.ngrok-free.dev/voice` (HTTP POST) and call it.

### Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `SARVAM_API_KEY` | ✅ | Sarvam AI key (STT + TTS) |
| `GEMINI_API_KEY` | ✅* | Google Gemini key (default LLM) |
| `OPENAI_API_KEY` | ✅* | OpenAI key (if `LLM_PROVIDER=openai`) |
| `LLM_PROVIDER` | | `gemini` (default) or `openai` |
| `TWILIO_ACCOUNT_SID` | ✅ | Twilio account SID |
| `TWILIO_AUTH_TOKEN` | ✅ | Twilio auth token |
| `SARVAM_VOICE` | | TTS voice (default: `ishita`) |
| `SARVAM_MODEL` | | TTS model (default: `bulbul:v3`) |

\*One of Gemini or OpenAI key required.

---

## Conversation Flow

```
Caller dials in
    │
    ▼
"Welcome to PulseFit! Are you a member?"
    │
    ├─ Yes → "Could you share your membership number and your name?"
    │         → authenticate_member(id, name)
    │         → Verified? → "Hello, Raj! How can I help?"
    │         → Failed (2 tries)? → continue as guest
    │
    └─ No / unclear → ask once more / skip to general help
              │
              ▼
Question received ──────────────────────────────────┐
    │                                                │
    ├─ Account query                      General gym query
    │  "When is my renewal?"              "Do you have yoga?"
    │        │                                   │
    │  get_member_details(id)            get_gym_information(query)
    │  → Answer ONLY the question        → KB match found? → Answer
    │    asked (not all data)            → No match? ──────────┐
    │                                                          │
    │                                                          ▼
    ├─ Caller requests human ──────────► Callback flow
    │  OR KB has no answer                   │
    │                                        │
    │     Verified member:                Unverified:
    │     name + phone auto-filled        ask name, phone,
    │     from DB — only ask time         time (one by one)
    │           │                              │
    │           ▼                              ▼
    │     create_callback_request → SQLite → "Booked!"
    │                                        │
    ▼                                        ▼
"Is there anything else I can help with?"
    │
    ├─ Yes → loop back
    └─ No  → "Thank you for calling PulseFit! Goodbye!"
              → call ends (triple safety net)
```

---

## Knowledge Base (22 entries)

The agent answers general gym questions using semantic search over this curated FAQ. Each entry is embedded with `all-MiniLM-L6-v2` at startup; incoming queries are matched by cosine similarity (threshold > 0.35). Source: [`app/kb.py`](app/kb.py).

| # | Topic | Sample answer |
|---|-------|---------------|
| 1 | Opening hours | Mon–Fri 5 AM – 11 PM, Sat 7 AM – 9 PM, Sun 8 AM – 6 PM |
| 2 | Membership plans & pricing | Basic ₹999/mo, Premium ₹1999/mo (gym + classes + sauna + diet), Student ₹599/mo |
| 3 | Corporate memberships | 20% discount on Premium for companies with 10+ employees |
| 4 | Guest pass policy | Premium: 5/year, Basic: 2/year, Student: 2/year. Guests sign waiver at front desk |
| 5 | Free trial | 7-day free trial, full gym access, no payment, just bring photo ID |
| 6 | Personal training | ₹800/session or ₹2500 for 4-session pack. All trainers certified |
| 7 | Yoga classes | Yoga Flow Mon & Wed 7 AM, Power Yoga Sat 8 AM. Free for Premium, ₹200 for others |
| 8 | Zumba classes | Tue & Thu 6 PM, Sat 9 AM. Free for Premium, ₹250 walk-in |
| 9 | HIIT classes | HIIT Blast Tue & Thu 6 PM, Sat 11 AM. 45-min sessions. Free for Premium |
| 10 | CrossFit | Mon/Wed/Fri 5 PM. Certified coaches. Free for Premium, ₹300 for others |
| 11 | Strength training | Free weights, squat racks, bench press, cables, deadlift platforms |
| 12 | Diet / nutrition | In-house nutritionist. Premium: 1 free session/mo. Others: ₹500/session |
| 13 | Locker policy | Day-use free (bring your lock or buy for ₹150). Permanent: ₹300/mo |
| 14 | Parking | Free lot: 50 car + 30 two-wheeler spaces |
| 15 | Holiday timings | Public holidays: 8 AM – 2 PM. Closed on Republic Day, Independence Day, Diwali |
| 16 | Membership freeze | Up to 3 months/year at no cost. Takes effect next billing cycle |
| 17 | Cancellation policy | Cancel anytime, 30-day notice, no fee. Access until end of billing period |
| 18 | Children policy | Under 16 not allowed on gym floor. Kids play area (ages 4–12) on weekends 8 AM – 12 PM |
| 19 | Payment methods | UPI, cards, net banking, cash, auto-pay, EMI for annual plans |
| 20 | Location & contact | 42 Sardar Patel Road, Navrangpura, Ahmedabad. 079-4123-4567 |
| 21 | Class schedule (full) | Yoga, HIIT, Spin, Zumba, CrossFit, Boxing — full weekly schedule |
| 22 | How to book a class | App, front desk, or phone. Book up to 7 days ahead, cancel 2 hours before |

If the caller asks something **not covered** by these 22 entries, the agent honestly says it doesn't have that information and offers to arrange a callback from a staff member (human handoff).

---

## LLM Tools

| Tool | What it does |
|------|-------------|
| `authenticate_member` | Verify member by ID + name (fuzzy match, 2 retries) |
| `get_member_details` | Fetch plan, renewal date, guest passes, booked classes |
| `get_gym_information` | Semantic search across 22 FAQ entries (cosine > 0.35) |
| `create_callback_request` | Book callback; auto-fills name+phone from DB for verified members |
| `end_call` | Gracefully end the call (queues `EndFrame`, drains TTS) |

---

## Key Engineering Decisions

### Why a custom Twilio serializer?
Pipecat's built-in `TwilioFrameSerializer` requires `stream_sid` at construction — but it only arrives in Twilio's `start` event AFTER the WebSocket connects. `AutoStreamSidTwilioFrameSerializer` captures it lazily during deserialization.

### Why RMS-based VAD instead of pyloudnorm?
Pipecat's default volume detection uses `pyloudnorm`, which clamps telephony audio (−40 to −60 LUFS) to exactly 0.0. Every frame is classified as silence. Our `audioop.rms()` override gives usable values (silence ~0.003, speech ~0.03–0.15).

### Why a code-level callback auto-fill instead of prompt instructions?
Gemini consistently ignored prompt instructions to not re-ask name/phone for verified members. Instead of fighting the LLM, the `create_callback_request` tool accepts `membership_id` and the Python handler looks up name + phone from SQLite. The LLM can't ask for information the tool doesn't require.

### Why a triple safety net for call ending?
Gemini via the OpenAI-compat endpoint sometimes emits tool names as literal text (`[end_call]`) instead of making function calls. `EndCallFilter` catches this at three levels: (1) proper tool call, (2) `[end_call]` text stripped before TTS, (3) farewell pattern detection ("Thank you" + "Goodbye").

### Why text sanitization before TTS?
Sarvam TTS spells out characters around hyphens and quotes ("4-session" → "four hyphen s-e-s-s-i-o-n"). A regex sanitizer in `run_tts()` strips these before the API call.

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Web framework | FastAPI |
| Voice pipeline | Pipecat 0.0.43 |
| Telephony | Twilio Voice + Media Streams |
| Speech-to-text | Sarvam AI Saaras v3 (REST) |
| Text-to-speech | Sarvam AI Bulbul v3 (REST) |
| LLM | Gemini 2.0 Flash / GPT-4o-mini (swappable) |
| VAD | Custom RMS-based (`audioop.rms()`) |
| Database | SQLite3 (auto-seeded, 20 members) |
| FAQ search | sentence-transformers (all-MiniLM-L6-v2) |
| Name matching | rapidfuzz (token sort ratio ≥ 85) |
| Tunneling | ngrok |

---

## What I'd change for production

- **Latency optimization** — current round-trip (STT REST + LLM + TTS REST) adds ~1–2s. Streaming STT (WebSocket-based) and streaming TTS would cut this significantly. Sarvam's streaming endpoints, or a switch to Deepgram + Cartesia, would be the first move.
- **Real warm transfer** — `end_call` currently announces the handoff and ends; a production system would use Twilio `<Dial>` to connect to a live support queue. The hook is already there in `create_callback_request`.
- **Per-word ASR confidence thresholds** — instead of the empty-transcript proxy for "didn't catch that," use Deepgram/Sarvam word-level confidence scores.
- **Persisted conversation logging** — turn counts, escalation rate, retrieval misses, per-call latency metrics to monitor KB-coverage gaps over time.
- **Load testing** for concurrent calls, and a health-check endpoint that pings all providers.
- **ChromaDB or FAISS** for the KB — the current cosine-similarity search works at 22 entries but wouldn't scale to hundreds. A proper vector DB with chunking + ingestion pipeline would be the next step.
