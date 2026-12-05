import asyncio
import glob
import html
import json
import logging
import os
import re
import shutil
import subprocess
import uuid
import sys
from typing import Awaitable, Callable
from urllib.parse import urlparse

import yt_dlp
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, F, types
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.filters import Command
from aiogram.types import FSInputFile
from aiogram.utils.keyboard import InlineKeyboardBuilder

load_dotenv()

# Logging sozlamalari
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# ================== SOZLAMALAR =================
# Token kodga yozilmaydi. U .env faylda yoki server o'zgaruvchilarida turadi.
BOT_TOKEN = os.getenv("BOT_TOKEN")
if not BOT_TOKEN:
    sys.exit("BOT_TOKEN topilmadi. .env faylga yoki muhit o'zgaruvchisiga yozing.")

PROXY_URL = os.getenv("PROXY_URL")  # Masalan: "socks5://127.0.0.1:1080" yoki None
# Instagram va ba'zan YouTube kirgan akkaunt cookie'sini talab qiladi (ixtiyoriy)
COOKIES_FILE = os.getenv("COOKIES_FILE")
# Railway uchun: cookies.txt ning to'liq matni YT_COOKIES o'zgaruvchisida turadi
YT_COOKIES = os.getenv("YT_COOKIES")
TEMP_DIR = "downloads"
MAX_FILE_SIZE_MB = 45.0
REQUEST_TIMEOUT = 300
DEFAULT_LANG = "uz"
MAX_PARALLEL_DOWNLOADS = int(os.getenv("MAX_PARALLEL_DOWNLOADS", "3"))

# Qo'llab-quvvatlanadigan domenlar
SUPPORTED_DOMAINS = (
    "youtube.com", "youtu.be", "instagram.com", 
    "pinterest.com", "pin.it", "tiktok.com", "vm.tiktok.com", "vt.tiktok.com"
)

# URL ajratib oluvchi Regex (Matn ichidan havolani topadi)
URL_REGEX = re.compile(r"https?://[^\s]+")

# ===============================================

def setup_cookies() -> None:
    """YT_COOKIES o'zgaruvchisidagi matnni faylga yozadi (Railway uchun)."""
    global COOKIES_FILE
    if not YT_COOKIES:
        return
    text = YT_COOKIES.replace("\r\n", "\n").strip() + "\n"
    path = "/tmp/yt_cookies.txt"
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    COOKIES_FILE = path
    logger.info("YT_COOKIES yuklandi (%d qator)", text.count("\n"))
    if not text.lstrip().startswith(("# Netscape", "# HTTP Cookie")):
        logger.warning("YT_COOKIES birinchi qatori '# Netscape HTTP Cookie File' emas. Format noto'g'ri bo'lishi mumkin.")

setup_cookies()

# Session va Bot yaratish
session = (
    AiohttpSession(proxy=PROXY_URL, timeout=REQUEST_TIMEOUT)
    if PROXY_URL
    else AiohttpSession(timeout=REQUEST_TIMEOUT)
)
bot = Bot(token=BOT_TOKEN, session=session)
dp = Dispatcher()

# Foydalanuvchi ma'lumotlari (Xotirada saqlanadi)
user_links: dict[int, str] = {}
user_langs: dict[int, str] = {}
active_downloads: set[int] = set()
download_slots = asyncio.Semaphore(MAX_PARALLEL_DOWNLOADS)

# ================== MAXSUS JAVOBLAR (SIZ SO'RAGAN) =================
KEYWORD_REPLIES: dict[str, dict[str, str]] = {
    "shokxzy": {
        "uz": "dinnaxxuy",
        "en": "dinnaxxuy",
        "ru": "dinnaxxuy",
    },
    "xarip": {
        "uz": "xarippi oynada korasa",
        "en": "xarippi oynada korasa",
        "ru": "xarippi oynada korasa",
    },
}

# ================== MATNLAR =================
TEXTS: dict[str, dict[str, str]] = {
    "uz": {
        "lang_prompt": "Tilni tanlang / Choose language / Выберите язык:",
        "lang_changed": "✅ Til <b>O'zbekcha</b>ga o'zgartirildi.",
        "start": (
            "Salom! Menga YouTube, Instagram, Pinterest yoki TikTok havolasini yuboring, "
            "MP3 yoki MP4 tanlash tugmalarini chiqaraman.\n"
            "Tilni o'zgartirish: /lang | Yordam: /help"
        ),
        "help": (
            "<b>📖 Botdan foydalanish yo'riqnomasi</b>\n\n"
            "1. Ochiq havola yuboring: <b>YouTube</b>, <b>Instagram</b>, <b>Pinterest</b> yoki <b>TikTok</b>.\n"
            "2. Media ma'lumotini ko'rib, <b>MP3 (Audio)</b> yoki <b>MP4 (Video)</b> tugmasini tanlang.\n"
            "3. Fayl yuklanib, Telegramga yuborilgunicha kuting.\n\n"
            "<b>Formatlar va cheklovlar:</b>\n"
            "• <b>MP4:</b> Platformaga mos asl formatda (<b>720p gacha</b>).\n"
            "• <b>MP3:</b> <b>192 kbps</b> audio.\n"
            "• <b>Maksimal hajm:</b> Fayl boshiga <b>45 MB</b>.\n"
            "• <b>Navbat:</b> Bir vaqtning o'zida faqat <b>1 ta</b> yuklash.\n\n"
            "<b>Maslahatlar:</b>\n"
            "• Havola ochiq (public) ekanligini tekshiring.\n"
            "• Katta videolarda timeout bo'lsa, <b>MP3</b> yoki qisqaroq videoni tanlang."
        ),
        "invalid_link": (
            "🔗 Iltimos, yaroqli <b>YouTube</b>, <b>Instagram</b>, <b>Pinterest</b> yoki <b>TikTok</b> havolasini yuboring.\n"
            "Yordam uchun /help buyrug'ini yuboring."
        ),
        "fetching_info": "🔍 Media ma'lumotlari tekshirilmoqda...",
        "info_error": "❌ Media ma'lumotlarini olib bo'lmadi. Havola yopiq, o'chirilgan yoki vaqtincha ishlamayotgan bo'lishi mumkin.",
        "media_card": (
            "📌 <b>Media ma'lumoti</b>\n"
            "• <b>Nomi:</b> {title}\n"
            "• <b>Muallif/Kanal:</b> {author}\n"
            "• <b>Davomiyligi:</b> {duration}\n\n"
            "Qaysi formatda yuklab olmoqchisiz?"
        ),
        "unknown_author": "Noma'lum",
        "unknown_duration": "Noma'lum",
        "btn_mp3": "🎵 MP3 (Audio)",
        "btn_mp4": "🎬 MP4 (Video)",
        "already_downloading": "⚠️ Sizda hozir boshqa yuklash jarayoni ketmoqda. Tugashini kuting.",
        "link_not_found": "❌ Havola topilmadi. Iltimos, qaytadan yaroqli havola yuboring.",
        "downloading": "⏳ <b>{fmt}</b> yuklanmoqda, iltimos kuting...",
        "uploading": "📤 Telegramga yuborilmoqda (<b>{size:.1f} MB</b>)...",
        "file_too_large": (
            "❌ Fayl hajmi (<b>{size:.1f} MB</b>) ruxsat etilgan <b>{limit:.0f} MB</b> limitidan katta.\n"
            "Qisqaroq video yoki MP3 formatini tanlab ko'ring."
        ),
        "download_error": "❌ Faylni yuklab bo'lmadi. Havola yopiq, o'chirilgan yoki cheklangan bo'lishi mumkin.",
        "generic_error": "❌ Xatolik yuz berdi:\n<code>{err}</code>",
    },
    "en": {
        "lang_prompt": "Tilni tanlang / Choose language / Выберите язык:",
        "lang_changed": "✅ Language switched to <b>English</b>.",
        "start": (
            "Hello! Send me a YouTube, Instagram, Pinterest, or TikTok link and choose MP3 or MP4.\n"
            "Change language: /lang | Help: /help"
        ),
        "help": (
            "<b>📖 How to use this bot</b>\n\n"
            "1. Send a public link from <b>YouTube</b>, <b>Instagram</b>, <b>Pinterest</b>, or <b>TikTok</b>.\n"
            "2. Review the media details and choose <b>MP3 (Audio)</b> or <b>MP4 (Video)</b>.\n"
            "3. Wait while the file is downloaded and uploaded to Telegram.\n\n"
            "<b>Formats & limits:</b>\n"
            "• <b>MP4:</b> Native aspect ratio per platform (<b>up to 720p</b>).\n"
            "• <b>MP3:</b> Audio at <b>192 kbps</b>.\n"
            "• <b>Max size:</b> <b>45 MB</b> per file.\n"
            "• <b>Queue:</b> Only <b>1</b> active download at a time.\n\n"
            "<b>Tips:</b>\n"
            "• Make sure the link is public and unrestricted.\n"
            "• If a large video times out, try <b>MP3</b> or a shorter video."
        ),
        "invalid_link": (
            "🔗 Please send a valid <b>YouTube</b>, <b>Instagram</b>, <b>Pinterest</b>, or <b>TikTok</b> link.\n"
            "Use /help for instructions."
        ),
        "fetching_info": "🔍 Fetching media details...",
        "info_error": "❌ Could not fetch media details. The link may be private, deleted, or unavailable.",
        "media_card": (
            "📌 <b>Media info</b>\n"
            "• <b>Title:</b> {title}\n"
            "• <b>Author/Channel:</b> {author}\n"
            "• <b>Duration:</b> {duration}\n\n"
            "Which format would you like to download?"
        ),
        "unknown_author": "Unknown",
        "unknown_duration": "Unknown",
        "btn_mp3": "🎵 MP3 (Audio)",
        "btn_mp4": "🎬 MP4 (Video)",
        "already_downloading": "⚠️ You already have an active download. Please wait for it to finish.",
        "link_not_found": "❌ Link not found. Please send a valid link again.",
        "downloading": "⏳ Downloading <b>{fmt}</b>, please wait...",
        "uploading": "📤 Uploading to Telegram (<b>{size:.1f} MB</b>)...",
        "file_too_large": (
            "❌ File size (<b>{size:.1f} MB</b>) exceeds the <b>{limit:.0f} MB</b> limit.\n"
            "Try a shorter video or choose MP3."
        ),
        "download_error": "❌ Could not download the media. It may be private, deleted, or restricted.",
        "generic_error": "❌ An error occurred:\n<code>{err}</code>",
    },
    "ru": {
        "lang_prompt": "Tilni tanlang / Choose language / Выберите язык:",
        "lang_changed": "✅ Язык изменён на <b>Русский</b>.",
        "start": (
            "Привет! Отправьте ссылку на YouTube, Instagram, Pinterest или TikTok и выберите MP3 или MP4.\n"
            "Сменить язык: /lang | Помощь: /help"
        ),
        "help": (
            "<b>📖 Как пользоваться ботом</b>\n\n"
            "1. Отправьте открытую ссылку на <b>YouTube</b>, <b>Instagram</b>, <b>Pinterest</b> или <b>TikTok</b>.\n"
            "2. Посмотрите информацию о файле и выберите <b>MP3 (Аудио)</b> или <b>MP4 (Видео)</b>.\n"
            "3. Дождитесь загрузки файла и отправки в Telegram.\n\n"
            "<b>Форматы и лимиты:</b>\n"
            "• <b>MP4:</b> Исходное соотношение сторон платформы (<b>до 720p</b>).\n"
            "• <b>MP3:</b> Аудио <b>192 kbps</b>.\n"
            "• <b>Макс. размер:</b> <b>45 МБ</b> на файл.\n"
            "• <b>Очередь:</b> Только <b>1</b> активная загрузка одновременно.\n\n"
            "<b>Советы:</b>\n"
            "• Убедитесь, что ссылка открыта и не ограничена.\n"
            "• При таймауте большого видео попробуйте <b>MP3</b> или видео покороче."
        ),
        "invalid_link": (
            "🔗 Пожалуйста, отправьте корректную ссылку на <b>YouTube</b>, <b>Instagram</b>, <b>Pinterest</b> или <b>TikTok</b>.\n"
            "Для справки введите /help."
        ),
        "fetching_info": "🔍 Получение информации о медиа...",
        "info_error": "❌ Не удалось получить данные о медиа. Возможно, ссылка закрыта, удалена или недоступна.",
        "media_card": (
            "📌 <b>Информация о медиа</b>\n"
            "• <b>Название:</b> {title}\n"
            "• <b>Автор/Канал:</b> {author}\n"
            "• <b>Длительность:</b> {duration}\n\n"
            "В каком формате хотите скачать?"
        ),
        "unknown_author": "Неизвестно",
        "unknown_duration": "Неизвестно",
        "btn_mp3": "🎵 MP3 (Аудио)",
        "btn_mp4": "🎬 MP4 (Видео)",
        "already_downloading": "⚠️ У вас уже идёт загрузка. Дождитесь её завершения.",
        "link_not_found": "❌ Ссылка не найдена. Пожалуйста, отправьте корректную ссылку заново.",
        "downloading": "⏳ Загрузка <b>{fmt}</b>, пожалуйста, подождите...",
        "uploading": "📤 Отправка в Telegram (<b>{size:.1f} МБ</b>)...",
        "file_too_large": (
            "❌ Размер файла (<b>{size:.1f} МБ</b>) превышает лимит <b>{limit:.0f} МБ</b>.\n"
            "Выберите более короткое видео или формат MP3."
        ),
        "download_error": "❌ Не удалось скачать файл. Возможно, он закрыт, удалён или ограничен.",
        "generic_error": "❌ Произошла ошибка:\n<code>{err}</code>",
    },
}
# ================== YORDAMCHI FUNKSIYALAR =================

def get_lang(user_id: int | None) -> str:
    if user_id is None:
        return DEFAULT_LANG
    return user_langs.get(user_id, DEFAULT_LANG)

def tr(user_id: int | None, key: str, **kwargs: object) -> str:
    lang = get_lang(user_id)
    template = TEXTS.get(lang, TEXTS[DEFAULT_LANG]).get(key) or TEXTS[DEFAULT_LANG][key]
    return template.format(**kwargs)

def extract_url(text: str | None) -> str | None:
    """Matndan birinchi URL ni ajratib oladi."""
    if not text:
        return None
    match = URL_REGEX.search(text)
    return match.group(0).rstrip(".,;:!?)]}>\"'") if match else None

def _host(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""

def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)

def is_supported_domain(url: str | None) -> bool:
    if not url:
        return False
    host = _host(url)
    return any(_host_matches(host, domain) for domain in SUPPORTED_DOMAINS)

def get_keyword_reply(user_id: int | None, text: str | None) -> str | None:
    if not text:
        return None
    normalized = text.strip().lower()
    # Aniq moslikni tekshirish
    entry = KEYWORD_REPLIES.get(normalized)
    if entry:
        lang = get_lang(user_id)
        return entry.get(lang) or entry.get(DEFAULT_LANG)
    return None

def detect_platform(url: str) -> str:
    host = _host(url)
    if _host_matches(host, "youtube.com") or _host_matches(host, "youtu.be"):
        return "youtube"
    if _host_matches(host, "instagram.com"):
        return "instagram"
    if _host_matches(host, "tiktok.com"):
        return "tiktok"
    if _host_matches(host, "pinterest.com") or _host_matches(host, "pin.it"):
        return "pinterest"
    return "other"

def format_duration(seconds: object, fallback: str) -> str:
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return fallback
    total = int(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"

def _probe_video_dimensions(file_path: str) -> tuple[int | None, int | None]:
    try:
        cmd = [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height", "-of", "json", file_path
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if proc.returncode == 0 and proc.stdout:
            data = json.loads(proc.stdout)
            streams = data.get("streams") or []
            if streams:
                w = streams[0].get("width")
                h = streams[0].get("height")
                if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
                    return w, h
    except Exception:
        pass
    return None, None

def _cleanup_temp_files(base_path: str) -> None:
    for path in glob.glob(f"{base_path}*"):
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            pass

def _find_output_file(base_path: str, expected_ext: str) -> str | None:
    direct = f"{base_path}.{expected_ext}"
    if os.path.isfile(direct):
        return direct
    matches = [p for p in glob.glob(f"{base_path}.*") if not p.endswith((".part", ".ytdl"))]
    if matches:
        matches.sort(key=lambda p: os.path.getsize(p), reverse=True)
        return matches[0]
    return None

def _base_ydl_opts() -> dict:
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True}
    if COOKIES_FILE and os.path.isfile(COOKIES_FILE):
        # Har so'rov uchun alohida nusxa: yt-dlp cookie faylni qayta yozadi
        copy_path = f"/tmp/cookies_{uuid.uuid4().hex}.txt"
        shutil.copyfile(COOKIES_FILE, copy_path)
        opts["cookiefile"] = copy_path
    if PROXY_URL:
        opts["proxy"] = PROXY_URL
    return opts

def _drop_cookie_copy(opts: dict) -> None:
    path = opts.get("cookiefile")
    if path and path != COOKIES_FILE:
        try:
            os.remove(path)
        except OSError:
            pass

def _is_bot_check(err: object) -> bool:
    msg = str(err).lower()
    return "confirm you" in msg and "not a bot" in msg

def _extract_info_only(url: str) -> dict:
    ydl_opts = _base_ydl_opts()
    # Faqat nom/muallif/davomiylik kerak: format tanlash xatosi kartani buzmasin
    ydl_opts["ignore_no_formats_error"] = True
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                raise RuntimeError("No info")
            if "entries" in info and info["entries"]:
                first = next((e for e in info["entries"] if e), None)
                if first:
                    info = first
            return info
    finally:
        _drop_cookie_copy(ydl_opts)

def _build_video_format_selector(platform: str) -> str:
    if platform == "youtube":
        return "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=720]+bestaudio/best[height<=720]/best"
    if platform in ("instagram", "tiktok"):
        return "best[ext=mp4]/best"
    return "best[ext=mp4]/best"

def _download_media(url: str, format_type: str, base_path: str) -> tuple[str, dict]:
    platform = detect_platform(url)
    ydl_opts = _base_ydl_opts()
    ydl_opts.update({
        "outtmpl": f"{base_path}.%(ext)s",
        "concurrent_fragment_downloads": 4,
    })
    if format_type == "mp3":
        ydl_opts.update({
            "format": "bestaudio/best",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}],
        })
        expected_ext = "mp3"
    else:
        ydl_opts.update({
            "format": _build_video_format_selector(platform),
            "merge_output_format": "mp4",
        })
        expected_ext = "mp4"

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if not info:
                raise RuntimeError("No info")
            final_path = _find_output_file(base_path, expected_ext)
            if not final_path:
                raise FileNotFoundError("File not found")
            return final_path, info
    finally:
        _drop_cookie_copy(ydl_opts)

async def _send_with_retry(coro_factory: Callable[[], Awaitable[types.Message]], retries: int = 2):
    last_exc = None
    for attempt in range(retries + 1):
        try:
            return await coro_factory()
        except Exception as exc:
            last_exc = exc
            if "timeout" not in str(exc).lower() and "timed out" not in str(exc).lower():
                raise
            await asyncio.sleep(2 * (attempt + 1))
    raise last_exc

# ================== HANDLERLAR =================

@dp.message(Command("start"))
async def start_handler(message: types.Message) -> None:
    uid = message.from_user.id
    await message.answer(tr(uid, "start"), parse_mode="HTML")

@dp.message(Command("help"))
async def help_handler(message: types.Message) -> None:
    uid = message.from_user.id
    await message.answer(tr(uid, "help"), parse_mode="HTML")

@dp.message(Command("lang"))
async def lang_handler(message: types.Message) -> None:
    uid = message.from_user.id
    builder = InlineKeyboardBuilder()
    builder.button(text="🇺🇿 O'zbekcha", callback_data="lang_uz")
    builder.button(text="🇬🇧 English", callback_data="lang_en")
    builder.button(text="🇷🇺 Русский", callback_data="lang_ru")
    builder.adjust(3)
    await message.answer(tr(uid, "lang_prompt"), reply_markup=builder.as_markup())

@dp.callback_query(F.data.startswith("lang_"))
async def set_language_callback(callback: types.CallbackQuery) -> None:
    await callback.answer()
    lang_code = callback.data.split("_", 1)[1]
    if lang_code in TEXTS:
        user_langs[callback.from_user.id] = lang_code
        await callback.message.edit_text(tr(callback.from_user.id, "lang_changed"), parse_mode="HTML")

@dp.message(F.text)
async def handle_text_message(message: types.Message) -> None:
    if not message.from_user or not message.text:
        return
    
    user_id = message.from_user.id
    text = message.text

    # 1. Maxsus kalit so'zlarni tekshirish
    keyword_reply = get_keyword_reply(user_id, text)
    if keyword_reply:
        await message.answer(keyword_reply, parse_mode="HTML")
        return

    # 2. URL ni ajratib olish
    url = extract_url(text)
    
    # 3. URL qo'llab-quvvatlanadimi?
    if url and is_supported_domain(url):
        user_links[user_id] = url
        wait_msg = await message.answer(tr(user_id, "fetching_info"), parse_mode="HTML")
        
        try:
            info = await asyncio.to_thread(_extract_info_only, url)
            raw_title = (info.get("title") or "Media").strip()
            title = html.escape(raw_title[:120])
            raw_author = (info.get("uploader") or info.get("channel") or "").strip()
            author = html.escape(raw_author[:80]) if raw_author else tr(user_id, "unknown_author")
            duration = format_duration(info.get("duration"), tr(user_id, "unknown_duration"))

            builder = InlineKeyboardBuilder()
            builder.button(text=tr(user_id, "btn_mp3"), callback_data="format_mp3")
            builder.button(text=tr(user_id, "btn_mp4"), callback_data="format_mp4")
            
            await wait_msg.edit_text(
                tr(user_id, "media_card", title=title, author=author, duration=duration),
                parse_mode="HTML",
                reply_markup=builder.as_markup(),
            )
        except Exception as err:
            if _is_bot_check(err):
                logger.error("YouTube bot-check: YT_COOKIES yangilang yoki proxy qo'shing.")
            logger.warning("Info error: %s", err)
            await wait_msg.edit_text(tr(user_id, "info_error"), parse_mode="HTML")
    else:
        # Agar URL bo'lmasa yoki noto'g'ri bo'lsa
        await message.answer(tr(user_id, "invalid_link"), parse_mode="HTML")

@dp.callback_query(F.data.startswith("format_"))
async def process_download(callback: types.CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    
    if user_id in active_downloads:
        await callback.message.answer(tr(user_id, "already_downloading"))
        return

    format_type = callback.data.split("_", 1)[1]
    if format_type not in ("mp3", "mp4"):
        return
    url = user_links.get(user_id)
    
    if not url:
        await callback.message.edit_text(tr(user_id, "link_not_found"), parse_mode="HTML")
        return

    active_downloads.add(user_id)
    os.makedirs(TEMP_DIR, exist_ok=True)
    base_path = os.path.join(TEMP_DIR, f"{user_id}_{uuid.uuid4().hex}")
    
    status_msg = await callback.message.edit_text(
        tr(user_id, "downloading", fmt=format_type.upper()),
        parse_mode="HTML",
    )

    try:
        async with download_slots:
            file_path, info = await asyncio.to_thread(_download_media, url, format_type, base_path)
        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)
        
        if file_size_mb > MAX_FILE_SIZE_MB:
            await status_msg.edit_text(
                tr(user_id, "file_too_large", size=file_size_mb, limit=MAX_FILE_SIZE_MB),
                parse_mode="HTML",
            )
            return

        await status_msg.edit_text(
            tr(user_id, "uploading", size=file_size_mb),
            parse_mode="HTML",
        )

        title = (info.get("title") or "Media")[:100]
        uploader = (info.get("uploader") or "")[:100] or None
        duration = info.get("duration")
        media_file = FSInputFile(file_path)
        chat_id = callback.message.chat.id

        if format_type == "mp3":
            await _send_with_retry(
                lambda: bot.send_audio(
                    chat_id=chat_id, audio=media_file, title=title, performer=uploader,
                    duration=int(duration) if duration else None,
                    request_timeout=REQUEST_TIMEOUT,
                )
            )
        else:
            probed_w, probed_h = await asyncio.to_thread(_probe_video_dimensions, file_path)
            width = probed_w or info.get("width")
            height = probed_h or info.get("height")
            
            await _send_with_retry(
                lambda: bot.send_video(
                    chat_id=chat_id, video=media_file, caption=html.escape(title), parse_mode="HTML",
                    duration=int(duration) if duration else None,
                    width=int(width) if width else None,
                    height=int(height) if height else None,
                    supports_streaming=True, request_timeout=REQUEST_TIMEOUT,
                )
            )
        
        try:
            await status_msg.delete()
        except Exception:
            pass

    except Exception as err:
        if _is_bot_check(err):
            logger.error("YouTube bot-check: YT_COOKIES yangilang yoki proxy qo'shing.")
        logger.exception("Download error: %s", err)
        try:
            await status_msg.edit_text(tr(user_id, "download_error"), parse_mode="HTML")
        except Exception:
            pass
    finally:
        active_downloads.discard(user_id)
        _cleanup_temp_files(base_path)

async def main() -> None:
    logger.info("Bot ishga tushdi...")
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Bot to'xtatildi.")