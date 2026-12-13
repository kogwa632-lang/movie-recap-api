import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import edge_tts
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

RECAP_JOBS = {}


class GenerateReq(BaseModel):
    prompt: str
    gemini_key: str
    pollinations_key: str = ""
    voice: str = "thiha_normal"
    aspect_ratio: str = "9:16"


def cleanup_dir(path: str):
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
        with urllib.request.urlopen(req, timeout=180) as resp:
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
    start_req = urllib.request.Request(
        start_url,
        data=json.dumps({"file": {"display_name": "recap_video"}}).encode("utf-8"),
        headers=start_headers,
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
        import time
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
    return max(float(out), 1.5)


def render_subtitle_png(text: str, out_png: str, width_pt: int = 460):
    safe_text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    markup = f'<span font_desc="Padauk Bold 22" foreground="#FFFFFF">{safe_text}</span>'
    subprocess.run(
        [
            "pango-view",
            "--no-display",
            "--markup",
            "--background=#000000B0",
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
        headers = {"Authorization": f"Bearer {api_key.strip()}", "User-Agent": "PenoAIStudio/1.0"}
    else:
        url = f"https://image.pollinations.ai/prompt/{encoded}?width={w}&height={h}&nologo=true"
        headers = {"User-Agent": "PenoAIStudio/1.0"}

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            Path(out_img).write_bytes(resp.read())
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Image Gen Error: {str(e)}")


@app.get("/")
def health_check():
    return {"status": "ok", "service": "PENO AI STUDIO"}


@app.post("/generate")
async def generate_video(req: GenerateReq):
    if not req.gemini_key.strip():
        raise HTTPException(status_code=400, detail="Gemini API Key ထည့်ပေးပါ။")
    if not req.prompt.strip():
        raise HTTPException(status_code=400, detail="ဇာတ်လမ်း/အကြောင်းအရာ ရေးပေးပါ။")

    img_w, img_h, vid_w, vid_h, sub_pt = ASPECT_MAP.get(req.aspect_ratio, ASPECT_MAP["9:16"])

    system_prompt = (
        "Create a short 4-scene Burmese video script for this topic: "
        f"'{req.prompt}'. "
        "Return a JSON object with key 'scenes', a list of 4 objects. "
        "Each object must have: "
        "'narration_my' (natural engaging Burmese voiceover sentence, 1-2 sentences) and "
        "'image_prompt' (detailed English visual prompt for AI image generation, cinematic, no text)."
    )
    raw = call_gemini(req.gemini_key, [{"text": system_prompt}])
    data = parse_json_text(raw)
    scenes = data.get("scenes", [])[:5]
    if not scenes:
        raise HTTPException(status_code=500, detail="Script ထုတ်မရပါ။")

    workdir = tempfile.mkdtemp(prefix="peno_gen_")
    try:
        clip_paths = []
        for idx, sc in enumerate(scenes):
            narration = sc.get("narration_my", "").strip()
            img_prompt = sc.get("image_prompt", req.prompt).strip()
            if not narration:
                continue

            img_path = os.path.join(workdir, f"img_{idx}.jpg")
            mp3_path = os.path.join(workdir, f"aud_{idx}.mp3")
            sub_path = os.path.join(workdir, f"sub_{idx}.png")
            clip_path = os.path.join(workdir, f"clip_{idx}.mp4")

            fetch_pollinations_image(img_prompt, img_path, img_w, img_h, req.pollinations_key)
            await synth_tts(narration, req.voice, mp3_path)
            dur = get_duration(mp3_path)
            render_subtitle_png(narration, sub_path, width_pt=sub_pt)

            ff_cmd = [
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
                f"[bg][1:v]overlay=(W-w)/2:H-h-40[outv]",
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
                "-threads",
                "1",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-shortest",
                clip_path,
            ]
            subprocess.run(ff_cmd, check=True)
            clip_paths.append(clip_path)

        concat_txt = os.path.join(workdir, "concat.txt")
        with open(concat_txt, "w", encoding="utf-8") as f:
            for cp in clip_paths:
                f.write(f"file '{cp}'\n")

        final_mp4 = os.path.join(workdir, "peno_ai_video.mp4")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", concat_txt, "-c", "copy", final_mp4],
            check=True,
        )
        return FileResponse(
            final_mp4,
            media_type="video/mp4",
            filename="peno_ai_video.mp4",
            background=BackgroundTask(cleanup_dir, workdir),
        )
    except Exception as e:
        cleanup_dir(workdir)
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=str(e))


async def process_recap_job(
    job_id: str,
    workdir: str,
    in_vid: str,
    gemini_key: str,
    voice: str,
    mode: str,
    anti_copy: bool,
    mirror: bool,
    watermark: str,
):
    try:
        RECAP_JOBS[job_id]["message"] = "⏳ ဗီဒီယိုကို AI ဖတ်နိုင်အောင် ပြင်ဆင်နေပါတယ်..."
        vid_dur = get_duration(in_vid)
        gemini_vid = os.path.join(workdir, "gemini_proxy.mp4")

        await asyncio.to_thread(
            subprocess.run,
            [
                "ffmpeg",
                "-y",
                "-i",
                in_vid,
                "-vf",
                "scale=trunc(min(360\\,iw)/2)*2:-2",
                "-r",
                "6",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "32",
                "-threads",
                "1",
                "-c:a",
                "aac",
                "-b:a",
                "48k",
                gemini_vid,
            ],
            check=True,
        )

        RECAP_JOBS[job_id]["message"] = "🤖 AI က ဗီဒီယိုတစ်ခုလုံးကို ကြည့်ရှုပြီး ဇာတ်လမ်းရေးနေပါတယ်..."
        file_uri = await asyncio.to_thread(upload_to_gemini_files, gemini_key, gemini_vid, "video/mp4")

        seg_count = max(3, min(18, int(vid_dur // 12) + 1))
        style_instruction = (
            "dramatic Burmese movie recap narration (ဇာတ်လမ်းပြန်ပြောပြသလို)"
            if mode == "recap"
            else "natural Burmese dubbing/commentary matching the action"
        )
        prompt = (
            f"Watch this entire {vid_dur:.1f}-second video and write a full-length {style_instruction}. "
            f"Return JSON with key 'lines': a list of {seg_count} Burmese narration segments covering the start, middle, and end. "
            "Each item must have 'text' (1-2 clear Burmese sentences)."
        )

        raw = await asyncio.to_thread(
            call_gemini,
            gemini_key,
            [
                {"fileData": {"mimeType": "video/mp4", "fileUri": file_uri}},
                {"text": prompt},
            ],
        )
        data = parse_json_text(raw)
        lines = [item.get("text", "").strip() for item in data.get("lines", []) if item.get("text", "").strip()]
        if not lines:
            raise RuntimeError("Recap စာသား ထုတ်မရပါ။")

        RECAP_JOBS[job_id]["message"] = "🎙️ မြန်မာအသံနဲ့ စာတန်းထိုး ဖန်တီးနေပါတယ်..."
        full_text = " ".join(lines)
        tts_mp3 = os.path.join(workdir, "recap_tts.mp3")
        await synth_tts(full_text, voice, tts_mp3)

        sub_png = os.path.join(workdir, "recap_sub.png")
        sub_text = "\n".join(lines[:3])
        await asyncio.to_thread(render_subtitle_png, sub_text, sub_png, 420)

        RECAP_JOBS[job_id]["message"] = "🎬 Anti-Copy + ဗီဒီယို ပေါင်းစပ်နေပါတယ် (ခဏစောင့်ပါ)..."
        vf_parts = []
        if mirror:
            vf_parts.append("hflip")
        if anti_copy:
            vf_parts.append("crop=trunc(iw*0.92/2)*2:trunc(ih*0.92/2)*2")
            vf_parts.append("eq=contrast=1.06:saturation=1.12:brightness=0.02")
        vf_parts.append("scale=trunc(min(720\\,iw)/2)*2:-2")

        filter_chain = f"[0:v]{','.join(vf_parts)}[base];[base][1:v]overlay=(W-w)/2:H-h-30[subv]"
        inputs = ["-i", in_vid, "-i", sub_png, "-i", tts_mp3]
        final_v_label = "[subv]"

        if watermark.strip():
            wm_png = os.path.join(workdir, "watermark.png")
            await asyncio.to_thread(render_watermark_png, watermark.strip(), wm_png)
            inputs = ["-i", in_vid, "-i", sub_png, "-i", wm_png, "-i", tts_mp3]
            filter_chain += ";[subv][2:v]overlay=W-w-20:20[wmv]"
            final_v_label = "[wmv]"
            audio_idx = "3:a"
        else:
            audio_idx = "2:a"

        out_mp4 = os.path.join(workdir, "peno_recap_video.mp4")
        ff_cmd = [
            "ffmpeg",
            "-y",
            *inputs,
            "-filter_complex",
            filter_chain,
            "-map",
            final_v_label,
            "-map",
            audio_idx,
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-threads",
            "1",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            out_mp4,
        ]
        await asyncio.to_thread(subprocess.run, ff_cmd, check=True)

        RECAP_JOBS[job_id]["status"] = "done"
        RECAP_JOBS[job_id]["out_mp4"] = out_mp4
        RECAP_JOBS[job_id]["message"] = "✅ Recap ဗီဒီယို ဖန်တီးပြီးပါပြီ!"
    except Exception as e:
        RECAP_JOBS[job_id]["status"] = "error"
        RECAP_JOBS[job_id]["message"] = f"❌ Error: {str(e)}"
        cleanup_dir(workdir)


@app.post("/recap_start")
async def recap_start(
    request: Request,
    gemini_key: str = "",
    voice: str = "nilar_fast",
    mode: str = "recap",
    anti_copy: bool = True,
    mirror: bool = True,
    watermark: str = "",
):
    if not gemini_key.strip():
        raise HTTPException(status_code=400, detail="Gemini API Key ထည့်ပေးပါ။")

    workdir = tempfile.mkdtemp(prefix="peno_recap_")
    in_vid = os.path.join(workdir, "input.mp4")
    total_bytes = 0
    try:
        with open(in_vid, "wb") as f:
            async for chunk in request.stream():
                total_bytes += len(chunk)
                if total_bytes > 150 * 1024 * 1024:
                    raise HTTPException(status_code=400, detail="ဗီဒီယိုဖိုင် 150MB ထက် မကျော်ရပါ။")
                f.write(chunk)
        if total_bytes == 0:
            raise HTTPException(status_code=400, detail="ဗီဒီယို ဖိုင်ရွေးပေးပါ။")
    except Exception as e:
        cleanup_dir(workdir)
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=str(e))

    job_id = uuid.uuid4().hex[:12]
    RECAP_JOBS[job_id] = {
        "status": "processing",
        "message": "⏳ ဗီဒီယို လက်ခံရရှိပြီး စတင်နေပါပြီ...",
        "workdir": workdir,
        "out_mp4": None,
    }
    asyncio.create_task(
        process_recap_job(job_id, workdir, in_vid, gemini_key, voice, mode, anti_copy, mirror, watermark)
    )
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
    return FileResponse(
        job["out_mp4"],
        media_type="video/mp4",
        filename="peno_recap_video.mp4",
        background=BackgroundTask(cleanup_dir, job["workdir"]),
    )
