import os, json, time, uuid, random, shutil, asyncio, urllib.parse, urllib.request, subprocess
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

class Req(BaseModel):
    api_key: str
    prompt: str
    voice: str = "nilar_normal"

@app.get("/")
def root():
    return {"status": "Movie Recap API is running"}

def call_gemini_with_retry(api_key: str, prompt: str):
    client = genai.Client(api_key=api_key.strip())
    sys_prompt = (
        "Create a short 4-scene Burmese story/video script for this topic: "
        + prompt
        + '. Return ONLY a valid JSON array of 4 objects. Each object must have: '
        '"narration" (natural spoken Burmese, 1-2 short sentences) and '
        '"image_prompt" (detailed English visual prompt for AI image generation, portrait vertical 9:16 style, no text).'
    )
    last_err = None
    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=sys_prompt,
            )
            txt = (resp.text or "").strip()
            if txt.startswith("```"):
                lines = txt.splitlines()
                if lines[0].startswith("```"):
                    lines = lines[1:]
                if lines and lines[-1].startswith("```"):
                    lines = lines[:-1]
                txt = "\n".join(lines).strip()
            scenes = json.loads(txt)
            if isinstance(scenes, list) and len(scenes) > 0:
                return scenes[:5]
        except Exception as e:
            last_err = e
            if "503" in str(e) or "UNAVAILABLE" in str(e) or "429" in str(e):
                time.sleep(3)
                continue
            raise
    raise last_err

def fetch_image(img_prompt: str, out_path: str, idx: int):
    encoded = urllib.parse.quote(img_prompt + ", vertical 9:16, cinematic lighting, high quality")
    seed = random.randint(100, 999999)
    urls = [
        f"[https://image.pollinations.ai/prompt/](https://image.pollinations.ai/prompt/){encoded}?width=720&height=1280&model=flux&nologo=true&seed={seed}",
        f"[https://image.pollinations.ai/prompt/](https://image.pollinations.ai/prompt/){encoded}?width=720&height=1280&model=turbo&nologo=true&seed={seed+1}",
    ]
    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0",
                    "Referer": "[https://movie-recap-app-tb8k.onrender.com/](https://movie-recap-app-tb8k.onrender.com/)",
                },
            )
            with urllib.request.urlopen(req, timeout=55) as r:
                data = r.read()
                if len(data) > 5000:
                    with open(out_path, "wb") as f:
                        f.write(data)
                    return
        except Exception:
            time.sleep(3)
    colors = [(28, 42, 72), (58, 32, 68), (24, 62, 58), (68, 44, 28)]
    im = Image.new("RGB", (720, 1280), colors[idx % len(colors)])
    draw = ImageDraw.Draw(im)
    draw.rectangle([40, 40, 680, 1240], outline=(180, 180, 200), width=4)
    im.save(out_path, "JPEG")

def render_subtitle_png(text: str, out_png: str):
    safe_txt = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    markup = f'<span font="Padauk Bold 24" foreground="#FFFFFF">{safe_txt}</span>'
    cmd = [
        "pango-view",
        "--markup",
        "--text=" + markup,
        "--width=580",
        "--align=center",
        "--background=#000000B0",
        "--margin=16",
        "-q",
        "-o",
        out_png,
    ]
    subprocess.run(cmd, check=True)

async def make_tts(text: str, out_mp3: str, voice_id: str):
    v_name, rate, pitch = VOICES.get(voice_id, VOICES["nilar_normal"])
    comm = edge_tts.Communicate(text, v_name, rate=rate, pitch=pitch)
    await comm.save(out_mp3)

@app.post("/generate")
async def generate_video(req: Req):
    if not req.api_key.strip() or not req.prompt.strip():
        raise HTTPException(status_code=400, detail="API Key and prompt are required")
    job_dir = f"/tmp/job_{uuid.uuid4().hex[:8]}"
    os.makedirs(job_dir, exist_ok=True)
    try:
        try:
            scenes = call_gemini_with_retry(req.api_key, req.prompt)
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
                time.sleep(3)
            fetch_image(img_prompt, img_path, i)
            await make_tts(narration, aud_path, req.voice)
            render_subtitle_png(narration, sub_path)

            ff_cmd = [
                "ffmpeg", "-y",
                "-loop", "1", "-i", img_path,
                "-i", sub_path,
                "-i", aud_path,
                "-filter_complex",
                "[0:v]scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1[bg];[bg][1:v]overlay=(W-w)/2:H-h-140[v]",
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
