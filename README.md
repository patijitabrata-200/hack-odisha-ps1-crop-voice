# Fasal Voice Log - Hack Odisha 6.0 PS1

A mobile-friendly push-to-talk voice crop-health log for farmers. The project is a Python FastAPI backend with a single-page frontend.

## Synthetic data only

All farmer and plot data is synthetic. Use only fictional farmer names, plot IDs and crop observations; do not enter real personal information or production field data.

## Setup

### 1. Configure the environment

```powershell
cd C:\Dev\ps1-crop-voice
Copy-Item .env.example .env
```

Replace `REPLACE_WITH_YOUR_KEY` in `.env` with a Gnani API key. Never put the key in frontend code.

### 2. Create the Python environment and install dependencies

```powershell
cd C:\Dev\ps1-crop-voice\backend
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### 3. Run the server

```powershell
cd C:\Dev\ps1-crop-voice
backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. Microphone access normally requires localhost or HTTPS.

## Gnani API model configuration

- This project uses the **Gnani API Platform only**, with no Agent Builder.
- STT: `POST /stt/v3` with the explicit form field `model=prisma-v3.0`
- LLM: `POST /v1/chat/completions` with `model=evon-v3.5`
- TTS: `POST /api/v1/tts/inference` with `model=timbre-v3.0`
- Authentication: server-side `X-API-Key-ID` header from `GNANI_API_KEY`

These models are used respectively for code-mixed speech transcription, structured report extraction and corrections, and spoken read-back.

## Safety behavior

The application deterministically and through Evon v3.5 detects outbreak-like language and flags the report. Its escalation criteria are informed by the public ICAR / DPPQS Integrated Pest Management (IPM) guidance cited below. For a flagged report, it instructs the farmer to contact the local agriculture officer immediately.

Pesticide names, chemicals, dosages and treatment advice are strictly refused. The app intentionally does not return treatment recommendations.

## Public agricultural guideline citation

Public guideline alignment: **Integrated Pest Management (IPM) guidelines issued by ICAR and the Directorate of Plant Protection, Quarantine & Storage (DPPQS), Department of Agriculture & Farmers Welfare, Government of India**.

- ICAR: <https://icar.gov.in/>
- DPPQS: <https://ppqs.gov.in/divisions/crop-protection/integrated-pest-management>

Replace or expand this citation with the specific crop and state extension document used before submission. Only official public guidance should be cited.

## Security notes

- `.env` is excluded by Git and is loaded only by the FastAPI backend.
- `.env.example` contains only a placeholder key.
- No secrets are stored in client code; frontend files do not receive or reference the API key.
- Use HTTPS in deployment and restrict CORS and network access appropriately.
