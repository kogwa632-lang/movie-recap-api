import os, json, time, uuid, random, base64, shutil, asyncio, urllib.parse, urllib.request, subprocess
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel
from google import genai
import edge_tts
from PIL import Image, ImageDraw

app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

VOICES = {
    "nilar_normal": ("my-MM-NilarNeural", "+15%", "+0Hz"),
    "nilar_fast": ("my-MM-NilarNeural", "+28%", "+10Hz"),
    "thiha_normal": ("my-MM-ThihaNeural", "+15%", "+0Hz"),
    "thiha_deep": ("my-MM-ThihaNeural", "+5%", "-20Hz"),
    "kid": ("my-MM-NilarNeural", "+20%", "+28Hz"),
    "elder": ("my-MM-ThihaNeural", "-5%", "-30Hz"),
}

SIZES = {
    "9:16": (512, 896, 720, 1280, 460, 140, "portrait vertical 9:16"),
    "16:9": (896, 512, 1280, 720, 750, 70, "landscape widescreen 16:9"),
    "1:1": (640, 640, 720, 720, 460, 85, "square 1:1"),
}

class Req(BaseModel):
    api_key: str
    prompt: str
    voice: str = "nilar_normal"
    ratio: str = "9:16"
    pollinations_key: str = ""

class RecapReq(BaseModel):
    api_key: str
    video_b64: str
    voice: str = "nilar_normal"
    style: str = "recap"

@app.get("/")
def root():
    return {"status": "Movie Recap API is running"}

def parse_json_array(txt: str):
    txt = (txt or "").strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return json.loads(txt)

def call_gemini_with_retry(api_key: str, contents):
    client = genai.Client(api_key=api_key.strip())
    last_err = None
    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=contents,
            )
            scenes = parse_json_array(resp.text)
            if isinstance(scenes, list) and len(scenes) > 0:
                return scenes[:6]
        except Exception as e:
            last_err = e
            if "503" in str(e) or "UNAVAILABLE" in str(e) or "429" in str(e):
                time.sleep(3)
                continue
            raise
    raise last_err

def fetch_image(img_prompt: str, out_path: str, idx: int, pw: int, ph: int, vw: int, vh: int, pol_key: str):
    encoded = urllib.parse.quote(img_prompt + ", cinematic lighting, high quality")
    seed = random.randint(100, 999999)
    attempts = []
    if pol_key.strip():
        attempts.append((
            f"[https://gen.pollinations.ai/image/](https://gen.pollinations.ai/image/){encoded}?model=black-forest-labs/flux.1-schnell&width={vw}&height={vh}&seed={seed}",
            {"User-Agent": "Mozilla/5.0", "Authorization": f"Bearer {pol_key.strip()}"},
        ))
    attempts.append((
        f"[https://image.pollinations.ai/prompt/](https://image.pollinations.ai/prompt/){encoded}?width={pw}&height={ph}&nologo=true&seed={seed}",
        {"User-Agent": "Mozilla/5.0"},
    ))
    attempts.append((
        f"[https://image.pollinations.ai/prompt/](https://image.pollinations.ai/prompt/){encoded}?width={pw}&height={ph}&seed={seed+1}",
        {"User-Agent": "Mozilla/5.0"},
    ))
    for url, headers in attempts:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=55) as r:
                data = r.read()
                if len(data) > 5000:
                    with open(out_path, "wb") as f:
                        f.write(data)
                    return
        except Exception:
            time.sleep(2)
    colors = [(28, 42, 72), (58, 32, 68), (24, 62, 58), (68, 44, 28)]
    im = Image.new("RGB", (vw, vh), colors[idx % len(colors)])
    draw = ImageDraw.Draw(im)
    draw.rectangle([30, 30, vw - 30, vh - 30], outline=(180, 180, 200), width=4)
    im.save(out_path, "JPEG")

def render_subtitle_png(text: str, out_png: str, sub_w: int):
    safe_txt = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    markup = f'<span font="Padauk Bold 22" foreground="#FFFFFF">{safe_txt}</span>'
    cmd = [
        "pango-view",
        "--markup",
        "--text=" + markup,
        f"--width={sub_w}",
        "--align=center",
        "--background=#000000B0",
        "--margin=14",
        "-q",
        "-o",
        out_png,
    ]
    subprocess.run(cmd, check=True)

async def make_tts(text: str, out_mp3: str, voice_id: str):
    v_name, rate, pitch = VOICES.get(voice_id, VOICES["nilar_normal"])
    comm = edge_tts.Communicate(text, v_name, rate=rate, pitch=pitch)
    await comm.save(out_mp3)

def get_duration(path: str) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path
    ]).decode().strip()
    return max(0.5, float(out))

@app.post("/generate")
async def generate_video(req: Req):
    if not req.api_key.strip() or not req.prompt.strip():
        raise HTTPException(status_code=400, detail="API Key and prompt are required")
    pw, ph, vw, vh, sub_w, sub_y, ratio_desc = SIZES.get(req.ratio, SIZES["9:16"])
    job_dir = f"/tmp/job_{uuid.uuid4().hex[:8]}"
    os.makedirs(job_dir, exist_ok=True)
    try:
        sys_prompt = (
            "Create a short 4-scene Burmese story/video script for this topic: "
            + req.prompt
            + '. Return ONLY a valid JSON array of 4 objects. Each object must have: '
            '"narration" (natural spoken Burmese, 1-2 short sentences) and '
            f'"image_prompt" (detailed English visual prompt for AI image generation, {ratio_desc} style, no text).'
        )
        try:
            scenes = call_gemini_with_retry(req.api_key, sys_prompt)
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Gemini error: {e}")

        clips = []
        for i, sc in enumerate(scenes):
            narration = str(sc.get("narration", "")).strip()
            img_prompt = str(sc.get("image_prompt", req.prompt)).strip()
            if not narration:
                continue
            img_path = os.path.join(job_dir, f"img_{i}.jpg")
            aud_path = os.path.join(job_dir, f"aud_{i}.mp3")
            sub_path = os.path.join(job_dir, f"sub_{i}.png")
            clip_path = os.path.join(job_dir, f"clip_{i}.mp4")

            if i > 0:
                time.sleep(2)
            fetch_image(img_prompt, img_path, i, pw, ph, vw, vh, req.pollinations_key)
            await make_tts(narration, aud_path, req.voice)
            render_subtitle_png(narration, sub_path, sub_w)

            ff_cmd = [
                "ffmpeg", "-y",
                "-loop", "1", "-i", img_path,
                "-i", sub_path,
                "-i", aud_path,
                "-filter_complex",
                f"[0:v]scale={vw}:{vh}:force_original_aspect_ratio=increase,crop={vw}:{vh},setsar=1[bg];[bg][1:v]overlay=(W-w)/2:H-h-{sub_y}[v]",
                "-map", "[v]", "-map", "2:a",
                "-c:v", "libx264", "-preset", "ultrafast", "-tune", "stillimage",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                "-shortest", clip_path,
            ]
            subprocess.run(ff_cmd, check=True)
            clips.append(clip_path)

        if not clips:
            raise HTTPException(status_code=500, detail="No clips generated")

        list_file = os.path.join(job_dir, "clips.txt")
        with open(list_file, "w") as f:
            for c in clips:
                f.write(f"file '{c}'\n")

        final_mp4 = os.path.join(job_dir, "final.mp4")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_file, "-c", "copy", final_mp4],
            check=True,
        )
        return FileResponse(
            final_mp4,
            media_type="video/mp4",
            filename="myanmar_ai_video.mp4",
            background=BackgroundTask(shutil.rmtree, job_dir, ignore_errors=True),
        )
    except HTTPException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/recap")
async def recap_video(req: RecapReq):
    if not req.api_key.strip() or not req.video_b64.strip():
        raise HTTPException(status_code=400, detail="API Key and video are required")
    job_dir = f"/tmp/recap_{uuid.uuid4().hex[:8]}"
    os.makedirs(job_dir, exist_ok=True)
    in_mp4 = os.path.join(job_dir, "input.mp4")
    uploaded_file = None
    client = genai.Client(api_key=req.api_key.strip())
    try:
        raw_b64 = req.video_b64.split(",", 1)[-1]
        with open(in_mp4, "wb") as f:
            f.write(base64.b64decode(raw_b64))

        uploaded_file = client.files.upload(file=in_mp4)
        for _ in range(30):
            info = client.files.get(name=uploaded_file.name)
            st = getattr(info.state, "name", str(info.state))
            if st == "ACTIVE":
                break
            if st == "FAILED":
                raise RuntimeError("Video processing failed on Gemini")
            time.sleep(2)

        style_inst = (
            "engaging Burmese movie recap narration explaining what happens step by step"
            if req.style == "recap"
            else "natural Burmese dubbing translating/summarizing the video dialogue and action"
        )
        recap_prompt = (
            f"Watch this video carefully and create a {style_inst}. "
            "Return ONLY a valid JSON array of 4 to 6 sequential objects covering the whole video from start to finish. "
            'Each object must have ONLY: "narration" (natural spoken Burmese, 1-2 short sentences).'
        )
        try:
            scenes = call_gemini_with_retry(req.api_key, [uploaded_file, recap_prompt])
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Gemini error: {e}")

        aud_files = []
        sub_files = []
        timings = []
        cur_t = 0.0
        for i, sc in enumerate(scenes):
            narration = str(sc.get("narration", "")).strip()
            if not narration:
                continue
            aud_path = os.path.join(job_dir, f"aud_{i}.mp3")
            sub_path = os.path.join(job_dir, f"sub_{i}.png")
            await make_tts(narration, aud_path, req.voice)
            render_subtitle_png(narration, sub_path, 420)
            dur = get_duration(aud_path)
            aud_files.append(aud_path)
            sub_files.append(sub_path)
            timings.append((cur_t, cur_t + dur))
            cur_t += dur

        if not aud_files:
            raise HTTPException(status_code=500, detail="No recap narration generated")

        aud_list = os.path.join(job_dir, "auds.txt")
        with open(aud_list, "w") as f:
            for a in aud_files:
                f.write(f"file '{a}'\n")
        full_aud = os.path.join(job_dir, "full_aud.mp3")
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", aud_list, "-c", "copy", full_aud],
            check=True,
        )

        vid_dur = get_duration(in_mp4)
        speed_factor = cur_t / vid_dur if vid_dur > 0 else 1.0
        inputs = ["-i", in_mp4, "-i", full_aud]
        for s in sub_files:
            inputs.extend(["-i", s])

        fc = [f"[0:v]scale=trunc(min(720\\,iw)/2)*2:-2,setpts={speed_factor:.4f}*PTS[v0]"]
        prev = "v0"
        for idx, (st, en) in enumerate(timings):
            inp_idx = idx + 2
            nxt = f"v{idx+1}"
            fc.append(f"[{prev}][{inp_idx}:v]overlay=(W-w)/2:H-h-90:enable='between(t,{st:.2f},{en:.2f})'[{nxt}]")
            prev = nxt

        final_mp4 = os.path.join(job_dir, "recap_final.mp4")
        ff_cmd = [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", ";".join(fc),
            "-map", f"[{prev}]", "-map", "1:a",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
            "-shortest", final_mp4,
        ]
        subprocess.run(ff_cmd, check=True)
        return FileResponse(
            final_mp4,
            media_type="video/mp4",
            filename="myanmar_recap_video.mp4",
            background=BackgroundTask(shutil.rmtree, job_dir, ignore_errors=True),
        )
    except HTTPException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if uploaded_file is not None:
            try:
                client.files.delete(name=uploaded_file.name)
            except Exception:
                pass
