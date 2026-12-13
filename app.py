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
PROJECTS = {}  # project_id -> {workdir, in_vid, duration, title, lines}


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


class UploadFinishReq(BaseModel):
    gemini_key: str
    voice: str = "nilar_fast"
    mode: str = "recap"
    aspect_ratio: str = "9:16"
    anti_copy: bool = True
    mirror: bool = True
    smart_cut: bool = True
    orig_audio: str = "mute"
    watermark: str = ""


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
    return max(float(out), 1.0)


def has_audio_stream(media_path: str) -> bool:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            media_path,
        ],
        text=True,
    ).strip()
    return bool(out)


def render_subtitle_png(text: str, out_png: str, width_pt: int = 460):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    markup = f'<span font_desc="Padauk Bold 22" foreground="#FFFFFF">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view",
            "--no-display",
            "--markup",
            "--background=#000000B8",
            "--margin=14",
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
        headers = {"Authorization": f"Bearer {api_key.strip()}", "User-Agent": "PenoAIStudio/2.0"}
    else:
        url = f"https://image.pollinations.ai/prompt/{encoded}?width={w}&height={h}&nologo=true"
        headers = {"User-Agent": "PenoAIStudio/2.0"}

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            Path(out_img).write_bytes(resp.read())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Image Gen Error: {str(e)}")


@app.get("/")
def health_check():
    return {"status": "ok", "service": "PENO AI STUDIO v3"}


# ---------------- AI VIDEO (ENGINE TAB) ----------------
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
        raw = await asyncio.to_thread(call_gemini, req.gemini_key, [{"text": system_prompt}])
        data = parse_json_text(raw)
        scenes = data.get("scenes", [])[:sc_count]
        if not scenes:
            raise RuntimeError("Script ထုတ်မရပါ။")

        wm_png = None
        if req.watermark.strip():
            wm_png = os.path.join(workdir, "watermark.png")
            await asyncio.to_thread(render_watermark_png, req.watermark.strip(), wm_png)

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
            await asyncio.to_thread(render_subtitle_png, narration, sub_path, sub_pt)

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
    if not req.gemini_key.strip():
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


# ---------------- VIDEO PROJECTS (VIDEOS -> VOICE -> EXPORT) ----------------
@app.post("/project_import_url")
async def project_import_url(req: ImportUrlReq):
    url = req.url.strip()
    if not url.startswith("http"):
        raise HTTPException(status_code=400, detail="Link မှားယွင်းနေပါသည်။")
    workdir = tempfile.mkdtemp(prefix="peno_proj_")
    out_tpl = os.path.join(workdir, "input.%(ext)s")
    try:
        cmd = [
            "yt-dlp",
            "--no-playlist",
            "-f", "mp4/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best",
            "--merge-output-format", "mp4",
            "--max-filesize", "500M",
            "-o", out_tpl,
            url,
        ]
        await asyncio.to_thread(subprocess.run, cmd, check=True, capture_output=True, text=True)
        files = [f for f in os.listdir(workdir) if f.startswith("input.")]
        if not files:
            raise RuntimeError("ဗီဒီယို Download ဆွဲမရပါ။")
        in_vid = os.path.join(workdir, files[0])
        dur = await asyncio.to_thread(get_duration, in_vid)
        proj_id = uuid.uuid4().hex[:12]
        PROJECTS[proj_id] = {"workdir": workdir, "in_vid": in_vid, "duration": dur, "title": url.split("/")[-1][:32] or "Imported Video", "lines": []}
        return {"project_id": proj_id, "duration": round(dur, 1), "title": PROJECTS[proj_id]["title"]}
    except Exception as e:
        cleanup_dir(workdir)
        raise HTTPException(status_code=400, detail=f"Link မှ ဗီဒီယို ယူမရပါ (ဖိုင်အနေနဲ့ ရွေးတင်ကြည့်ပါ): {str(e)[:150]}")


@app.post("/recap_upload_init")
def recap_upload_init(req: UploadInitReq):
    if req.total_size > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="ဗီဒီယိုဖိုင် 500MB ထက် မကျော်ရပါ။")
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
        raise HTTPException(status_code=400, detail="ဗီဒီယိုဖိုင် 500MB ထက် မကျော်ရပါ။")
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
    PROJECTS[proj_id] = {"workdir": up["workdir"], "in_vid": up["in_vid"], "duration": dur, "title": up["title"], "lines": []}
    return {"project_id": proj_id, "duration": round(dur, 1), "title": up["title"]}


@app.post("/project_analyze/{project_id}")
async def project_analyze(project_id: str, req: AnalyzeReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project ရှာမတွေ့ပါ (ဖိုင်ပြန်တင်ပေးပါ)။")
    if not req.gemini_key.strip():
        raise HTTPException(status_code=400, detail="Engine Tab ထဲမှာ Gemini API Key အရင်ထည့်ပါ။")

    in_vid = proj["in_vid"]
    vid_dur = proj["duration"]
    workdir = proj["workdir"]
    gemini_vid = os.path.join(workdir, "gemini_proxy.mp4")

    fps_val = "4" if vid_dur > 300 else "6"
    await asyncio.to_thread(
        subprocess.run,
        [
            "ffmpeg", "-y", "-i", in_vid,
            "-vf", "scale=trunc(min(320\\,iw)/2)*2:-2", "-r", fps_val,
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "34", "-threads", "1",
            "-c:a", "aac", "-b:a", "32k", gemini_vid,
        ],
        check=True,
    )

    file_uri = await asyncio.to_thread(upload_to_gemini_files, req.gemini_key, gemini_vid, "video/mp4")
    seg_count = max(4, min(28, int(vid_dur // 18) + 2))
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
        if not lines:
            raise RuntimeError("Voice Tab ထဲမှာ မြန်မာစာသား (Lines) အရင်ထုတ်ပါ။")

        RECAP_JOBS[job_id]["message"] = f"🎙️ မြန်မာအသံနဲ့ စာတန်းထိုး ({len(lines)} ပိုင်း) ဖန်တီးနေပါတယ်..."
        seg_mp3s, seg_subs, timings = [], [], []
        cur_t = 0.0
        sub_pt = 460 if req.aspect_ratio in ("9:16", "1:1") else 700

        for idx, line_text in enumerate(lines):
            mp3_p = os.path.join(workdir, f"tts_{idx}.mp3")
            sub_p = os.path.join(workdir, f"sub_{idx}.png")
            await synth_tts(line_text, req.voice, mp3_p)
            d = await asyncio.to_thread(get_duration, mp3_p)
            await asyncio.to_thread(render_subtitle_png, line_text, sub_p, sub_pt)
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

        source_vid = in_vid
        orig_audio = req.orig_audio
        if req.smart_cut and vid_dur > tts_dur + 4.0:
            RECAP_JOBS[job_id]["message"] = "✂️ Copyright လွတ်အောင် ဇာတ်ဝင်ခန်းတိုလေးတွေ ဖြတ်ဆက်နေပါတယ်..."
            source_vid = await build_smart_cut_video(in_vid, vid_dur, tts_dur, workdir)
            orig_audio = "mute"

        RECAP_JOBS[job_id]["message"] = "🛡️ Anti-Copy + TT/YT/FB Format ပေါင်းစပ်နေပါတယ်..."
        vf_parts = []
        if req.mirror:
            vf_parts.append("hflip")
        if req.anti_copy:
            vf_parts.append("crop=trunc(iw*0.90/2)*2:trunc(ih*0.90/2)*2")
            vf_parts.append("eq=contrast=1.07:saturation=1.14:brightness=0.02:gamma=1.03")
            vf_parts.append("setpts=0.95*PTS")

        base_chain = ",".join(vf_parts) if vf_parts else "null"
        if req.aspect_ratio in ("9:16", "16:9", "1:1"):
            _, _, tw, th, _ = ASPECT_MAP[req.aspect_ratio]
            format_filter = (
                f"[0:v]{base_chain},split=2[bg_src][fg_src];"
                f"[bg_src]scale={tw}:{th}:force_original_aspect_ratio=increase,crop={tw}:{th},boxblur=20:5[bg];"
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

        if req.watermark.strip():
            wm_png = os.path.join(workdir, "watermark.png")
            await asyncio.to_thread(render_watermark_png, req.watermark.strip(), wm_png)
            inputs.extend(["-i", wm_png])
            filter_parts.append(f"{cur_v}[{next_idx}:v]overlay=W-w-20:20[wmv]")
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
        RECAP_JOBS[job_id]["message"] = "✅ ဗီဒီယို Export ပြီးပါပြီ!"
    except Exception as e:
        RECAP_JOBS[job_id]["status"] = "error"
        RECAP_JOBS[job_id]["message"] = f"❌ Error: {str(e)}"


@app.post("/project_export/{project_id}")
async def project_export(project_id: str, req: ExportReq):
    proj = PROJECTS.get(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project ရှာမတွေ့ပါ (ဖိုင်ပြန်တင်ပေးပါ)။")
    job_id = uuid.uuid4().hex[:12]
    RECAP_JOBS[job_id] = {"status": "processing", "message": "⏳ Export စတင်နေပါပြီ...", "workdir": proj["workdir"], "out_mp4": None}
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
