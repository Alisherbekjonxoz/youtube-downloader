FROM python:3.12-slim

# ffmpeg: MP3 va video birlashtirish uchun
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# deno: yt-dlp YouTube formatlarini ochish uchun JS runtime sifatida ishlatadi
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

CMD ["python", "bot.py"]
