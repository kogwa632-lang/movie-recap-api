import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import edge_tts
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

app = FastAPI(title="PENO AI STUDIO PRO API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Peno-Clone-Mode"],
)

VOICE_MAP = {
    "peno_boy": ("my-MM-ThihaNeural", "+14%", "+6Hz"),
    "peno_girl": ("my-MM-NilarNeural", "+13%", "+4Hz"),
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
    "gem_zawzaw": ("my-MM-ThihaNeural", "+10%", "+0Hz"),
    "gem_kyawkyaw": ("my-MM-ThihaNeural", "+14%", "-8Hz"),
    "gem_aungaung": ("my-MM-ThihaNeural", "+18%", "+6Hz"),
    "gem_thura": ("my-MM-ThihaNeural", "+4%", "-16Hz"),
    "gem_minmin": ("my-MM-ThihaNeural", "+8%", "+4Hz"),
    "gem_yeye": ("my-MM-ThihaNeural", "+16%", "-4Hz"),
    "gem_khinkhin": ("my-MM-NilarNeural", "+10%", "+0Hz"),
    "gem_hninhnin": ("my-MM-NilarNeural", "+14%", "+6Hz"),
    "gem_susu": ("my-MM-NilarNeural", "+16%", "+10Hz"),
    "gem_thida": ("my-MM-NilarNeural", "+6%", "-6Hz"),
}

GEMINI_TTS_VOICES = {
    "peno_girl": "Leda",
    "peno_boy": "Puck",
    "gem_zawzaw": "Charon",
    "gem_kyawkyaw": "Fenrir",
    "gem_aungaung": "Puck",
    "gem_thura": "Orus",
    "gem_minmin": "Iapetus",
    "gem_yeye": "Alnilam",
    "gem_khinkhin": "Kore",
    "gem_hninhnin": "Aoede",
    "gem_susu": "Leda",
    "gem_thida": "Sulafat",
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
    "noto_serif_bold": ("Noto Serif Myanmar Bold", 1),
    "aj27": ("AJ 27", 1),
    "akkhayar_brush": ("Akkhayar Brush", 1),
    "myanmar_holiday": ("Myanmar Holiday", 1),
    "myanmar_yinmar": ("Myanmar Yinmar", 1),
    "myanmar_wazo": ("Myanmar Mobile", 1),
    "noto_sans_bold": ("Noto Sans Myanmar Bold", 1),
    "noto_sans_ui_bold": ("Noto Sans Myanmar UI Bold", 1),
    "phantee_hand": ("PT13_Phantee Hand Written", 1),
    "sabel": ("Choco cooky", 1),
    "cherry_unicode": ("Cherry Unicode", 1),
    "myanmar_black": ("MyanmarBlack", 1),
    "myanmar_square": ("MyanmarSquare", 1),
    "yoeyar_one": ("YoeYar-One", 1),
    "pyidaungsu": ("Pyidaungsu", 0),
    "akkhayar_space": ("Akkhayar Space", 1),
    "burmese_handwriting": ("Burmese Handwriting", 1),
    "sm10_mingalar": ("SM10_Mingalar", 1),
    "myanmar_headone": ("MyanmarHeadOne", 1),
    "sm08_antivirus": ("SM08_AntiVirus", 1),
    "ot_chiangmai": ("OTFree01_ChiangMai", 1),
    "tharlon": ("Tharlon, Noto Sans Myanmar", 0),
    "padauk_italic": ("Padauk Bold Italic", 2),
    "padauk_book_bold": ("Padauk Book Bold", 1),
    "padauk_bold": ("Padauk Bold", 0),
    "padauk": ("Padauk", 0),
    "padauk_book": ("Padauk Book", 1),
    "noto_sans": ("Noto Sans Myanmar", 0),
    "noto_serif": ("Noto Serif Myanmar", 0),
    "sans_default": ("Noto Sans Bold", 0),
}

LOCAL_FONTS_DIR = Path(__file__).resolve().parent / "fonts"
USER_FONT_FILES = {
    "aj27": ("AJ 27 Regular.ttf", "AJ 27"),
    "akkhayar_brush": ("AkkhayarBrush-Regular.ttf", "Akkhayar Brush"),
    "myanmar_holiday": ("MyanmarHoliday.ttf", "Myanmar Holiday"),
    "myanmar_yinmar": ("MyanmarYinmar.ttf", "Myanmar Yinmar"),
    "myanmar_wazo": ("MyanmarWazo.ttf", "Myanmar Mobile"),
    "noto_sans_bold": ("NotoSansMyanmar-Bold.ttf", "Noto Sans Myanmar Bold"),
    "noto_sans_ui_bold": ("NotoSansMyanmarUI-Bold.ttf", "Noto Sans Myanmar UI Bold"),
    "phantee_hand": ("Phantee Hand Written.ttf", "PT13_Phantee Hand Written"),
    "sabel": ("Sabel.ttf", "Choco cooky"),
}

CUSTOM_FONT_URLS = {
    "myanmar_tagu": "https://cdn.jsdelivr.net/gh/kokoye2007/fonts-myanmar@master/MyanmarTagu.ttf",
    "myanmar_waso": "https://cdn.jsdelivr.net/gh/kokoye2007/fonts-myanmar@master/MyanmarWaso.ttf",
    "myanmar_sabae": "https://cdn.jsdelivr.net/gh/kokoye2007/fonts-myanmar@master/MyanmarSabae.ttf",
    "myanmar_square_light": "https://cdn.jsdelivr.net/gh/kokoye2007/fonts-myanmar@master/MyanmarSquareLight.ttf",
    "myanmar_yinmar": "https://cdn.jsdelivr.net/gh/kokoye2007/fonts-myanmar@master/MyanmarYinmar.ttf",
    "myanmar_khyay": "https://cdn.jsdelivr.net/gh/kokoye2007/fonts-myanmar@master/MyanmarKhyay.ttf",
    "cherry_unicode": "https://raw.githubusercontent.com/AungMyoKyaw/Myanmar-Unicode-Fonts/master/CherryUnicode/Cherry_Unicode.ttf",
    "myanmar_black": "https://raw.githubusercontent.com/AungMyoKyaw/Myanmar-Unicode-Fonts/master/MyanmarBlack/MyanmarBlack.ttf",
    "myanmar_square": "https://raw.githubusercontent.com/AungMyoKyaw/Myanmar-Unicode-Fonts/master/MyanmarSquare/MyanmarSquare.ttf",
    "yoeyar_one": "https://raw.githubusercontent.com/AungMyoKyaw/Myanmar-Unicode-Fonts/master/YoeYarOne/YoeYar-One%20Regular.ttf",
    "akkhayar_space": "https://huggingface.co/amkyawdev/zero-onnx-myanmar/resolve/main/Akkhayar-Space-Regular.ttf",
    "akkhayar_brush": "https://cdn.jsdelivr.net/gh/zFont/main@main/Fonts/Language/Myanmar/2024/AkkhayarBrush-Regular.ttf",
    "myanmar_holiday": "https://cdn.jsdelivr.net/gh/zFont/main@main/Fonts/Language/Myanmar/Unicode/MyanmarHoliday.ttf",
    "burmese_handwriting": "https://cdn.jsdelivr.net/gh/zFont/main@main/Fonts/Language/Myanmar/Unicode/2023/Burmese-Handwriting.ttf",
    "sm10_mingalar": "https://cdn.jsdelivr.net/gh/zFont/main@main/Fonts/Language/Myanmar/2024/SM10_Mingalar-Regular.ttf",
    "myanmar_headone": "https://cdn.jsdelivr.net/gh/zFont/main@main/Fonts/Language/Myanmar/2024/MyanmarHeadOne.ttf",
    "sm08_antivirus": "https://cdn.jsdelivr.net/gh/zFont/main@main/Fonts/Language/Myanmar/2024/SM08_AntiVirus-Regular.ttf",
    "ot_chiangmai": "https://cdn.jsdelivr.net/gh/zFont/main@main/Fonts/Language/Myanmar/2024/OTFree01_ChiangMai-Regular.ttf",
}
_FONT_CACHE_DIR = Path.home() / ".local" / "share" / "fonts" / "peno_fonts"
_FONT_LOCK = threading.Lock()
_CUSTOM_FONT_FAMILIES: dict[str, str] = {}
_LOCAL_FONTS_SYNCED = False


def _sync_local_fonts() -> None:
    global _LOCAL_FONTS_SYNCED
    if _LOCAL_FONTS_SYNCED:
        return
    with _FONT_LOCK:
        if _LOCAL_FONTS_SYNCED:
            return
        if LOCAL_FONTS_DIR.exists():
            _FONT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            copied = False
            for ttf in LOCAL_FONTS_DIR.glob("*.ttf"):
                dst = _FONT_CACHE_DIR / ttf.name
                if not dst.exists() or dst.stat().st_size != ttf.stat().st_size:
                    shutil.copy2(ttf, dst)
                    copied = True
            if copied:
                subprocess.run(["fc-cache", "-f", str(_FONT_CACHE_DIR)], check=False, capture_output=True)
        _LOCAL_FONTS_SYNCED = True


def _ensure_custom_font(font_key: str) -> tuple[Path | None, str | None]:
    if font_key in USER_FONT_FILES:
        _sync_local_fonts()
        fname, default_fam = USER_FONT_FILES[font_key]
        local_p = LOCAL_FONTS_DIR / fname
        if local_p.exists():
            return local_p, default_fam
    url = CUSTOM_FONT_URLS.get(font_key)
    if not url:
        return None, None
    with _FONT_LOCK:
        _FONT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        ttf_path = _FONT_CACHE_DIR / f"{font_key}.ttf"
        if not ttf_path.exists() or ttf_path.stat().st_size < 5000:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=25) as resp:
                    ttf_path.write_bytes(resp.read())
                subprocess.run(["fc-cache", "-f", str(_FONT_CACHE_DIR)], check=False, capture_output=True)
            except Exception:
                return None, None
        fam = _CUSTOM_FONT_FAMILIES.get(font_key)
        if not fam and ttf_path.exists():
            try:
                res = subprocess.run(
                    ["fc-scan", "--format", "%{family[0]}", str(ttf_path)],
                    capture_output=True, text=True, check=False
                )
                fam = (res.stdout or "").strip().splitlines()[0].strip() if res.stdout else ""
                if fam:
                    _CUSTOM_FONT_FAMILIES[font_key] = fam
            except Exception:
                fam = ""
        return ttf_path, (fam or None)

ASPECT_MAP = {
    "9:16": (768, 1344, 1080, 1920, 560),
    "16:9": (1344, 768, 1920, 1080, 880),
    "1:1": (1024, 1024, 1080, 1080, 560),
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
    gemini_key: str = ""
    use_voice_clone: bool = False
    project_id: str = ""
    hf_clone_url: str = ""


class ExportReq(BaseModel):
    voice: str = "nilar_soft"
    voice_pitch: float = 1.0
    voice_speed: float = 1.0
    elevenlabs_key: str = ""
    gemini_key: str = ""
    hf_clone_url: str = ""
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
    font_family: str = "noto_serif_bold"
    font_size: int = 24
    show_subtitles: bool = True
    sub_color: str = "#FFFFFF"
    sub_bg: str = "#00000099"
    watermark: str = ""
    logo_b64: str = ""
    manual_script: str = ""


def cleanup_dir(path: str):
    if path:
        shutil.rmtree(path, ignore_errors=True)


def prune_stale_state(max_age_sec: int = 7200):
    now = time.time()
    for store in (UPLOADS, PROJECTS, JOBS):
        stale_keys = [k for k, v in list(store.items()) if now - v.get("created_at", now) > max_age_sec]
        for k in stale_keys:
            item = store.pop(k, None)
            if item and item.get("workdir"):
                cleanup_dir(item["workdir"])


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


def get_video_dimensions(media_path: str) -> tuple[int, int]:
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=s=x:p=0",
                media_path,
            ],
            text=True,
        ).strip()
        w_str, h_str = out.split("x")
        return max(2, int(w_str)), max(2, int(h_str))
    except Exception:
        return 1280, 720


def get_key(req_val: str, env_name: str) -> str:
    v = (req_val or "").strip()
    return v if v else os.environ.get(env_name, "").strip()


def parse_json_text(raw: str):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE)
    return json.loads(cleaned)


GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-3.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash-lite",
]


def call_gemini(gemini_key: str, parts: list, json_mode: bool = True) -> str:
    payload = {"contents": [{"parts": parts}]}
    if json_mode:
        payload["generationConfig"] = {"responseMimeType": "application/json", "maxOutputTokens": 16384}
    body_bytes = json.dumps(payload).encode("utf-8")
    key_q = urllib.parse.quote(gemini_key.strip())
    last_err = None
    fallback_models = list(GEMINI_MODELS)
    for extra_m in ("gemini-2.5-flash-lite", "gemini-2.0-flash", "gemini-1.5-flash"):
        if extra_m not in fallback_models:
            fallback_models.append(extra_m)
    for model_name in fallback_models:
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent?key={key_q}"
        )
        for attempt in range(2):
            req = urllib.request.Request(
                url,
                data=body_bytes,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=180) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return data["candidates"][0]["content"]["parts"][0]["text"]
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="ignore")
                last_err = f"Gemini API Error ({e.code}) [{model_name}]: {err_body[:240]}"
                if e.code in (429, 500, 502, 503, 504):
                    if attempt == 0:
                        time.sleep(1.5)
                        continue
                    break  # try next model
                if e.code == 404:
                    break  # try next model
                raise RuntimeError(last_err)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                last_err = f"Gemini Network/Timeout [{model_name}]: {e}"
                if attempt == 0:
                    time.sleep(1.2)
                    continue
                break
    raise RuntimeError(last_err or "Gemini API Error: no available model.")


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



def is_audio_only_project(proj: dict) -> bool:
    title = str(proj.get("title", "")).lower()
    path = str(proj.get("video", "")).lower()
    if title.endswith((".m4a", ".mp3", ".aac", ".wav", ".ogg", ".opus")) or path.endswith((".m4a", ".mp3", ".aac", ".wav", ".ogg", ".opus")):
        return True
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", proj["video"]],
            text=True,
            timeout=10,
        ).strip()
        return out == ""
    except Exception:
        return False


def get_audio_mime(proj: dict) -> str:
    t = (str(proj.get("title", "")) + " " + str(proj.get("video", ""))).lower()
    if ".mp3" in t: return "audio/mpeg"
    if ".wav" in t: return "audio/wav"
    if ".ogg" in t or ".opus" in t: return "audio/ogg"
    return "audio/mp4"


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

    for _ in range(90):
        check_url = f"https://generativelanguage.googleapis.com/v1beta/{file_name}?key={key_q}"
        with urllib.request.urlopen(check_url, timeout=30) as resp:
            st_data = json.loads(resp.read().decode("utf-8"))
        state = st_data.get("state", "ACTIVE")
        if state == "ACTIVE":
            return file_uri
        if state == "FAILED":
            raise RuntimeError("Gemini က ဗီဒီယိုကို ဖတ်မရပါ။")
        time.sleep(0.8)
    raise RuntimeError("Gemini File processing အချိန်ကြာလွန်းနေပါသည်။")


def make_gemini_proxy(in_vid: str, out_proxy: str):
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            in_vid,
            "-vf",
            "scale=trunc(min(240\\,iw)/2)*2:-2,format=yuv420p",
            "-r",
            "2",
            "-c:v",
            "libx264",
            "-profile:v",
            "baseline",
            "-level",
            "3.1",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            "-crf",
            "36",
            "-movflags",
            "+faststart",
            "-threads",
            "0",
            "-c:a",
            "aac",
            "-ac",
            "1",
            "-b:a",
            "32k",
            out_proxy,
        ],
        check=True,
    )


def extract_keyframe_parts(video_path: str, workdir: str, num_frames: int = 8):
    import base64
    dur = max(1.0, get_duration(video_path))
    parts = []
    for i in range(num_frames):
        ts = round((i + 0.5) * dur / num_frames, 2)
        jpg = os.path.join(workdir, f"kf_{i}.jpg")
        subprocess.run(
            [
                "ffmpeg", "-y", "-ss", str(ts), "-i", video_path,
                "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "5", jpg,
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if os.path.exists(jpg) and os.path.getsize(jpg) > 500:
            b64 = base64.b64encode(Path(jpg).read_bytes()).decode("ascii")
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": b64}})
    return parts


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


def get_peno_voice_id(voice_key: str) -> str:
    if voice_key == "peno_boy":
        return os.environ.get("PENO_BOY_VOICE_ID", "").strip()
    if voice_key == "peno_girl":
        return os.environ.get("PENO_GIRL_VOICE_ID", "").strip()
    return ""


def synth_elevenlabs_sync(text: str, api_key: str, out_mp3: str, voice_id: str = "") -> bool:
    if not api_key.strip():
        return False
    vid = (voice_id or "").strip() or "21m00Tcm4TlvDq8ikWAM"
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{vid}"
    for model_id in ("eleven_v3", "eleven_multilingual_v2"):
        payload = {
            "text": text,
            "model_id": model_id,
            "voice_settings": {"stability": 0.45, "similarity_boost": 0.80},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "xi-api-key": api_key.strip(),
                "Accept": "audio/mpeg",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            if len(data) > 500:
                Path(out_mp3).write_bytes(data)
                return True
        except urllib.error.HTTPError as he:
            if model_id == "eleven_v3" and he.code in (400, 422):
                continue
            return False
        except Exception:
            return False
    return False


VOICE_TIMBRE_FILTERS = {
    "peno_boy": "asetrate=24000*1.07,aresample=24000,atempo=0.9346,highpass=f=85,equalizer=f=175:t=q:w=1.2:g=3.0,equalizer=f=3200:t=q:w=1.5:g=3.4,acompressor=threshold=-18dB:ratio=2.5:attack=15:release=120",
    "peno_girl": "asetrate=24000*1.06,aresample=24000,atempo=0.9434,highpass=f=105,equalizer=f=250:t=q:w=1.2:g=2.0,equalizer=f=4200:t=q:w=1.4:g=3.2,acompressor=threshold=-18dB:ratio=2.2:attack=15:release=120",
    "gem_zawzaw": "asetrate=24000*0.94,aresample=24000,atempo=1.0638,equalizer=f=140:t=q:w=1.1:g=4.0,equalizer=f=2400:t=q:w=1.4:g=2.2,acompressor=threshold=-18dB:ratio=2.5:attack=15:release=120",
    "gem_kyawkyaw": "asetrate=24000*0.89,aresample=24000,atempo=1.1236,equalizer=f=110:t=q:w=1.0:g=4.5,equalizer=f=1800:t=q:w=1.3:g=2.5,acompressor=threshold=-16dB:ratio=2.8:attack=12:release=100",
    "gem_aungaung": "asetrate=24000*1.11,aresample=24000,atempo=0.9009,highpass=f=95,equalizer=f=3400:t=q:w=1.5:g=3.8,acompressor=threshold=-18dB:ratio=2.2:attack=15:release=120",
    "gem_thura": "asetrate=24000*0.84,aresample=24000,atempo=1.1905,equalizer=f=95:t=q:w=1.0:g=5.5,equalizer=f=2100:t=q:w=1.4:g=2.0,acompressor=threshold=-16dB:ratio=3.0:attack=10:release=110",
    "gem_minmin": "asetrate=24000*0.97,aresample=24000,atempo=1.0309,equalizer=f=200:t=q:w=1.2:g=2.5,equalizer=f=3000:t=q:w=1.4:g=-1.5,acompressor=threshold=-20dB:ratio=2.0:attack=20:release=140",
    "gem_yeye": "asetrate=24000*1.09,aresample=24000,atempo=0.9174,equalizer=f=2800:t=q:w=1.3:g=4.2,acompressor=threshold=-16dB:ratio=2.6:attack=12:release=100",
    "gem_khinkhin": "asetrate=24000*0.95,aresample=24000,atempo=1.0526,equalizer=f=220:t=q:w=1.2:g=2.5,equalizer=f=3500:t=q:w=1.4:g=2.0,acompressor=threshold=-18dB:ratio=2.2:attack=15:release=120",
    "gem_hninhnin": "asetrate=24000*1.08,aresample=24000,atempo=0.9259,highpass=f=115,equalizer=f=4500:t=q:w=1.5:g=3.5,acompressor=threshold=-18dB:ratio=2.2:attack=15:release=120",
    "gem_susu": "asetrate=24000*1.14,aresample=24000,atempo=0.8772,highpass=f=120,equalizer=f=4800:t=q:w=1.4:g=4.0,acompressor=threshold=-18dB:ratio=2.2:attack=15:release=120",
    "gem_thida": "asetrate=24000*0.91,aresample=24000,atempo=1.0989,equalizer=f=180:t=q:w=1.1:g=3.5,equalizer=f=2800:t=q:w=1.4:g=-1.5,acompressor=threshold=-18dB:ratio=2.2:attack=18:release=130",
}


def apply_peno_vocal_master(in_mp3: str, out_mp3: str, voice_key: str):
    af = VOICE_TIMBRE_FILTERS.get(
        voice_key,
        "acompressor=threshold=-18dB:ratio=2.0:attack=20:release=120",
    )
    subprocess.run(
        ["ffmpeg", "-y", "-i", in_mp3, "-af", af, "-c:a", "libmp3lame", "-b:a", "128k", out_mp3],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True
    )


def synth_gemini_tts_sync(
    text: str,
    gemini_voice: str,
    api_key: str,
    out_mp3: str,
    pitch_mult: float = 1.0,
    speed_mult: float = 1.0,
) -> bool:
    if not api_key or not api_key.strip() or not text.strip():
        return False
    import base64
    raw_pcm = out_mp3 + "_gem.pcm"
    for model_id in ("gemini-2.5-flash-preview-tts", "gemini-2.5-flash-tts"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={api_key.strip()}"
        payload = {
            "contents": [{"parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": gemini_voice}
                    }
                },
            },
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            parts = body.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            b64 = ""
            for pt in parts:
                idata = pt.get("inlineData") or pt.get("inline_data") or {}
                if idata.get("data"):
                    b64 = idata["data"]
                    break
            if not b64:
                continue
            pcm_bytes = base64.b64decode(b64)
            if len(pcm_bytes) < 500:
                continue
            Path(raw_pcm).write_bytes(pcm_bytes)
            af_parts = []
            pm = max(0.75, min(1.35, float(pitch_mult or 1.0)))
            sm = max(0.75, min(1.50, float(speed_mult or 1.0)))
            if abs(pm - 1.0) > 0.01:
                tempo_comp = max(0.5, min(2.0, sm / pm))
                af_parts.append(f"asetrate=24000*{pm:.4f},aresample=24000,atempo={tempo_comp:.4f}")
            elif abs(sm - 1.0) > 0.01:
                af_parts.append(f"atempo={sm:.4f}")
            cmd = ["ffmpeg", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", raw_pcm]
            if af_parts:
                cmd += ["-af", ",".join(af_parts)]
            cmd += ["-c:a", "libmp3lame", "-b:a", "128k", out_mp3]
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            if os.path.exists(raw_pcm):
                os.remove(raw_pcm)
            return os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 500
        except Exception:
            if os.path.exists(raw_pcm):
                try: os.remove(raw_pcm)
                except Exception: pass
            continue
    return False



MY_TTS_PRONUNCIATION_MAP = [
    ("သီတင်း", "သတင်း"),
    ("သေနတ်", "သနတ်"),
    ("စာရင်း", "စရင်း"),
    ("အဓိပ္ပာယ်", "အဓိပ်ပါယ်"),
    ("ပုဂ္ဂိုလ်", "ပုဂ္ဂို"),
    ("ပြဿနာ", "ပြတ်သနာ"),
    ("အန္တရာယ်", "အန်တရာယ်"),
    ("တိရစ္ဆာန်", "တရိတ်ဆန်"),
    ("တနင်္ဂနွေ", "တနင်းဂနွေ"),
    ("တနင်္လာ", "တနင်းလာ"),
    ("အင်္ဂါ", "အင်ဂါ"),
    ("ဗုဒ္ဓဟူး", "ဗုတ်ဒဟူး"),
    ("ကြာသပတေး", "ကြာသာပတေး"),
    ("ပဋိပက္ခ", "ပတိပက်ခ"),
    ("သန္နိဋ္ဌာန်", "သန်နိတ်ထန်"),
    ("၎င်း", "လည်းကောင်း"),
    ("၍", "ရွေ့"),
    ("၌", "နိုက်"),
    ("၏", "အိ"),
]


def normalize_myanmar_for_tts(text: str) -> str:
    """Convert common written-form Myanmar words to natural spoken pronunciation
    ONLY for TTS synthesis, leaving on-screen subtitle spelling untouched."""
    if not text or not any("\u1000" <= ch <= "\u109F" for ch in text):
        return text
    out = text
    for written, spoken in MY_TTS_PRONUNCIATION_MAP:
        if written in out:
            out = out.replace(written, spoken)
    # Soften stray sentence-final literary verb endings for spoken flow
    out = out.replace("ဖြစ်သည်။", "ဖြစ်တယ်။")
    out = out.replace("ဟုတ်ပါသည်။", "ဟုတ်ပါတယ်။")
    return out


_TTS_CACHE_DIR = Path("/tmp/peno_tts_cache")

def _tts_cache_path(text: str, voice_key: str, pitch_mult: float, speed_mult: float) -> Path:
    import hashlib
    _TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = f"{voice_key}|{pitch_mult:.2f}|{speed_mult:.2f}|{text}"
    h = hashlib.sha1(key.encode("utf-8")).hexdigest()
    return _TTS_CACHE_DIR / f"{h}.mp3"

def _calc_voice_match_params(sample_path: str) -> tuple[str, float]:
    """Match uploaded voice sample pitch (F0 Hz) to nearest Myanmar neural voice without external paid servers."""
    try:
        f0 = float(detect_voice_f0(sample_path))
    except Exception:
        f0 = 155.0
    if f0 < 165.0:
        base_voice = "thiha_normal"
        ref_base = 122.0
    else:
        base_voice = "nilar_normal"
        ref_base = 212.0
    ratio = f0 / ref_base if ref_base > 0 else 1.0
    pitch_mult = max(0.78, min(1.28, round(ratio, 2)))
    return base_voice, pitch_mult

async def synth_tts(
    text: str,
    voice_key: str,
    out_mp3: str,
    pitch_mult: float = 1.0,
    speed_mult: float = 1.0,
    elevenlabs_key: str = "",
    gemini_key: str = "",
):
    text = normalize_myanmar_for_tts(text)
    if not text.strip():
        return
    ekey = get_key(elevenlabs_key, "ELEVENLABS_API_KEY")
    custom_vid = get_peno_voice_id(voice_key)
    cache_p = None
    if not (ekey and custom_vid):
        cache_p = _tts_cache_path(text, voice_key, pitch_mult, speed_mult)
        if cache_p.exists() and cache_p.stat().st_size > 256:
            shutil.copy2(str(cache_p), out_mp3)
            return
    if ekey and custom_vid:
        ok = await asyncio.to_thread(synth_elevenlabs_sync, text, ekey, out_mp3, custom_vid)
        if ok:
            return
    gkey = get_key(gemini_key, "GEMINI_API_KEY")
    gem_voice = GEMINI_TTS_VOICES.get(voice_key)
    if gkey and gem_voice:
        ok = await asyncio.to_thread(synth_gemini_tts_sync, text, gem_voice, gkey, out_mp3, pitch_mult, speed_mult)
        if ok:
            if cache_p is not None and os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 256:
                try: shutil.copy2(out_mp3, str(cache_p))
                except Exception: pass
            return
    v_name, rate_str, pitch_str = resolve_voice(voice_key, pitch_mult, speed_mult)
    needs_fx = voice_key in VOICE_TIMBRE_FILTERS
    raw_mp3 = out_mp3 + "_raw.mp3" if needs_fx else out_mp3
    last_err = None
    for attempt in range(2):
        try:
            comm = edge_tts.Communicate(text=text, voice=v_name, rate=rate_str, pitch=pitch_str)
            await asyncio.wait_for(comm.save(raw_mp3), timeout=25)
            if os.path.exists(raw_mp3) and os.path.getsize(raw_mp3) > 200:
                last_err = None
                break
        except Exception as e:
            last_err = e
            await asyncio.sleep(0.6)
    if last_err is not None and (not os.path.exists(raw_mp3) or os.path.getsize(raw_mp3) <= 200):
        raise last_err
    if needs_fx:
        await asyncio.to_thread(apply_peno_vocal_master, raw_mp3, out_mp3, voice_key)
        if os.path.exists(raw_mp3):
            os.remove(raw_mp3)
    if cache_p is not None and os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 256:
        try: shutil.copy2(out_mp3, str(cache_p))
        except Exception: pass


async def synth_tts_parallel(
    lines: list[str],
    voice_key: str,
    out_mp3: str,
    workdir: str,
    pitch_mult: float = 1.0,
    speed_mult: float = 1.0,
    elevenlabs_key: str = "",
    gemini_key: str = "",
):
    clean = [ln.strip() for ln in lines if ln.strip()]
    ekey = get_key(elevenlabs_key, "ELEVENLABS_API_KEY")
    gkey = get_key(gemini_key, "GEMINI_API_KEY")
    if len(clean) <= 1 or (ekey and get_peno_voice_id(voice_key)):
        await synth_tts(" ".join(clean), voice_key, out_mp3, pitch_mult, speed_mult, ekey, gkey)
        return
    # Batch lines into fast chunks to slash WebSocket/API roundtrips
    chunks = []
    if gkey and voice_key in GEMINI_TTS_VOICES and len(clean) > 4:
        chunk_size = max(2, (len(clean) + 3) // 4)
        chunks = [" ".join(clean[i:i + chunk_size]) for i in range(0, len(clean), chunk_size)]
    elif len(clean) > 6:
        buf, buf_len = [], 0
        for ln in clean:
            if buf and (buf_len + len(ln) > 420 or len(buf) >= 4):
                chunks.append(" ".join(buf))
                buf, buf_len = [], 0
            buf.append(ln)
            buf_len += len(ln) + 1
        if buf:
            chunks.append(" ".join(buf))
    else:
        chunks = clean
    part_paths = [os.path.join(workdir, f"tts_p{i}.mp3") for i in range(len(chunks))]
    sem = asyncio.Semaphore(3 if (gkey and voice_key in GEMINI_TTS_VOICES) else 12)
    async def _run_part(txt, p_path):
        async with sem:
            await synth_tts(txt, voice_key, p_path, pitch_mult, speed_mult, "", gkey)
    await asyncio.gather(*(_run_part(txt, p_path) for txt, p_path in zip(chunks, part_paths)))
    concat_f = os.path.join(workdir, "tts_concat.txt")
    with open(concat_f, "w", encoding="utf-8") as cf:
        for p_path in part_paths:
            if os.path.exists(p_path) and os.path.getsize(p_path) > 0:
                cf.write(f"file '{p_path}'\n")
    await asyncio.to_thread(
        subprocess.run,
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_f, "-c", "copy", out_mp3],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True
    )



def detect_voice_f0(sample_path: str) -> float:
    import struct, wave
    wav_path = sample_path + "_f0.wav"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-i", sample_path, "-t", "6", "-ac", "1", "-ar", "8000", "-vn", wav_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        with wave.open(wav_path, "rb") as wf:
            raw = wf.readframes(wf.getnframes())
        if len(raw) < 800:
            return 150.0
        samples = struct.unpack(f"<{len(raw) // 2}h", raw)
        sr = 8000
        frame_len = 400
        min_lag = sr // 320
        max_lag = sr // 75
        pitches = []
        for start in range(0, len(samples) - frame_len, frame_len):
            frame = samples[start : start + frame_len]
            energy = sum(x * x for x in frame) / frame_len
            if energy < 200000:
                continue
            best_lag, best_corr = 0, -1.0
            for lag in range(min_lag, max_lag + 1):
                corr = sum(frame[i] * frame[i + lag] for i in range(frame_len - lag))
                if corr > best_corr:
                    best_corr = corr
                    best_lag = lag
            if best_lag > 0 and best_corr > 0:
                pitches.append(sr / best_lag)
        if not pitches:
            return 150.0
        pitches.sort()
        return round(pitches[len(pitches) // 2], 1)
    except Exception:
        return 150.0
    finally:
        if os.path.exists(wav_path):
            os.remove(wav_path)


def _hf_openvoice_clone_sync(
    hf_url: str,
    sample_path: str,
    text: str,
    out_mp3: str,
    base_voice: str = "my-MM-NilarNeural",
) -> bool:
    base = hf_url.strip().rstrip("/")
    if not base:
        return False
    boundary = f"----PenoHF{uuid.uuid4().hex}"
    sample_bytes = Path(sample_path).read_bytes()
    fname = Path(sample_path).name or "sample.wav"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="text"\r\n\r\n{text}\r\n'.encode("utf-8"),
        f'--{boundary}\r\nContent-Disposition: form-data; name="base_voice"\r\n\r\n{base_voice}\r\n'.encode("utf-8"),
        f'--{boundary}\r\nContent-Disposition: form-data; name="sample"; filename="{fname}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode("utf-8")
        + sample_bytes
        + b"\r\n",
        f"--{boundary}--\r\n".encode("utf-8"),
    ]
    req = urllib.request.Request(
        f"{base}/clone",
        data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = resp.read()
    if len(data) > 500:
        Path(out_mp3).write_bytes(data)
        return True
    return False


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
    font_size: int = 16,
    sub_color: str = "#FFFFFF",
    sub_bg: str = "#00000088",
):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    font_name, spacing = FONT_MAP.get(font_family, ("Noto Serif Myanmar Bold", 1))
    if font_family in USER_FONT_FILES or font_family in CUSTOM_FONT_URLS:
        _, detected_fam = _ensure_custom_font(font_family)
        if detected_fam:
            font_name = detected_fam
    font_desc = f"{font_name} {max(10, min(32, font_size))}"
    bg_arg = "#00000000" if sub_bg == "none" else sub_bg
    ls_attr = f' letter_spacing="{spacing * 1024}"' if spacing else ""
    markup = f'<span font_desc="{font_desc}" foreground="{sub_color}"{ls_attr}>{safe_text}</span>'
    subprocess.run(
        [
            "pango-view",
            "--no-display",
            "--markup",
            f"--background={bg_arg}",
            "--margin=5",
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
    markup = f'<span font_desc="Padauk Bold 16" foreground="#FFFFFFC8">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view",
            "--no-display",
            "--markup",
            "--background=transparent",
            "--margin=4",
            "--output",
            out_png,
            "-t",
            markup,
        ],
        check=True,
    )
    # Add soft transparent drop-shadow (no background box) for readability on bright scenes
    try:
        from PIL import Image, ImageFilter
        fg = Image.open(out_png).convert("RGBA")
        w, h = fg.size
        alpha = fg.split()[3]
        shadow = Image.new("RGBA", (w, h), (0, 0, 0, 185))
        shadow.putalpha(alpha)
        shadow = shadow.filter(ImageFilter.GaussianBlur(radius=2))
        canvas = Image.new("RGBA", (w + 6, h + 6), (0, 0, 0, 0))
        canvas.alpha_composite(shadow, (3, 3))
        canvas.alpha_composite(fg, (2, 2))
        canvas.save(out_png)
    except Exception:
        pass


def fetch_pollinations_image(prompt: str, out_img: str, w: int, h: int, api_key: str = ""):
    sharp_prompt = f"{prompt}, ultra sharp, 4k uhd, crisp focus, high detail, cinematic lighting, no blur"
    encoded = urllib.parse.quote(sharp_prompt)
    seed = abs(hash(prompt)) % 999999 + 1
    if api_key.strip():
        url = (
            f"https://gen.pollinations.ai/image/{encoded}"
            f"?model=black-forest-labs/flux.1-schnell&width={w}&height={h}&seed={seed}&enhance=true&nologo=true"
        )
        headers = {"Authorization": f"Bearer {api_key.strip()}", "User-Agent": "PenoAIStudio/1.0"}
    else:
        url = (
            f"https://image.pollinations.ai/prompt/{encoded}"
            f"?model=flux&width={w}&height={h}&seed={seed}&enhance=true&nologo=true"
        )
        headers = {"User-Agent": "PenoAIStudio/1.0"}

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = resp.read()
        if not data or len(data) < 1024:
            raise RuntimeError("AI image download failed or empty")
        Path(out_img).write_bytes(data)


@app.get("/app", response_class=HTMLResponse)
@app.get("/ui", response_class=HTMLResponse)
def serve_web_app():
    idx = Path(__file__).parent / "index.html"
    if not idx.exists():
        return HTMLResponse("<h3>index.html not found</h3>", status_code=404)
    return HTMLResponse(
        content=idx.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store"},
    )




@app.get("/api/sub_preview_png")
async def get_sub_preview_png(
    text: str = "စာတန်းထိုး နမူနာ",
    font_family: str = "noto_serif_bold",
    font_size: int = 20,
    sub_color: str = "#FACC15",
    sub_bg: str = "#000000B8",
):
    workdir = tempfile.mkdtemp(prefix="peno_subp_")
    out_png = os.path.join(workdir, "sub.png")
    try:
        await asyncio.to_thread(
            render_subtitle_png,
            text[:120],
            out_png,
            400,
            font_family,
            max(12, min(30, font_size)),
            sub_color,
            sub_bg,
        )
        return FileResponse(
            out_png,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=300"},
            background=BackgroundTask(cleanup_dir, workdir),
        )
    except Exception as e:
        cleanup_dir(workdir)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/fonts/{font_key}.ttf")
async def get_custom_font(font_key: str):
    if font_key not in USER_FONT_FILES and font_key not in CUSTOM_FONT_URLS:
        raise HTTPException(status_code=404, detail="Font not found")
    ttf_path, _ = await asyncio.to_thread(_ensure_custom_font, font_key)
    if not ttf_path or not ttf_path.exists():
        raise HTTPException(status_code=502, detail="Font download failed")
    return FileResponse(
        str(ttf_path),
        media_type="font/ttf",
        headers={"Cache-Control": "public, max-age=86400"},
    )

@app.get("/")
def health_check():
    prune_stale_state()
    return {
        "status": "ok",
        "service": "PENO AI STUDIO PRO",
        "version": "6.3",
        "server_keys": {
            "gemini": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
            "openai": bool(os.environ.get("OPENAI_API_KEY", "").strip()),
            "elevenlabs": bool(os.environ.get("ELEVENLABS_API_KEY", "").strip()),
        },
    }


@app.post("/recap_upload_init")
def recap_upload_init(req: UploadInitReq):
    prune_stale_state()
    upload_id = uuid.uuid4().hex[:12]
    workdir = tempfile.mkdtemp(prefix="peno_up_")
    UPLOADS[upload_id] = {
        "workdir": workdir,
        "path": os.path.join(workdir, "input.mp4"),
        "title": req.filename or "video.mp4",
        "created_at": time.time(),
    }
    return {"upload_id": upload_id}


@app.post("/recap_upload_chunk/{upload_id}")
async def recap_upload_chunk(upload_id: str, request: Request, offset: int | None = None):
    up = UPLOADS.get(upload_id)
    if not up:
        raise HTTPException(status_code=404, detail="Upload ID မတွေ့ပါ။")
    path = up["path"]
    if offset is not None and offset >= 0:
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            pos = offset
            async for chunk in request.stream():
                if not chunk:
                    continue
                if hasattr(os, "pwrite"):
                    written = os.pwrite(fd, chunk, pos)
                    pos += written
                else:
                    os.lseek(fd, pos, os.SEEK_SET)
                    written = os.write(fd, chunk)
                    pos += written
            return {"ok": True, "end": pos}
        finally:
            os.close(fd)
    with open(path, "ab", buffering=1024 * 1024) as f:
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
        "created_at": time.time(),
    }
    return {"project_id": pid, "title": up["title"], "duration": dur}


def fallback_scrape_video(url: str, out_vid: str) -> bool:
    headers = {
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
        "Accept-Language": "en-US,en;q=0.9",
    }
    # 1. Try Cobalt public API fallback (bypasses Render IP 429 on YouTube/TikTok/FB/IG)
    try:
        cb_req = urllib.request.Request(
            "https://api.cobalt.tools/",
            data=json.dumps({"url": url, "videoQuality": "720"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": headers["User-Agent"]},
            method="POST",
        )
        with urllib.request.urlopen(cb_req, timeout=20) as cb_resp:
            cb_data = json.loads(cb_resp.read().decode("utf-8", errors="ignore"))
            dl_url = cb_data.get("url") or ""
            if dl_url.startswith("http"):
                vreq = urllib.request.Request(dl_url, headers=headers)
                with urllib.request.urlopen(vreq, timeout=60) as vresp:
                    data = vresp.read()
                if len(data) > 50_000:
                    Path(out_vid).write_bytes(data)
                    return True
    except Exception:
        pass

    # 2. Try HTML og:video / mp4 scrape safely
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=25) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        patterns = [
            r'<meta[^>]+property=["\']og:video["\'][^>]+content=["\']([^"\']+)["\']',
            r'"masterUrl"\s*:\s*"([^"]+)"',
            r'"url"\s*:\s*"(https?:[^"]+\.mp4[^"]*)"',
            r'(https?://[^"\'\s]+\.mp4[^"\'\s]*)',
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
    except Exception:
        pass
    return False


@app.post("/project_import_url")
async def project_import_url(req: ImportUrlReq):
    prune_stale_state()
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
            "--no-playlist",
            "--no-warnings",
            "--geo-bypass",
            "--extractor-args", "youtube:player_client=android_vr,ios,mweb",
            "-f", "best[ext=mp4][height<=720]/best[ext=mp4]/bestaudio[ext=m4a]/best",
            "--max-filesize", "300M",
            "--print", "after_move:title",
            "-o", out_vid,
            url,
        ]
        res = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            title = res.stdout.strip().splitlines()[-1][:80] or title
        if res.returncode != 0 or not os.path.exists(out_vid):
            ok = await asyncio.to_thread(fallback_scrape_video, url, out_vid)
            if not ok:
                err_tail = (res.stderr or res.stdout or "").strip()[-180:]
                if "429" in err_tail or "Too Many Requests" in err_tail or "Sign in" in err_tail:
                    raise RuntimeError("YouTube မှ Cloud Server IP ကို ခေတ္တကန့်သတ်ထားပါတယ် (429) — ဗီဒီယိုကို ဖုန်းထဲ Save ပြီး 📁 ဖိုင်ရွေးထည့်ပေးပါ။")
                raise RuntimeError(f"ဒီ Link ကို တိုက်ရိုက်ဒေါင်းမရပါ (ဖုန်းထဲ Save ပြီး 📁 ဖိုင်ရွေးထည့်ပါ)။ {err_tail}")
        dur = get_duration(out_vid)
        PROJECTS[pid] = {
            "workdir": workdir,
            "video": out_vid,
            "title": title,
            "duration": dur,
            "audio": None,
            "logo": None,
            "created_at": time.time(),
        }
        return {"project_id": pid, "title": title, "duration": dur}
    except Exception as e:
        is_yt = ("youtube.com/" in url.lower()) or ("youtu.be/" in url.lower())
        if is_yt:
            # Normalize to watch?v= URL for Gemini direct video analysis (no download needed!)
            m_yt = re.search(r"(?:youtu\.be/|v=|shorts/)([A-Za-z0-9_-]{11})", url)
            norm_yt = f"https://www.youtube.com/watch?v={m_yt.group(1)}" if m_yt else url
            PROJECTS[pid] = {
                "id": pid,
                "workdir": workdir,
                "video": None,
                "audio": None,
                "youtube_url": norm_yt,
                "title": "YouTube Video",
                "duration": 0.0,
                "logo": None,
                "created_at": time.time(),
            }
            return {"project_id": pid, "title": "YouTube Video (Direct AI)", "duration": 0.0, "youtube_url": norm_yt}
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



class AiThumbReq(BaseModel):
    lines: list[str] = []
    gemini_key: str = ""
    pollinations_key: str = ""


@app.post("/project_ai_thumbnail/{project_id}")
async def project_ai_thumbnail(project_id: str, req: AiThumbReq):
    proj = PROJECTS.get(project_id)
    if not proj or not os.path.exists(proj["video"]):
        raise HTTPException(status_code=404, detail="Project ဗီဒီယို မတွေ့ပါ။")
    in_vid = proj["video"]
    dur = proj.get("duration") or get_duration(in_vid) or 10.0
    workdir = tempfile.mkdtemp(prefix="peno_thumb_")
    frame_jpg = os.path.join(workdir, "frame.jpg")
    out_jpg = os.path.join(workdir, "thumb.jpg")
    try:
        seek_t = max(0.5, min(dur * 0.35, dur - 0.5))
        await asyncio.to_thread(
            subprocess.run,
            [
                "ffmpeg", "-y", "-ss", f"{seek_t:.2f}", "-i", in_vid,
                "-frames:v", "1", "-vf", "scale='min(720,iw)':-2,eq=contrast=1.12:saturation=1.18",
                "-q:v", "2", frame_jpg,
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )
        gkey = get_key(req.gemini_key, "GEMINI_API_KEY")
        pkey = get_key(req.pollinations_key, "POLLINATIONS_API_KEY")
        prompt_text = ""
        if gkey and os.path.exists(frame_jpg):
            try:
                import base64
                b64 = base64.b64encode(Path(frame_jpg).read_bytes()).decode("ascii")
                ctx = " ".join(req.lines[:3])[:260] if req.lines else ""
                body = {
                    "contents": [{
                        "parts": [
                            {"text": f"Describe this exact movie scene in 15-25 English words as a dramatic cinematic movie poster prompt (preserve the exact character gender, age, costume, setting, and action). Context: {ctx}"},
                            {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                        ]
                    }]
                }
                g_req = urllib.request.Request(
                    f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={urllib.parse.quote(gkey)}",
                    data=json.dumps(body).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(g_req, timeout=20) as g_resp:
                    g_data = json.loads(g_resp.read().decode("utf-8"))
                prompt_text = (
                    g_data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                    .strip()
                )
            except Exception:
                prompt_text = ""
        if prompt_text:
            try:
                q = urllib.parse.quote(f"{prompt_text}, movie poster, dramatic lighting, ultra detailed")
                p_url = f"https://image.pollinations.ai/prompt/{q}?width=512&height=896&nologo=true"
                headers = {"User-Agent": "Mozilla/5.0"}
                if pkey:
                    headers["Authorization"] = f"Bearer {pkey}"
                p_req = urllib.request.Request(p_url, headers=headers)
                with urllib.request.urlopen(p_req, timeout=30) as p_resp:
                    img_bytes = p_resp.read()
                if len(img_bytes) > 5000:
                    Path(out_jpg).write_bytes(img_bytes)
                    return FileResponse(out_jpg, media_type="image/jpeg", background=BackgroundTask(cleanup_dir, workdir))
            except Exception:
                pass
        if os.path.exists(frame_jpg):
            shutil.copy2(frame_jpg, out_jpg)
            return FileResponse(out_jpg, media_type="image/jpeg", background=BackgroundTask(cleanup_dir, workdir))
        raise RuntimeError("Thumbnail ဖန်တီးမရပါ။")
    except Exception as e:
        cleanup_dir(workdir)
        raise HTTPException(status_code=500, detail=str(e))


class BuildAudioReq(BaseModel):
    lines: list[str] = []
    voice: str = "thiha_normal"
    voice_pitch: float = 1.0
    voice_speed: float = 1.0
    use_voice_clone: bool = False
    hf_clone_url: str = ""
    elevenlabs_key: str = ""
    gemini_key: str = ""

@app.post("/project_build_audio/{project_id}")
async def project_build_audio(project_id: str, req: BuildAudioReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        wd = tempfile.mkdtemp(prefix="peno_p_")
        proj = {"id": project_id, "workdir": wd, "lines": req.lines or []}
        PROJECTS[project_id] = proj
    lines = [ln.strip() for ln in (req.lines or proj.get("lines") or []) if ln and ln.strip()]
    if not lines:
        raise HTTPException(status_code=400, detail="စာသား (Lines) မရှိသေးပါ — Script အရင်ထုတ်ပါ။")
    wd = proj["workdir"]
    os.makedirs(wd, exist_ok=True)
    out_mp3 = os.path.join(wd, "built_voiceover.mp3")
    used_clone = False
    if req.use_voice_clone:
        sample_file = proj.get("voice_sample") or proj.get("audio")
        hf_url = get_key(req.hf_clone_url, "HF_VOICE_CLONE_URL")
        ekey = get_key(req.elevenlabs_key, "ELEVENLABS_API_KEY")
        if sample_file and os.path.exists(sample_file) and hf_url:
            try:
                f0 = await asyncio.to_thread(detect_voice_f0, sample_file)
                base_v = "my-MM-ThihaNeural" if f0 < 165.0 else "my-MM-NilarNeural"
                used_clone = await asyncio.to_thread(_hf_openvoice_clone_sync, hf_url, sample_file, " ".join(lines), out_mp3, base_v)
            except Exception:
                used_clone = False
        if not used_clone and sample_file and os.path.exists(sample_file) and ekey:
            try:
                await asyncio.to_thread(_elevenlabs_clone_and_tts_sync, ekey, sample_file, " ".join(lines), out_mp3, proj.get("cloned_voice_id"))
                used_clone = True
            except Exception:
                used_clone = False
        if not used_clone and sample_file and os.path.exists(sample_file):
            fb_voice, matched_pitch = await asyncio.to_thread(_calc_voice_match_params, sample_file)
            final_pitch = max(0.75, min(1.30, round(matched_pitch * (req.voice_pitch or 1.0), 2)))
            await synth_tts_parallel(lines, fb_voice, out_mp3, wd, final_pitch, req.voice_speed, req.elevenlabs_key, req.gemini_key)
            used_clone = True
    if not used_clone:
        await synth_tts_parallel(lines, req.voice, out_mp3, wd, req.voice_pitch, req.voice_speed, req.elevenlabs_key, req.gemini_key)
    proj["audio"] = out_mp3
    proj["lines"] = lines
    # Pre-encode lightweight mono AAC immediately so Android download starts in <1s with no timeout
    out_m4a = os.path.join(wd, "voice_mux.m4a")
    try:
        await asyncio.to_thread(
            subprocess.run,
            [
                "ffmpeg", "-y", "-i", out_mp3,
                "-vn", "-c:a", "aac", "-b:a", "64k", "-ar", "24000", "-ac", "1",
                "-movflags", "+faststart",
                out_m4a,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        proj["audio_aac"] = out_m4a
    except Exception:
        proj["audio_aac"] = ""
    return {"status": "ok", "project_id": project_id, "lines": len(lines), "aac_ready": bool(proj.get("audio_aac"))}


class RecapV2Req(BaseModel):
    target_minutes: int = 15
    language: str = "my"
    gemini_key: str = ""
    gemini_file_uri: str = ""
    gemini_mime: str = ""
    youtube_url: str = ""
    duration: float = 0.0

@app.post("/project_recap_v2/{project_id}")
async def project_recap_v2(project_id: str, req: RecapV2Req):
    proj = PROJECTS.get(project_id)
    cached_uri = (req.gemini_file_uri or (proj.get("gemini_file_uri") if proj else "") or "").strip()
    cached_mime = (req.gemini_mime or (proj.get("gemini_mime") if proj else "") or "audio/mp4").strip()
    yt_url = (req.youtube_url or (proj.get("youtube_url") if proj else "") or "").strip()

    if not proj and not cached_uri and not yt_url:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ — ဗီဒီယိုကို ပြန်ရွေးပေးပါ။")

    audio_path = proj.get("audio") if proj else None
    if proj and (not audio_path or not os.path.exists(audio_path)):
        vid_p = proj.get("video")
        if vid_p and os.path.exists(vid_p):
            if is_audio_only_project(proj):
                audio_path = vid_p
            else:
                ext_m4a = os.path.join(proj.get("workdir") or "/tmp", "recap_v2_audio.m4a")
                try:
                    subprocess.run(
                        ["ffmpeg", "-y", "-i", vid_p, "-vn", "-c:a", "aac", "-b:a", "64k", "-ac", "1", "-ar", "16000", ext_m4a],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
                    )
                    audio_path = ext_m4a
                    proj["audio"] = ext_m4a
                except Exception:
                    audio_path = None
    if not yt_url and not cached_uri and (not audio_path or not os.path.exists(audio_path)):
        raise HTTPException(status_code=404, detail="အသံဖိုင် မတွေ့ပါ — ဗီဒီယိုကို ပြန်ရွေးပေးပါ။")
    gkey = get_key(req.gemini_key, "GEMINI_API_KEY")
    if not gkey:
        raise HTTPException(status_code=400, detail="GEMINI_API_KEY မရှိပါ။")

    dur = float((proj.get("duration") if proj else 0) or req.duration or (get_duration(audio_path) if (audio_path and os.path.exists(audio_path)) else 0) or 600.0)
    target_min = max(1, min(25, int(req.target_minutes or 15)))
    # ~4-5 spoken narration beats per minute for natural movie recap pacing
    beat_count = max(8, min(45, target_min * 3))
    lang = "en" if str(req.language).lower().startswith("en") else "my"

    def _fmt_mmss(sec: float) -> str:
        s = max(0, int(sec))
        h, rem = divmod(s, 3600)
        m, ss = divmod(rem, 60)
        return f"{h}:{m:02d}:{ss:02d}" if h else f"{m:02d}:{ss:02d}"

    if lang == "en":
        lang_rule = (
            "Write gripping, cinematic ENGLISH movie-recap storytelling in 3rd person present tense "
            "(like Mystery Recapped / Top YouTube Movie Recap narrators). "
            "Open with a strong HOOK (intriguing question, twist, or high-stakes moment — never a boring summary intro). "
            "Connect EVERY beat seamlessly with cause-and-effect transitions ('Because of that...', 'Little did he know...', "
            "'Just when things seem safe...', 'That forces him to...'). "
            "Build suspense, humor, and emotional stakes. Never write dry disconnected scene descriptions."
        )
    else:
        lang_rule = (
            "Write gripping, addictive SPOKEN BURMESE (မြန်မာ စကားပြောဟန်) movie-recap storytelling in 3rd person "
            "(like a top viral Burmese YouTube/TikTok Movie Recap channel). "
            "STORYTELLING RULES:\n"
            "- Beat 1 MUST start with a strong HOOK (စိတ်ဝင်စားစရာ မေးခွန်း/အချိုးအကွေ့/ထူးခြားတဲ့ အဖြစ်အပျက် — 'ဒီဇာတ်ကားကတော့...' လို ပျင်းစရာ အစ မသုံးပါနဲ့).\n"
            "- Connect EVERY beat smoothly to the previous one using natural Burmese transitions "
            "('ဒါပေမဲ့...', 'အဲ့ဒီအချိန်မှာပဲ...', 'မထင်မှတ်ထားတဲ့...', 'ဒီလိုနဲ့...', 'တကယ်တမ်းတော့...', 'ဒါကြောင့်ပဲ...').\n"
            "- Keep character names, relationships, and motivations consistent so the whole script reads like ONE continuous exciting story — never jump randomly between unrelated scenes.\n"
            "- Skip boring small talk or dry Wikipedia-style listing; focus on conflict, suspense, twists, humor, and emotional payoff.\n"
            "- STRICT LANGUAGE: 100% natural spoken Burmese (စကားပြောဟန်), NO literary endings (သည်/၏/၌/၎င်း/မည်/၍/သဖြင့်). "
            "Use lively spoken endings (တယ်/ပြီ/ဘူး/လိုက်တယ်/ဖြစ်သွားတယ်/နေတာပဲ/ဆိုပါတော့). "
            "Keep connected Burmese words/particles TOGETHER with NO extra spaces between syllables."
        )

    prompt = (
        f"You are a viral Movie Recap storyteller. Listen carefully to the ENTIRE audio track "
        f"(total duration: {_fmt_mmss(dur)} / {int(dur)} seconds) from start to finish.\n"
        f"Craft ONE tightly connected, exciting ~{target_min}-minute movie recap divided into EXACTLY {beat_count} flowing chronological beats "
        f"(Hook -> Setup -> Rising Conflict -> Plot Twists -> Climax -> Satisfying Ending).\n"
        f"STRICT SCENE RULES: SKIP all studio logos, opening title cards, opening credits, black screens, "
        f"subtitle/text-only screens, and end credits! Every beat's start/end timestamp MUST point ONLY to real "
        f"on-screen movie story/character action scenes.\n\n"
        f"{lang_rule}\n\n"
        f"Each beat should be 2–4 smooth, connected spoken sentences that naturally hand off into the next beat (like one continuous voiceover script, NOT isolated bullet points).\n"
        f"Return ONLY a valid JSON array (no markdown fences, no extra text) in this exact format:\n"
        f'[{{"start": 0, "end": 18, "text": "..."}}, {{"start": 45, "end": 65, "text": "..."}}]'
    )

    used_file_uri = cached_uri
    used_mime = cached_mime
    try:
        if yt_url:
            raw = await asyncio.to_thread(
                call_gemini,
                gkey,
                [{"text": prompt}, {"file_data": {"file_uri": yt_url}}],
                True,
            )
        elif cached_uri:
            try:
                raw = await asyncio.to_thread(
                    call_gemini,
                    gkey,
                    [{"text": prompt}, {"file_data": {"mime_type": cached_mime, "file_uri": cached_uri}}],
                    True,
                )
            except Exception as ce:
                if audio_path and os.path.exists(audio_path):
                    used_file_uri = ""
                    raw = None
                else:
                    raise HTTPException(status_code=410, detail=f"Cached Gemini file expired — ဗီဒီယိုကို ပြန်ရွေးပေးပါ။ ({ce})")
        else:
            raw = None

        if raw is None:
            ap_low = str(audio_path).lower()
            if ap_low.endswith(".mp3"):
                used_mime = "audio/mpeg"
            elif ap_low.endswith(".wav"):
                used_mime = "audio/wav"
            elif ap_low.endswith((".ogg", ".opus")):
                used_mime = "audio/ogg"
            elif ap_low.endswith(".webm"):
                used_mime = "audio/webm"
            else:
                used_mime = get_audio_mime(proj) if proj else "audio/mp4"
            used_file_uri = await asyncio.to_thread(upload_to_gemini_files, gkey, audio_path, used_mime)
            raw = await asyncio.to_thread(
                call_gemini,
                gkey,
                [{"text": prompt}, {"file_data": {"mime_type": used_mime, "file_uri": used_file_uri}}],
                True,
            )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini Recap Error: {e}")

    # Parse JSON array cleanly
    import json as _json
    txt = (raw or "").strip()
    txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.I)
    txt = re.sub(r"\s*```$", "", txt)
    m_arr = re.search(r"\[[\s\S]*\]", txt)
    scenes = []
    if m_arr:
        try:
            parsed = _json.loads(m_arr.group(0))
            if isinstance(parsed, list):
                for item in parsed:
                    if not isinstance(item, dict):
                        continue
                    t = str(item.get("text") or "").strip()
                    if not t:
                        continue
                    def _to_sec(v, default=0.0):
                        if v is None:
                            return default
                        if isinstance(v, (int, float)):
                            return float(v)
                        s = str(v).strip()
                        if ":" in s:
                            parts = s.split(":")
                            try:
                                if len(parts) == 3:
                                    return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
                                if len(parts) == 2:
                                    return int(parts[0]) * 60 + float(parts[1])
                            except Exception:
                                return default
                        try:
                            return float(s)
                        except Exception:
                            return default
                    st = max(0.0, min(dur, _to_sec(item.get("start"), 0.0)))
                    en = max(st + 2.0, min(dur, _to_sec(item.get("end"), st + 12.0)))
                    scenes.append({"start": round(st, 1), "end": round(en, 1), "text": t})
        except Exception:
            scenes = []

    if not scenes:
        # Recover individual JSON objects even if the array closing bracket was truncated
        def _to_sec_fb(v, default=0.0):
            if v is None:
                return default
            if isinstance(v, (int, float)):
                return float(v)
            s = str(v).strip()
            if ":" in s:
                parts = s.split(":")
                try:
                    if len(parts) == 3:
                        return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
                    if len(parts) == 2:
                        return int(parts[0]) * 60 + float(parts[1])
                except Exception:
                    return default
            try:
                return float(s)
            except Exception:
                return default

        for m_obj in re.finditer(r'\{[^{}]*"text"\s*:\s*"(?:\\.|[^"\\])*"[^{}]*\}', txt):
            try:
                obj = _json.loads(m_obj.group(0))
                t = str(obj.get("text") or "").strip()
                if not t:
                    continue
                st = max(0.0, min(dur, _to_sec_fb(obj.get("start"), 0.0)))
                en = max(st + 2.0, min(dur, _to_sec_fb(obj.get("end"), st + 12.0)))
                scenes.append({"start": round(st, 1), "end": round(en, 1), "text": t})
            except Exception:
                continue

    if not scenes:
        # Last-resort line fallback with JSON stripping
        fb_lines = []
        for ln in txt.splitlines():
            ln = re.sub(r"^\d+[\.\)]\s*", "", ln).strip()
            if not ln or ln in ("[", "]", "{", "}", ","):
                continue
            m_t = re.search(r'"text"\s*:\s*"((?:\\.|[^"\\])*)"', ln)
            if m_t:
                ln = m_t.group(1).replace('\\"', '"').strip()
            if len(ln) > 4:
                fb_lines.append(ln)
        step = dur / max(1, len(fb_lines))
        for i, ln in enumerate(fb_lines):
            st = round(i * step, 1)
            en = round(min(dur, st + max(6.0, step * 0.7)), 1)
            scenes.append({"start": st, "end": en, "text": ln})

    if not scenes:
        raise HTTPException(status_code=500, detail="Recap script မထွက်လာပါ — ထပ်စမ်းကြည့်ပါ။")

    lines = [sc["text"] for sc in scenes]
    if proj is not None:
        proj["recap_scenes"] = scenes
        proj["lines"] = lines
        if used_file_uri:
            proj["gemini_file_uri"] = used_file_uri
            proj["gemini_mime"] = used_mime
    return {
        "status": "ok",
        "project_id": project_id,
        "language": lang,
        "target_minutes": target_min,
        "duration": dur,
        "scenes": scenes,
        "lines": lines,
        "gemini_file_uri": used_file_uri,
        "gemini_mime": used_mime,
        "gemini_uploaded_at": int(time.time() * 1000) if used_file_uri else 0,
    }


@app.get("/project_audio_aac/{project_id}")
def project_audio_aac(project_id: str):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ။")
    cached_m4a = proj.get("audio_aac") or os.path.join(proj["workdir"], "voice_mux.m4a")
    if cached_m4a and os.path.exists(cached_m4a) and os.path.getsize(cached_m4a) > 1000:
        return FileResponse(cached_m4a, media_type="audio/mp4", filename="peno_voice.m4a")
    aud = proj.get("audio")
    if not aud or not os.path.exists(aud):
        raise HTTPException(status_code=404, detail="အသံဖိုင် (Voiceover) မထုတ်ရသေးပါ။")
    out_m4a = os.path.join(proj["workdir"], "voice_mux.m4a")
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", aud,
                "-vn", "-c:a", "aac", "-b:a", "64k", "-ar", "24000", "-ac", "1",
                "-movflags", "+faststart",
                out_m4a,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        proj["audio_aac"] = out_m4a
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"AAC convert error: {e}")
    return FileResponse(out_m4a, media_type="audio/mp4", filename="peno_voice.m4a")


@app.get("/project_stream/{project_id}")
def project_stream(project_id: str):
    proj = PROJECTS.get(project_id)
    if not proj or not os.path.exists(proj["video"]):
        raise HTTPException(status_code=404, detail="Project ဗီဒီယို မတွေ့ပါ။")
    return FileResponse(proj["video"], media_type="video/mp4")


def _ensure_proj_shell(project_id: str) -> dict:
    proj = PROJECTS.get(project_id)
    if not proj:
        wd = tempfile.mkdtemp(prefix=f"peno_re_{project_id[:8]}_")
        proj = {"id": project_id, "workdir": wd, "video": "", "audio": "", "title": project_id, "duration": 0.0, "lines": []}
        PROJECTS[project_id] = proj
    elif not proj.get("workdir") or not os.path.exists(proj["workdir"]):
        proj["workdir"] = tempfile.mkdtemp(prefix=f"peno_re_{project_id[:8]}_")
    return proj

@app.post("/project_upload_audio/{project_id}")
async def project_upload_audio(project_id: str, file: UploadFile = File(...)):
    proj = _ensure_proj_shell(project_id)
    raw_aud = os.path.join(proj["workdir"], "raw_audio" + (Path(file.filename or ".webm").suffix or ".webm"))
    out_mp3 = os.path.join(proj["workdir"], "custom_audio.mp3")
    with open(raw_aud, "wb") as f:
        f.write(await file.read())
    try:
        await asyncio.to_thread(
            subprocess.run,
            ["ffmpeg", "-y", "-i", raw_aud, "-vn", "-ac", "1", "-ar", "44100", "-b:a", "128k", out_mp3],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        proj["audio"] = out_mp3
    except Exception:
        proj["audio"] = raw_aud
    return {"ok": True}


@app.post("/project_upload_voice_sample/{project_id}")
async def project_upload_voice_sample(project_id: str, file: UploadFile = File(...)):
    proj = _ensure_proj_shell(project_id)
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



MY_SPOKEN_RULE = (
    "CRITICAL BURMESE LANGUAGE RULES: "
    "1) Write 100% natural, everyday SPOKEN Burmese (စကားပြောဟန်) like a popular Myanmar movie recap YouTuber / cinema dubbing actor — "
    "NEVER use stiff literary/formal endings (သည်၊ ၏၊ ၌၊ ၎င်း၊ သောကြောင့်၊ ဖြစ်သည်၊ မည်၊ ၍၊ ဟု၊ လေသည်။). "
    "Use natural spoken endings (တယ်၊ တာ၊ နေတာ၊ လိုက်တယ်၊ ဖြစ်နေတယ်၊ သွားပြီ၊ လို့၊ မလား၊ ပါဦး၊ နော်၊ ပဲ). "
    "2) NO ROBOTIC SYLLABLE SPACING: Keep Burmese words and their attached particles/postpositions TOGETHER with NO spaces between them. "
    "BAD: 'ဒီမနက် လည်း အဲ့ ဒီ ရဲစခန်း က လူ တွေ ဟာ လေ'. "
    "GOOD: 'ဒီမနက်လည်း အဲ့ဒီရဲစခန်းက လူတွေ...'. "
    "Only put spaces between complete meaningful phrases, so TTS reads smoothly without awkward pauses. "
    "3) CONSISTENT PRONOUNS (CRITICAL for Dubbing): NEVER mix male/rough pronouns with female/polite pronouns in the same line! "
    "BAD: 'ဟေ့ကောင် ဇာန်ထွန်း၊ ရှင် သတိထားပါဦး'. "
    "GOOD (casual male): 'ဟေ့ကောင်၊ မင်း သတိထားဦးနော်'. "
    "GOOD (female to male): 'ကိုထွန်း၊ ရှင် သတိထားပါဦးနော်'. "
    "4) Keep lines natural, concise, emotional, and punchy — avoid awkward literal word-for-word translation from Chinese/English. "
)


@app.post("/project_transcript/{project_id}")
async def project_transcript(project_id: str, req: TranscriptReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project မတွေ့ပါ။")
    gkey = get_key(req.gemini_key, "GEMINI_API_KEY")
    if not gkey:
        raise HTTPException(status_code=400, detail="Gemini Key ထည့်ပေးပါ။")
    lang_name = LANG_NAMES.get(req.language, "Burmese")
    if is_audio_only_project(proj):
        amime = get_audio_mime(proj)
        file_uri = await asyncio.to_thread(upload_to_gemini_files, gkey, proj["video"], amime)
        g_parts = [
            {"fileData": {"mimeType": amime, "fileUri": file_uri}},
            {"text": "Transcribe all spoken dialogue and describe the story and mood of this audio chronologically with timestamps."},
        ]
        transcript = await asyncio.to_thread(call_gemini, gkey, g_parts, False)
        my_rule = MY_SPOKEN_RULE if req.language == "my" else ""
        manual_prompt = (
            f"Write a natural engaging {lang_name} movie recap / subtitle script (separated by new lines, 1-2 sentences per line). "
            f"{my_rule}"
            f"Base it on this transcript:\n\n{transcript}"
        )
        return {"manual_prompt": manual_prompt}
    proxy = os.path.join(proj["workdir"], "gemini_proxy.mp4")
    if not os.path.exists(proxy):
        await asyncio.to_thread(make_gemini_proxy, proj["video"], proxy)
    try:
        file_uri = await asyncio.to_thread(upload_to_gemini_files, gkey, proxy, "video/mp4")
        g_parts = [
            {"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}},
            {"text": "Transcribe and describe what happens in this video chronologically with timestamps."},
        ]
    except Exception:
        kf_parts = await asyncio.to_thread(extract_keyframe_parts, proj["video"], proj["workdir"], 10)
        if not kf_parts:
            raise
        g_parts = kf_parts + [
            {"text": "Describe what happens across these chronological video frames with timestamps."}
        ]
    transcript = await asyncio.to_thread(call_gemini, gkey, g_parts, False)
    my_rule = MY_SPOKEN_RULE if req.language == "my" else ""
    manual_prompt = (
        f"Write a natural engaging {lang_name} movie recap / subtitle script (separated by new lines, 1-2 sentences per line). "
        f"{my_rule}"
        f"Base it on this video transcript:\n\n{transcript}"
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
        seg_count = max(3, min(80, int(round(dur / 9.0))))

        JOBS[job_id]["message"] = "⚡ ဗီဒီယိုကို အမြန်ဆုံး စစ်ဆေးနေပါတယ်..."

        my_rule = MY_SPOKEN_RULE if req.language == "my" else ""
        if req.mode == "dub":
            style_desc = (
                f"natural first-person character dialogue dubbing in spoken {lang_name} "
                "(speak AS the characters themselves talking directly to each other with real emotion—do NOT narrate in third person)"
            )
            mode_rule = (
                "MODE: CHARACTER DUBBING (1st/2nd person spoken dialogue). "
                "In Burmese, use natural pronouns fitting the relationship and scene (e.g. ငါ/မင်း, ကျွန်တော်/ခင်ဗျား, ရှင်/နင်, ဆရာ/တပည့်). "
                "Write what the characters actually SAY to each other, NOT a narrator describing what they do. "
            )
        else:
            style_desc = (
                f"natural, catchy, third-person storytelling {lang_name} movie recap narration "
                "(like a hit Myanmar movie recap creator explaining the story to viewers)"
            )
            mode_rule = (
                "MODE: NARRATION / RECAP (3rd-person storyteller). "
                "Tell the story smoothly as a narrator describing the plot, characters, and suspense to the audience. "
            )
        prompt = (
            f"Watch this entire {dur:.1f}s video and write {seg_count} connected {style_desc} lines in {lang_name}. "
            f"{mode_rule}"
            f"{my_rule}"
            "Split sentences ONLY at natural meaning/clause boundaries using proper punctuation ('၊' and '။' in Burmese) "
            "so no phrase is awkwardly cut in half, and keep each line short (10-16 words) so it stays compact at the bottom of the screen without covering the video. "
            "Cover the ENTIRE audio/video chronologically from 0:00 all the way to the very end (do NOT stop after the first scene!). ""Every single line MUST be unique and advance the story or dialogue — NEVER repeat or duplicate any line. ""Return JSON with key 'lines': a list of strings."
        )

        JOBS[job_id]["message"] = f"🤖 {lang_name} ဖြင့် စာသားထုတ်နေပါတယ်..."
        gkey = get_key(req.gemini_key, "GEMINI_API_KEY")
        okey = get_key(req.openai_key, "OPENAI_API_KEY")
        if (req.ai_provider == "openai" and okey) or (not gkey and okey):
            raw = await asyncio.to_thread(call_openai_compat, okey, prompt)
        else:
            if not gkey:
                raise RuntimeError("Server တွင် AI API Key မရှိသေးပါ (Render Environment Variables ထဲတွင် GEMINI_API_KEY ထည့်ပေးပါ)။")
            if is_audio_only_project(proj):
                amime = get_audio_mime(proj)
                audio_prompt = prompt.replace("Watch this entire", "Listen carefully to this entire").replace("video and write", "audio track and write")
                file_uri = await asyncio.to_thread(upload_to_gemini_files, gkey, proj["video"], amime)
                g_parts = [{"fileData": {"mimeType": amime, "fileUri": file_uri}}, {"text": audio_prompt}]
            else:
                kf_parts = await asyncio.to_thread(extract_keyframe_parts, proj["video"], proj["workdir"], 8)
                if kf_parts:
                    g_parts = kf_parts + [{"text": prompt}]
                else:
                    proxy = os.path.join(proj["workdir"], "gemini_proxy.mp4")
                    if not os.path.exists(proxy):
                        await asyncio.to_thread(make_gemini_proxy, proj["video"], proxy)
                    file_uri = await asyncio.to_thread(upload_to_gemini_files, gkey, proxy, "video/mp4")
                    g_parts = [{"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}}, {"text": prompt}]
            raw = await asyncio.to_thread(call_gemini, gkey, g_parts, True)
        data = parse_json_text(raw)
        lines = []
        for item in data.get("lines", []):
            if isinstance(item, dict):
                t = item.get("text", "").strip()
            else:
                t = str(item).strip()
            if t and t not in lines:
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
    JOBS[job_id] = {"status": "processing", "message": "⏳ စတင်နေပါတယ်...", "lines": [], "created_at": time.time()}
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
        if req.use_voice_clone:
            proj = PROJECTS.get(req.project_id) if req.project_id else None
            sample_file = (proj or {}).get("voice_sample") or (proj or {}).get("audio")
            if not sample_file or not os.path.exists(sample_file):
                raise RuntimeError("အသံနမူနာဖိုင် မတွေ့ပါ — ကိုယ်ပိုင်အသံ အရင်ရွေးချယ်ပါ။")
            ekey = get_key(req.elevenlabs_key, "ELEVENLABS_API_KEY")
            hf_url = get_key(req.hf_clone_url, "HF_VOICE_CLONE_URL")
            used_clone = False
            clone_err = ""
            if hf_url:
                try:
                    f0 = await asyncio.to_thread(detect_voice_f0, sample_file)
                    base_v = "my-MM-ThihaNeural" if f0 < 165.0 else "my-MM-NilarNeural"
                    used_clone = await asyncio.to_thread(
                        _hf_openvoice_clone_sync,
                        hf_url,
                        sample_file,
                        req.text or "မင်္ဂလာပါ",
                        out_mp3,
                        base_v,
                    )
                except Exception as ce:
                    clone_err = str(ce)
                    used_clone = False
            if not used_clone and ekey:
                try:
                    await asyncio.to_thread(
                        _elevenlabs_clone_and_tts_sync,
                        ekey,
                        sample_file,
                        req.text or "မင်္ဂလာပါ",
                        out_mp3,
                        (proj or {}).get("cloned_voice_id"),
                    )
                    used_clone = True
                except Exception as ee:
                    clone_err = str(ee)
                    used_clone = False
            if not used_clone:
                # Local pitch-matched Myanmar TTS fallback (works free without external Colab/API server)
                fb_voice, matched_pitch = await asyncio.to_thread(_calc_voice_match_params, sample_file)
                final_pitch = max(0.75, min(1.30, round(matched_pitch * (req.voice_pitch or 1.0), 2)))
                await synth_tts(
                    text=req.text or "မင်္ဂလာပါ",
                    voice_key=fb_voice,
                    out_mp3=out_mp3,
                    pitch_mult=final_pitch,
                    speed_mult=req.voice_speed,
                    elevenlabs_key=req.elevenlabs_key,
                    gemini_key=req.gemini_key,
                )
                return FileResponse(
                    out_mp3,
                    media_type="audio/mpeg",
                    filename="preview.mp3",
                    headers={"X-Peno-Clone-Mode": "local_pitch_match"},
                    background=BackgroundTask(shutil.rmtree, workdir, True),
                )
            if False:
                raise RuntimeError(
                    "🧬 Voice Clone Server မချိတ်ဆက်နိုင်ပါ — Colab ကို ပြန်ဖွင့်ပြီး URL အသစ်ထည့်ပါ"
                    + (f" ({clone_err[:90]})" if clone_err else "")
                )
        else:
            preview_text = (req.text or "").strip()
            vk = (req.voice or "").lower()
            sample_by_prefix = {
                "en_": "Hello! Today I am going to tell you an exciting movie story.",
                "th_": "สวัสดีครับ วันนี้จะมาเล่าเรื่องหนังสนุกๆ ให้ฟังกันครับ",
                "zh_": "大家好，今天我来给大家讲一个非常精彩的电影故事。",
                "ja_": "こんにちは。今日はとても面白い映画のストーリーを紹介します。",
                "ko_": "안녕하세요! 오늘 정말 재미있는 영화 이야기를 들려드릴게요.",
            }
            for pref, samp in sample_by_prefix.items():
                if vk.startswith(pref):
                    # If text is empty or contains Myanmar script, use native sample so edge-tts returns audio
                    if not preview_text or any("\u1000" <= ch <= "\u109F" for ch in preview_text):
                        preview_text = samp
                    break
            if not preview_text:
                preview_text = "မင်္ဂလာပါ"
            await synth_tts(
                preview_text,
                req.voice,
                out_mp3,
                req.voice_pitch,
                req.voice_speed,
                get_key(req.elevenlabs_key, "ELEVENLABS_API_KEY"),
                get_key(req.gemini_key, "GEMINI_API_KEY"),
            )
        _hdrs = {}
        if req.use_voice_clone:
            _hdrs["X-Peno-Clone-Mode"] = "hf_openvoice" if hf_url else "elevenlabs"
        return FileResponse(out_mp3, media_type="audio/mpeg", headers=_hdrs, background=BackgroundTask(cleanup_dir, workdir))
    except Exception as e:
        cleanup_dir(workdir)
        raise HTTPException(status_code=500, detail=str(e))


def build_blur_regions(req: ExportReq) -> list[tuple[float, float, float, float]]:
    if req.blur_eraser == "none":
        return []
    if req.blur_eraser == "auto_sub":
        return [(0.50, 0.82, 0.92, 0.20)]
    if req.blur_eraser == "auto_logo_tr":
        return [(0.86, 0.10, 0.26, 0.14), (0.14, 0.10, 0.26, 0.14)]
    if req.blur_eraser == "auto_both":
        return [(0.50, 0.82, 0.92, 0.20), (0.86, 0.10, 0.26, 0.14), (0.14, 0.10, 0.26, 0.14)]
    if req.blur_eraser == "manual":
        return [(req.blur_x, req.blur_y, max(0.08, req.blur_w), max(0.05, req.blur_h))]
    return []


async def run_export_job(job_id: str, proj: dict, req: ExportReq):
    workdir = tempfile.mkdtemp(prefix="peno_exp_")
    try:
        in_vid = proj["video"]
        raw_dur = proj.get("duration") or get_duration(in_vid)
        eff_start = max(0.0, req.trim_start)
        eff_end = req.trim_end if req.trim_end > eff_start else raw_dur
        clip_dur = max(1.0, (eff_end - eff_start) / max(0.5, req.video_speed))

        audio_track = None
        if not req.sub_only:
            if req.use_voice_clone:
                sample_file = proj.get("voice_sample") or proj.get("audio")
                if not sample_file or not os.path.exists(sample_file):
                    raise RuntimeError("အသံနမူနာဖိုင် မတွေ့ပါ — 📁 ကိုယ်ပိုင်ဖိုင် (သို့) 🔴 အသံသွင်း မှတစ်ဆင့် အသံအရင်ထည့်ပါ။")
                if not req.lines:
                    raise RuntimeError("AI စကားပြောခိုင်းရန် စာသား (Lines) အရင်ထုတ်ပါ။")
                ekey = get_key(req.elevenlabs_key, "ELEVENLABS_API_KEY")
                hf_url = get_key(req.hf_clone_url, "HF_VOICE_CLONE_URL")
                audio_track = os.path.join(workdir, "cloned_tts.mp3")
                used_clone = False
                if hf_url:
                    try:
                        JOBS[job_id]["message"] = "🧬 OpenVoice V2 (Free AI) ဖြင့် ကိုယ်ပိုင်အသံ Clone ဖန်တီးနေပါတယ်..."
                        f0 = await asyncio.to_thread(detect_voice_f0, sample_file)
                        base_v = "my-MM-ThihaNeural" if f0 < 165.0 else "my-MM-NilarNeural"
                        used_clone = await asyncio.to_thread(
                            _hf_openvoice_clone_sync,
                            hf_url,
                            sample_file,
                            " ".join(req.lines),
                            audio_track,
                            base_v,
                        )
                    except Exception:
                        used_clone = False
                if not used_clone and ekey:
                    try:
                        JOBS[job_id]["message"] = "🧬 ကိုယ်ပိုင်အသံနမူနာဖြင့် AI စကားပြော ဖန်တီးနေပါတယ်..."
                        vid = await asyncio.to_thread(
                            _elevenlabs_clone_and_tts_sync,
                            ekey,
                            sample_file,
                            " ".join(req.lines),
                            audio_track,
                            proj.get("cloned_voice_id"),
                        )
                        proj["cloned_voice_id"] = vid
                        used_clone = True
                    except Exception:
                        used_clone = False
                if not used_clone:
                    JOBS[job_id]["message"] = "🧬 ကိုယ်ပိုင်အသံ Pitch ညှိပြီး မြန်မြန် အသံထုတ်နေပါတယ်..."
                    fb_voice, matched_pitch = await asyncio.to_thread(_calc_voice_match_params, sample_file)
                    final_pitch = max(0.75, min(1.30, round(matched_pitch * (req.voice_pitch or 1.0), 2)))
                    await synth_tts_parallel(
                        req.lines,
                        fb_voice,
                        audio_track,
                        workdir,
                        final_pitch,
                        req.voice_speed,
                        req.elevenlabs_key,
                        req.gemini_key,
                    )
                    used_clone = True
            elif req.use_custom_audio and proj.get("audio") and os.path.exists(proj["audio"]):
                audio_track = proj["audio"]
            elif req.lines:
                JOBS[job_id]["message"] = "🎙️ AI အသံ ဖန်တီးနေပါတယ်..."
                audio_track = os.path.join(workdir, "tts.mp3")
                await synth_tts_parallel(
                    req.lines,
                    req.voice,
                    audio_track,
                    workdir,
                    req.voice_pitch,
                    req.voice_speed,
                    req.elevenlabs_key,
                    req.gemini_key,
                )

        target_dur = clip_dur
        if audio_track and os.path.exists(audio_track):
            aud_dur = get_duration(audio_track)
            target_dur = min(clip_dur, aud_dur) if aud_dur > 0.5 else clip_dur

        max_h = 480 if req.quality == "480p" else (1080 if req.quality == "1080p" else 720)
        if req.aspect_ratio == "9:16":
            out_w, out_h = (480, 854) if req.quality == "480p" else ((1080, 1920) if req.quality == "1080p" else (720, 1280))
        elif req.aspect_ratio == "16:9":
            out_w, out_h = (854, 480) if req.quality == "480p" else ((1920, 1080) if req.quality == "1080p" else (1280, 720))
        elif req.aspect_ratio == "1:1":
            out_w, out_h = max_h, max_h
        else:
            src_w, src_h = await asyncio.to_thread(get_video_dimensions, in_vid)
            scale_r = min(1.0, max_h / max(1, min(src_w, src_h)))
            out_w = max(2, (int(src_w * scale_r) // 2) * 2)
            out_h = max(2, (int(src_h * scale_r) // 2) * 2)

        sub_items = []
        clean_lines = [ln.strip() for ln in (req.lines or []) if ln.strip()]
        if clean_lines:
            JOBS[job_id]["message"] = f"💬 စာတန်းထိုး {len(clean_lines)} ကြောင်း ပြင်ဆင်နေပါတယ်..."
            max_sub_px = int(out_w * 0.88)
            width_pt = max(180, int((max_sub_px - 24) * 72 / 96))
            ref_w = 1280.0 if req.aspect_ratio == "16:9" else 720.0
            scaled_font = max(10, int(round(req.font_size * 0.72 * (out_w / ref_w))))

            async def render_line_png(idx: int, txt: str):
                p_out = os.path.join(workdir, f"sub_{idx}.png")
                await asyncio.to_thread(
                    render_subtitle_png,
                    txt,
                    p_out,
                    width_pt,
                    req.font_family,
                    scaled_font,
                    req.sub_color,
                    req.sub_bg,
                )
                return p_out

            png_paths = await asyncio.gather(*(render_line_png(i, t) for i, t in enumerate(clean_lines)))
            weights = [max(4, len(t)) for t in clean_lines]
            total_w = sum(weights) or 1
            cur_t = 0.0
            for i, p_out in enumerate(png_paths):
                seg_t = (weights[i] / total_w) * target_dur
                sub_items.append((p_out, cur_t, cur_t + seg_t))
                cur_t += seg_t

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
        if req.blur_mode == "soft":
            vf_parts.append("boxblur=1.5:1")
        elif req.blur_mode == "strong":
            vf_parts.append("boxblur=4:1")
        if abs(req.video_speed - 1.0) > 0.01:
            vf_parts.append(f"setpts=PTS/{req.video_speed}")
        if req.fade_io:
            vf_parts.append("fade=t=in:st=0:d=0.45")

        inputs = []
        if req.trim_start > 0:
            inputs += ["-ss", str(req.trim_start)]
        if req.trim_end > req.trim_start:
            inputs += ["-to", str(req.trim_end)]
        inputs += ["-i", in_vid]

        pre_filter = ",".join(vf_parts) if vf_parts else "null"
        if req.blur_mode == "bg_only" and req.aspect_ratio != "original":
            chain = (
                f"[0:v]{pre_filter},split=2[bg_src][fg_src];"
                f"[bg_src]scale={out_w//4}:{out_h//4}:force_original_aspect_ratio=increase:flags=fast_bilinear,crop={out_w//4}:{out_h//4},boxblur=4:1,scale={out_w}:{out_h}:flags=fast_bilinear[bg];"
                f"[fg_src]scale={out_w}:{out_h}:force_original_aspect_ratio=decrease[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2[base]"
            )
        else:
            chain = (
                f"[0:v]{pre_filter},"
                f"scale={out_w}:{out_h}:force_original_aspect_ratio=decrease:flags=fast_bilinear,"
                f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2[base]"
            )

        last_v = "[base]"
        in_idx = 1

        blur_regions = build_blur_regions(req)
        for bi, (bx, by, bw, bh) in enumerate(blur_regions):
            rw = max(16, int(out_w * bw) // 2 * 2)
            rh = max(16, int(out_h * bh) // 2 * 2)
            rx = max(0, min(out_w - rw, int(out_w * bx - rw / 2)))
            ry = max(0, min(out_h - rh, int(out_h * by - rh / 2)))
            chain += (
                f";{last_v}split=2[bmain_{bi}][bsrc_{bi}];"
                f"[bsrc_{bi}]crop={rw}:{rh}:{rx}:{ry},boxblur=20:3[bpatch_{bi}];"
                f"[bmain_{bi}][bpatch_{bi}]overlay={rx}:{ry}[blured_{bi}]"
            )
            last_v = f"[blured_{bi}]"

        sx = max(0.05, min(0.95, req.sub_x))
        sy = max(0.05, min(0.95, req.sub_y))
        for si, (p_out, t0, t1) in enumerate(sub_items):
            inputs += ["-i", p_out]
            next_v = f"[subv_{si}]"
            chain += (
                f";{last_v}[{in_idx}:v]overlay=W*{sx}-w/2:H*{sy}-h/2:"
                f"enable='between(t,{t0:.2f},{t1:.2f})'{next_v}"
            )
            last_v = next_v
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
            chain += f";{last_v}[{in_idx}:v]overlay=x='(W-w-40)*(0.5+0.45*sin(t*0.37))+20':y='(H-h-40)*(0.5+0.45*cos(t*0.23))+20'[wmv]"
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
            "-r",
            "20" if req.quality == "480p" else "24",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-crf",
            "29",
            "-threads",
            "0",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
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
    JOBS[job_id] = {"status": "processing", "message": "⏳ Export စတင်နေပါတယ်...", "out_mp4": None, "created_at": time.time()}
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
        my_rule_gen = MY_SPOKEN_RULE if req.language == "my" else ""
        prompt = (
            f"Create a {req.scene_count}-scene video script in {lang_name} for: '{req.prompt}'. "
            f"{my_rule_gen}"
            f"Return JSON with key 'scenes', a list of {req.scene_count} objects, each having "
            f"'narration' (1-2 engaging sentences in {lang_name}) and "
            "'image_prompt' (detailed cinematic English image prompt, no text)."
        )
        JOBS[job_id]["message"] = f"🤖 {lang_name} ဇာတ်ညွှန်း ရေးနေပါတယ်..."
        gkey = get_key(req.gemini_key, "GEMINI_API_KEY")
        okey = get_key(req.openai_key, "OPENAI_API_KEY")
        pkey = get_key(req.pollinations_key, "POLLINATIONS_API_KEY")
        scenes = []
        if (req.manual_script or "").strip():
            ms = req.manual_script.strip()
            try:
                parsed = parse_json_text(ms)
                scenes = parsed.get("scenes", []) if isinstance(parsed, dict) else []
            except Exception:
                scenes = []
            if not scenes:
                lines_m = [ln.strip(" -•0123456789.)") for ln in ms.splitlines() if ln.strip()]
                scenes = [{"narration": ln, "image_prompt": f"cinematic high quality illustration of {req.prompt}, scene {i+1}"} for i, ln in enumerate(lines_m[: req.scene_count])]
        else:
            if (req.ai_provider == "openai" and okey) or (not gkey and okey):
                raw = await asyncio.to_thread(call_openai_compat, okey, prompt)
            else:
                if not gkey:
                    raise RuntimeError("Server တွင် AI Key မရှိသေးပါ — 'ကိုယ့်ဘာသာ (Manual)' ကိုဖွင့်ပြီး ChatGPT / Gemini မှ စာသားကူးထည့်သုံးနိုင်ပါတယ်။")
                raw = await asyncio.to_thread(call_gemini, gkey, [{"text": prompt}], True)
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

            tasks = [
                asyncio.to_thread(fetch_pollinations_image, img_prompt, img_path, img_w, img_h, pkey),
                synth_tts(narration, req.voice, mp3_path, 1.0, 1.0, "", gkey),
            ]
            if req.show_subtitles:
                tasks.append(
                    asyncio.to_thread(
                        render_subtitle_png,
                        narration,
                        sub_path,
                        sub_pt,
                        req.font_family if req.language == "my" else "sans_default",
                        req.font_size,
                        req.sub_color,
                        req.sub_bg,
                    )
                )
            await asyncio.gather(*tasks)
            dur = get_duration(mp3_path)
            if req.show_subtitles:
                ff_inputs = ["-loop", "1", "-i", img_path, "-i", sub_path, "-i", mp3_path]
                ff_filter = (
                    f"[0:v]scale={vid_w}:{vid_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={vid_w}:{vid_h},unsharp=5:5:0.75:5:5:0.0,setsar=1[bg];"
                    "[bg][1:v]overlay=(W-w)/2:H-h-80[outv]"
                )
                a_map = "2:a"
            else:
                ff_inputs = ["-loop", "1", "-i", img_path, "-i", mp3_path]
                ff_filter = (
                    f"[0:v]scale={vid_w}:{vid_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={vid_w}:{vid_h},unsharp=5:5:0.75:5:5:0.0,setsar=1[outv]"
                )
                a_map = "1:a"
            await asyncio.to_thread(
                subprocess.run,
                [
                    "ffmpeg",
                    "-y",
                    *ff_inputs,
                    "-filter_complex",
                    ff_filter,
                    "-map",
                    "[outv]",
                    "-map",
                    a_map,
                    "-t",
                    f"{dur:.2f}",
                    "-r",
                    "24",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "21",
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
        concat_mp4 = os.path.join(workdir, "peno_ai_concat.mp4")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", "-movflags", "+faststart", concat_mp4],
            check=True,
        )
        final_mp4 = os.path.join(workdir, "peno_ai_video.mp4")
        has_logo = bool((req.logo_b64 or "").strip())
        has_wm = bool((req.watermark or "").strip())
        if has_logo or has_wm:
            import base64
            ov_inputs = ["-i", concat_mp4]
            ov_chain = "[0:v]null[base]"
            ov_last = "[base]"
            ov_idx = 1
            if has_logo:
                b64_data = req.logo_b64.split(",", 1)[-1]
                logo_path = os.path.join(workdir, "ai_logo.png")
                with open(logo_path, "wb") as lf:
                    lf.write(base64.b64decode(b64_data))
                ov_inputs += ["-i", logo_path]
                ov_chain += f";[{ov_idx}:v]scale=96:-1[alg];{ov_last}[alg]overlay=W-w-20:20[algv]"
                ov_last = "[algv]"
                ov_idx += 1
            if has_wm:
                wm_png = os.path.join(workdir, "ai_wm.png")
                await asyncio.to_thread(render_watermark_png, req.watermark.strip(), wm_png)
                ov_inputs += ["-i", wm_png]
                ov_chain += f";{ov_last}[{ov_idx}:v]overlay=x='(W-w-40)*(0.5+0.45*sin(t*0.37))+20':y='(H-h-40)*(0.5+0.45*cos(t*0.23))+20'[awmv]"
                ov_last = "[awmv]"
            subprocess.run(
                ["ffmpeg", "-y", *ov_inputs, "-filter_complex", ov_chain, "-map", ov_last, "-map", "0:a?",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "copy", "-movflags", "+faststart", final_mp4],
                check=True,
            )
        else:
            os.replace(concat_mp4, final_mp4)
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
    JOBS[job_id] = {"status": "processing", "message": "⏳ AI ဗီဒီယို စတင်နေပါတယ်...", "out_mp4": None, "created_at": time.time()}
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
