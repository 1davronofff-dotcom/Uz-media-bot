import asyncio
import logging
import os
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from google import genai
from shazamio import Shazam
import yt_dlp

BOT_TOKEN = os.getenv("BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

DOWNLOAD_DIR = Path("downloads")
DOWNLOAD_DIR.mkdir(exist_ok=True)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
ai_client = genai.Client(api_key=GEMINI_API_KEY)
shazam = Shazam()

URL_REGEX = re.compile(r"https?://\S+")


class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Bot ishlamoqda!")

    def log_message(self, format, *args):
        pass


def start_health_server():
    port = int(os.getenv("PORT", 7860))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


def download_video_sync(url: str, output_template: str) -> str:
    ydl_opts = {
        "format": "best[ext=mp4][filesize<50M]/best[ext=mp4]/best",
        "outtmpl": output_template,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return ydl.prepare_filename(info)


async def recognize_music(file_path: str) -> str | None:
    try:
        result = await shazam.recognize(file_path)
        track = result.get("track")
        if not track:
            return None
        title = track.get("title", "Noma'lum qo'shiq")
        subtitle = track.get("subtitle", "Noma'lum ijrochi")
        return f"🎵 Musiqa: {subtitle} — {title}"
    except Exception as e:
        logging.warning(f"Shazam xatosi: {e}")
        return None


@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    await message.answer(
        "Assalomu alaykum! Men 3 ta vazifani bajaraman:\n\n"
        "1. 📥 Video havolasini yuboring — videoni yuklab, musiqasini topaman.\n"
        "2. 🎵 Audio, ovozli xabar yoki video yuboring — qo'shiq nomini aniqlayman.\n"
        "3. 🤖 Istalgan savol yozing — AI yordamchi sifatida javob beraman."
    )


@dp.message(F.text.regexp(URL_REGEX))
async def handle_video_url(message: types.Message):
    url = URL_REGEX.search(message.text).group(0)
    status_msg = await message.answer("⏳ Video yuklanmoqda va musiqa tekshirilmoqda...")
    uid = uuid.uuid4().hex
    output_template = str(DOWNLOAD_DIR / f"{uid}.%(ext)s")
    file_path = None

    try:
        file_path = await asyncio.to_thread(download_video_sync, url, output_template)
        file_size_mb = os.path.getsize(file_path) / (1024 * 1024)

        if file_size_mb > 49.5:
            await status_msg.edit_text("⚠️ Video hajmi 50 MB dan katta, Telegram bot yubora olmaydi.")
            return

        music_info = await recognize_music(file_path)
        caption = music_info if music_info else "✅ Video yuklandi."

        await message.answer_video(
            video=types.FSInputFile(file_path),
            caption=caption,
        )
        await status_msg.delete()
    except Exception as e:
        logging.error(f"Yuklash xatosi: {e}")
        await status_msg.edit_text("❌ Videoni yuklab bo'lmadi. Havola ochiq ekanligini tekshiring.")
    finally:
        if file_path and os.path.exists(file_path):
            os.remove(file_path)


@dp.message(F.audio | F.voice | F.video | F.video_note)
async def handle_media_recognition(message: types.Message):
    status_msg = await message.answer("🎧 Musiqa aniqlanmoqda...")
    media = message.audio or message.voice or message.video or message.video_note
    temp_path = str(DOWNLOAD_DIR / f"{uuid.uuid4().hex}.media")

    try:
        await bot.download(media, destination=temp_path)
        music_info = await recognize_music(temp_path)
        if music_info:
            await status_msg.edit_text(music_info)
        else:
            await status_msg.edit_text("😔 Afsuski, ushbu audiodan musiqa topilmadi.")
    except Exception as e:
        logging.error(f"Media xatosi: {e}")
        await status_msg.edit_text("❌ Faylni qayta ishlashda xatolik yuz berdi.")
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@dp.message(F.text)
async def handle_ai_chat(message: types.Message):
    await bot.send_chat_action(chat_id=message.chat.id, action="typing")
    try:
        response = await ai_client.aio.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=message.text,
        )
        await message.answer(response.text)
    except Exception as e:
        logging.error(f"AI xatosi: {e}")
        await message.answer("⚠️ AI javob berishda vaqtinchalik xatolik yuz berdi.")


async def main():
    logging.basicConfig(level=logging.INFO)
    threading.Thread(target=start_health_server, daemon=True).start()
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
