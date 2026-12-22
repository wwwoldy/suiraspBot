
import asyncio
import logging
import os
import sqlite3
from datetime import date, datetime, timedelta
from io import BytesIO
from zoneinfo import ZoneInfo

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, ReplyKeyboardMarkup, KeyboardButton,
    ReplyKeyboardRemove
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from pypdf import PdfReader

TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = 1091247611
TZ = ZoneInfo("Europe/Samara")

logging.basicConfig(level=logging.INFO)

bot = Bot(token=TOKEN)
dp = Dispatcher()
scheduler = AsyncIOScheduler(timezone=TZ)

db = sqlite3.connect("schedule.db")
db.execute("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    platoon INTEGER
)
""")
db.execute("""
CREATE TABLE IF NOT EXISTS schedules (
    date TEXT,
    platoon INTEGER,
    text TEXT,
    PRIMARY KEY(date, platoon)
)
""")
db.commit()

def keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="1 взвод"),
             KeyboardButton(text="2 взвод"),
             KeyboardButton(text="3 взвод")],
            [KeyboardButton(text="Сегодня"),
             KeyboardButton(text="Завтра")]
        ],
        resize_keyboard=True
    )

def get_platoon(user_id):
    row = db.execute(
        "SELECT platoon FROM users WHERE user_id=?",
        (user_id,)
    ).fetchone()
    return row[0] if row else None

@dp.message(CommandStart())
async def start(message: Message):
    db.execute(
        "INSERT OR IGNORE INTO users(user_id) VALUES(?)",
        (message.from_user.id,)
    )
    db.commit()
    await message.answer(
        "Привет! Выбери свой взвод:",
        reply_markup=keyboard()
    )

@dp.message(F.text.in_({"1 взвод", "2 взвод", "3 взвод"}))
async def choose_platoon(message: Message):
    platoon = int(message.text[0])
    db.execute(
        "INSERT OR REPLACE INTO users VALUES(?, ?)",
        (message.from_user.id, platoon)
    )
    db.commit()
    await message.answer(
        f"Ты записан в {platoon} взвод.",
        reply_markup=keyboard()
    )

async def send_schedule(message: Message, day: date):
    platoon = get_platoon(message.from_user.id)
    if not platoon:
        await message.answer("Сначала выбери взвод командой /start.")
        return

    row = db.execute(
        "SELECT text FROM schedules WHERE date=? AND platoon=?",
        (day.isoformat(), platoon)
    ).fetchone()

    await message.answer(
        row[0] if row else f"Расписание на {day:%d.%m.%Y} пока не загружено."
    )

@dp.message(Command("today"))
async def today(message: Message):
    await send_schedule(message, datetime.now(TZ).date())

@dp.message(Command("tomorrow"))
async def tomorrow(message: Message):
    await send_schedule(
        message,
        datetime.now(TZ).date() + timedelta(days=1)
    )

@dp.message(F.text == "Сегодня")
async def today_button(message: Message):
    await today(message)

@dp.message(F.text == "Завтра")
async def tomorrow_button(message: Message):
    await tomorrow(message)

@dp.message(Command("stop"))
async def stop(message: Message):
    db.execute("DELETE FROM users WHERE user_id=?", (message.from_user.id,))
    db.commit()
    await message.answer("Рассылка отключена. Чтобы вернуться, нажми /start.")

@dp.message(Command("help"))
async def help_command(message: Message):
    await message.answer(
        "Команды:\n/start — регистрация\n"
        "/today — расписание на сегодня\n"
        "/tomorrow — расписание на завтра\n"
        "/stop — отключить рассылку"
    )

@dp.message(Command("upload"))
async def upload_help(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer(
        "Отправь PDF-документ с подписью:\n"
        "YYYY-MM-DD\n"
        "Например: 2026-12-23"
    )

@dp.message(F.document)
async def receive_pdf(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    document = message.document
    if not document.file_name.lower().endswith(".pdf"):
        await message.answer("Нужен PDF-файл.")
        return

    caption = (message.caption or "").strip()
    try:
        schedule_date = date.fromisoformat(caption)
    except ValueError:
        await message.answer(
            "Укажи дату в подписи к PDF в формате YYYY-MM-DD."
        )
        return

    file = BytesIO()
    await bot.download(document, destination=file)
    file.seek(0)

    reader = PdfReader(file)
    pages = [page.extract_text() or "" for page in reader.pages]
    full_text = "\n".join(pages)

    # Временный вариант: сохраняем извлечённый текст целиком.
    # Разделение PDF по взводам нужно проверить на исходном документе.
    for platoon in (1, 2, 3):
        db.execute(
            "INSERT OR REPLACE INTO schedules VALUES(?, ?, ?)",
            (schedule_date.isoformat(), platoon, full_text)
        )
    db.commit()

    await message.answer(
        "PDF прочитан и сохранён. ВНИМАНИЕ: текст пока общий для всех "
        "взводов — перед рассылкой нужно настроить разделение."
    )

async def daily_mailing():
    tomorrow_date = datetime.now(TZ).date() + timedelta(days=1)
    for user_id, platoon in db.execute(
        "SELECT user_id, platoon FROM users"
    ).fetchall():
        row = db.execute(
            "SELECT text FROM schedules WHERE date=? AND platoon=?",
            (tomorrow_date.isoformat(), platoon)
        ).fetchone()
        if row:
            try:
                await bot.send_message(
                    user_id,
                    f"Расписание на {tomorrow_date:%d.%m.%Y}:\n\n{row[0]}"
                )
            except Exception:
                logging.exception("Не удалось отправить расписание")

async def main():
    if not TOKEN:
        raise RuntimeError("Не задан BOT_TOKEN в переменных окружения")

    scheduler.add_job(
        daily_mailing,
        CronTrigger(hour=17, minute=0, timezone=TZ)
    )
    scheduler.start()

    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
