import asyncio, logging, os, re, subprocess, threading, uuid, zipfile
from html import escape as esc
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import CommandStart
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup
from google import genai
from google.genai import types as gtypes
from shazamio import Shazam
import yt_dlp

logging.basicConfig(level=logging.INFO)
BOT_TOKEN = os.getenv("BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
DL = Path("downloads")
DL.mkdir(exist_ok=True)

bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()
ai = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
shazam = Shazam()

URL_RE = re.compile(r"https?://\S+")
IMG_RE = re.compile(r"(^/img\b|\b(rasm|surat|image|photo)\w*\s+(chiz|yarat|generatsiya|yasab|qilib|tashla|draw|generate|create)\b|\b(chiz|yarat|generatsiya|draw|generate)\w*\s+(rasm|surat|image)\b)", re.I)
FILE_RE = re.compile(r"(^/file\b|\b(fayl|file|hujjat|document)\w*\s+(qilib|tayyorla|yarat|tashla|yubor|create|make|send)\b|\.(pdf|docx|txt|csv|html|py|json|md)\b|\b(pdf|word|docx|txt|csv|html)\s+(qilib|fayl|file|tayyorla|tashla|yubor)\b)", re.I)

ai_users: set[int] = set()
cache: dict[str, list[dict]] = {}

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"OK")
    def log_message(self, *a): pass

def run_health():
    HTTPServer(("0.0.0.0", int(os.getenv("PORT", 10000))), Health).serve_forever()

def kb_normal():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="🤖 AI Yordamchi")]], resize_keyboard=True, input_field_placeholder="Silka yuboring, qo'shiq yozing yoki AI tugmasini bosing...")

def kb_ai():
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="🔙 Musiqa va Video rejimiga qaytish")]], resize_keyboard=True, input_field_placeholder="Savol yozing, 'rasm chiz: ...' yoki 'fayl qilib ber: ...'")

def search_sync(q: str) -> list[dict]:
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True}) as ydl:
        info = ydl.extract_info(f"ytsearch8:{q}", download=False)
        res = []
        for x in (info.get("entries") or []) if info else []:
            if not x: continue
            s = int(x.get("duration") or 0)
            res.append({"title": x.get("title", "Qo'shiq"), "artist": x.get("uploader") or "", "dur": f"{s//60}:{s%60:02d}" if s else "", "url": x.get("url") or f"https://www.youtube.com/watch?v={x.get('id')}"})
        return res

def dl_mp3_sync(url: str, uid: str) -> Path:
    opts = {"format": "bestaudio/best", "outtmpl": str(DL / f"{uid}.%(ext)s"), "noplaylist": True, "quiet": True, "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]}
    with yt_dlp.YoutubeDL(opts) as ydl: ydl.download([url])
    return DL / f"{uid}.mp3"

def dl_video_sync(url: str, uid: str) -> tuple[Path | None, str]:
    opts = {"format": "best[ext=mp4][filesize<48M]/best[filesize<48M]/best[ext=mp4]/best", "outtmpl": str(DL / f"{uid}.%(ext)s"), "noplaylist": True, "quiet": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        if not info: return None, "Audio"
        p = Path(ydl.prepare_filename(info))
        if p.exists(): return p, info.get("title") or "Musiqa"
        for f in DL.glob(f"{uid}.*"): return f, info.get("title") or "Musiqa"
        return None, "Musiqa"

def to_mp3_sync(vpath: Path, apath: Path) -> bool:
    try:
        subprocess.run(["ffmpeg", "-y", "-i", str(vpath), "-vn", "-acodec", "libmp3lame", "-ab", "192k", str(apath)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return apath.exists()
    except Exception: return False

def make_docx(path: Path, text: str):
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{esc(l)}</w:t></w:r></w:p>' for l in text.splitlines()) or "<w:p/>"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')

def make_pdf(path: Path, text: str):
    for a, b in {"ʻ": "'", "ʼ": "'", "‘": "'", "’": "'", "“": '"', "”": '"', "—": "-", "–": "-"}.items(): text = text.replace(a, b)
    clean = text.encode("latin-1", "replace").decode("latin-1")
    lines = [l[i:i+88] for l in clean.splitlines() for i in range(0, max(len(l), 1), 88)] or [" "]
    pages = [lines[i:i+46] for i in range(0, len(lines), 46)]
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{' '.join(f'{4+i*2} 0 R' for i in range(len(pages)))}] /Count {len(pages)} >>".encode(), b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, pl in enumerate(pages):
        cmds = ["BT /F1 11 Tf 45 790 Td 15 TL"] + [f"({l.replace(chr(92), chr(92)*2).replace('(', chr(92)+'(').replace(')', chr(92)+')')}) Tj T*" for l in pl] + ["ET"]
        sb = "\n".join(cmds).encode("latin-1")
        objs += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {5+i*2} 0 R >>".encode(), f"<< /Length {len(sb)} >>\nstream\n".encode() + sb + b"\nendstream"]
    out, offs = bytearray(b"%PDF-1.4\n"), [0]
    for n, ob in enumerate(objs, 1):
        offs.append(len(out)); out += f"{n} 0 obj\n".encode() + ob + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offs[1:])
    out += f"trailer\n<< /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    path.write_bytes(bytes(out))

def vkm_kb(sid: str, n: int):
    rows = [[InlineKeyboardButton(text=str(j+1), callback_data=f"vkm:{sid}:{j}") for j in range(i, min(i+4, n))] for i in range(0, n, 4)]
    rows.append([InlineKeyboardButton(text="❌ Yopish", callback_data="vkm_close")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

@dp.message(CommandStart())
async def cmd_start(m: types.Message):
    if m.from_user: ai_users.discard(m.from_user.id)
    await m.answer("Assalomu alaykum! Bot tayyor:\n\n📥 <b>Silka yuboring</b> — ham videoni, ham qo'shiqni (MP3) birga tashlayman\n🎵 <b>Qo'shiq nomini yozing</b> — VKM botdek ro'yxatdan yuklaysiz\n🤖 <b>AI Yordamchi</b> — pastdagi tugmani bossangiz AI rejimiga o'tasiz (savol-javob, rasm chizish va fayl tayyorlash)", parse_mode="HTML", reply_markup=kb_normal())

@dp.message(F.text == "🤖 AI Yordamchi")
async def on_ai(m: types.Message):
    if m.from_user: ai_users.add(m.from_user.id)
    await m.answer("🤖 <b>AI Yordamchi rejimi yoqildi!</b>\n\n• <b>Savol:</b> Istalgan savolingizni yozing\n• <b>Rasm chizish:</b> <i>\"Rasm chiz: ...\"</i> deb yozing\n• <b>Fayl yaratish:</b> <i>\"Rezyume yozib .docx fayl qilib ber\"</i> yoki <i>\".pdf / .txt / .py fayl tashla\"</i>\n• <b>Tahlil:</b> Rasm yoki hujjat yuborsangiz o'qib beraman", parse_mode="HTML", reply_markup=kb_ai())

@dp.message(F.text == "🔙 Musiqa va Video rejimiga qaytish")
async def off_ai(m: types.Message):
    if m.from_user: ai_users.discard(m.from_user.id)
    await m.answer("✅ <b>Musiqa va Video rejimiga qaytdingiz.</b>\nSilka yuboring (video + MP3) yoki qo'shiq nomini yozing.", parse_mode="HTML", reply_markup=kb_normal())

async def link_both(m: types.Message, url: str):
    st = await m.answer("⏳ Video va qo'shiq yuklanmoqda...")
    uid = uuid.uuid4().hex
    apath = DL / f"{uid}_a.mp3"
    try:
        vpath, title = await asyncio.to_thread(dl_video_sync, url, uid)
        if not vpath or not vpath.exists():
            return await st.edit_text("❌ Videoni yuklab bo'lmadi.")
        if vpath.stat().st_size > 49 * 1024 * 1024:
            return await st.edit_text("❌ Video 50 MB dan katta.")
        has_a = await asyncio.to_thread(to_mp3_sync, vpath, apath)
        artist = "Saveasbot"
        if has_a:
            try:
                out = await asyncio.wait_for(shazam.recognize(str(apath)), timeout=8)
                tr = out.get("track") if isinstance(out, dict) else None
                if tr: title, artist = tr.get("title") or title, tr.get("subtitle") or artist
            except Exception: pass
        await bot.send_chat_action(m.chat.id, "upload_video")
        await m.answer_video(FSInputFile(vpath), caption="🎬 Video yuklandi", reply_markup=kb_normal())
        if has_a and apath.exists() and apath.stat().st_size > 1024:
            await bot.send_chat_action(m.chat.id, "upload_audio")
            await m.answer_audio(FSInputFile(apath), title=title[:60], performer=artist, caption="🎵 Videodagi musiqa (MP3)", reply_markup=kb_normal())
        await st.delete()
    except Exception as e:
        logging.error(f"Link err: {e}")
        await st.edit_text("❌ Yuklashda xatolik yuz berdi.")
    finally:
        for f in DL.glob(f"{uid}*"): f.unlink(missing_ok=True)

async def music_search(m: types.Message, q: str):
    st = await m.answer(f"🔎 <b>{esc(q)}</b> qidirilmoqda...", parse_mode="HTML")
    try:
        tracks = await asyncio.to_thread(search_sync, q)
        if not tracks: return await st.edit_text("😔 Hech narsa topilmadi.")
        if len(cache) > 150: cache.clear()
        sid = uuid.uuid4().hex[:8]
        cache[sid] = tracks
        txt = f"🎵 <b>Natijalar:</b> {esc(q)}\n\n" + "\n".join(f"<b>{i}.</b> {esc(t['title'])}{' ('+t['dur']+')' if t['dur'] else ''}" for i, t in enumerate(tracks, 1))
        await st.edit_text(txt, parse_mode="HTML", reply_markup=vkm_kb(sid, len(tracks)))
    except Exception as e:
        logging.error(f"Search err: {e}")
        await st.edit_text("❌ Qidiruvda xatolik.")

@dp.callback_query(F.data == "vkm_close")
async def cb_close(c: types.CallbackQuery):
    if c.message: await c.message.delete()
    await c.answer()

@dp.callback_query(F.data.startswith("vkm:"))
async def cb_dl(c: types.CallbackQuery):
    _, sid, idx = c.data.split(":")
    tracks = cache.get(sid)
    if not tracks or int(idx) >= len(tracks):
        return await c.answer("Ro'yxat eskirgan, qayta qidiring.", show_alert=True)
    tr = tracks[int(idx)]
    await c.answer("⏳ Yuklanmoqda...")
    st = await c.message.answer(f"⏬ Yuklanmoqda: <b>{esc(tr['title'])}</b>...", parse_mode="HTML")
    uid = uuid.uuid4().hex
    try:
        ap = await asyncio.to_thread(dl_mp3_sync, tr["url"], uid)
        await bot.send_chat_action(c.message.chat.id, "upload_audio")
        await c.message.answer_audio(FSInputFile(ap), title=tr["title"], performer=tr["artist"])
        await st.delete()
    except Exception as e:
        logging.error(f"MP3 err: {e}")
        await st.edit_text("❌ Qo'shiqni yuklashda xatolik.")
    finally:
        for f in DL.glob(f"{uid}*"): f.unlink(missing_ok=True)

async def ai_image(m: types.Message, prompt: str):
    if not ai: return await m.answer("⚠️ GEMINI_API_KEY yo'q.", reply_markup=kb_ai())
    st = await m.answer("🎨 Rasm chizilmoqda...")
    uid = uuid.uuid4().hex
    ipath = DL / f"{uid}.jpg"
    try:
        img_bytes = None
        try:
            r = await ai.aio.models.generate_content(model="gemini-2.5-flash-image", contents=prompt, config=gtypes.GenerateContentConfig(response_modalities=["IMAGE"]))
            for p in r.candidates[0].content.parts:
                if getattr(p, "inline_data", None) and p.inline_data.data:
                    img_bytes = p.inline_data.data; break
        except Exception: pass
        if not img_bytes:
            r2 = await ai.aio.models.generate_images(model="imagen-3.0-generate-002", prompt=prompt, config=gtypes.GenerateImagesConfig(number_of_images=1, output_mime_type="image/jpeg"))
            if r2.generated_images: img_bytes = r2.generated_images[0].image.image_bytes
        if not img_bytes: return await st.edit_text("⚠️ Rasm yaratib bo'lmadi.")
        ipath.write_bytes(img_bytes)
        await bot.send_chat_action(m.chat.id, "upload_photo")
        await m.answer_photo(FSInputFile(ipath), caption=f"🎨 {esc(prompt[:200])}", parse_mode="HTML", reply_markup=kb_ai())
        await st.delete()
    except Exception as e:
        logging.error(f"Img err: {e}")
        await st.edit_text("⚠️ Rasm yaratishda xatolik (bepul tarif kvotasi cheklangan bo'lishi mumkin).")
    finally:
        ipath.unlink(missing_ok=True)

async def ai_file(m: types.Message, prompt: str):
    if not ai: return await m.answer("⚠️ GEMINI_API_KEY yo'q.", reply_markup=kb_ai())
    st = await m.answer("📄 Fayl tayyorlanmoqda...")
    uid = uuid.uuid4().hex
    opath = None
    try:
        sys_p = "Fayl yaratuvchi AI. 1-qatorda faqat: FILENAME: nomi.kengaytma (.txt, .docx, .pdf, .html, .csv, .py, .json, .md). 2-qatordan toza matn/kod yoz (``` belgisiz)."
        r = await ai.aio.models.generate_content(model="gemini-3.5-flash-lite", contents=f"{sys_p}\n\nSo'rov: {prompt}")
        lines = (r.text or "").strip().splitlines()
        fname, body = "hujjat.txt", (r.text or "Bo'sh")
        if lines and lines[0].upper().startswith("FILENAME:"):
            cand = re.sub(r"[^a-zA-Z0-9._-]", "_", lines[0].split(":", 1)[1].strip())
            if "." in cand: fname = cand[:50]
            body = "\n".join(lines[1:]).strip() or "Bo'sh"
        opath = DL / f"{uid}_{fname}"
        ext = Path(fname).suffix.lower()
        if ext == ".docx": await asyncio.to_thread(make_docx, opath, body)
        elif ext == ".pdf": await asyncio.to_thread(make_pdf, opath, body)
        else: opath.write_text(body, encoding="utf-8")
        await bot.send_chat_action(m.chat.id, "upload_document")
        await m.answer_document(FSInputFile(opath), caption=f"📄 <b>{esc(fname)}</b>", parse_mode="HTML", reply_markup=kb_ai())
        await st.delete()
    except Exception as e:
        logging.error(f"File err: {e}")
        await st.edit_text("❌ Fayl yaratishda xatolik.")
    finally:
        if opath and opath.exists(): opath.unlink(missing_ok=True)

@dp.message(F.photo)
async def on_photo(m: types.Message):
    if not m.from_user or m.from_user.id not in ai_users:
        return await m.answer("🤖 Rasm tahlili uchun avval <b>🤖 AI Yordamchi</b> tugmasini bosing.", parse_mode="HTML", reply_markup=kb_normal())
    await bot.send_chat_action(m.chat.id, "typing")
    p = DL / f"{uuid.uuid4().hex}.jpg"
    try:
        await bot.download(m.photo[-1], destination=p)
        r = await ai.aio.models.generate_content(model="gemini-3.5-flash-lite", contents=[gtypes.Part.from_bytes(data=p.read_bytes(), mime_type="image/jpeg"), m.caption or "Rasmda nima bor? Tushuntirib ber."])
        for i in range(0, len(r.text or ""), 4000): await m.answer((r.text or "")[i:i+4000], reply_markup=kb_ai())
    except Exception: await m.answer("❌ Rasmni tahlil qilib bo'lmadi.", reply_markup=kb_ai())
    finally: p.unlink(missing_ok=True)

@dp.message(F.document)
async def on_doc(m: types.Message):
    if not m.from_user or m.from_user.id not in ai_users:
        return await m.answer("🤖 Faylni o'qish uchun avval <b>🤖 AI Yordamchi</b> tugmasini bosing.", parse_mode="HTML", reply_markup=kb_normal())
    await bot.send_chat_action(m.chat.id, "typing")
    p = DL / f"{uuid.uuid4().hex}_{m.document.file_name or 'f'}"
    try:
        await bot.download(m.document, destination=p)
        r = await ai.aio.models.generate_content(model="gemini-3.5-flash-lite", contents=[gtypes.Part.from_bytes(data=p.read_bytes(), mime_type=m.document.mime_type or "text/plain"), m.caption or "Ushbu faylni o'qib tahlil qilib ber."])
        for i in range(0, len(r.text or ""), 4000): await m.answer((r.text or "")[i:i+4000], reply_markup=kb_ai())
    except Exception: await m.answer("❌ Faylni o'qishda xatolik.", reply_markup=kb_ai())
    finally: p.unlink(missing_ok=True)

@dp.message(F.voice | F.audio | F.video | F.video_note)
async def on_shazam(m: types.Message):
    st = await m.answer("🎧 Musiqa aniqlanmoqda...")
    p = DL / f"{uuid.uuid4().hex}.ogg"
    try:
        await bot.download(m.voice or m.audio or m.video or m.video_note, destination=p)
        out = await shazam.recognize(str(p))
        tr = out.get("track") if isinstance(out, dict) else None
        if not tr: return await st.edit_text("😔 Qo'shiqni aniqlab bo'lmadi.")
        await st.delete()
        await music_search(m, f"{tr.get('subtitle','')} - {tr.get('title','')}".strip(" -"))
    except Exception: await st.edit_text("❌ Ovozni tekshirishda xatolik.")
    finally: p.unlink(missing_ok=True)

@dp.message(F.text)
async def on_text(m: types.Message):
    t = m.text.strip()
    if m.from_user and m.from_user.id in ai_users:
        if IMG_RE.search(t): return await ai_image(m, t)
        if FILE_RE.search(t): return await ai_file(m, t)
        await bot.send_chat_action(m.chat.id, "typing")
        try:
            r = await ai.aio.models.generate_content(model="gemini-3.5-flash-lite", contents=t)
            for i in range(0, len(r.text or "Javob yo'q"), 4000): await m.answer((r.text or "Javob yo'q")[i:i+4000], reply_markup=kb_ai())
        except Exception as e:
            logging.error(f"AI err: {e}")
            await m.answer("⚠️ AI javob berishda xatolik yuz berdi.", reply_markup=kb_ai())
        return
    u = URL_RE.search(t)
    if u: return await link_both(m, u.group(0))
    await music_search(m, t)

async def main():
    threading.Thread(target=run_health, daemon=True).start()
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
