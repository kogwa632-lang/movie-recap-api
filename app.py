import ast
import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

import edge_tts
from fastapi import FastAPI, HTTPException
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


class GenerateReq(BaseModel):
    prompt: str
    gemini_key: str
    pollinations_key: str = ""
    voice: str = "thiha_normal"
    aspect_ratio: str = "9:16"


class RecapReq(BaseModel):
    video_base64: str
    mime_type: str = "video/mp4"
    gemini_key: str
    voice: str = "thiha_normal"
    mode: str = "recap"
    anti_copy: bool = True
    mirror: bool = True
    watermark: str = ""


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
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=502, detail=f"Gemini API Error ({e.code}): {err_body[:300]}")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Gemini Error: {str(e)}")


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
    markup = (
        f'<span font_desc="Padauk Bold 22" foreground="#FFFFFF">{text}</span>'
    )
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
    safe_text = (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .strip()
    )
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

            safe_sub = narration.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            render_subtitle_png(safe_sub, sub_path, width_pt=sub_pt)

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
                "veryfast",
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
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                concat_txt,
                "-c",
                "copy",
                final_mp4,
            ],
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


@app.post("/recap")
async def recap_video(req: RecapReq):
    if not req.gemini_key.strip():
        raise HTTPException(status_code=400, detail="Gemini API Key ထည့်ပေးပါ။")
    if not req.video_base64.strip():
        raise HTTPException(status_code=400, detail="ဗီဒီယို ဖိုင်ရွေးပေးပါ။")

    workdir = tempfile.mkdtemp(prefix="peno_recap_")
    try:
        b64_data = req.video_base64.split(",")[-1]
        raw_bytes = base64.b64decode(b64_data)
        if len(raw_bytes) > 22 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="ဗီဒီယိုဖိုင် 20MB ထက် မကျော်ရပါ။")

        in_vid = os.path.join(workdir, "input.mp4")
        Path(in_vid).write_bytes(raw_bytes)
        vid_dur = get_duration(in_vid)

        style_instruction = (
            "dramatic Burmese movie recap narration (ဇာတ်လမ်းပြန်ပြောပြသလို)"
            if req.mode == "recap"
            else "natural Burmese dubbing/commentary matching the action"
        )
        prompt = (
            f"Watch this {vid_dur:.1f}s video and write a {style_instruction}. "
            "Return JSON with key 'lines': a list of 2 to 4 short Burmese narration segments "
            "that fit smoothly inside the video duration. Each item must have 'text' (Burmese string)."
        )

        raw = call_gemini(
            req.gemini_key,
            [
                {"inlineData": {"mimeType": req.mime_type, "data": b64_data}},
                {"text": prompt},
            ],
        )
        data = parse_json_text(raw)
        lines = [item.get("text", "").strip() for item in data.get("lines", []) if item.get("text", "").strip()]
        if not lines:
            raise HTTPException(status_code=500, detail="Recap စာသား ထုတ်မရပါ။")

        full_text = " ".join(lines)
        tts_mp3 = os.path.join(workdir, "recap_tts.mp3")
        await synth_tts(full_text, req.voice, tts_mp3)

        sub_png = os.path.join(workdir, "recap_sub.png")
        sub_text = "\n".join(lines[:3])
        safe_sub = sub_text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        render_subtitle_png(safe_sub, sub_png, width_pt=420)

        vf_parts = []
        if req.mirror:
            vf_parts.append("hflip")
        if req.anti_copy:
            vf_parts.append("crop=trunc(iw*0.92/2)*2:trunc(ih*0.92/2)*2")
            vf_parts.append("eq=contrast=1.06:saturation=1.12:brightness=0.02")
        vf_parts.append("scale=trunc(min(720\\,iw)/2)*2:-2")

        filter_chain = f"[0:v]{','.join(vf_parts)}[base];[base][1:v]overlay=(W-w)/2:H-h-30[subv]"
        inputs = ["-i", in_vid, "-i", sub_png, "-i", tts_mp3]
        final_v_label = "[subv]"

        if req.watermark.strip():
            wm_png = os.path.join(workdir, "watermark.png")
            render_watermark_png(req.watermark.strip(), wm_png)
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
            "veryfast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            out_mp4,
        ]
        subprocess.run(ff_cmd, check=True)

        return FileResponse(
            out_mp4,
            media_type="video/mp4",
            filename="peno_recap_video.mp4",
            background=BackgroundTask(cleanup_dir, workdir),
        )
    except Exception as e:
        cleanup_dir(workdir)
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=500, detail=str(e))
