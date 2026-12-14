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
    "nilar_normal": ("my-MM-NilarNeural", 15, 0),
    "nilar_fast": ("my-MM-NilarNeural", 28, 10),
    "thiha_normal": ("my-MM-ThihaNeural", 15, 0),
    "thiha_deep": ("my-MM-ThihaNeural", 5, -20),
    "kid": ("my-MM-NilarNeural", 20, 28),
    "elder": ("my-MM-ThihaNeural", -5, -30),
}

FONT_MAP = {
    "padauk_bold": "Padauk Bold",
    "padauk": "Padauk",
    "noto_sans": "Noto Sans Myanmar Bold",
    "noto_serif": "Noto Serif Myanmar Bold",
}

ASPECT_MAP = {
    "9:16": (512, 896, 720, 1280, 460),
    "16:9": (896, 512, 1280, 720, 750),
    "1:1": (640, 640, 720, 720, 460),
}

MAX_UPLOAD_BYTES = 10 * 1024 * 1024 * 1024  # 10GB
RECAP_JOBS = {}
GEN_JOBS = {}
UPLOADS = {}
PROJECTS = {}


class GenerateReq(BaseModel):
    prompt: str
    gemini_key: str = ""
    openai_key: str = ""
    ai_provider: str = "gemini"  # gemini or openai
    pollinations_key: str = ""
    voice: str = "thiha_normal"
    aspect_ratio: str = "9:16"
    scene_count: int = 8
    font_family: str = "padauk_bold"
    font_size: int = 22
    watermark: str = ""


class UploadInitReq(BaseModel):
    filename: str = "video.mp4"
    total_size: int = 0


class ImportUrlReq(BaseModel):
    url: str


class AnalyzeReq(BaseModel):
    gemini_key: str = ""
    openai_key: str = ""
    ai_provider: str = "gemini"
    mode: str = "recap"
    script_text: str = ""


class ExportReq(BaseModel):
    voice: str = "nilar_fast"
    voice_pitch: float = 1.0
    voice_speed: float = 1.0
    use_custom_audio: bool = False
    aspect_ratio: str = "9:16"
    anti_copy: bool = True
    mirror: bool = True
    smart_cut: bool = True
    orig_audio: str = "mute"
    font_family: str = "padauk_bold"
    font_size: int = 22
    sub_color: str = "#FFFFFF"
    brightness: float = 0.02
    contrast: float = 1.07
    saturation: float = 1.14
    blur_mode: str = "bg_only"
    video_speed: float = 1.05
    trim_start: float = 0.0
    trim_end: float = 0.0
    logo_pos: str = "top_right"
    logo_size: int = 90
    watermark: str = ""
    lines: Optional[List[str]] = None


def cleanup_dir(path: str):
    if path:
        shutil.rmtree(path, ignore_errors=True)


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
    url = "https://api.openai.com/v1/chat/completions"
    payload = {
        "model": "gpt-4o-mini",
        "messages": [
            {"role": "system", "content": "You are a helpful Burmese movie recap scriptwriter. Always respond with valid JSON."},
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


async def synth_tts(text: str, voice_key: str, out_mp3: str, extra_speed: float = 1.0, extra_pitch: float = 1.0):
    voice_name, base_rate, base_pitch = VOICE_MAP.get(voice_key, VOICE_MAP["thiha_normal"])
    rate_pct = int(base_rate + (extra_speed - 1.0) * 100)
    pitch_hz = int(base_pitch + (extra_pitch - 1.0) * 100)
    rate_str = f"{rate_pct:+d}%"
    pitch_str = f"{pitch_hz:+d}Hz"
    comm = edge_tts.Communicate(text=text, voice=voice_name, rate=rate_str, pitch=pitch_str)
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


def render_subtitle_png(
    text: str,
    out_png: str,
    width_pt: int = 460,
    font_key: str = "padauk_bold",
    font_size: int = 22,
    color_hex: str = "#FFFFFF",
):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    font_name = FONT_MAP.get(font_key, "Padauk Bold")
    sz = max(14, min(40, int(font_size)))
    col = color_hex if re.match(r"^#[0-9A-Fa-f]{6}$", color_hex or "") else "#FFFFFF"
    markup = f'<span font_desc="{font_name} {sz}" foreground="{col}">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view", "--no-display", "--markup", "--background=#000000B8",
            "--margin=14", f"--width={width_pt}", "--align=center",
            "--output", out_png, "-t", markup,
        ],
        check=True,
    )


def render_watermark_png(text: str, out_png: str, font_key: str = "padauk_bold"):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").strip()
    font_name = FONT_MAP.get(font_key, "Padauk Bold")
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
        headers = {"Authorization": f"Bearer {api_key.strip()}", "User-Agent": "PenoAIStudio/4.0"}
    else:
        url = f"https://image.pollinations.ai/prompt/{encoded}?width={w}&height={h}&nologo=true"
        headers = {"User-Agent": "PenoAIStudio/4.0"}

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            Path(out_img).write_bytes(resp.read())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Image Gen Error: {str(e)}")


@app.get("/")
def health_check():
    return {"status": "ok", "service": "PENO AI STUDIO PRO v4"}


async def process_generate_job(job_id: str, workdir: str, req: GenerateReq):
    try:
        img_w, img_h, vid_w, vid_h, sub_pt = ASPECT_MAP.get(req.aspect_ratio, ASPECT_MAP["9:16"])
        sc_count = max(3, min(12, int(req.scene_count)))

        GEN_JOBS[job_id]["message"] = f"🤖 AI က ဇာတ်လမ်း ({sc_count} ခန်း) ရေးနေပါတယ်..."
        system_prompt = (
            f"Create an engaging {sc_count}-scene Burmese video script for this topic: "
            f"'{req.prompt}'. "
            f"Return a JSON object with key 'scenes', a list of {sc_count} objects. "
            "Each object must have: "
            "'narration_my' (natural engaging Burmese voiceover, 1-2 sentences) and "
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
            narration = sc.get("narration_my", "").strip()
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
            await asyncio.to_thread(render_subtitle_png, narration, sub_path, sub_pt, req.font_family, req.font_size)

            frames = max(24, int(dur * 24) + 12)
            vf = (
                f"[0:v]scale={vid_w * 2}:{vid_h * 2}:force_original_aspect_ratio=increase,"
                f"crop={vid_w * 2}:{vid_h * 2},"
                f"zoompan=z='min(zoom+0.001,1.12)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d={frames}:s={vid_w}x{vid_h}:fps=24,setsar=1[bg];"
                f"[bg][1:v]overlay=(W-w)/2:H-h-50[subv]"
            )
            inputs = ["-i", img_path, "-i", sub_path, "-i", mp3_path]
            out_label = "[subv]"
            aud_idx = "2:a"
            if wm_png:
                vf += ";[subv][2:v]overlay=W-w-20:20[wmv]"
                inputs = ["-i", img_path, "-i", sub_path, "-i", wm_png, "-i", mp3_path]
                out_label = "[wmv]"
                aud_idx = "3:a"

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

        final_mp4 = os.path.join(workdir, "peno_ai_video.mp4")
        await asyncio.to_thread(
            subprocess.run,
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", final_mp4],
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
def generate_download(job_id: str):
    job = GEN_JOBS.pop(job_id, None)
    if not job or not job.get("out_mp4") or not os.path.exists(job["out_mp4"]):
        raise HTTPException(status_code=404, detail="ဗီဒီယို ဖိုင်မရှိပါ။")
    return FileResponse(job["out_mp4"], media_type="video/mp4", filename="peno_ai_video.mp4", background=BackgroundTask(cleanup_dir, job["workdir"]))


@app.post("/project_import_url")
async def project_import_url(req: ImportUrlReq):
    url = req.url.strip()
    if not url.startswith("http"):
        raise HTTPException(status_code=400, detail="Link မှားယွင်းနေပါသည်။")
    workdir = tempfile.mkdtemp(prefix="peno_proj_")
    out_tpl = os.path.join(workdir, "input.%(ext)s")
    try:
        cmd = [
            "yt-dlp", "--no-playlist",
            "-f", "mp4/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best",
            "--merge-output-format", "mp4",
            "-o", out_tpl, url,
        ]
        await asyncio.to_thread(subprocess.run, cmd, check=True, capture_output=True, text=True)
        files = [f for f in os.listdir(workdir) if f.startswith("input.")]
        if not files:
            raise RuntimeError("ဗီဒီယို Download ဆွဲမရပါ။")
        in_vid = os.path.join(workdir, files[0])
        dur = await asyncio.to_thread(get_duration, in_vid)
        proj_id = uuid.uuid4().hex[:12]
        PROJECTS[proj_id] = {"workdir": workdir, "in_vid": in_vid, "duration": dur, "title": url.split("/")[-1][:32] or "Imported Video", "lines": [], "custom_audio": None, "logo_path": None}
        return {"project_id": proj_id, "duration": round(dur, 1), "title": PROJECTS[proj_id]["title"]}
    except Exception as e:
        cleanup_dir(workdir)
        raise HTTPException(status_code=400, detail=f"Link မှ ဗီဒီယို ယူမရပါ: {str(e)[:150]}")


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


@app.post("/project_analyze/{project_id}")
async def project_analyze(project_id: str, req: AnalyzeReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project ရှာမတွေ့ပါ (ဖိုင်ပြန်တင်ပေးပါ)။")

    # Option A: Generate/Format Recap lines from pasted text (using ChatGPT or Gemini or direct split)
    if req.script_text.strip():
        txt = req.script_text.strip()
        if req.ai_provider == "openai" and req.openai_key.strip():
            prompt = (
                f"Turn or rewrite this story/script into engaging Burmese movie recap narration segments:\n\n{txt}\n\n"
                "Return JSON with key 'lines': a list of objects each having 'text' (1-2 clear Burmese sentences)."
            )
            raw = await asyncio.to_thread(call_openai, req.openai_key, prompt)
            data = parse_json_text(raw)
            lines = [item.get("text", "").strip() for item in data.get("lines", []) if item.get("text", "").strip()]
        elif req.gemini_key.strip():
            prompt = (
                f"Turn or rewrite this story/script into engaging Burmese movie recap narration segments:\n\n{txt}\n\n"
                "Return JSON with key 'lines': a list of objects each having 'text' (1-2 clear Burmese sentences)."
            )
            raw = await asyncio.to_thread(call_gemini, req.gemini_key, [{"text": prompt}])
            data = parse_json_text(raw)
            lines = [item.get("text", "").strip() for item in data.get("lines", []) if item.get("text", "").strip()]
        else:
            # Direct line-by-line split if no API key needed for pasted text
            lines = [l.strip() for l in re.split(r"[\n။]+", txt) if l.strip()]

        if not lines:
            raise HTTPException(status_code=500, detail="စာသား ထုတ်မရပါ။")
        proj["lines"] = lines
        return {"lines": lines}

    # Option B: Watch video via Gemini File API
    if not req.gemini_key.strip():
        raise HTTPException(status_code=400, detail="ဗီဒီယိုကြည့်ပြီး Recap ထုတ်ရန် Engine ထဲမှာ Gemini API Key ထည့်ပါ (သို့မဟုတ် စာသားတိုက်ရိုက်ထည့်ပါ)။")

    in_vid = proj["in_vid"]
    vid_dur = proj["duration"]
    workdir = proj["workdir"]
    gemini_vid = os.path.join(workdir, "gemini_proxy.mp4")

    fps_val = "2" if vid_dur > 1800 else ("4" if vid_dur > 300 else "6")
    await asyncio.to_thread(
        subprocess.run,
        [
            "ffmpeg", "-y", "-i", in_vid,
            "-vf", "scale=trunc(min(320\\,iw)/2)*2:-2", "-r", fps_val,
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "35", "-threads", "1",
            "-c:a", "aac", "-b:a", "32k", gemini_vid,
        ],
        check=True,
    )

    file_uri = await asyncio.to_thread(upload_to_gemini_files, req.gemini_key, gemini_vid, "video/mp4")
    seg_count = max(4, min(30, int(vid_dur // 20) + 2))
    style_instruction = (
        "dramatic Burmese movie recap narration (ဇာတ်လမ်းပြန်ပြောပြသလို စိတ်ဝင်စားဖွယ်)"
        if req.mode == "recap"
        else "natural Burmese dubbing/commentary matching the action"
    )
    prompt = (
        f"Watch this entire {vid_dur:.1f}-second video and write a full-length {style_instruction}. "
        f"Return JSON with key 'lines': a list of {seg_count} Burmese narration segments covering start, middle, and climax/end. "
        "Each item must have 'text' (1-2 clear, engaging Burmese sentences)."
    )
    raw = await asyncio.to_thread(
        call_gemini,
        req.gemini_key,
        [{"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}}, {"text": prompt}],
    )
    data = parse_json_text(raw)
    lines = [item.get("text", "").strip() for item in data.get("lines", []) if item.get("text", "").strip()]
    if not lines:
        raise HTTPException(status_code=500, detail="Recap စာသား ထုတ်မရပါ။")
    proj["lines"] = lines
    return {"lines": lines}


async def build_smart_cut_video(in_vid: str, vid_dur: float, target_dur: float, workdir: str) -> str:
    clip_len = 3.5
    num_clips = max(4, min(36, int(target_dur / clip_len) + 1))
    usable_dur = max(vid_dur - clip_len - 1.0, 1.0)
    step = usable_dur / num_clips

    cut_paths = []
    for i in range(num_clips):
        start_t = min(i * step, usable_dur)
        seg_out = os.path.join(workdir, f"cut_{i}.mp4")
        cmd = [
            "ffmpeg", "-y", "-ss", f"{start_t:.2f}", "-i", in_vid,
            "-t", f"{clip_len:.2f}", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1", "-an", seg_out,
        ]
        await asyncio.to_thread(subprocess.run, cmd, check=True)
        cut_paths.append(seg_out)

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
                per_d = tts_dur / len(lines)
                for idx, line_text in enumerate(lines[:20]):
                    sub_p = os.path.join(workdir, f"sub_{idx}.png")
                    await asyncio.to_thread(
                        render_subtitle_png, line_text, sub_p, sub_pt, req.font_family, req.font_size, req.sub_color
                    )
                    seg_subs.append(sub_p)
                    timings.append((idx * per_d, (idx + 1) * per_d))
        else:
            if not lines:
                raise RuntimeError("မြန်မာစာသား (Lines) အရင်ထုတ်ပါ (သို့မဟုတ် ကိုယ်ပိုင်အသံ ထည့်ပါ)။")
            RECAP_JOBS[job_id]["message"] = f"🎙️ မြန်မာအသံနဲ့ စာတန်းထိုး ({len(lines)} ပိုင်း) ဖန်တီးနေပါတယ်..."
            seg_mp3s = []
            cur_t = 0.0
            for idx, line_text in enumerate(lines):
                mp3_p = os.path.join(workdir, f"tts_{idx}.mp3")
                sub_p = os.path.join(workdir, f"sub_{idx}.png")
                await synth_tts(line_text, req.voice, mp3_p, req.voice_speed, req.voice_pitch)
                d = await asyncio.to_thread(get_duration, mp3_p)
                await asyncio.to_thread(
                    render_subtitle_png, line_text, sub_p, sub_pt, req.font_family, req.font_size, req.sub_color
                )
                seg_mp3s.append(mp3_p)
                seg_subs.append(sub_p)
                timings.append((cur_t, cur_t + d))
                cur_t += d

            tts_concat = os.path.join(workdir, "tts_concat.txt")
            with open(tts_concat, "w", encoding="utf-8") as f:
                for mp3_p in seg_mp3s:
                    f.write(f"file '{mp3_p}'\n")
            tts_mp3 = os.path.join(workdir, "recap_tts.mp3")
            await asyncio.to_thread(
                subprocess.run,
                ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", tts_concat, "-c", "copy", tts_mp3],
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
        if req.mirror:
            vf_parts.append("hflip")
        if req.anti_copy:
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

        base_chain = ",".join(vf_parts) if vf_parts else "null"
        if req.aspect_ratio in ("9:16", "16:9", "1:1"):
            _, _, tw, th, _ = ASPECT_MAP[req.aspect_ratio]
            bg_blur = "boxblur=22:6" if req.blur_mode != "none" else "eq=brightness=-0.25"
            format_filter = (
                f"[0:v]{base_chain},split=2[bg_src][fg_src];"
                f"[bg_src]scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},{bg_blur}[bg];"
                f"[fg_src]scale={tw}:{th}:force_original_aspect_ratio=decrease[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[base]"
            )
        else:
            format_filter = f"[0:v]{base_chain},scale=trunc(min(720\\,iw)/2)*2:-2,setsar=1[base]"

        inputs = ["-i", source_vid, "-i", tts_mp3]
        filter_parts = [format_filter]
        cur_v = "[base]"
        next_idx = 2

        for idx, (sub_p, (st_t, en_t)) in enumerate(zip(seg_subs[:20], timings[:20])):
            inputs.extend(["-i", sub_p])
            out_lbl = f"[sv{idx}]"
            filter_parts.append(
                f"{cur_v}[{next_idx}:v]overlay=(W-w)/2:H-h-40:enable='between(t,{st_t:.2f},{en_t:.2f})'{out_lbl}"
            )
            cur_v = out_lbl
            next_idx += 1

        if proj.get("logo_path") and os.path.exists(proj["logo_path"]):
            inputs.extend(["-i", proj["logo_path"]])
            lsz = max(40, min(220, int(req.logo_size)))
            pos_map = {
                "top_left": "20:20",
                "top_right": "W-w-20:20",
                "bottom_left": "20:H-h-20",
                "bottom_right": "W-w-20:H-h-20",
            }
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

        src_has_audio = await asyncio.to_thread(has_audio_stream, source_vid)
        if orig_audio == "low" and src_has_audio:
            filter_parts.append("[0:a]volume=0.08,asetrate=44100*1.03,aresample=44100[oa];[1:a]volume=1.0[va];[oa][va]amix=inputs=2:duration=shortest[outa]")
            audio_map = "[outa]"
        else:
            audio_map = "1:a"

        out_mp4 = os.path.join(workdir, "peno_recap_video.mp4")
        ff_cmd = [
            "ffmpeg", "-y", *inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", cur_v, "-map", audio_map,
            "-c:v", "libx264", "-preset", "ultrafast", "-threads", "1",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", out_mp4,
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
def recap_download(job_id: str):
    job = RECAP_JOBS.pop(job_id, None)
    if not job or not job.get("out_mp4") or not os.path.exists(job["out_mp4"]):
        raise HTTPException(status_code=404, detail="ဗီဒီယို ဖိုင်မရှိပါ။")
    return FileResponse(job["out_mp4"], media_type="video/mp4", filename="peno_recap_video.mp4")
