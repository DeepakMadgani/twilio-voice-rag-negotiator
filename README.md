# AdvocateCall — Voice-First Dispute & Negotiation AI Agent

> **Twilio Voice AI Hackathon (Track 1: The Voice AI Agent)**  
> **License:** [MIT](LICENSE)

**AdvocateCall** is an outbound and interactive consumer dispute & billing negotiation agent built on **Twilio ConversationRelay**, **Twilio Voice JS SDK**, **Twilio Programmable Messaging (SMS)**, **FastAPI WebSockets**, and **BM25 Policy RAG**.

Instead of waiting on hold or arguing over policy terms manually, AdvocateCall negotiates on the customer's behalf, cites exact contract clauses (`§2.1`, `§4.2`) in real time, truncates assistant memory strictly to spoken prefixes on caller barge-in, supports live operator steering via WebSocket, and locks final settlements behind a 4-digit human authorization PIN.

---

## Architecture

```text
[Phone / Browser Judge Mode via Twilio Voice JS SDK]
                         │
      TwiML <Connect><ConversationRelay> + DTMF + Barge-In
                         │
                         ▼
         [FastAPI Server & voice_core/ (WebSockets)]
           ├── X-Twilio-Signature HMAC Verification
           ├── SpokenPrefixTracker (Interrupt History Truncation)
           └── PII / OTP Redaction Before SQLite Logging
                         │
                         ▼
         [AdvocateNegotiator + Hybrid BM25 PolicyRAG]
           ├── Retrieves Exact Contract Sections (§2.1, §4.2...)
           ├── Injects Real-Time Operator "Steer" Guidance
           └── Deterministic Settlement Guard (PIN-Locked)
                         │
          ┌──────────────┴──────────────┐
          ▼                             ▼
[React 4-Page Workspace]      [Twilio REST API]
 - Overview & Judge Presets    - Outbound PSTN Call Dispatch
 - Policy Vault (PDF + Probe)  - Call Takeover Redirect (<Dial><Client>)
 - 3-Col Negotiation Desk      - SMS Settlement Confirmation Receipt
 - Call Ledger & Receipts
```

---

## Project Structure

```text
track_1/
├── backend/
│   ├── voice_core/             # Reusable Twilio ConversationRelay, TwiML, Barge-in, HMAC, Voice SDK, & SMS helpers
│   ├── domain/                 # Track 1 presets, BM25 PolicyRAG, PII redaction, Negotiator, SQLite ledger
│   ├── tests/test_core.py      # Pytest suite (barge-in, RAG, PII masking, TwiML, PIN guard)
│   ├── main.py                 # FastAPI REST + WebSockets + SPA static hosting
│   ├── pyproject.toml          # uv Python dependencies
│   └── .env.example            # Environment variable template
├── frontend/
│   ├── src/voice_sdk/          # Reusable @twilio/voice-sdk + ConversationRelay hook
│   ├── src/pages/              # Overview, Policy Vault, Negotiation Desk, Call Ledger
│   └── package.json
├── Dockerfile                  # Single-container build (React dist + FastAPI WebSockets)
├── render.yaml                 # 1-click Render Web Service blueprint
├── .devcontainer/              # GitHub Codespaces config
└── start_local.ps1             # Local Windows launcher
```

---

## Quick Start (Personal Laptop)

### 1. Prerequisites
* **Python 3.11+** and **`uv`** (`pip install uv` or Astral installer)
* **Node.js 20+** and `npm`
* Personal **Twilio account** (for live Voice SDK / PSTN / SMS) + personal **Groq** or **Google Gemini** API key

### 2. Configure Environment
```bash
cd backend
cp .env.example .env
```
Edit `backend/.env` with your personal credentials (keep `LLM_PROVIDER=mock` if testing offline first):
```env
TWILIO_ACCOUNT_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_API_KEY=SK...
TWILIO_API_SECRET=...
TWILIO_PHONE_NUMBER=+1...
TWILIO_TWIML_APP_SID=AP...
TWILIO_VALIDATE_SIGNATURE=false
PUBLIC_BASE_URL=http://localhost:8000
LLM_PROVIDER=groq
LLM_MODEL=llama-3.3-70b-versatile
LLM_API_KEY=gsk_...
SETTLEMENT_PIN=4829
```

### 3. Install & Run Locally
**Backend (Terminal 1):**
```bash
cd backend
uv sync --all-groups
uv run pytest -v
uv run uvicorn main:app --reload --port 8000
```

**Frontend (Terminal 2):**
```bash
cd frontend
npm install
npm run dev
```
Open **`http://localhost:5173`** (or run `./start_local.ps1` on Windows).

---

## Live Twilio Testing (Tunnel or Render Cloud)

### Option A: Local + Tunnel (`cloudflared` or `ngrok`)
1. Run `cloudflared tunnel --url http://localhost:8000` (or `ngrok http 8000`).
2. Copy the `https://...` URL into `PUBLIC_BASE_URL` in `backend/.env` (and set `TWILIO_VALIDATE_SIGNATURE=true` if validating webhooks).
3. In Twilio Console → **TwiML Apps → AdvocateCall**, set **Voice Request URL** (`HTTP POST`) to `https://<your-domain>/twiml/browser`.
4. *(Optional)* In Twilio Console → **Phone Numbers → Active Numbers**, set your number's **Voice Webhook** (`HTTP POST`) to `https://<your-domain>/twiml/inbound` so anyone dialing your Twilio number hits ConversationRelay directly.

### Option B: 1-Click Cloud Deploy on Render (Recommended for Devpost Judges)
1. Push `track_1/` to a clean personal GitHub repository (`.env` and `*.db` are gitignored).
2. On [Render](https://render.com), create a **Blueprint** or **Web Service (Docker)** pointing to the repo's `Dockerfile`.
3. Fill the secret environment variables from `render.yaml`, set `PUBLIC_BASE_URL` to your `https://<app>.onrender.com` URL, and update your Twilio TwiML App **Request URL** to `https://<app>.onrender.com/twiml/browser`.

---

## How Judges Test in 60 Seconds
1. Open the app and click **Launch** on any preset (e.g., *Apex Fiber Internet — \$45 Late Fee Waiver*).
2. Click **Connect judge browser call** inside **Negotiation desk**.
3. Speak (or click sample pushback lines) as the support rep—watch **Policy clauses** highlight live as the AI cites `§2.1` / `§4.2`.
4. Interrupt mid-sentence to test **Barge-in** spoken-prefix truncation, send a **Live human steer**, offer `\$65`, and unlock the settlement with PIN **`4829`**.
