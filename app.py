import asyncio
import json
import os
import re
import unicodedata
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

# Natural, soft, human-like neural voices across languages
VOICE_MAP = {
    # Burmese (gentle, natural human pacing)
    "nilar_soft": ("my-MM-NilarNeural", 4, 2),
    "nilar_normal": ("my-MM-NilarNeural", 8, 0),
    "nilar_fast": ("my-MM-NilarNeural", 16, 4),
    "thiha_soft": ("my-MM-ThihaNeural", 3, -4),
    "thiha_normal": ("my-MM-ThihaNeural", 8, 0),
    "thiha_deep": ("my-MM-ThihaNeural", 0, -14),
    "kid": ("my-MM-NilarNeural", 12, 22),
    "elder": ("my-MM-ThihaNeural", -6, -22),
    # English
    "en_female": ("en-US-AvaNeural", 2, 0),
    "en_male": ("en-US-AndrewNeural", 2, -2),
    # Thai
    "th_female": ("th-TH-PremwadeeNeural", 4, 0),
    "th_male": ("th-TH-NiwatNeural", 4, -2),
    # Chinese
    "zh_female": ("zh-CN-XiaoxiaoNeural", 4, 0),
    "zh_male": ("zh-CN-YunxiNeural", 4, -2),
    # Japanese
    "ja_female": ("ja-JP-NanamiNeural", 4, 0),
    "ja_male": ("ja-JP-KeitaNeural", 4, -2),
    # Korean
    "ko_female": ("ko-KR-SunHiNeural", 4, 0),
    "ko_male": ("ko-KR-InJoonNeural", 4, -2),
}

LANG_NAMES = {
    "my": "Burmese (မြန်မာဘာသာ)",
    "en": "English",
    "th": "Thai (ภาษาไทย)",
    "zh": "Chinese (中文)",
    "ja": "Japanese (日本語)",
    "ko": "Korean (한국어)",
}

FONT_MAP = {
    "padauk_bold": ("Padauk", "bold", "normal", 0),
    "padauk": ("Padauk", "normal", "normal", 0),
    "padauk_book": ("Padauk Book", "normal", "normal", 500),
    "padauk_book_bold": ("Padauk Book", "bold", "normal", 500),
    "noto_sans": ("Noto Sans Myanmar", "normal", "normal", 0),
    "noto_sans_bold": ("Noto Sans Myanmar", "bold", "normal", 1600),
    "noto_serif": ("Noto Serif Myanmar", "normal", "normal", 0),
    "noto_serif_bold": ("Noto Serif Myanmar", "bold", "normal", 800),
    "padauk_italic": ("Padauk", "bold", "italic", 0),
    "noto_sans_italic": ("Noto Sans Myanmar", "bold", "italic", 1200),
}

ASPECT_MAP = {
    "9:16": (512, 896, 720, 1280, 460),
    "16:9": (896, 512, 1280, 720, 750),
    "1:1": (640, 640, 720, 720, 460),
}

MAX_UPLOAD_BYTES = 10 * 1024 * 1024 * 1024  # 10GB
RECAP_JOBS = {}
GEN_JOBS = {}
ANALYZE_JOBS = {}
UPLOADS = {}
PROJECTS = {}


class GenerateReq(BaseModel):
    prompt: str
    gemini_key: str = ""
    openai_key: str = ""
    ai_provider: str = "gemini"
    pollinations_key: str = ""
    voice: str = "thiha_soft"
    language: str = "my"
    aspect_ratio: str = "9:16"
    quality: str = "720p"
    scene_count: int = 8
    font_family: str = "padauk_bold"
    font_size: int = 22
    watermark: str = ""


class UploadInitReq(BaseModel):
    filename: str = "video.mp4"
    total_size: int = 0


class ImportUrlReq(BaseModel):
    url: str


class VideoSearchReq(BaseModel):
    query: str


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
    text: str = "မင်္ဂလာပါ၊ ဒီနေ့တော့ စိတ်ဝင်စားစရာ ဇာတ်ကားကောင်းလေးတစ်ကားကို ပြောပြပေးပါမယ်။"
    elevenlabs_key: str = ""


class TranscriptReq(BaseModel):
    gemini_key: str
    language: str = "my"


class ExportReq(BaseModel):
    voice: str = "nilar_soft"
    voice_pitch: float = 1.0
    voice_speed: float = 1.0
    elevenlabs_key: str = ""
    use_custom_audio: bool = False
    aspect_ratio: str = "9:16"
    quality: str = "720p"
    anti_copy: bool = True
    mirror: bool = True
    smart_cut: bool = True
    orig_audio: str = "mute"
    font_family: str = "padauk_bold"
    font_size: int = 22
    sub_color: str = "#FFFFFF"
    sub_bg: str = "#000000B8"
    brightness: float = 0.02
    contrast: float = 1.07
    saturation: float = 1.14
    blur_mode: str = "bg_only"
    video_speed: float = 1.05
    trim_start: float = 0.0
    trim_end: float = 0.0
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
    logo_pos: str = "top_right"
    logo_x: float = 0.86
    logo_y: float = 0.12
    logo_size: int = 90
    watermark: str = ""
    lines: Optional[List[str]] = None


def cleanup_dir(path: str):
    if path:
        shutil.rmtree(path, ignore_errors=True)


def natural_style_rules(lang_code: str) -> str:
    lang_label = LANG_NAMES.get(lang_code, "Burmese")
    if lang_code == "my":
        return (
            "Write in authentic, natural, expressive spoken Myanmar Movie Recap style (မြန်မာရုပ်ရှင် Recap ပြောဟန် စစ်စစ်). "
            "Accurately match the actual plot events, character actions, and spoken dialogue in the video—NEVER invent unrelated events. "
            "Use natural spoken Burmese grammar, appropriate character pronouns, and smooth connectors (အဲဒီနောက်မှာတော့, တကယ်တမ်းကျတော့, ဒါပေမဲ့, ဘာဖြစ်လို့လဲဆိုတော့). "
            "CRITICAL FORMATTING: Put a single space between natural Burmese phrases/clauses (e.g. 'လူဆိုးအုပ်စုက သားငယ်လေးကို ဖမ်းဆီးဖို့ ကြိုးစားနေချိန်မှာ') so subtitles NEVER break in the middle of a word."
        )
    return (
        f"Write in warm, natural, spoken conversational {lang_label}. "
        "Match the actual spoken dialogue and story events accurately—never robotic or stiff."
    )


def call_gemini(gemini_key: str, parts: list) -> str:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-3.5-flash-lite:generateContent?key={urllib.parse.quote(gemini_key.strip())}"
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


def call_openai(openai_key: str, prompt: str) -> str:
    k = openai_key.strip()
    if k.startswith("gsk_"):
        url = "https://api.groq.com/openai/v1/chat/completions"
        model = "llama-3.3-70b-versatile"
    elif k.startswith("sk-or-"):
        url = "https://openrouter.ai/api/v1/chat/completions"
        model = "meta-llama/llama-3.3-70b-instruct:free"
    else:
        url = "https://api.openai.com/v1/chat/completions"
        model = "gpt-4o-mini"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a warm, expressive human movie storyteller and translator. Always respond with valid JSON."},
            {"role": "user", "content": prompt},
        ],
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {openai_key.strip()}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"]
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=502, detail=f"ChatGPT API Error ({e.code}): {err_body[:300]}")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"ChatGPT Error: {str(e)}")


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


async def synth_tts(text: str, voice_key: str, out_mp3: str, extra_speed: float = 1.0, extra_pitch: float = 1.0, elevenlabs_key: str = "", apply_eq: bool = True):
    if elevenlabs_key and elevenlabs_key.strip():
        def _el_tts():
            el_voice = "pNInz6obpgDQGcFmaJgB" if "thiha" in voice_key or "male" in voice_key or "elder" in voice_key else "21m00Tcm4TlvDq8ikWAM"
            r = requests.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{el_voice}",
                headers={"xi-api-key": elevenlabs_key.strip(), "Content-Type": "application/json"},
                json={"text": text, "model_id": "eleven_multilingual_v2", "voice_settings": {"stability": 0.45, "similarity_boost": 0.78}},
                timeout=45,
            )
            r.raise_for_status()
            Path(out_mp3).write_bytes(r.content)
        try:
            await asyncio.to_thread(_el_tts)
            return
        except Exception:
            pass  # Fallback to Studio Mic EQ edge-tts if ElevenLabs key fails or quota ends

    voice_name, base_rate, base_pitch = VOICE_MAP.get(voice_key, VOICE_MAP["nilar_soft"])
    rate_pct = int(base_rate + (extra_speed - 1.0) * 100)
    pitch_hz = int(base_pitch + (extra_pitch - 1.0) * 100)
    rate_str = f"{rate_pct:+d}%"
    pitch_str = f"{pitch_hz:+d}Hz"
    if not apply_eq:
        comm = edge_tts.Communicate(text=text, voice=voice_name, rate=rate_str, pitch=pitch_str)
        await comm.save(out_mp3)
        return
    raw_mp3 = out_mp3 + ".raw.mp3"
    comm = edge_tts.Communicate(text=text, voice=voice_name, rate=rate_str, pitch=pitch_str)
    await comm.save(raw_mp3)
    af = "highpass=f=85,lowpass=f=9500,equalizer=f=220:width_type=h:width=160:g=3,acompressor=threshold=-18dB:ratio=2.8:attack=10:release=120"
    await asyncio.to_thread(
        subprocess.run,
        ["ffmpeg", "-y", "-i", raw_mp3, "-af", af, "-b:a", "128k", out_mp3],
        check=True,
    )
    if os.path.exists(raw_mp3):
        os.remove(raw_mp3)



def get_video_dims(media_path: str) -> tuple:
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", media_path,
            ],
            text=True,
        ).strip()
        w, h = out.split("x")
        return max(320, int(w)), max(320, int(h))
    except Exception:
        return 720, 1280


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



_MM_DEP = set(
    [chr(c) for c in range(0x102B, 0x103F)]
    + [chr(c) for c in range(0x1056, 0x105A)]
    + [chr(c) for c in range(0x1062, 0x1065)]
    + [chr(c) for c in range(0x1067, 0x106E)]
    + [chr(c) for c in range(0x1071, 0x1075)]
    + [chr(c) for c in range(0x1082, 0x108E)]
    + ["\u108F"]
    + [chr(c) for c in range(0x109A, 0x109E)]
)


def split_clusters(text: str) -> list:
    clusters = []
    i = 0
    n = len(text)
    while i < n:
        buf = text[i]
        i += 1
        while i < n:
            ch = text[i]
            if ch == "\u1039":
                buf += ch
                i += 1
                if i < n:
                    buf += text[i]
                    i += 1
                continue
            if unicodedata.combining(ch) != 0 or ch in _MM_DEP:
                buf += ch
                i += 1
                continue
            break
        clusters.append(buf)
    return clusters


def split_subtitle_chunks(text: str, aspect_ratio: str = "9:16", font_size: int = 22) -> list:
    text = " ".join((text or "").split()).strip()
    if not text:
        return []
    is_wide = aspect_ratio in ("16:9", "original")
    base_cpl = 28 if is_wide else 18
    if font_size >= 26:
        base_cpl = max(14, base_cpl - 4)
    elif font_size <= 17:
        base_cpl += 4

    # Split into natural phrase tokens by spaces and punctuation so Burmese words are NEVER chopped mid-word
    tokens = re.findall(r"[^\s။၊,.!?—]+(?:[။၊,.!?—]+)?", text)
    lines = []
    cur_line = ""
    cur_len = 0

    for tok in tokens:
        t_len = len(split_clusters(tok))
        if cur_len == 0:
            # If single unspaced token is still very long, split cleanly at cluster boundary
            if t_len > base_cpl + 8:
                cls = split_clusters(tok)
                for i in range(0, len(cls), base_cpl):
                    lines.append("".join(cls[i : i + base_cpl]))
            else:
                cur_line = tok
                cur_len = t_len
        elif cur_len + 1 + t_len <= base_cpl:
            cur_line += " " + tok
            cur_len += 1 + t_len
        else:
            lines.append(cur_line)
            if t_len > base_cpl + 8:
                cls = split_clusters(tok)
                for i in range(0, len(cls), base_cpl):
                    lines.append("".join(cls[i : i + base_cpl]))
                cur_line = ""
                cur_len = 0
            else:
                cur_line = tok
                cur_len = t_len
        # Force clean line break after sentence/clause punctuation
        if cur_line and cur_line[-1] in ("။", "၊", ".", "!", "?", "。"):
            lines.append(cur_line)
            cur_line = ""
            cur_len = 0

    if cur_line:
        lines.append(cur_line)

    chunks = []
    for i in range(0, len(lines), 2):
        chunks.append("\n".join(lines[i : i + 2]))
    return chunks or [text]



def hex_to_ass(color_hex: str, default_alpha: str = "00") -> str:
    h = (color_hex or "").strip().lstrip("#")
    if len(h) == 6:
        r, g, b = h[0:2], h[2:4], h[4:6]
        return f"&H{default_alpha}{b}{g}{r}".upper()
    if len(h) == 8:
        r, g, b, a = h[0:2], h[2:4], h[4:6], h[6:8]
        ass_a = f"{255 - int(a, 16):02X}"
        return f"&H{ass_a}{b}{g}{r}".upper()
    return f"&H{default_alpha}FFFFFF"


def fmt_ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def write_ass_file(
    ass_path: str,
    chunks_with_times: list,
    tw: int,
    th: int,
    font_key: str,
    font_size: int,
    color_hex: str,
    bg_hex: str,
    sub_x: float,
    sub_y: float,
):
    f_info = FONT_MAP.get(font_key, ("Padauk", "bold", "normal", 0))
    if isinstance(f_info, str):
        f_name, f_weight, f_style, f_space = f_info, "normal", "normal", 0
    else:
        f_name, f_weight, f_style, f_space = f_info
    bold_flag = -1 if f_weight == "bold" else 0
    ital_flag = -1 if f_style == "italic" else 0
    spacing_px = max(0, f_space // 400)
    scaled_sz = max(20, int(round(font_size * (tw / 460.0))))
    primary_c = hex_to_ass(color_hex, "00")
    no_bg = not bg_hex or bg_hex.lower() in ("none", "transparent")
    if no_bg:
        b_style = 1
        outline_px = 3
        shadow_px = 1
        out_c = "&H00000000"
        back_c = "&H80000000"
    else:
        b_style = 3
        outline_px = 8
        shadow_px = 0
        ass_bg = hex_to_ass(bg_hex, "48")
        out_c = ass_bg
        back_c = ass_bg

    px = int(max(40, min(tw - 40, tw * float(sub_x))))
    py = int(max(30, min(th - 30, th * float(sub_y))))

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {tw}\n"
        f"PlayResY: {th}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{f_name},{scaled_sz},{primary_c},&H000000FF,{out_c},{back_c},"
        f"{bold_flag},{ital_flag},0,0,100,100,{spacing_px},0,{b_style},{outline_px},{shadow_px},5,20,20,20,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = []
    for txt, st_t, en_t in chunks_with_times:
        clean_t = txt.replace("\\", "\\\\").replace("{", "").replace("}", "").replace("\n", "\\N")
        events.append(f"Dialogue: 0,{fmt_ass_time(st_t)},{fmt_ass_time(en_t)},Default,,0,0,0,,{{\pos({px},{py})}}{clean_t}")
    Path(ass_path).write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def render_subtitle_png(
    text: str,
    out_png: str,
    width_pt: int = 460,
    font_key: str = "padauk_bold",
    font_size: int = 22,
    color_hex: str = "#FFFFFF",
    bg_hex: str = "#000000B8",
):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    f_info = FONT_MAP.get(font_key, ("Padauk", "bold", "normal", 0))
    if isinstance(f_info, str):
        f_name, f_weight, f_style, f_space = f_info, "normal", "normal", 0
    else:
        f_name, f_weight, f_style, f_space = f_info
    sz = max(14, min(40, int(font_size)))
    col = color_hex if re.match(r"^#[0-9A-Fa-f]{6}$", color_hex or "") else "#FFFFFF"
    if not bg_hex or bg_hex.lower() in ("none", "transparent"):
        bg_arg = "--background=transparent"
    elif re.match(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$", bg_hex):
        bg_arg = f"--background={bg_hex if len(bg_hex) == 9 else bg_hex + 'CC'}"
    else:
        bg_arg = "--background=#000000B8"
    markup = f'<span font_family="{f_name}" size="{sz * 1024}" weight="{f_weight}" style="{f_style}" letter_spacing="{f_space}" foreground="{col}">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view", "--no-display", "--markup", bg_arg,
            "--margin=10", f"--width={width_pt}", "--align=center",
            "--output", out_png, "-t", markup,
        ],
        check=True,
    )


def render_watermark_png(text: str, out_png: str, font_key: str = "padauk_bold"):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").strip()
    f_wm = FONT_MAP.get(font_key, ("Padauk", "bold", "normal", 0))
    font_name = f_wm[0] if isinstance(f_wm, tuple) else f_wm
    markup = f'<span font_desc="{font_name} 16" foreground="#FFFFFFCC">{safe_text}</span>'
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
        headers = {"Authorization": f"Bearer {api_key.strip()}", "User-Agent": "PenoAIStudio/5.0"}
    else:
        url = f"https://image.pollinations.ai/prompt/{encoded}?width={w}&height={h}&nologo=true"
        headers = {"User-Agent": "PenoAIStudio/5.0"}

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            Path(out_img).write_bytes(resp.read())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Image Gen Error: {str(e)}")


@app.get("/")
def health_check():
    return {"status": "ok", "service": "PENO AI STUDIO PRO v5"}

@app.post("/voice_preview")
async def voice_preview(req: VoicePreviewReq):
    workdir = tempfile.mkdtemp(prefix="peno_vp_")
    out_mp3 = os.path.join(workdir, "preview.mp3")
    await synth_tts(req.text[:220], req.voice, out_mp3, req.voice_speed, req.voice_pitch, req.elevenlabs_key)
    return FileResponse(out_mp3, media_type="audio/mpeg", background=BackgroundTask(cleanup_dir, workdir))



async def process_generate_job(job_id: str, workdir: str, req: GenerateReq):
    try:
        img_w, img_h, vid_w, vid_h, sub_pt = ASPECT_MAP.get(req.aspect_ratio, ASPECT_MAP["9:16"])
        sc_count = max(3, min(12, int(req.scene_count)))
        style_rule = natural_style_rules(req.language)

        GEN_JOBS[job_id]["message"] = f"🤖 AI က ဇာတ်လမ်း ({sc_count} ခန်း) ရေးနေပါတယ်..."
        system_prompt = (
            f"Create an engaging {sc_count}-scene video script for this topic: '{req.prompt}'. "
            f"{style_rule} "
            f"Return a JSON object with key 'scenes', a list of {sc_count} objects. "
            "Each object must have: "
            "'narration' (1-2 warm, natural spoken sentences in the target language) and "
            "'image_prompt' (detailed English visual prompt for AI image generation, cinematic, no text)."
        )
        if req.ai_provider == "openai" and req.openai_key.strip():
            raw = await asyncio.to_thread(call_openai, req.openai_key, system_prompt)
        else:
            raw = await asyncio.to_thread(call_gemini, req.gemini_key, [{"text": system_prompt}])

        data = parse_json_text(raw)
        scenes = data.get("scenes", [])[:sc_count]
        if not scenes:
            raise RuntimeError("Script ထုတ်မရပါ။")

        wm_png = None
        if req.watermark.strip():
            wm_png = os.path.join(workdir, "watermark.png")
            await asyncio.to_thread(render_watermark_png, req.watermark.strip(), wm_png, req.font_family)

        clip_paths = []
        total_sc = len(scenes)
        for idx, sc in enumerate(scenes):
            narration = (sc.get("narration") or sc.get("narration_my") or "").strip()
            img_prompt = sc.get("image_prompt", req.prompt).strip()
            if not narration:
                continue

            GEN_JOBS[job_id]["message"] = f"🎨 အခန်း ({idx + 1}/{total_sc}) ပုံနဲ့ အသံ ဖန်တီးနေပါတယ်..."
            img_path = os.path.join(workdir, f"img_{idx}.jpg")
            mp3_path = os.path.join(workdir, f"aud_{idx}.mp3")
            sub_path = os.path.join(workdir, f"sub_{idx}.png")
            clip_path = os.path.join(workdir, f"clip_{idx}.mp4")

            await asyncio.to_thread(fetch_pollinations_image, img_prompt, img_path, img_w, img_h, req.pollinations_key)
            await synth_tts(narration, req.voice, mp3_path)
            dur = await asyncio.to_thread(get_duration, mp3_path)
            chunks = split_subtitle_chunks(narration, req.aspect_ratio, req.font_size)
            total_chars = sum(max(1, len(c.replace("\n", ""))) for c in chunks)

            frames = max(24, int(dur * 24) + 12)
            vf_parts = [
                f"[0:v]scale={vid_w * 2}:{vid_h * 2}:force_original_aspect_ratio=increase,"
                f"crop={vid_w * 2}:{vid_h * 2},"
                f"zoompan=z='min(zoom+0.001,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s={vid_w}x{vid_h}:fps=24,setsar=1[bg]"
            ]
            inputs = ["-i", img_path]
            cur_v = "[bg]"
            next_i = 1
            ct = 0.0
            for c_idx, ch_txt in enumerate(chunks):
                ch_dur = dur * (max(1, len(ch_txt.replace("\n", ""))) / total_chars)
                t0, t1 = ct, ct + ch_dur
                ct = t1
                ch_png = os.path.join(workdir, f"sub_{idx}_{c_idx}.png")
                await asyncio.to_thread(render_subtitle_png, ch_txt, ch_png, sub_pt, req.font_family, req.font_size)
                inputs.extend(["-i", ch_png])
                out_lbl = f"[sv{c_idx}]"
                vf_parts.append(f"{cur_v}[{next_i}:v]overlay=(W-w)/2:H-h-50:enable='between(t,{t0:.2f},{t1:.2f})'{out_lbl}")
                cur_v = out_lbl
                next_i += 1

            if wm_png:
                inputs.extend(["-i", wm_png])
                vf_parts.append(f"{cur_v}[{next_i}:v]overlay=W-w-20:20[wmv]")
                cur_v = "[wmv]"
                next_i += 1

            inputs.extend(["-i", mp3_path])
            aud_idx = f"{next_i}:a"
            out_label = cur_v
            vf = ";".join(vf_parts)

            ff_cmd = [
                "ffmpeg", "-y", *inputs,
                "-filter_complex", vf,
                "-map", out_label, "-map", aud_idx,
                "-t", f"{dur:.2f}",
                "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                clip_path,
            ]
            await asyncio.to_thread(subprocess.run, ff_cmd, check=True)
            clip_paths.append(clip_path)

        if not clip_paths:
            raise RuntimeError("ဗီဒီယို အခန်းများ ဖန်တီးမရပါ။")

        GEN_JOBS[job_id]["message"] = "🎬 ဗီဒီယိုအားလုံးကို ပေါင်းစပ်နေပါတယ်..."
        concat_txt = os.path.join(workdir, "concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as f:
            for cp in clip_paths:
                f.write(f"file '{cp}'\n")

        final_mp4 = os.path.join(tempfile.gettempdir(), f"peno_out_gen_{job_id}.mp4")
        await asyncio.to_thread(
            subprocess.run,
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", "-movflags", "+faststart", final_mp4],
            check=True,
        )
        GEN_JOBS[job_id]["status"] = "done"
        GEN_JOBS[job_id]["out_mp4"] = final_mp4
        GEN_JOBS[job_id]["message"] = "✅ AI ဗီဒီယို ဖန်တီးပြီးပါပြီ!"
    except Exception as e:
        GEN_JOBS[job_id]["status"] = "error"
        GEN_JOBS[job_id]["message"] = f"❌ Error: {str(e)}"
        cleanup_dir(workdir)


@app.post("/generate_start")
async def generate_start(req: GenerateReq):
    if req.ai_provider == "openai":
        if not req.openai_key.strip():
            raise HTTPException(status_code=400, detail="ChatGPT (OpenAI) API Key ထည့်ပေးပါ။")
    elif not req.gemini_key.strip():
        raise HTTPException(status_code=400, detail="Gemini API Key ထည့်ပေးပါ။")
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="ဇာတ်လမ်း/အကြောင်းအရာ ရေးပေးပါ။")
    workdir = tempfile.mkdtemp(prefix="peno_gen_")
    job_id = uuid.uuid4().hex[:12]
    GEN_JOBS[job_id] = {"status": "processing", "message": "⏳ AI ဗီဒီယို စတင်နေပါပြီ...", "workdir": workdir, "out_mp4": None}
    asyncio.create_task(process_generate_job(job_id, workdir, req))
    return {"job_id": job_id}


@app.get("/generate_status/{job_id}")
def generate_status(job_id: str):
    job = GEN_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job ရှာမတွေ့ပါ။")
    return {"status": job["status"], "message": job["message"]}


@app.get("/generate_download/{job_id}")
def generate_download(job_id: str, dl: int = 0):
    job = GEN_JOBS.get(job_id)
    path = job.get("out_mp4") if job else None
    if not path or not os.path.exists(path):
        fallback = os.path.join(tempfile.gettempdir(), f"peno_out_gen_{job_id}.mp4")
        path = fallback if os.path.exists(fallback) else None
    if not path:
        raise HTTPException(status_code=404, detail="ဗီဒီယို ဖိုင်မရှိပါ။")
    if dl == 1:
        return FileResponse(path, media_type="video/mp4", filename="peno_ai_video.mp4")
    return FileResponse(path, media_type="video/mp4")



@app.post("/video_search")
async def video_search(req: VideoSearchReq):
    q = (req.query or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="ရှာဖွေလိုသော စာသား ရိုက်ထည့်ပါ။")
    cmd = [
        "yt-dlp", "--flat-playlist", "--dump-json", "--no-warnings",
        "--no-check-certificate", f"ytsearch10:{q}"
    ]
    try:
        res = await asyncio.to_thread(
            subprocess.run, cmd, capture_output=True, text=True, timeout=30
        )
        items = []
        for line in (res.stdout or "").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                vid_url = obj.get("webpage_url") or obj.get("url") or ""
                if vid_url and not vid_url.startswith("http"):
                    vid_url = f"https://www.youtube.com/watch?v={vid_url}"
                thumbs = obj.get("thumbnails") or []
                thumb = thumbs[-1].get("url") if thumbs else (obj.get("thumbnail") or "")
                items.append({
                    "title": obj.get("title") or "Untitled Video",
                    "url": vid_url,
                    "duration": int(obj.get("duration") or 0),
                    "channel": obj.get("uploader") or obj.get("channel") or "",
                    "thumb": thumb,
                })
            except Exception:
                continue
        return {"results": items}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Search Error: {str(e)}")


@app.post("/project_import_url")
async def project_import_url(req: ImportUrlReq):
    url = req.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="Link ထည့်ပေးပါ။")
    workdir = tempfile.mkdtemp(prefix="peno_proj_")
    out_tpl = os.path.join(workdir, "input.%(ext)s")
    try:
        res = await asyncio.to_thread(
            subprocess.run,
            [
                "yt-dlp", "--no-playlist", "--no-check-certificate",
                "--user-agent", "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36",
                "-f", "b[ext=mp4]/bv*+ba/b",
                "--merge-output-format", "mp4",
                "-o", out_tpl, url,
            ],
            capture_output=True, text=True, timeout=180,
        )
        if res.returncode != 0:
            err_lines = [l.strip() for l in (res.stderr or "").splitlines() if l.strip()]
            err_msg = err_lines[-1] if err_lines else "Download failed"
            raise RuntimeError(err_msg)
        files = [f for f in os.listdir(workdir) if f.startswith("input.") and not f.endswith(".part")]
        if not files:
            raise RuntimeError("ဗီဒီယို Download မရပါ။")
        in_vid = os.path.join(workdir, files[0])
        dur = await asyncio.to_thread(get_duration, in_vid)
        proj_id = uuid.uuid4().hex[:12]
        PROJECTS[proj_id] = {"workdir": workdir, "in_vid": in_vid, "duration": dur, "title": url[:42], "lines": [], "custom_audio": None, "logo_path": None}
        return {"project_id": proj_id, "duration": round(dur, 1), "title": url[:42]}
    except Exception as e:
        cleanup_dir(workdir)
        raise HTTPException(status_code=400, detail=f"Link မှ ဗီဒီယို ယူမရပါ: {str(e)}")


@app.post("/recap_upload_init")
def recap_upload_init(req: UploadInitReq):
    if req.total_size > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="ဗီဒီယိုဖိုင် 10GB ထက် မကျော်ရပါ။")
    workdir = tempfile.mkdtemp(prefix="peno_proj_")
    in_vid = os.path.join(workdir, "input.mp4")
    Path(in_vid).touch()
    upload_id = uuid.uuid4().hex[:12]
    UPLOADS[upload_id] = {"workdir": workdir, "in_vid": in_vid, "bytes": 0, "title": req.filename}
    return {"upload_id": upload_id}


@app.post("/recap_upload_chunk/{upload_id}")
async def recap_upload_chunk(upload_id: str, request: Request):
    up = UPLOADS.get(upload_id)
    if not up:
        raise HTTPException(status_code=404, detail="Upload session မတွေ့ပါ။")
    chunk = await request.body()
    up["bytes"] += len(chunk)
    if up["bytes"] > MAX_UPLOAD_BYTES:
        cleanup_dir(up["workdir"])
        UPLOADS.pop(upload_id, None)
        raise HTTPException(status_code=400, detail="ဗီဒီယိုဖိုင် 10GB ထက် မကျော်ရပါ။")
    with open(up["in_vid"], "ab") as f:
        f.write(chunk)
    return {"received": up["bytes"]}


@app.post("/project_upload_commit/{upload_id}")
async def project_upload_commit(upload_id: str):
    up = UPLOADS.pop(upload_id, None)
    if not up or not os.path.exists(up["in_vid"]) or up["bytes"] == 0:
        if up:
            cleanup_dir(up["workdir"])
        raise HTTPException(status_code=400, detail="ဗီဒီယို ဖိုင်မပြည့်စုံပါ။")
    dur = await asyncio.to_thread(get_duration, up["in_vid"])
    proj_id = uuid.uuid4().hex[:12]
    PROJECTS[proj_id] = {"workdir": up["workdir"], "in_vid": up["in_vid"], "duration": dur, "title": up["title"], "lines": [], "custom_audio": None, "logo_path": None}
    return {"project_id": proj_id, "duration": round(dur, 1), "title": up["title"]}


@app.post("/project_upload_audio/{project_id}")
async def project_upload_audio(project_id: str, file: UploadFile = File(...)):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project ရှာမတွေ့ပါ။")
    out_audio = os.path.join(proj["workdir"], "custom_voice_" + (file.filename or "audio.mp3"))
    with open(out_audio, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            f.write(chunk)
    proj["custom_audio"] = out_audio
    return {"status": "ok", "filename": file.filename}


@app.post("/project_upload_logo/{project_id}")
async def project_upload_logo(project_id: str, file: UploadFile = File(...)):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project ရှာမတွေ့ပါ။")
    out_logo = os.path.join(proj["workdir"], "logo_" + (file.filename or "logo.png"))
    with open(out_logo, "wb") as f:
        while chunk := await file.read(1024 * 1024):
            f.write(chunk)
    proj["logo_path"] = out_logo
    return {"status": "ok", "filename": file.filename}



def build_gemini_proxy(in_vid: str, vid_dur: float, workdir: str) -> str:
    gemini_vid = os.path.join(workdir, "gemini_proxy.mp4")
    if os.path.exists(gemini_vid) and os.path.getsize(gemini_vid) > 0:
        return gemini_vid
    cmd = ["ffmpeg", "-y"]
    if vid_dur > 300:
        cmd.extend(["-skip_frame", "nokey"])
    fps_val = "0.5" if vid_dur > 3600 else ("1" if vid_dur > 1800 else ("2" if vid_dur > 300 else "4"))
    cmd.extend([
        "-i", in_vid,
        "-vf", "scale=trunc(min(320\\,iw)/2)*2:-2",
        "-r", fps_val,
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "36", "-threads", "0",
        "-ac", "1", "-ar", "16000", "-c:a", "aac", "-b:a", "24k",
        gemini_vid,
    ])
    subprocess.run(cmd, check=True)
    return gemini_vid


@app.post("/project_transcript/{project_id}")
async def project_transcript(project_id: str, req: TranscriptReq):
    """Extracts spoken transcript + scene summary and generates a ready-to-copy ChatGPT/Gemini manual prompt."""
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project ရှာမတွေ့ပါ။")
    if not req.gemini_key.strip():
        raise HTTPException(status_code=400, detail="Transcript ထုတ်ရန် Engine ထဲမှာ Gemini API Key အရင်ထည့်ပါ။")
    in_vid = proj["in_vid"]
    vid_dur = proj["duration"]
    workdir = proj["workdir"]
    gemini_vid = await asyncio.to_thread(build_gemini_proxy, in_vid, vid_dur, workdir)
    file_uri = await asyncio.to_thread(upload_to_gemini_files, req.gemini_key, gemini_vid, "video/mp4")
    prompt = (
        f"Transcribe all spoken dialogue and briefly describe key visual scenes with timestamps for this {vid_dur:.1f}s video. "
        "Return JSON with key 'transcript': a list of objects each having 'time' (e.g. '00:00-00:10') and 'text'."
    )
    raw = await asyncio.to_thread(
        call_gemini,
        req.gemini_key,
        [{"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}}, {"text": prompt}],
    )
    data = parse_json_text(raw)
    items = data.get("transcript", [])
    transcript_lines = [f"[{it.get('time', '')}] {it.get('text', '').strip()}" for it in items if it.get("text", "").strip()]
    transcript_text = "\n".join(transcript_lines)
    lang_label = LANG_NAMES.get(req.language, "Burmese (မြန်မာဘာသာ)")
    style_rule = natural_style_rules(req.language)
    manual_prompt = (
        f"Translate and rewrite this video transcript into natural, expressive {lang_label} movie recap narration lines.\n"
        f"{style_rule}\n"
        "Output ONLY the narration lines, one per line, without timestamps or numbering.\n\n"
        f"TRANSCRIPT:\n{transcript_text}"
    )
    return {"transcript": transcript_text, "manual_prompt": manual_prompt}


async def run_analyze_job(job_id: str, proj: dict, req: AnalyzeReq):
    try:
        style_rule = natural_style_rules(req.language)
        lang_label = LANG_NAMES.get(req.language, "Burmese (မြန်မာဘာသာ)")

        if req.script_text.strip():
            txt = req.script_text.strip()
            ANALYZE_JOBS[job_id]["message"] = "🤖 စာသားကို သဘာဝကျကျ ပြန်ပြင်/ဘာသာပြန်နေပါတယ်..."
            if req.ai_provider == "openai" and req.openai_key.strip():
                prompt = (
                    f"Translate or rewrite this story/script into {lang_label} movie recap narration segments.\n"
                    f"{style_rule}\n\n{txt}\n\n"
                    "Return JSON with key 'lines': a list of objects each having 'text' (1-2 warm, natural spoken sentences)."
                )
                raw = await asyncio.to_thread(call_openai, req.openai_key, prompt)
                data = parse_json_text(raw)
                lines = [item.get("text", "").strip() for item in data.get("lines", []) if item.get("text", "").strip()]
            elif req.gemini_key.strip() and not any(ord(c) >= 0x1000 and ord(c) <= 0x109F for c in txt[:60]):
                prompt = (
                    f"Translate or rewrite this story/script into {lang_label} movie recap narration segments.\n"
                    f"{style_rule}\n\n{txt}\n\n"
                    "Return JSON with key 'lines': a list of objects each having 'text' (1-2 warm, natural spoken sentences)."
                )
                raw = await asyncio.to_thread(call_gemini, req.gemini_key, [{"text": prompt}])
                data = parse_json_text(raw)
                lines = [item.get("text", "").strip() for item in data.get("lines", []) if item.get("text", "").strip()]
            else:
                lines = [l.strip() for l in re.split(r"[\n။]+", txt) if l.strip()]

            if not lines:
                raise RuntimeError("စာသား ထုတ်မရပါ။")
            proj["lines"] = lines
            ANALYZE_JOBS[job_id]["lines"] = lines
            ANALYZE_JOBS[job_id]["status"] = "done"
            ANALYZE_JOBS[job_id]["message"] = f"✅ စာသား {len(lines)} ပိုင်း ထုတ်ပြီးပါပြီ!"
            return

        if not req.gemini_key.strip():
            raise RuntimeError("Engine ထဲမှာ Gemini API Key ထည့်ပါ (သို့မဟုတ် စာသားတိုက်ရိုက်ထည့်ပါ)။")

        in_vid = proj["in_vid"]
        vid_dur = proj["duration"]
        workdir = proj["workdir"]
        ANALYZE_JOBS[job_id]["message"] = "⏳ ဗီဒီယိုကို AI ဖတ်နိုင်အောင် အမြန်ပြင်ဆင်နေပါတယ်..."
        gemini_vid = await asyncio.to_thread(build_gemini_proxy, in_vid, vid_dur, workdir)

        ANALYZE_JOBS[job_id]["message"] = "🤖 AI က ဗီဒီယိုကြည့်ပြီး သဘာဝကျတဲ့ ဇာတ်ညွှန်း ရေးနေပါတယ်..."
        file_uri = await asyncio.to_thread(upload_to_gemini_files, req.gemini_key, gemini_vid, "video/mp4")
        seg_count = max(4, min(30, int(vid_dur // 20) + 2))
        mode_desc = f"{lang_label} movie recap narration matching every scene and spoken dialogue" if req.mode == "recap" else f"{lang_label} accurate line-by-line dialogue translation matching each speaker"
        prompt = (
            f"Watch this entire {vid_dur:.1f}-second video and write a full-length {mode_desc}. "
            f"{style_rule} "
            f"Return JSON with key 'lines': a list of {seg_count} segments covering start, middle, and climax/end. "
            "Each item must have 'text' (1-2 warm, natural, smooth spoken sentences)."
        )
        raw = await asyncio.to_thread(
            call_gemini,
            req.gemini_key,
            [{"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}}, {"text": prompt}],
        )
        data = parse_json_text(raw)
        lines = [item.get("text", "").strip() for item in data.get("lines", []) if item.get("text", "").strip()]
        if not lines:
            raise RuntimeError("Recap စာသား ထုတ်မရပါ။")
        proj["lines"] = lines
        ANALYZE_JOBS[job_id]["lines"] = lines
        ANALYZE_JOBS[job_id]["status"] = "done"
        ANALYZE_JOBS[job_id]["message"] = f"✅ စာသား {len(lines)} ပိုင်း ထုတ်ပြီးပါပြီ!"
    except Exception as e:
        ANALYZE_JOBS[job_id]["status"] = "error"
        ANALYZE_JOBS[job_id]["message"] = f"❌ Error: {str(e)}"


@app.post("/project_analyze_start/{project_id}")
async def project_analyze_start(project_id: str, req: AnalyzeReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project ရှာမတွေ့ပါ (ဖိုင်ပြန်တင်ပေးပါ)။")
    job_id = uuid.uuid4().hex[:12]
    ANALYZE_JOBS[job_id] = {"status": "processing", "message": "⏳ စာသားထုတ်ခြင်း စတင်နေပါပြီ...", "lines": []}
    asyncio.create_task(run_analyze_job(job_id, proj, req))
    return {"job_id": job_id}


@app.get("/analyze_status/{job_id}")
def analyze_status(job_id: str):
    job = ANALYZE_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job ရှာမတွေ့ပါ။")
    return {"status": job["status"], "message": job["message"], "lines": job.get("lines", [])}


async def build_smart_cut_video(in_vid: str, vid_dur: float, target_dur: float, workdir: str) -> str:
    clip_len = max(3.5, target_dur / 18.0) if target_dur > 63 else 3.5
    num_clips = max(4, min(18, int(target_dur / clip_len) + 1))
    usable_dur = max(vid_dur - clip_len - 1.0, 1.0)
    step = usable_dur / num_clips
    sem = asyncio.Semaphore(4)

    async def cut_one(i: int) -> str:
        start_t = min(i * step, usable_dur)
        seg_out = os.path.join(workdir, f"cut_{i}.mp4")
        cmd = [
            "ffmpeg", "-y", "-ss", f"{start_t:.2f}", "-i", in_vid,
            "-t", f"{clip_len:.2f}", "-c:v", "copy", "-avoid_negative_ts", "make_zero", "-an", seg_out,
        ]
        async with sem:
            await asyncio.to_thread(subprocess.run, cmd, check=True)
        return seg_out

    cut_paths = await asyncio.gather(*(cut_one(i) for i in range(num_clips)))
    concat_txt = os.path.join(workdir, "cuts.txt")
    with open(concat_txt, "w", encoding="utf-8") as f:
        for cp in cut_paths:
            f.write(f"file '{cp}'\n")

    stitched = os.path.join(workdir, "stitched_cuts.mp4")
    await asyncio.to_thread(
        subprocess.run,
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", stitched],
        check=True,
    )
    return stitched


async def process_export_job(job_id: str, proj: dict, req: ExportReq):
    workdir = proj["workdir"]
    in_vid = proj["in_vid"]
    vid_dur = proj["duration"]
    lines = [l.strip() for l in (req.lines or proj.get("lines") or []) if l.strip()]
    try:
        work_vid = in_vid
        if req.trim_start > 0 or (req.trim_end > req.trim_start and req.trim_end < vid_dur):
            RECAP_JOBS[job_id]["message"] = "✂️ ဗီဒီယို Trim ဖြတ်တောက်နေပါတယ်..."
            trimmed_vid = os.path.join(workdir, "trimmed.mp4")
            trim_cmd = ["ffmpeg", "-y", "-ss", f"{max(0.0, req.trim_start):.2f}", "-i", in_vid]
            if req.trim_end > req.trim_start:
                trim_cmd.extend(["-to", f"{req.trim_end:.2f}"])
            trim_cmd.extend(["-c", "copy", trimmed_vid])
            await asyncio.to_thread(subprocess.run, trim_cmd, check=True)
            work_vid = trimmed_vid
            vid_dur = await asyncio.to_thread(get_duration, work_vid)

        seg_subs, timings = [], []
        sub_pt = 460 if req.aspect_ratio in ("9:16", "1:1") else 700

        if req.use_custom_audio and proj.get("custom_audio") and os.path.exists(proj["custom_audio"]):
            RECAP_JOBS[job_id]["message"] = "🎙️ ကိုယ်ပိုင်အသံ (Custom Audio) ချိန်ညှိနေပါတယ်..."
            raw_aud = proj["custom_audio"]
            tts_mp3 = os.path.join(workdir, "custom_processed.mp3")
            pitch_val = max(0.75, min(1.35, req.voice_pitch))
            tempo_val = max(0.75, min(1.5, req.voice_speed / pitch_val))
            af = f"asetrate=44100*{pitch_val:.3f},aresample=44100,atempo={tempo_val:.3f}"
            await asyncio.to_thread(subprocess.run, ["ffmpeg", "-y", "-i", raw_aud, "-af", af, tts_mp3], check=True)
            tts_dur = await asyncio.to_thread(get_duration, tts_mp3)

            if lines:
                all_chunks = []
                for line_text in lines[:30]:
                    all_chunks.extend(split_subtitle_chunks(line_text, req.aspect_ratio, req.font_size))
                total_ch = sum(max(1, len(c.replace("\n", ""))) for c in all_chunks) or 1
                cur_t = 0.0
                for ch_txt in all_chunks:
                    ch_dur = tts_dur * (max(1, len(ch_txt.replace("\n", ""))) / total_ch)
                    seg_subs.append(ch_txt)
                    timings.append((cur_t, cur_t + ch_dur))
                    cur_t += ch_dur
        else:
            if not lines:
                raise RuntimeError("စာသား (Lines) အရင်ထုတ်ပါ (သို့မဟုတ် ကိုယ်ပိုင်အသံ ထည့်ပါ)။")
            RECAP_JOBS[job_id]["message"] = f"🎙️ နူးညံ့အသက်ပါတဲ့ အသံနဲ့ စာတန်းထိုး ({len(lines)} ပိုင်း) ဖန်တီးနေပါတယ်..."
            tts_sem = asyncio.Semaphore(8)

            async def build_line_tts(idx: int, line_text: str):
                mp3_p = os.path.join(workdir, f"tts_{idx}.mp3")
                async with tts_sem:
                    await synth_tts(line_text, req.voice, mp3_p, req.voice_speed, req.voice_pitch, req.elevenlabs_key, apply_eq=False)
                d = await asyncio.to_thread(get_duration, mp3_p)
                chunks = split_subtitle_chunks(line_text, req.aspect_ratio, req.font_size)
                return mp3_p, d, chunks

            results = await asyncio.gather(*(build_line_tts(idx, lt) for idx, lt in enumerate(lines)))
            seg_mp3s = []
            cur_t = 0.0
            for mp3_p, d, chunks in results:
                seg_mp3s.append(mp3_p)
                total_ch = sum(max(1, len(ch_txt.replace("\n", ""))) for ch_txt in chunks) or 1
                sub_t = cur_t
                for ch_txt in chunks:
                    ch_dur = d * (max(1, len(ch_txt.replace("\n", ""))) / total_ch)
                    seg_subs.append(ch_txt)
                    timings.append((sub_t, sub_t + ch_dur))
                    sub_t += ch_dur
                cur_t += d

            tts_concat = os.path.join(workdir, "tts_concat.txt")
            with open(tts_concat, "w", encoding="utf-8") as f:
                for mp3_p in seg_mp3s:
                    f.write(f"file '{mp3_p}'\n")
            raw_tts = os.path.join(workdir, "recap_tts_raw.mp3")
            tts_mp3 = os.path.join(workdir, "recap_tts.mp3")
            await asyncio.to_thread(
                subprocess.run,
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", tts_concat, "-c", "copy", raw_tts],
                check=True,
            )
            af_eq = "highpass=f=85,lowpass=f=9500,equalizer=f=220:width_type=h:width=160:g=3,acompressor=threshold=-18dB:ratio=2.8:attack=10:release=120"
            await asyncio.to_thread(
                subprocess.run,
                ["ffmpeg", "-y", "-i", raw_tts, "-af", af_eq, "-b:a", "128k", tts_mp3],
                check=True,
            )
            tts_dur = cur_t

        source_vid = work_vid
        orig_audio = req.orig_audio
        if req.smart_cut and vid_dur > tts_dur + 4.0:
            RECAP_JOBS[job_id]["message"] = "✂️ Copyright လွတ်အောင် ဇာတ်ဝင်ခန်းတိုလေးတွေ ဖြတ်ဆက်နေပါတယ်..."
            source_vid = await build_smart_cut_video(work_vid, vid_dur, tts_dur, workdir)
            orig_audio = "mute"

        RECAP_JOBS[job_id]["message"] = "🎬 Pro Editing + Color + Blur + Logo ပေါင်းစပ်နေပါတယ်..."
        vf_parts = []
        if req.rotate == 90:
            vf_parts.append("transpose=1")
        elif req.rotate == 180:
            vf_parts.append("hflip,vflip")
        elif req.rotate == 270:
            vf_parts.append("transpose=2")
        if req.mirror:
            vf_parts.append("hflip")
        z = max(1.0, min(1.6, float(req.zoom)))
        if z > 1.01:
            vf_parts.append(f"crop=trunc(iw/{z:.2f}/2)*2:trunc(ih/{z:.2f}/2)*2")
        elif req.anti_copy:
            vf_parts.append("crop=trunc(iw*0.90/2)*2:trunc(ih*0.90/2)*2")
        vf_parts.append(f"eq=brightness={req.brightness:.2f}:contrast={req.contrast:.2f}:saturation={req.saturation:.2f}")

        spd = max(0.7, min(1.8, req.video_speed))
        if req.anti_copy and abs(spd - 1.0) < 0.01:
            spd = 1.05
        if abs(spd - 1.0) >= 0.01:
            vf_parts.append(f"setpts={1.0 / spd:.3f}*PTS")

        if req.blur_mode == "soft":
            vf_parts.append("gblur=sigma=1.5")
        elif req.blur_mode == "strong":
            vf_parts.append("boxblur=10:2")

        q_map = {"480p": 480, "720p": 720, "1080p": 1080}
        max_dim = q_map.get(req.quality, 720)
        pre_scale = f"scale=trunc(min({max_dim}\\,iw)/2)*2:-2"
        base_chain = ",".join([pre_scale] + vf_parts)
        if req.aspect_ratio in ("9:16", "16:9", "1:1"):
            _, _, base_tw, base_th, _ = ASPECT_MAP[req.aspect_ratio]
            scale_r = max_dim / 720.0
            tw = int(round(base_tw * scale_r / 2) * 2)
            th = int(round(base_th * scale_r / 2) * 2)
            if req.blur_mode != "none":
                bg_blur = f"scale=180:-2,boxblur=4:2,scale={tw}:{th}"
            else:
                bg_blur = f"scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},eq=brightness=-0.25"
            format_filter = (
                f"[0:v]{base_chain},split=2[bg_src][fg_src];"
                f"[bg_src]{bg_blur}[bg];"
                f"[fg_src]scale={tw}:{th}:force_original_aspect_ratio=decrease[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]"
            )
        else:
            format_filter = f"[0:v]{base_chain},setsar=1[base]"

        inputs = ["-fflags", "+genpts", "-i", source_vid, "-i", tts_mp3]
        filter_parts = [format_filter]
        cur_v = "[base]"
        next_idx = 2

        # Watermark / Hard-Sub Blur Eraser (Auto or Manual)
        eraser_boxes = []
        if req.blur_eraser == "auto_sub":
            eraser_boxes.append((0.50, 0.84, 0.84, 0.16))
        elif req.blur_eraser == "auto_logo_tr":
            eraser_boxes.append((0.86, 0.10, 0.24, 0.14))
        elif req.blur_eraser == "auto_both":
            eraser_boxes.append((0.50, 0.84, 0.84, 0.16))
            eraser_boxes.append((0.86, 0.10, 0.24, 0.14))
        elif req.blur_eraser == "manual":
            eraser_boxes.append((
                max(0.05, min(0.95, float(req.blur_x))),
                max(0.05, min(0.95, float(req.blur_y))),
                max(0.08, min(0.96, float(req.blur_w))),
                max(0.05, min(0.45, float(req.blur_h))),
            ))

        for b_idx, (bx, by, bw, bh) in enumerate(eraser_boxes):
            filter_parts.append(
                f"{cur_v}split=2[eb_m{b_idx}][eb_c{b_idx}];"
                f"[eb_c{b_idx}]crop=trunc(iw*{bw:.3f}/2)*2:trunc(ih*{bh:.3f}/2)*2:"
                f"max(0\,min(iw-iw*{bw:.3f}\,iw*{bx:.3f}-iw*{bw:.3f}/2)):"
                f"max(0\,min(ih-ih*{bh:.3f}\,ih*{by:.3f}-ih*{bh:.3f}/2)),"
                f"boxblur=14:4[eb_b{b_idx}];"
                f"[eb_m{b_idx}][eb_b{b_idx}]overlay="
                f"max(0\,min(W-w\,W*{bx:.3f}-w/2)):"
                f"max(0\,min(H-h\,H*{by:.3f}-h/2))[eb_out{b_idx}]"
            )
            cur_v = f"[eb_out{b_idx}]"

        if seg_subs:
            ass_file = os.path.join(workdir, "subs.ass")
            if req.aspect_ratio in ("9:16", "16:9", "1:1"):
                out_w, out_h = tw, th
            else:
                vw, vh = await asyncio.to_thread(get_video_dims, source_vid)
                out_w = min(max_dim, vw)
                out_h = int(round(vh * (out_w / float(vw)) / 2) * 2)
            chunks_timed = [(txt, st_t, en_t) for txt, (st_t, en_t) in zip(seg_subs, timings)]
            write_ass_file(
                ass_file, chunks_timed, out_w, out_h,
                req.font_family, req.font_size, req.sub_color, req.sub_bg, req.sub_x, req.sub_y
            )
            esc_ass = ass_file.replace("\\", "/").replace(":", "\\:")
            filter_parts.append(f"{cur_v}ass='{esc_ass}'[subv]")
            cur_v = "[subv]"

        if proj.get("logo_path") and os.path.exists(proj["logo_path"]):
            inputs.extend(["-i", proj["logo_path"]])
            lsz = max(40, min(220, int(req.logo_size)))
            pos_map = {
                "top_left": "20:20",
                "top_right": "W-w-20:20",
                "bottom_left": "20:H-h-20",
                "bottom_right": "W-w-20:H-h-20",
            }
            if req.logo_pos == "custom":
                lx = max(0.05, min(0.95, float(req.logo_x)))
                ly = max(0.05, min(0.95, float(req.logo_y)))
                pos_xy = f"max(10\,min(W-w-10\,W*{lx:.3f}-w/2)):max(10\,min(H-h-10\,H*{ly:.3f}-h/2))"
            else:
                pos_xy = pos_map.get(req.logo_pos, "W-w-20:20")
            filter_parts.append(f"[{next_idx}:v]scale={lsz}:-1[lg];{cur_v}[lg]overlay={pos_xy}[lgv]")
            cur_v = "[lgv]"
            next_idx += 1

        if req.watermark.strip():
            wm_png = os.path.join(workdir, "watermark.png")
            await asyncio.to_thread(render_watermark_png, req.watermark.strip(), wm_png, req.font_family)
            inputs.extend(["-i", wm_png])
            filter_parts.append(f"{cur_v}[{next_idx}:v]overlay=20:20[wmv]")
            cur_v = "[wmv]"
            next_idx += 1

        if req.fade_io and tts_dur > 1.2:
            fade_out_t = max(0.5, tts_dur - 0.5)
            filter_parts.append(f"{cur_v}fade=t=in:st=0:d=0.4,fade=t=out:st={fade_out_t:.2f}:d=0.4[fv]")
            cur_v = "[fv]"

        src_has_audio = await asyncio.to_thread(has_audio_stream, source_vid)
        if orig_audio == "low" and src_has_audio:
            filter_parts.append("[0:a]volume=0.08,asetrate=44100*1.03,aresample=44100[oa];[1:a]volume=1.0[va];[oa][va]amix=inputs=2:duration=shortest[outa]")
            audio_map = "[outa]"
        else:
            audio_map = "1:a"

        out_mp4 = os.path.join(tempfile.gettempdir(), f"peno_out_recap_{job_id}.mp4")
        ff_cmd = [
            "ffmpeg", "-y", *inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", cur_v, "-map", audio_map,
            "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1",
            "-t", f"{tts_dur + 0.5:.2f}", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", "-shortest", out_mp4,
        ]
        await asyncio.to_thread(subprocess.run, ff_cmd, check=True)

        RECAP_JOBS[job_id]["status"] = "done"
        RECAP_JOBS[job_id]["out_mp4"] = out_mp4
        RECAP_JOBS[job_id]["message"] = "✅ Pro Video Export ပြီးပါပြီ!"
    except Exception as e:
        RECAP_JOBS[job_id]["status"] = "error"
        RECAP_JOBS[job_id]["message"] = f"❌ Error: {str(e)}"


@app.post("/project_export/{project_id}")
async def project_export(project_id: str, req: ExportReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project ရှာမတွေ့ပါ (ဖိုင်ပြန်တင်ပေးပါ)။")
    job_id = uuid.uuid4().hex[:12]
    RECAP_JOBS[job_id] = {"status": "processing", "message": "⏳ Pro Export စတင်နေပါပြီ...", "workdir": proj["workdir"], "out_mp4": None}
    asyncio.create_task(process_export_job(job_id, proj, req))
    return {"job_id": job_id}


@app.get("/recap_status/{job_id}")
def recap_status(job_id: str):
    job = RECAP_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job ရှာမတွေ့ပါ။")
    return {"status": job["status"], "message": job["message"]}


@app.get("/recap_download/{job_id}")
def recap_download(job_id: str, dl: int = 0):
    job = RECAP_JOBS.get(job_id)
    path = job.get("out_mp4") if job else None
    if not path or not os.path.exists(path):
        fallback = os.path.join(tempfile.gettempdir(), f"peno_out_recap_{job_id}.mp4")
        path = fallback if os.path.exists(fallback) else None
    if not path:
        raise HTTPException(status_code=404, detail="ဗီဒီယို ဖိုင်မရှိပါ။")
    if dl == 1:
        return FileResponse(path, media_type="video/mp4", filename="peno_recap_video.mp4")
    return FileResponse(path, media_type="video/mp4")


@app.get("/project_stream/{project_id}")
def project_stream(project_id: str):
    proj = PROJECTS.get(project_id)
    if not proj or not proj.get("in_vid") or not os.path.exists(proj["in_vid"]):
        raise HTTPException(status_code=404, detail="ဗီဒီယို ဖိုင်မရှိပါ။")
    return FileResponse(proj["in_vid"], media_type="video/mp4")
