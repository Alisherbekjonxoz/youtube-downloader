# Media yuklovchi Telegram bot

YouTube, Instagram, Pinterest va TikTok havolasini yuborsangiz, bot MP3 yoki MP4 formatida yuklab beradi. Til: o'zbekcha, inglizcha, ruscha (/lang).

Bot aiogram 3 va yt-dlp asosida yozilgan. Video 720p gacha, fayl hajmi 45 MB gacha. Bitta foydalanuvchi bir vaqtda bitta yuklash qila oladi.

## Ishga tushirish

Python 3.10 yoki undan yangisi va ffmpeg kerak. ffmpeg MP3 ga o'tkazish va video birlashtirish uchun ishlatiladi.

```
git clone <repo-manzili>
cd <repo-papkasi>
python -m venv venv
source venv/bin/activate        # Windowsda: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # ichiga BOT_TOKEN ni yozing
python bot.py
```

Tokenni @BotFather dan olasiz. Uni hech qachon kodga yoki GitHubga yozmang, faqat .env faylda tursin.

## Docker

```
docker build -t media-bot .
docker run -d --env-file .env --restart unless-stopped media-bot
```

Railway yoki Render kabi hostingda Dockerfile o'zi taniladi. BOT_TOKEN ni hosting sozlamalaridagi Variables bo'limiga qo'shing.

## Sozlamalar

BOT_TOKEN majburiy. Qolganlari ixtiyoriy.

PROXY_URL: bot Telegramga yoki saytlarga proxy orqali chiqsin desangiz, masalan socks5://127.0.0.1:1080.

COOKIES_FILE: cookie fayl yo'li. Instagram ko'pincha kirgan akkaunt cookie'sini so'raydi, serverdagi YouTube ham shunday. Faylni brauzer kengaytmasi bilan Netscape formatida eksport qiling va GitHubga qo'shmang.

MAX_PARALLEL_DOWNLOADS: serverda bir vaqtda nechta yuklash ketishi, standart 3.

## Eslatma

Saytlar o'zgarib turgani uchun yt-dlp vaqti-vaqti bilan eskirib qoladi. Yuklash to'satdan ishlamay qolsa, avval `pip install -U yt-dlp` ni sinab ko'ring.
