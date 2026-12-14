FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    pango1.0-tools \
    fonts-sil-padauk \
    fonts-noto-core \
    curl \
    fontconfig \
    && mkdir -p /usr/share/fonts/truetype/myanmar \
    && curl -fsSL -o /usr/share/fonts/truetype/myanmar/NotoSerifMyanmar-Regular.ttf https://github.com/google/fonts/raw/main/ofl/notoserifmyanmar/NotoSerifMyanmar-Regular.ttf || true \
    && curl -fsSL -o /usr/share/fonts/truetype/myanmar/NotoSerifMyanmar-Bold.ttf https://github.com/google/fonts/raw/main/ofl/notoserifmyanmar/NotoSerifMyanmar-Bold.ttf || true \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT:-10000}"]
