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

import edge_tts
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

app = FastAPI(title="PENO AI STUDIO PRO API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

VOICE_MAP = {
    "nilar_soft": ("my-MM-NilarNeural", "+8%", "-2Hz"),
    "thiha_soft": ("my-MM-ThihaNeural", "+8%", "-5Hz"),
    "nilar_normal": ("my-MM-NilarNeural", "+15%", "+0Hz"),
    "nilar_fast": ("my-MM-NilarNeural", "+28%", "+10Hz"),
    "thiha_normal": ("my-MM-ThihaNeural", "+15%", "+0Hz"),
    "thiha_deep": ("my-MM-ThihaNeural", "+5%", "-20Hz"),
    "kid": ("my-MM-NilarNeural", "+20%", "+28Hz"),
    "elder": ("my-MM-ThihaNeural", "-5%", "-30Hz"),
    "en_female": ("en-US-AvaNeural", "+0%", "+0Hz"),
    "en_male": ("en-US-AndrewNeural", "+0%", "+0Hz"),
    "th_female": ("th-TH-PremwadeeNeural", "+0%", "+0Hz"),
    "th_male": ("th-TH-NiwatNeural", "+0%", "+0Hz"),
    "zh_female": ("zh-CN-XiaoxiaoNeural", "+0%", "+0Hz"),
    "zh_male": ("zh-CN-YunxiNeural", "+0%", "+0Hz"),
    "ja_female": ("ja-JP-NanamiNeural", "+0%", "+0Hz"),
    "ja_male": ("ja-JP-KeitaNeural", "+0%", "+0Hz"),
    "ko_female": ("ko-KR-SunHiNeural", "+0%", "+0Hz"),
    "ko_male": ("ko-KR-InJoonNeural", "+0%", "+0Hz"),
}

LANG_NAMES = {
    "my": "Burmese (Myanmar)",
    "en": "English",
    "th": "Thai",
    "zh": "Chinese (Simplified)",
    "ja": "Japanese",
    "ko": "Korean",
    "ms": "Malay (Bahasa Melayu)",
    "id": "Indonesian (Bahasa Indonesia)",
    "vi": "Vietnamese",
    "hi": "Hindi",
    "km": "Khmer (Cambodian)",
    "lo": "Lao",
    "fil": "Filipino (Tagalog)",
    "ta": "Tamil",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "pt": "Portuguese",
    "ru": "Russian",
    "ar": "Arabic",
    "it": "Italian",
    "tr": "Turkish",
}

FONT_MAP = {
    "padauk_bold": "Padauk Bold",
    "padauk": "Padauk",
    "padauk_book": "Padauk Book",
    "padauk_book_bold": "Padauk Book Bold",
    "noto_sans": "Noto Sans Myanmar",
    "noto_sans_bold": "Noto Sans Myanmar Bold",
    "noto_serif": "Noto Serif Myanmar",
    "noto_serif_bold": "Noto Serif Myanmar Bold",
    "padauk_italic": "Padauk Bold Italic",
    "noto_sans_italic": "Noto Sans Myanmar Bold Italic",
}

ASPECT_MAP = {
    "9:16": (512, 896, 720, 1280, 460),
    "16:9": (896, 512, 1280, 720, 750),
    "1:1": (640, 640, 720, 720, 460),
}

UPLOADS = {}
PROJECTS = {}
JOBS = {}


class UploadInitReq(BaseModel):
    filename: str
    total_size: int = 0


class ImportUrlReq(BaseModel):
    url: str


class VideoSearchReq(BaseModel):
    query: str


class TranscriptReq(BaseModel):
    gemini_key: str
    language: str = "my"


class AnalyzeReq(BaseModel):
    gemini_key: str = ""
    openai_key: str = ""
    ai_provider: str = "gemini"
    mode: str = "recap"
    language: str = "my"
    script_text: str = ""


class VoicePreviewReq(BaseModel):
    voice: str = "nilar_soft"
    voice_pitch: float = 1.0
    voice_speed: float = 1.0
    text: str = "မင်္ဂလာပါ"
    elevenlabs_key: str = ""


class ExportReq(BaseModel):
    voice: str = "nilar_soft"
    voice_pitch: float = 1.0
    voice_speed: float = 1.0
    elevenlabs_key: str = ""
    use_custom_audio: bool = False
    use_voice_clone: bool = False
    sub_only: bool = False
    aspect_ratio: str = "9:16"
    quality: str = "720p"
    anti_copy: bool = True
    mirror: bool = True
    smart_cut: bool = False
    orig_audio: str = "mute"
    font_family: str = "padauk_bold"
    font_size: int = 22
    sub_color: str = "#FFFFFF"
    sub_bg: str = "#000000B8"
    brightness: float = 0.02
    contrast: float = 1.07
    saturation: float = 1.14
    blur_mode: str = "none"
    video_speed: float = 1.05
    sub_pos: str = "bottom"
    sub_x: float = 0.50
    sub_y: float = 0.78
    zoom: float = 1.0
    rotate: int = 0
    fade_io: bool = False
    blur_eraser: str = "none"
    blur_x: float = 0.50
    blur_y: float = 0.84
    blur_w: float = 0.75
    blur_h: float = 0.14
    trim_start: float = 0.0
    trim_end: float = 0.0
    logo_pos: str = "top_right"
    logo_x: float = 0.86
    logo_y: float = 0.12
    logo_size: int = 90
    watermark: str = ""
    lines: list[str] = []


class GenerateReq(BaseModel):
    prompt: str
    gemini_key: str = ""
    openai_key: str = ""
    ai_provider: str = "gemini"
    pollinations_key: str = ""
    voice: str = "nilar_soft"
    language: str = "my"
    aspect_ratio: str = "9:16"
    scene_count: int = 8
    font_family: str = "padauk_bold"
    font_size: int = 22
    watermark: str = ""


def cleanup_dir(path: str):
    shutil.rmtree(path, ignore_errors=True)


def get_duration(media_path: str) -> float:
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                media_path,
            ],
            text=True,
        ).strip()
        return max(round(float(out), 1), 1.0)
    except Exception:
        return 10.0


def parse_json_text(raw: str):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    return json.loads(cleaned)


def call_gemini(gemini_key: str, parts: list, json_mode: bool = True) -> str:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-3.5-flash-lite:generateContent?key={urllib.parse.quote(gemini_key.strip())}"
    )
    payload = {"contents": [{"parts": parts}]}
    if json_mode:
        payload["generationConfig"] = {"responseMimeType": "application/json"}
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Gemini API Error ({e.code}): {err_body[:300]}")


def call_openai_compat(api_key: str, prompt: str) -> str:
    key = api_key.strip()
    if key.startswith("gsk_"):
        url = "https://api.groq.com/openai/v1/chat/completions"
        model = "llama-3.3-70b-versatile"
    elif key.startswith("sk-or-"):
        url = "https://openrouter.ai/api/v1/chat/completions"
        model = "openai/gpt-4o-mini"
    else:
        url = "https://api.openai.com/v1/chat/completions"
        model = "gpt-4o-mini"

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"AI API Error ({e.code}): {err_body[:300]}")


def upload_to_gemini_files(gemini_key: str, file_path: str, mime_type: str = "video/mp4") -> str:
    key_q = urllib.parse.quote(gemini_key.strip())
    file_size = os.path.getsize(file_path)
    start_url = f"https://generativelanguage.googleapis.com/upload/v1beta/files?key={key_q}"
    start_req = urllib.request.Request(
        start_url,
        data=json.dumps({"file": {"display_name": "peno_video"}}).encode("utf-8"),
        headers={
            "X-Goog-Upload-Protocol": "resumable",
            "X-Goog-Upload-Command": "start",
            "X-Goog-Upload-Header-Content-Length": str(file_size),
            "X-Goog-Upload-Header-Content-Type": mime_type,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(start_req, timeout=60) as resp:
        upload_url = resp.headers.get("X-Goog-Upload-URL")
    if not upload_url:
        raise RuntimeError("Gemini File Upload URL မရပါ။")

    video_bytes = Path(file_path).read_bytes()
    up_req = urllib.request.Request(
        upload_url,
        data=video_bytes,
        headers={
            "Content-Length": str(file_size),
            "X-Goog-Upload-Offset": "0",
            "X-Goog-Upload-Command": "upload, finalize",
        },
        method="POST",
    )
    with urllib.request.urlopen(up_req, timeout=240) as resp:
        info = json.loads(resp.read().decode("utf-8"))
    file_obj = info.get("file", info)
    file_uri = file_obj["uri"]
    file_name = file_obj["name"]

    for _ in range(45):
        check_url = f"https://generativelanguage.googleapis.com/v1beta/{file_name}?key={key_q}"
        with urllib.request.urlopen(check_url, timeout=30) as resp:
            st_data = json.loads(resp.read().decode("utf-8"))
        state = st_data.get("state", "ACTIVE")
        if state == "ACTIVE":
            return file_uri
        if state == "FAILED":
            raise RuntimeError("Gemini က ဗီဒီယိုကို ဖတ်မရပါ။")
        time.sleep(2)
    raise RuntimeError("Gemini File processing အချိန်ကြာလွန်းနေပါသည်။")


def make_gemini_proxy(in_vid: str, out_proxy: str):
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            in_vid,
            "-vf",
            "scale=trunc(min(240\\,iw)/2)*2:-2",
            "-r",
            "2",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "36",
            "-threads",
            "0",
            "-c:a",
            "aac",
            "-b:a",
            "48k",
            out_proxy,
        ],
        check=True,
    )


def resolve_voice(voice_key: str, pitch_mult: float = 1.0, speed_mult: float = 1.0):
    if voice_key in VOICE_MAP:
        v_name, base_rate, base_pitch = VOICE_MAP[voice_key]
    elif "-" in voice_key:
        v_name, base_rate, base_pitch = voice_key, "+0%", "+0Hz"
    else:
        v_name, base_rate, base_pitch = VOICE_MAP["nilar_soft"]

    if abs(speed_mult - 1.0) > 0.01:
        pct = int(round((speed_mult - 1.0) * 100))
        rate_str = f"{pct:+d}%"
    else:
        rate_str = base_rate

    if abs(pitch_mult - 1.0) > 0.01:
        hz = int(round((pitch_mult - 1.0) * 100))
        pitch_str = f"{hz:+d}Hz"
    else:
        pitch_str = base_pitch

    return v_name, rate_str, pitch_str


async def synth_tts(text: str, voice_key: str, out_mp3: str, pitch_mult: float = 1.0, speed_mult: float = 1.0):
    v_name, rate_str, pitch_str = resolve_voice(voice_key, pitch_mult, speed_mult)
    comm = edge_tts.Communicate(text=text, voice=v_name, rate=rate_str, pitch=pitch_str)
    await comm.save(out_mp3)


def _elevenlabs_clone_and_tts_sync(
    api_key: str,
    sample_path: str | None,
    text: str,
    out_mp3: str,
    cached_voice_id: str | None = None,
) -> str:
    voice_id = cached_voice_id
    if not voice_id:
        if not sample_path or not os.path.exists(sample_path):
            raise RuntimeError("အသံနမူနာဖိုင် မတွေ့ပါ။")
        clean_mp3 = sample_path + "_clean.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-i", sample_path, "-t", "60", "-ac", "1", "-ar", "44100", "-b:a", "128k", clean_mp3],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        boundary = f"----PenoBoundary{uuid.uuid4().hex}"
        with open(clean_mp3, "rb") as sf:
            sample_bytes = sf.read()
        parts = [
            f'--{boundary}\r\nContent-Disposition: form-data; name="name"\r\n\r\nPenoUserVoice\r\n'.encode(),
            f'--{boundary}\r\nContent-Disposition: form-data; name="remove_background_noise"\r\n\r\ntrue\r\n'.encode(),
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="sample.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n'.encode()
            + sample_bytes
            + b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
        body = b"".join(parts)
        req_add = urllib.request.Request(
            "https://api.elevenlabs.io/v1/voices/add",
            data=body,
            headers={
                "xi-api-key": api_key,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req_add, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        voice_id = data.get("voice_id")
        if not voice_id:
            raise RuntimeError("ElevenLabs Voice Clone မအောင်မြင်ပါ။")

    for model_id in ("eleven_v3", "eleven_multilingual_v2"):
        payload = json.dumps({
            "text": text,
            "model_id": model_id,
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.8},
        }).encode("utf-8")
        req_tts = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
            data=payload,
            headers={
                "xi-api-key": api_key,
                "Content-Type": "application/json",
                "Accept": "audio/mpeg",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req_tts, timeout=90) as resp:
                with open(out_mp3, "wb") as out_f:
                    out_f.write(resp.read())
            return voice_id
        except urllib.error.HTTPError as he:
            if model_id == "eleven_v3" and he.code in (400, 422):
                continue
            err_body = he.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"ElevenLabs Error ({he.code}): {err_body[:180]}")
    return voice_id


def render_subtitle_png(
    text: str,
    out_png: str,
    width_pt: int = 440,
    font_family: str = "padauk_bold",
    font_size: int = 22,
    sub_color: str = "#FFFFFF",
    sub_bg: str = "#000000B8",
):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    font_desc = f"{FONT_MAP.get(font_family, 'Padauk Bold')} {max(12, min(40, font_size))}"
    bg_arg = "#00000000" if sub_bg == "none" else sub_bg
    markup = f'<span font_desc="{font_desc}" foreground="{sub_color}">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view",
            "--no-display",
            "--markup",
            f"--background={bg_arg}",
            "--margin=12",
            f"--width={width_pt}",
            "--align=center",
            "--output",
            out_png,
            "-t",
            markup,
        ],
        check=True,
    )


def render_watermark_png(text: str, out_png: str):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").strip()
    markup = f'<span font_desc="Padauk Bold 16" foreground="#FFFFFFCC">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view",
            "--no-display",
            "--markup",
            "--background=#00000066",
            "--margin=8",
            "--output",
            out_png,
            "-t",
            markup,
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
        headers = {"Authorization": f"Bearer {api_key.strip()}", "User-Agent": "PenoAIStudio/1.0"}
    else:
        url = f"https://image.pollinations.ai/prompt/{encoded}?width={w}&height={h}&nologo=true"
        headers = {"User-Agent": "PenoAIStudio/1.0"}

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=90) as resp:
        Path(out_img).write_bytes(resp.read())


@app.get("/")
def health_check():
    return {"status": "ok", "service": "PENO AI STUDIO PRO"}


@app.post("/recap_upload_init")
def recap_upload_init(req: UploadInitReq):
    upload_id = uuid.uuid4().hex[:12]
    workdir = tempfile.mkdtemp(prefix="peno_up_")
    UPLOADS[upload_id] = {
        "workdir": workdir,
        "path": os.path.join(workdir, "input.mp4"),
        "title": req.filename or "video.mp4",
    }
    return {"upload_id": upload_id}


@app.post("/recap_upload_chunk/{upload_id}")
async def recap_upload_chunk(upload_id: str, request: Request):
    up = UPLOADS.get(upload_id)
    if not up:
        raise HTTPException(status_code=404, detail="Upload ID မတွေ့ပါ။")
    with open(up["path"], "ab") as f:
        async for chunk in request.stream():
            f.write(chunk)
    return {"ok": True}


@app.post("/project_upload_commit/{upload_id}")
def project_upload_commit(upload_id: str):
    up = UPLOADS.pop(upload_id, None)
    if not up or not os.path.exists(up["path"]):
        raise HTTPException(status_code=404, detail="ဖိုင်မတွေ့ပါ။")
    pid = uuid.uuid4().hex[:12]
    dur = get_duration(up["path"])
    PROJECTS[pid] = {
        "workdir": up["workdir"],
        "video": up["path"],
        "title": up["title"],
        "duration": dur,
        "audio": None,
        "logo": None,
    }
    return {"project_id": pid, "title": up["title"], "duration": dur}


def fallback_scrape_video(url: str, out_vid: str) -> bool:
    headers = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
        "Accept-Language": "en-US,en;q=0.9",
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        html = resp.read().decode("utf-8", errors="ignore")
    patterns = [
        r'<meta[^>]+property=["\']og:video["\'][^>]+content=["\']([^"\']+)["\']',
        r'"masterUrl"\s*:\s*"([^"]+)"',
        r'"url"\s*:\s*"(https?:[^"]+\.mp4[^"]*)"',
        r'(https?://[^"\'\\s]+\.mp4[^"\'\\s]*)',
    ]
    for pat in patterns:
        m = re.search(pat, html)
        if m:
            vurl = m.group(1).replace("\\u002F", "/").replace("\\/", "/")
            vreq = urllib.request.Request(vurl, headers=headers)
            with urllib.request.urlopen(vreq, timeout=60) as vresp:
                data = vresp.read()
            if len(data) > 50_000:
                Path(out_vid).write_bytes(data)
                return True
    return False


@app.post("/project_import_url")
async def project_import_url(req: ImportUrlReq):
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="Video Link ထည့်ပေးပါ။")
    pid = uuid.uuid4().hex[:12]
    workdir = tempfile.mkdtemp(prefix="peno_url_")
    out_vid = os.path.join(workdir, "input.mp4")
    title = "Imported Video"
    try:
        cmd = [
            "yt-dlp",
            "--no-check-certificates",
            "--user-agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
            "-f", "best[ext=mp4]/mp4/best",
            "--max-filesize", "300M",
            "-o", out_vid,
            url,
        ]
        res = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)
        if res.returncode != 0 or not os.path.exists(out_vid):
            ok = await asyncio.to_thread(fallback_scrape_video, url, out_vid)
            if not ok:
                err_tail = (res.stderr or res.stdout or "").strip()[-180:]
                raise RuntimeError(f"ဒီ Link ကို တိုက်ရိုက်ဒေါင်းမရပါ (Login လိုအပ်တာ ဖြစ်နိုင်ပါတယ် — ဖုန်းထဲ Save ပြီး 📁 ဖိုင်ရွေးထည့်ပါ)။ {err_tail}")
        dur = get_duration(out_vid)
        PROJECTS[pid] = {
            "workdir": workdir,
            "video": out_vid,
            "title": title,
            "duration": dur,
            "audio": None,
            "logo": None,
        }
        return {"project_id": pid, "title": title, "duration": dur}
    except Exception as e:
        cleanup_dir(workdir)
        raise HTTPException(status_code=400, detail=f"Link မှ ဒေါင်းမရပါ: {str(e)}")


@app.post("/video_search")
async def video_search(req: VideoSearchReq):
    q = req.query.strip()
    if not q:
        raise HTTPException(status_code=400, detail="ရှာဖွေလိုသော စာသားထည့်ပါ။")
    try:
        out = await asyncio.to_thread(
            subprocess.check_output,
            ["yt-dlp", "--dump-json", "--flat-playlist", f"ytsearch10:{q}"],
            text=True,
        )
        results = []
        for line in out.strip().splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            vid_url = item.get("webpage_url") or item.get("url") or ""
            if vid_url and not vid_url.startswith("http"):
                vid_url = f"https://www.youtube.com/watch?v={vid_url}"
            results.append(
                {
                    "title": item.get("title", "Untitled"),
                    "channel": item.get("channel") or item.get("uploader") or "",
                    "duration": item.get("duration") or 0,
                    "thumb": item.get("thumbnail") or "",
                    "url": vid_url,
                }
            )
        return {"results": results}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Video Search Error: {str(e)}")


@app.get("/project_stream/{project_id}")
def project_stream(project_id: str):
    proj = PROJECTS.get(project_id)
    if not proj or not os.path.exists(proj["video"]):
        raise HTTPException(status_code=404, detail="Project ဗီဒီယို မတွေ့ပါ။")
    return FileResponse(proj["video"], media_type="video/mp4")


@app.post("/project_upload_audio/{project_id}")
async def project_upload_audio(project_id: str, file: UploadFile = File(...)):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ။")
    out_aud = os.path.join(proj["workdir"], "custom_audio" + Path(file.filename or ".mp3").suffix)
    with open(out_aud, "wb") as f:
        f.write(await file.read())
    proj["audio"] = out_aud
    return {"ok": True}


@app.post("/project_upload_voice_sample/{project_id}")
async def project_upload_voice_sample(project_id: str, file: UploadFile = File(...)):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ။")
    out_sample = os.path.join(proj["workdir"], "voice_sample" + (Path(file.filename or ".mp3").suffix or ".mp3"))
    with open(out_sample, "wb") as f:
        f.write(await file.read())
    proj["voice_sample"] = out_sample
    proj["cloned_voice_id"] = None
    return {"ok": True}


@app.post("/project_upload_logo/{project_id}")
async def project_upload_logo(project_id: str, file: UploadFile = File(...)):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ။")
    out_logo = os.path.join(proj["workdir"], "logo.png")
    with open(out_logo, "wb") as f:
        f.write(await file.read())
    proj["logo"] = out_logo
    return {"ok": True}


@app.post("/project_transcript/{project_id}")
async def project_transcript(project_id: str, req: TranscriptReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ။")
    if not req.gemini_key.strip():
        raise HTTPException(status_code=400, detail="Gemini Key ထည့်ပေးပါ။")
    lang_name = LANG_NAMES.get(req.language, "Burmese")
    proxy = os.path.join(proj["workdir"], "gemini_proxy.mp4")
    if not os.path.exists(proxy):
        await asyncio.to_thread(make_gemini_proxy, proj["video"], proxy)
    file_uri = await asyncio.to_thread(upload_to_gemini_files, req.gemini_key, proxy, "video/mp4")
    transcript = await asyncio.to_thread(
        call_gemini,
        req.gemini_key,
        [
            {"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}},
            {"text": "Transcribe and describe what happens in this video chronologically with timestamps."},
        ],
        False,
    )
    manual_prompt = (
        f"Write a natural engaging {lang_name} movie recap / subtitle script (separated by new lines, 1-2 sentences per line) "
        f"based on this video transcript:\n\n{transcript}"
    )
    return {"manual_prompt": manual_prompt}


async def run_analyze_job(job_id: str, proj: dict, req: AnalyzeReq):
    try:
        if req.script_text.strip():
            lines = [s.strip() for s in re.split(r"\n+", req.script_text.strip()) if s.strip()]
            JOBS[job_id]["lines"] = lines
            JOBS[job_id]["status"] = "done"
            JOBS[job_id]["message"] = f"✅ စာသား {len(lines)} ကြောင်း ထည့်သွင်းပြီးပါပြီ!"
            return

        lang_name = LANG_NAMES.get(req.language, "Burmese")
        dur = proj["duration"]
        seg_count = max(3, min(20, int(dur // 10) + 1))

        JOBS[job_id]["message"] = "⏳ ဗီဒီယိုကို AI ကြည့်ရှုနိုင်အောင် ပြင်ဆင်နေပါတယ်..."
        proxy = os.path.join(proj["workdir"], "gemini_proxy.mp4")
        if not os.path.exists(proxy):
            await asyncio.to_thread(make_gemini_proxy, proj["video"], proxy)

        style_desc = (
            f"natural engaging {lang_name} movie recap narration"
            if req.mode == "recap"
            else f"accurate {lang_name} subtitle translation matching the dialogue and action"
        )
        prompt = (
            f"Watch this entire {dur:.1f}s video and write {seg_count} {style_desc} lines in {lang_name}. "
            "Return JSON with key 'lines': a list of strings (each string 1-2 short sentences)."
        )

        JOBS[job_id]["message"] = f"🤖 {lang_name} ဖြင့် စာသားထုတ်နေပါတယ်..."
        if req.ai_provider == "openai" and req.openai_key.strip():
            raw = await asyncio.to_thread(call_openai_compat, req.openai_key, prompt)
        else:
            if not req.gemini_key.strip():
                raise RuntimeError("Gemini API Key ထည့်ပေးပါ။")
            file_uri = await asyncio.to_thread(upload_to_gemini_files, req.gemini_key, proxy, "video/mp4")
            raw = await asyncio.to_thread(
                call_gemini,
                req.gemini_key,
                [{"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}}, {"text": prompt}],
                True,
            )
        data = parse_json_text(raw)
        lines = []
        for item in data.get("lines", []):
            if isinstance(item, dict):
                t = item.get("text", "").strip()
            else:
                t = str(item).strip()
            if t:
                lines.append(t)
        if not lines:
            raise RuntimeError("စာသား ထုတ်မရပါ။")

        JOBS[job_id]["lines"] = lines
        JOBS[job_id]["status"] = "done"
        JOBS[job_id]["message"] = f"✅ {lang_name} စာသား {len(lines)} ကြောင်း ရပါပြီ!"
    except Exception as e:
        JOBS[job_id]["status"] = "error"
        JOBS[job_id]["message"] = f"❌ {str(e)}"


@app.post("/project_analyze_start/{project_id}")
async def project_analyze_start(project_id: str, req: AnalyzeReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ။")
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"status": "processing", "message": "⏳ စတင်နေပါတယ်...", "lines": []}
    asyncio.create_task(run_analyze_job(job_id, proj, req))
    return {"job_id": job_id}


@app.get("/analyze_status/{job_id}")
def analyze_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job မတွေ့ပါ။")
    return {"status": job["status"], "message": job["message"], "lines": job.get("lines", [])}


@app.post("/voice_preview")
async def voice_preview(req: VoicePreviewReq):
    workdir = tempfile.mkdtemp(prefix="peno_vp_")
    out_mp3 = os.path.join(workdir, "preview.mp3")
    try:
        await synth_tts(req.text or "မင်္ဂလာပါ", req.voice, out_mp3, req.voice_pitch, req.voice_speed)
        return FileResponse(out_mp3, media_type="audio/mpeg", background=BackgroundTask(cleanup_dir, workdir))
    except Exception as e:
        cleanup_dir(workdir)
        raise HTTPException(status_code=500, detail=str(e))


async def run_export_job(job_id: str, proj: dict, req: ExportReq):
    workdir = tempfile.mkdtemp(prefix="peno_exp_")
    try:
        in_vid = proj["video"]
        sub_png = os.path.join(workdir, "sub.png")
        has_sub = bool(req.lines)
        if has_sub:
            sub_text = "\n".join(req.lines[:3])
            width_pt = 680 if req.aspect_ratio == "16:9" else 440
            await asyncio.to_thread(
                render_subtitle_png,
                sub_text,
                sub_png,
                width_pt,
                req.font_family,
                req.font_size,
                req.sub_color,
                req.sub_bg,
            )

        audio_track = None
        if not req.sub_only:
            if req.use_custom_audio and proj.get("audio") and os.path.exists(proj["audio"]):
                audio_track = proj["audio"]
            elif req.use_voice_clone and proj.get("voice_sample") and os.path.exists(proj["voice_sample"]):
                ekey = (req.elevenlabs_key or "").strip()
                if not ekey:
                    raise RuntimeError("ကိုယ်ပိုင်အသံနမူနာ (Voice Clone) သုံးရန် ⚙️ Engine ထဲတွင် ElevenLabs API Key ထည့်ပေးပါ (သို့မဟုတ် အသံသွင်းပြီးသားဖိုင် တိုက်ရိုက်ထည့်သုံးနိုင်ပါသည်)။")
                if not req.lines:
                    raise RuntimeError("AI စကားပြောခိုင်းရန် စာသား (Lines) အရင်ထုတ်ပါ။")
                JOBS[job_id]["message"] = "🧬 ကိုယ်ပိုင်အသံနမူနာဖြင့် AI စကားပြော ဖန်တီးနေပါတယ်..."
                audio_track = os.path.join(workdir, "cloned_tts.mp3")
                vid = await asyncio.to_thread(
                    _elevenlabs_clone_and_tts_sync,
                    ekey,
                    proj["voice_sample"],
                    " ".join(req.lines),
                    audio_track,
                    proj.get("cloned_voice_id"),
                )
                proj["cloned_voice_id"] = vid
            elif req.lines:
                JOBS[job_id]["message"] = "🎙️ AI အသံ ဖန်တီးနေပါတယ်..."
                audio_track = os.path.join(workdir, "tts.mp3")
                await synth_tts(" ".join(req.lines), req.voice, audio_track, req.voice_pitch, req.voice_speed)

        JOBS[job_id]["message"] = "🎬 ဗီဒီယို Edit + Export ပြုလုပ်နေပါတယ်..."
        vf_parts = []
        if req.mirror:
            vf_parts.append("hflip")
        if req.rotate in (90, 180, 270):
            if req.rotate == 90:
                vf_parts.append("transpose=1")
            elif req.rotate == 180:
                vf_parts.append("transpose=1,transpose=1")
            elif req.rotate == 270:
                vf_parts.append("transpose=2")
        if req.zoom > 1.01:
            z = req.zoom
            vf_parts.append(f"crop=trunc(iw/{z}/2)*2:trunc(ih/{z}/2)*2")
        elif req.anti_copy:
            vf_parts.append("crop=trunc(iw*0.92/2)*2:trunc(ih*0.92/2)*2")
        if req.anti_copy or abs(req.brightness) > 0.005 or abs(req.contrast - 1.0) > 0.01 or abs(req.saturation - 1.0) > 0.01:
            vf_parts.append(f"eq=contrast={req.contrast}:saturation={req.saturation}:brightness={req.brightness}")
        if abs(req.video_speed - 1.0) > 0.01:
            vf_parts.append(f"setpts=PTS/{req.video_speed}")

        max_h = 480 if req.quality == "480p" else (1080 if req.quality == "1080p" else 720)
        if req.aspect_ratio == "9:16":
            w, h = (480, 854) if req.quality == "480p" else ((1080, 1920) if req.quality == "1080p" else (720, 1280))
            vf_parts.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
        elif req.aspect_ratio == "16:9":
            w, h = (854, 480) if req.quality == "480p" else ((1920, 1080) if req.quality == "1080p" else (1280, 720))
            vf_parts.append(f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2")
        elif req.aspect_ratio == "1:1":
            vf_parts.append(f"scale={max_h}:{max_h}:force_original_aspect_ratio=decrease,pad={max_h}:{max_h}:(ow-iw)/2:(oh-ih)/2")
        else:
            vf_parts.append(f"scale=trunc(min({max_h}\\,iw)/2)*2:-2")

        inputs = []
        if req.trim_start > 0:
            inputs += ["-ss", str(req.trim_start)]
        if req.trim_end > req.trim_start:
            inputs += ["-to", str(req.trim_end)]
        inputs += ["-i", in_vid]

        chain = f"[0:v]{','.join(vf_parts)}[base]"
        last_v = "[base]"
        in_idx = 1

        if has_sub:
            inputs += ["-i", sub_png]
            sx = max(0.05, min(0.95, req.sub_x))
            sy = max(0.05, min(0.95, req.sub_y))
            chain += f";{last_v}[{in_idx}:v]overlay=W*{sx}-w/2:H*{sy}-h/2[subv]"
            last_v = "[subv]"
            in_idx += 1

        if proj.get("logo") and os.path.exists(proj["logo"]):
            inputs += ["-i", proj["logo"]]
            lx = max(0.05, min(0.95, req.logo_x))
            ly = max(0.05, min(0.95, req.logo_y))
            chain += f";[{in_idx}:v]scale={req.logo_size}:-1[lg];{last_v}[lg]overlay=W*{lx}-w/2:H*{ly}-h/2[lgv]"
            last_v = "[lgv]"
            in_idx += 1

        if req.watermark.strip():
            wm_png = os.path.join(workdir, "wm.png")
            await asyncio.to_thread(render_watermark_png, req.watermark.strip(), wm_png)
            inputs += ["-i", wm_png]
            chain += f";{last_v}[{in_idx}:v]overlay=20:20[wmv]"
            last_v = "[wmv]"
            in_idx += 1

        map_args = ["-map", last_v]
        if req.sub_only or not audio_track:
            map_args += ["-map", "0:a?"]
        else:
            inputs += ["-i", audio_track]
            aud_i = in_idx
            if req.orig_audio == "low":
                chain += f";[0:a]volume=0.22[oa];[oa][{aud_i}:a]amix=inputs=2:duration=shortest[outa]"
                map_args += ["-map", "[outa]"]
            else:
                map_args += ["-map", f"{aud_i}:a"]

        out_mp4 = os.path.join(workdir, "peno_export.mp4")
        ff_cmd = [
            "ffmpeg",
            "-y",
            *inputs,
            "-filter_complex",
            chain,
            *map_args,
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "fastdecode",
            "-crf",
            "28",
            "-threads",
            "0",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            out_mp4,
        ]
        await asyncio.to_thread(subprocess.run, ff_cmd, check=True)
        JOBS[job_id]["status"] = "done"
        JOBS[job_id]["out_mp4"] = out_mp4
        JOBS[job_id]["workdir"] = workdir
        JOBS[job_id]["message"] = "✅ Export ပြီးပါပြီ!"
    except Exception as e:
        cleanup_dir(workdir)
        JOBS[job_id]["status"] = "error"
        JOBS[job_id]["message"] = f"❌ Error: {str(e)}"


@app.post("/project_export/{project_id}")
async def project_export(project_id: str, req: ExportReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ။")
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"status": "processing", "message": "⏳ Export စတင်နေပါတယ်...", "out_mp4": None}
    asyncio.create_task(run_export_job(job_id, proj, req))
    return {"job_id": job_id}


@app.get("/recap_status/{job_id}")
def recap_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job မတွေ့ပါ။")
    return {"status": job["status"], "message": job["message"]}


@app.get("/recap_download/{job_id}")
def recap_download(job_id: str):
    job = JOBS.get(job_id)
    if not job or not job.get("out_mp4") or not os.path.exists(job["out_mp4"]):
        raise HTTPException(status_code=404, detail="ဗီဒီယို ဖိုင်မရှိပါ။")
    return FileResponse(job["out_mp4"], media_type="video/mp4", filename="peno_recap_video.mp4")


async def run_generate_job(job_id: str, req: GenerateReq):
    workdir = tempfile.mkdtemp(prefix="peno_ai_")
    try:
        lang_name = LANG_NAMES.get(req.language, "Burmese")
        img_w, img_h, vid_w, vid_h, sub_pt = ASPECT_MAP.get(req.aspect_ratio, ASPECT_MAP["9:16"])
        prompt = (
            f"Create a {req.scene_count}-scene video script in {lang_name} for: '{req.prompt}'. "
            f"Return JSON with key 'scenes', a list of {req.scene_count} objects, each having "
            f"'narration' (1-2 engaging sentences in {lang_name}) and "
            "'image_prompt' (detailed cinematic English image prompt, no text)."
        )
        JOBS[job_id]["message"] = f"🤖 {lang_name} ဇာတ်ညွှန်း ရေးနေပါတယ်..."
        if req.ai_provider == "openai" and req.openai_key.strip():
            raw = await asyncio.to_thread(call_openai_compat, req.openai_key, prompt)
        else:
            raw = await asyncio.to_thread(call_gemini, req.gemini_key, [{"text": prompt}], True)
        scenes = parse_json_text(raw).get("scenes", [])[: req.scene_count]
        if not scenes:
            raise RuntimeError("Script ထုတ်မရပါ။")

        JOBS[job_id]["message"] = f"⚡ Scene {len(scenes)} ခုလုံးကို တပြိုင်နက်တည်း အမြန်ဖန်တီးနေပါတယ်..."

        async def build_scene(idx, sc):
            narration = (sc.get("narration") or sc.get("narration_my") or "").strip()
            img_prompt = (sc.get("image_prompt") or req.prompt).strip()
            if not narration:
                return None
            img_path = os.path.join(workdir, f"img_{idx}.jpg")
            mp3_path = os.path.join(workdir, f"aud_{idx}.mp3")
            sub_path = os.path.join(workdir, f"sub_{idx}.png")
            clip_path = os.path.join(workdir, f"clip_{idx}.mp4")

            await asyncio.gather(
                asyncio.to_thread(fetch_pollinations_image, img_prompt, img_path, img_w, img_h, req.pollinations_key),
                synth_tts(narration, req.voice, mp3_path),
                asyncio.to_thread(render_subtitle_png, narration, sub_path, sub_pt, req.font_family, req.font_size),
            )
            dur = get_duration(mp3_path)
            await asyncio.to_thread(
                subprocess.run,
                [
                    "ffmpeg",
                    "-y",
                    "-loop",
                    "1",
                    "-i",
                    img_path,
                    "-i",
                    sub_path,
                    "-i",
                    mp3_path,
                    "-filter_complex",
                    f"[0:v]scale={vid_w}:{vid_h}:force_original_aspect_ratio=increase,crop={vid_w}:{vid_h},setsar=1[bg];"
                    "[bg][1:v]overlay=(W-w)/2:H-h-40[outv]",
                    "-map",
                    "[outv]",
                    "-map",
                    "2:a",
                    "-t",
                    f"{dur:.2f}",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-crf",
                    "28",
                    "-threads",
                    "0",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-shortest",
                    clip_path,
                ],
                check=True,
            )
            return clip_path

        built = await asyncio.gather(*(build_scene(i, s) for i, s in enumerate(scenes)))
        clip_paths = [c for c in built if c]

        concat_txt = os.path.join(workdir, "concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as f:
            for cp in clip_paths:
                f.write(f"file '{cp}'\n")
        final_mp4 = os.path.join(workdir, "peno_ai_video.mp4")
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", final_mp4], check=True)
        JOBS[job_id]["status"] = "done"
        JOBS[job_id]["out_mp4"] = final_mp4
        JOBS[job_id]["workdir"] = workdir
        JOBS[job_id]["message"] = "✅ AI ဗီဒီယို ဖန်တီးပြီးပါပြီ!"
    except Exception as e:
        cleanup_dir(workdir)
        JOBS[job_id]["status"] = "error"
        JOBS[job_id]["message"] = f"❌ Error: {str(e)}"


@app.post("/generate_start")
async def generate_start(req: GenerateReq):
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {"status": "processing", "message": "⏳ AI ဗီဒီယို စတင်နေပါတယ်...", "out_mp4": None}
    asyncio.create_task(run_generate_job(job_id, req))
    return {"job_id": job_id}


@app.get("/generate_status/{job_id}")
def generate_status(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job မတွေ့ပါ။")
    return {"status": job["status"], "message": job["message"]}


@app.get("/generate_download/{job_id}")
def generate_download(job_id: str):
    job = JOBS.get(job_id)
    if not job or not job.get("out_mp4") or not os.path.exists(job["out_mp4"]):
        raise HTTPException(status_code=404, detail="ဗီဒီယို ဖိုင်မရှိပါ။")
    return FileResponse(job["out_mp4"], media_type="video/mp4", filename="peno_ai_video.mp4")
