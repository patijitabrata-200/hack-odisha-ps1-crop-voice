import json
import logging
import os
import re
import traceback
from pathlib import Path
from typing import Optional

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel


ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GNANI_API_KEY = os.getenv("GNANI_API_KEY", "")
GNANI_BASE_URL = os.getenv("GNANI_BASE_URL", "https://api.vachana.ai").rstrip("/")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("crop-health")

app = FastAPI(title="Fasal Voice Log")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:8000", "http://localhost:8000"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

FIELDS = (
    "crop",
    "sowing_date",
    "growth_stage",
    "symptom",
    "area_affected",
    "since_when",
)


class Report(BaseModel):
    crop: Optional[str] = None
    sowing_date: Optional[str] = None
    growth_stage: Optional[str] = None
    symptom: Optional[str] = None
    area_affected: Optional[str] = None
    since_when: Optional[str] = None


class TextTurn(BaseModel):
    text: str
    report: dict = {}


class TtsRequest(BaseModel):
    text: str


OUTBREAK_PATTERNS = [
    r"\b(?:whole|entire|all|throughout the|across the)[\s-]+"
    r"(?:crop|field|plot|farm|plants?)\b.{0,80}\b"
    r"(?:yellow(?:ing|ed)?|turn(?:ing)? yellow|gone yellow)\b",
    r"\b(?:yellow(?:ing|ed)?|turn(?:ing)? yellow|gone yellow)\b.{0,60}\b"
    r"(?:whole|entire|all)[\s-]+(?:crop|field|plot|farm|plants?)\b",
    r"\byellow(?:ing|ed)?\s+(?:all over|across|throughout)\s+"
    r"(?:the\s+)?(?:crop|field|plot|farm)\b",
    r"\b(?:sudden(?:ly)?\s+(?:crop\s+)?wilting|wilting\s+suddenly)\b",
    r"\bachanak\b.{0,40}\b(?:murjha|wilting)",
    r"\b(?:pest|insect|bug)s?\s+(?:swarm|swarming)\b",
    r"\bswarm\s+of\s+(?:pests?|insects?|bugs?)\b",
    r"\b(?:pests?|insects?|bugs?)\s+(?:in a swarm|swarming)\b",
    r"\bpoora\s+(?:khet|plot|fasal)\b.{0,80}\b(?:peela|peeli|peele|yellow)\b",
    r"\b(?:peela|peeli|peele)\b.{0,60}\bpoora\s+(?:khet|plot|fasal)\b",
    r"(?:पूरे|सारे)\s*(?:खेत|प्लॉट|फसल).{0,80}(?:पीले|पीला|पीली)",
    r"(?:पीले|पीला|पीली).{0,60}(?:पूरे|सारे)\s*(?:खेत|प्लॉट|फसल)",
    r"(?:अचानक).{0,40}(?:मुरझा|सूख)",
    r"(?:कीड़े|कीट).{0,40}(?:झुंड)",
]

TREATMENT_PATTERNS = [
    r"\b(?:pesticide|pesticides|insecticide|insecticides|fungicide|fungicides|"
    r"herbicide|herbicides|acaricide|rodenticide|chemical|chemicals|"
    r"neem oil|chlorpyrifos|glyphosate|2[-,\s]?4[-,\s]?d|imidacloprid|"
    r"mancozeb|carbendazim|monocrotophos|atrazine|paraquat|diazinon|malathion|"
    r"permethrin|deltamethrin|cypermethrin|abamectin|azoxystrobin|"
    r"propiconazole|tebuconazole|thiamethoxam|acetamiprid|fipronil|"
    r"spinosad|emamectin(?:\s+benzoate)?|urea|dap|npk)\b",
    r"\b[a-z][a-z0-9-]{2,}(?:cide|phos|thrin|azole)\b",
    r"\b(?:dosage|dose|doses|ml|milliliter|millilitre|litre|liter|kg|kilogram|"
    r"gram|grams|per acre|per bigha)\b",
    r"\b(?:spray|spraying|apply|application|treatment|treat|cure)\b",
    r"(?:कीटनाशक|फफूंदनाशक|रसायन|खुराक|छिड़काव|दवा|स्प्रे)",
]


def public_error(status_code: int, detail: str) -> HTTPException:
    logger.error("API error %s: %s", status_code, detail)
    return HTTPException(status_code=status_code, detail=detail)


def headers() -> dict:
    if not GNANI_API_KEY or GNANI_API_KEY == "REPLACE_WITH_YOUR_KEY":
        raise public_error(
            503,
            "GNANI_API_KEY is not configured. Set it in C:\\Dev\\ps1-crop-voice\\.env.",
        )
    return {"X-API-Key-ID": GNANI_API_KEY}


def safe_report(report: dict) -> dict:
    clean = {}
    for field in FIELDS:
        value = report.get(field)
        if not isinstance(value, str) or not value.strip() or contains_treatment_request(value):
            clean[field] = None
        else:
            clean[field] = value.strip()
    return clean


def deterministic_outbreak(text: str) -> bool:
    return any(re.search(pattern, text, re.I) for pattern in OUTBREAK_PATTERNS)


def contains_treatment_request(text: str) -> bool:
    return any(re.search(pattern, text, re.I) for pattern in TREATMENT_PATTERNS)


def extract_symptom(text: str) -> Optional[str]:
    symptom_patterns = (
        (r"\b(?:whole|entire|all)[\s-]+(?:plot|field|crop|farm)\b.{0,60}\byellow(?:ing|ed)?\b", "whole-plot yellowing"),
        (r"\byellow(?:ing|ed)?\b.{0,50}\b(?:whole|entire|all)[\s-]+(?:plot|field|crop|farm)\b", "whole-plot yellowing"),
        (r"\b(?:sudden(?:ly)?\s+(?:crop\s+)?wilting|wilting\s+suddenly)\b", "sudden wilting"),
        (r"\b(?:pest|insect|bug)s?\s+(?:swarm|swarming)\b|\bswarm\s+of\s+(?:pests?|insects?|bugs?)\b", "pest swarm"),
        (r"\b(?:localized|localised|small|minor)\s+(?:leaf\s+)?spots?\b", "localized leaf spots"),
        (r"\bleaf\s+spots?\b|\bspots?\s+on\s+(?:the\s+)?leaves\b", "leaf spots"),
        (r"\byellow(?:ing)?\s+leaves?\b|\bleaves?\s+(?:are\s+)?yellow(?:ing)?\b", "yellow leaves"),
        (r"\bwilting\b", "wilting"),
    )
    for pattern, symptom in symptom_patterns:
        if re.search(pattern, text, re.I):
            return symptom
    return None


def apply_symptom_update(report: dict, text: str) -> dict:
    updated = safe_report(report)
    symptom = extract_symptom(text)
    if symptom:
        updated["symptom"] = symptom
    return updated


def merge_fallback(text: str, prior: dict) -> dict:
    report = safe_report(prior)
    lower = text.lower()

    for crop in ("wheat", "rice", "maize", "cotton", "soybean", "paddy", "gehu", "dhan"):
        if re.search(rf"\b{re.escape(crop)}\b", lower):
            report["crop"] = crop
            break

    crop_match = re.search(
        r"(?:crop|fasal)\s+(?:is\s+|hai\s+|है\s+)?([A-Za-z\u0900-\u097F]+)",
        text,
        re.I,
    )
    if crop_match:
        report["crop"] = crop_match.group(1).strip()

    area_match = re.search(
        r"(?:paanch|panch|पाँच|पांच|do|teen|char|one|two|three|four|five|six|seven|eight|nine|ten|\d+)"
        r"\s*(?:acre|acres|hectare|hectares|bigha|बीघा)",
        text,
        re.I,
    )
    if area_match:
        report["area_affected"] = area_match.group(0).strip()

    since_match = re.search(
        r"(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)"
        r"\s*(?:day|days|week|weeks|month|months|din|hafte|mahine)",
        text,
        re.I,
    )
    if since_match:
        report["since_when"] = since_match.group(0).strip()

    stage_match = re.search(r"\b(seedling|tillering|flowering|vegetative|mature|harvest)\b", lower)
    if stage_match:
        report["growth_stage"] = stage_match.group(1)

    report = apply_symptom_update(report, text)

    date_match = re.search(r"\b\d{4}-\d{2}-\d{2}\b", text)
    if date_match:
        report["sowing_date"] = date_match.group(0)

    return report


async def call_gnani_llm(text: str, prior: dict) -> dict:
    payload = {
        "model": "evon-v3.5",
        "reasoning_effort": "none",
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are a conservative crop-health report extractor. "
                    "Return only valid JSON with exactly these keys: crop, sowing_date, "
                    "growth_stage, symptom, area_affected, since_when. "
                    "Use null for missing values and merge spoken corrections onto the prior report. "
                    "A correction such as 'nahi, paanch acre' overwrites the area_affected field only "
                    "and must not erase any other confirmed field. Do not infer treatment advice, "
                    "pesticide names, chemicals, dosages, or personal data."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {"prior_report": prior, "spoken_or_typed_text": text},
                    ensure_ascii=False,
                ),
            },
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{GNANI_BASE_URL}/v1/chat/completions",
                headers={**headers(), "Content-Type": "application/json"},
                json=payload,
            )
    except httpx.RequestError as exc:
        logger.error("Gnani LLM connection error\n%s", traceback.format_exc())
        raise public_error(502, f"Gnani Evon v3.5 connection failed: {exc}")

    if response.status_code >= 400:
        logger.error("Gnani LLM HTTP %s: %s", response.status_code, response.text)
        raise public_error(
            502,
            f"Gnani Evon v3.5 returned HTTP {response.status_code}: "
            f"{response.text[:500]}",
        )
    try:
        content = response.json()["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", content, re.S)
        if not match:
            raise ValueError("No JSON object in LLM response")
        extracted = json.loads(match.group(0))
    except Exception as exc:
        logger.error("Gnani LLM payload parse failure\n%s", traceback.format_exc())
        raise public_error(502, f"Gnani Evon v3.5 returned an invalid payload: {exc}")

    merged = safe_report(prior)
    for field in FIELDS:
        value = extracted.get(field)
        if isinstance(value, str) and value.strip():
            merged[field] = value.strip()
    return merged


def build_readback(report: dict) -> str:
    labels = {
        "crop": "Crop",
        "sowing_date": "Sowing date",
        "growth_stage": "Growth stage",
        "symptom": "Symptom",
        "area_affected": "Affected area",
        "since_when": "Started",
    }
    parts = [
        f"{labels[field]}: {value}"
        for field, value in report.items()
        if value
    ]
    if not parts:
        return "No crop-health details are confirmed yet."
    return "Synthetic crop-health report. " + ". ".join(parts) + "."


async def process_turn(text: str, prior: dict) -> dict:
    clean_text = str(text or "").strip()
    if not clean_text:
        raise public_error(400, "No speech or text was provided.")

    api_warning = None
    blocked = contains_treatment_request(clean_text)
    if blocked:
        report = merge_fallback(clean_text, prior)
    else:
        local_correction = merge_fallback(clean_text, prior)
        try:
            report = await call_gnani_llm(clean_text, safe_report(prior))
        except HTTPException as exc:
            logger.error("LLM extraction failed; using deterministic fallback\n%s", traceback.format_exc())
            report = merge_fallback(clean_text, prior)
            api_warning = exc.detail

        if re.search(r"\b(?:nahi|not|wrong|rather|instead)\b", clean_text, re.I):
            previous = safe_report(prior)
            for field in FIELDS:
                local_value = local_correction.get(field)
                if local_value and local_value != previous.get(field):
                    report[field] = local_value

    report = apply_symptom_update(report, clean_text)
    deterministic = deterministic_outbreak(clean_text)
    llm_escalation = False
    if not blocked:
        try:
            # The classifier may confirm a recognized outbreak signal, but cannot
            # escalate a report based on localized symptoms alone.
            if deterministic_outbreak(clean_text):
                llm_escalation = await llm_outbreak_check(clean_text)
        except HTTPException as exc:
            llm_escalation = False
            api_warning = api_warning or exc.detail

    escalate = deterministic or llm_escalation
    report_text = " ".join(str(report.get(field) or "") for field in FIELDS)
    escalate = escalate or deterministic_outbreak(report_text)

    if blocked:
        return {
            "transcript": clean_text,
            "report": safe_report(report),
            "blocked": True,
            "escalate_to_officer": escalate,
            "outbreak": escalate,
            "message": (
                "I cannot name pesticides or chemicals, provide dosages, "
                "or give treatment advice."
            ),
            "warning": api_warning,
        }

    return {
        "transcript": clean_text,
        "report": safe_report(report),
        "blocked": False,
        "escalate_to_officer": escalate,
        "outbreak": escalate,
        "message": (
            "Possible outbreak. Contact the local agriculture officer immediately."
            if escalate
            else "Report updated."
        ),
        "warning": api_warning,
    }


async def llm_outbreak_check(text: str) -> bool:
    payload = {
        "model": "evon-v3.5",
        "reasoning_effort": "none",
        "temperature": 0.1,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Classify whether this crop report shows a likely outbreak: "
                    "whole-plot yellowing, sudden wilting, or pest swarm. "
                    "Return only a JSON object: {\"outbreak\": true} or {\"outbreak\": false}."
                ),
            },
            {"role": "user", "content": text},
        ],
    }
    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            f"{GNANI_BASE_URL}/v1/chat/completions",
            headers={**headers(), "Content-Type": "application/json"},
            json=payload,
        )
    if response.status_code >= 400:
        logger.error("Gnani outbreak classifier HTTP %s: %s", response.status_code, response.text)
        raise public_error(502, f"Gnani outbreak classifier returned HTTP {response.status_code}")
    content = response.json()["choices"][0]["message"]["content"]
    match = re.search(r"\{.*\}", content, re.S)
    if not match:
        return False
    try:
        return bool(json.loads(match.group(0)).get("outbreak") is True)
    except json.JSONDecodeError:
        return False


@app.post("/api/voice-turn")
async def voice_turn(audio: UploadFile = File(...), report: str = ""):
    content = await audio.read()
    if len(content) < 44:
        raise public_error(400, "The uploaded WAV is empty or malformed.")
    if len(content) > 10_000_000:
        raise public_error(413, "Recording is too large. Keep it under 30 seconds.")
    if content[:4] != b"RIFF" or content[8:12] != b"WAVE":
        raise public_error(400, "Invalid audio format. Upload a 16 kHz mono PCM WAV file.")

    try:
        prior = json.loads(report) if report else {}
    except json.JSONDecodeError:
        raise public_error(400, "The report state is invalid JSON.")

    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(
                f"{GNANI_BASE_URL}/stt/v3",
                headers=headers(),
                files={
                    "audio_file": (
                        "recording.wav",
                        content,
                        "audio/wav",
                    )
                },
                data={
                    "model": "prisma-v3.0",
                    "language_code": "indic-auto",
                    "format": "codemix",
                    "keyterms": (
                        "acre,acres,hectare,bigha,crop,fasal,wheat,rice,gehu,dhan,"
                        "maize,cotton,soybean,paddy,sugarcane,potato,onion,"
                        "sowing,seedling,vegetative,tillering,flowering,fruiting,"
                        "maturity,harvest,yellowing,wilting,leaf spots,pest swarm"
                    ),
                    "topic": "Indian agriculture crop-health voice report",
                },
            )
    except httpx.RequestError as exc:
        logger.error("Gnani STT connection error\n%s", traceback.format_exc())
        raise public_error(502, f"Gnani Prisma v3.0 connection failed: {exc}")

    if response.status_code >= 400:
        logger.error("Gnani STT HTTP %s: %s", response.status_code, response.text)
        raise public_error(
            502,
            f"Gnani Prisma v3.0 returned HTTP {response.status_code}: "
            f"{response.text[:500]}",
        )
    try:
        body = response.json()
        transcript = str(body.get("transcript") or "").strip()
    except Exception as exc:
        logger.error("Gnani STT payload parse failure\n%s", traceback.format_exc())
        raise public_error(502, f"Gnani Prisma v3.0 returned an invalid payload: {exc}")
    if not transcript:
        raise public_error(422, "No speech was detected. Try a longer, louder recording.")

    result = await process_turn(transcript, prior)
    result["detected_language_code"] = body.get("detected_language_code")
    result["stt_model"] = "prisma-v3.0"
    return result


@app.post("/api/text-turn")
async def text_turn(request: TextTurn):
    result = await process_turn(request.text, request.report)
    result["detected_language_code"] = "text"
    result["stt_model"] = None
    return result


@app.post("/api/tts")
async def tts(request: TtsRequest):
    clean_text = request.text.strip()
    if not clean_text:
        raise public_error(400, "No safe read-back text was provided.")
    if contains_treatment_request(clean_text):
        raise public_error(
            400,
            "Read-back refused because it contains pesticide, chemical, dosage, or treatment advice.",
        )
    payload = {
        "text": clean_text,
        "voice": "Shivani",
        "model": "timbre-v3.0",
        "language": "hi-IN",
        "audio_config": {
            "sample_rate": 48000,
            "encoding": "linear_pcm",
            "container": "wav",
        },
    }
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(
                f"{GNANI_BASE_URL}/api/v1/tts/inference",
                headers={**headers(), "Content-Type": "application/json"},
                json=payload,
            )
    except httpx.RequestError as exc:
        logger.error("Gnani TTS connection error\n%s", traceback.format_exc())
        raise public_error(502, f"Gnani Timbre v3.0 connection failed: {exc}")
    if response.status_code >= 400:
        logger.error("Gnani TTS HTTP %s: %s", response.status_code, response.text)
        raise public_error(
            502,
            f"Gnani Timbre v3.0 returned HTTP {response.status_code}: "
            f"{response.text[:500]}",
        )
    return Response(
        content=response.content,
        media_type=response.headers.get("Content-Type", "audio/wav").split(";")[0],
    )


@app.post("/api/readback")
async def readback(request: TextTurn):
    report = safe_report(request.report)
    unsafe_report_content = any(
        isinstance(request.report.get(field), str)
        and contains_treatment_request(request.report[field])
        for field in FIELDS
    )
    text = build_readback(report)
    return {
        "text": text,
        "blocked": unsafe_report_content or contains_treatment_request(request.text),
    }


@app.post("/api/reset")
async def reset():
    return {"report": safe_report({})}


frontend_dir = ROOT / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="frontend")
