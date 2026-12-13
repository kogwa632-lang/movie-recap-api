import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import List, Optional

import edge_tts
import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

app = FastAPI(title="PENO AI STUDIO API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

VOICE_MAP = {
    "nilar_normal": ("my-MM-NilarNeural", "+15%", "+0Hz"),
    "nilar_fast": ("my-MM-NilarNeural", "+28%", "+10Hz"),
    "thiha_normal": ("my-MM-ThihaNeural", "+15%", "+0Hz"),
    "thiha_deep": ("my-MM-ThihaNeural", "+5%", "-20Hz"),
    "kid": ("my-MM-NilarNeural", "+20%", "+28Hz"),
    "elder": ("my-MM-ThihaNeural", "-5%", "-30Hz"),
}

ASPECT_MAP = {
    "9:16": (512, 896, 720, 1280, 460),
    "16:9": (896, 512, 1280, 720, 750),
    "1:1": (640, 640, 720, 720, 460),
}

MAX_UPLOAD_BYTES = 500 * 1024 * 1024
RECAP_JOBS = {}
GEN_JOBS = {}
UPLOADS = {}
PROJECTS = {}


class GenerateReq(BaseModel):
    prompt: str
    gemini_key: str
    pollinations_key: str = ""
    voice: str = "thiha_normal"
    aspect_ratio: str = "9:16"
    scene_count: int = 8
    watermark: str = ""


class UploadInitReq(BaseModel):
    filename: str = "video.mp4"
    total_size: int = 0


class ImportUrlReq(BaseModel):
    url: str


class AnalyzeReq(BaseModel):
    gemini_key: str
    mode: str = "recap"


class ExportReq(BaseModel):
    voice: str = "nilar_fast"
    aspect_ratio: str = "9:16"
    anti_copy: bool = True
    mirror: bool = True
    smart_cut: bool = True
    orig_audio: str = "mute"
    watermark: str = ""
    lines: Optional[List[str]] = None


def cleanup_dir(path: str):
    if path:
        shutil.rmtree(path, ignore_errors=True)


def call_gemini(gemini_key: str, parts: list) -> str:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={urllib.parse.quote(gemini_key.strip())}"
    )
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=240) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=502, detail=f"Gemini API Error ({e.code}): {err_body[:300]}")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini Error: {str(e)}")


def upload_to_gemini_files(gemini_key: str, file_path: str, mime_type: str = "video/mp4") -> str:
    key_q = urllib.parse.quote(gemini_key.strip())
    file_size = os.path.getsize(file_path)
    start_url = f"https://generativelanguage.googleapis.com/upload/v1beta/files?key={key_q}"
    start_headers = {
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(file_size),
        "X-Goog-Upload-Header-Content-Type": mime_type,
        "Content-Type": "application/json",
    }
    start_resp = requests.post(
        start_url,
        json={"file": {"display_name": "recap_video"}},
        headers=start_headers,
        timeout=60,
    )
    start_resp.raise_for_status()
    upload_url = start_resp.headers.get("X-Goog-Upload-URL")
    if not upload_url:
        raise RuntimeError("Gemini File Upload URL မရပါ။")

    with open(file_path, "rb") as f:
        up_resp = requests.post(
            upload_url,
            data=f,
            headers={
                "Content-Length": str(file_size),
                "X-Goog-Upload-Offset": "0",
                "X-Goog-Upload-Command": "upload, finalize",
            },
            timeout=300,
        )
    up_resp.raise_for_status()
    info = up_resp.json()

    file_obj = info.get("file", info)
    file_uri = file_obj["uri"]
    file_name = file_obj["name"]

    for _ in range(60):
        check_url = f"https://generativelanguage.googleapis.com/v1beta/{file_name}?key={key_q}"
        st_resp = requests.get(check_url, timeout=30)
        st_resp.raise_for_status()
        st_data = st_resp.json()
        state = st_data.get("state", "ACTIVE")
        if state == "ACTIVE":
            return file_uri
        if state == "FAILED":
            raise RuntimeError("Gemini က ဗီဒီယိုကို ဖတ်မရပါ။")
        time.sleep(2)
    raise RuntimeError("Gemini File processing အချိန်ကြာလွန်းနေပါသည်။")


def parse_json_text(raw: str):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    return json.loads(cleaned)


async def synth_tts(text: str, voice_key: str, out_mp3: str):
    voice_name, rate, pitch = VOICE_MAP.get(voice_key, VOICE_MAP["thiha_normal"])
    comm = edge_tts.Communicate(text=text, voice=voice_name, rate=rate, pitch=pitch)
    await comm.save(out_mp3)


def get_duration(media_path: str) -> float:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", media_path,
        ],
        text=True,
    ).strip()
    return max(float(out), 1.0)


def has_audio_stream(media_path: str) -> bool:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "a",
            "-show_entries", "stream=index", "-of", "csv=p=0", media_path,
        ],
        text=True,
    ).strip()
    return bool(out)


def render_subtitle_png(text: str, out_png: str, width_pt: int = 460):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    markup = f'<span font_desc="Padauk Bold 22" foreground="#FFFFFF">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view", "--no-display", "--markup", "--background=#000000B8",
            "--margin=14", f"--width={width_pt}", "--align=center",
            "--output", out_png, "-t", markup,
        ],
        check=True,
    )


def render_watermark_png(text: str, out_png: str):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").strip()
    markup = f'<span font_desc="Padauk Bold 16" foreground="#FFFFFFCC">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view", "--no-display", "--markup", "--background=#00000066",
            "--margin=8", "--output", out_png, "-t", markup,
        ],
        check=True,
    )


def fetch_pollinations_image(prompt: str, out_img: str, w: int, h: int, api_key: str = ""):
    encoded = urllib.parse.quote(prompt)
    if api_key.strip():
        url = (
            f"https://gen.pollinations.ai/image/{encoded}"
            f"?model=black-forest-labs/flux.1-schnell&width={w}&height={h}&nologo=true"
        )
        headers = {"Authorization": f"Bearer {api_key.strip()}", "User-Agent": "PenoAIStudio/2.0"}
    else:
        url = f
