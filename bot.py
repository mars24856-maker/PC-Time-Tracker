import os
import sqlite3
from datetime import datetime, timedelta
from calendar import monthrange

from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    ContextTypes, filters
)

TOKEN = os.getenv("9228971182:AAHgPgG87gMC7w9P1gMpNuA4b-3aI9ZFUcg")

db = sqlite3.connect("tracker.db", check_same_thread=False)
db.execute("""
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    start TEXT,
    end TEXT
)
""")
db.commit()

DAYS = [
    "Понеділок", "Вівторок", "Середа",
    "Четвер", "П'ятниця", "Субота", "Неділя"
]

keyboard = ReplyKeyboardMarkup([
    ["▶️ Почати", "⏹ Закінчити"],
    ["📅 За день", "📊 За тиждень"],
    ["🗓 За місяць", "📈 За квартал"],
    ["📚 Історія"]
], resize_keyboard=True)


def fmt(seconds):
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m = rem // 60
    return f"{h} год {m} хв"


def get_sessions(user_id, start, end):
    return db.execute("""
        SELECT id, start, end FROM sessions
        WHERE user_id=? AND start < ?
        AND (end IS NULL OR end > ?)
        ORDER BY start
    """, (user_id, end.isoformat(), start.isoformat())).fetchall()


def make_report(user_id, start, end, title):
    rows = get_sessions(user_id, start, end)
    now = datetime.now()

    daily = {}
    total = 0

    day = start.date()
    while day < end.date():
        daily[day] = {"seconds": 0, "sessions": []}
        day += timedelta(days=1)

    for sid, s, e in rows:
        session_start = datetime.fromisoformat(s)
        session_end = datetime.fromisoformat(e) if e else now

        actual_start = max(session_start, start)
        actual_end = min(session_end, end, now)

        if actual_end <= actual_start:
            continue

        total += (actual_end - actual_start).total_seconds()

        # Розділяємо сесії, якщо вони переходять через північ
        current = actual_start
        while current < actual_end:
            next_day = datetime.combine(
                current.date() + timedelta(days=1),
                datetime.min.time()
            )
            segment_end = min(next_day, actual_end)
            seconds = (segment_end - current).total_seconds()

            if current.date() not in daily:
                daily[current.date()] = {
                    "seconds": 0, "sessions": []
                }

            daily[current.date()]["seconds"] += seconds
            daily[current.date()]["sessions"].append(
                (current, segment_end, sid, e is None)
            )
            current = segment_end

    text = f"📊 {title}\n"
    text += f"Загалом: {fmt(total)}\n"
    text += f"Кількість сесій: {len(rows)}\n"
    text += "━━━━━━━━━━━━━━\n\n"

    for date in sorted(daily):
        info = daily[date]
        if not info["sessions"]:
            continue

        text += f"📅 {DAYS[date.weekday()]}, {date:%d.%m.%Y}\n"

        for a, b, sid, active in info["sessions"]:
            label = " 🟢 АКТИВНА" if active else ""
            text += (
                f"  {a:%H:%M} — {b:%H:%M}"
                f" | {fmt((b-a).total_seconds())}{label}\n"
            )

        text += f"  Разом: {fmt(info['seconds'])}\n\n"

    if not rows:
        text += "Поки немає жодної сесії за цей період."

    return text


async def send_long(update, text):
    for i in range(0, len(text), 3500):
        await update.message.reply_text(text[i:i+3500])


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "💻 PC Time Tracker\n\n"
        "Обирай дію в меню нижче!",
        reply_markup=keyboard
    )


async def handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    msg = update.message.text
    now = datetime.now()

    active = db.execute("""
        SELECT id FROM sessions
        WHERE user_id=? AND end IS NULL
    """, (user_id,)).fetchone()

    if msg == "▶️ Почати":
        if active:
            await update.message.reply_text(
                "⚠️ Ти вже маєш активну сесію!"
            )
            return

        db.execute(
            "INSERT INTO sessions (user_id, start) VALUES (?, ?)",
            (user_id, now.isoformat(timespec="seconds"))
        )
        db.commit()

        await update.message.reply_text(
            f"🟢 Сесію розпочато о {now:%H:%M}!"
        )

    elif msg == "⏹ Закінчити":
        if not active:
            await update.message.reply_text(
                "⚠️ Немає активної сесії."
            )
            return

        db.execute(
            "UPDATE sessions SET end=? WHERE id=?",
            (now.isoformat(timespec="seconds"), active[0])
        )
        db.commit()

        await update.message.reply_text(
            f"🔴 Сесію завершено о {now:%H:%M}!"
        )

    elif msg == "📅 За день":
        start_date = now.replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        end_date = start_date + timedelta(days=1)
        report = make_report(
            user_id, start_date, end_date, "Статистика за день"
        )
        await send_long(update, report)

    elif msg == "📊 За тиждень":
        start_date = (
            now - timedelta(days=now.weekday())
        ).replace(hour=0, minute=0, second=0, microsecond=0)
        end_date = start_date + timedelta(days=7)

        report = make_report(
            user_id, start_date, end_date, "Статистика за тиждень"
        )
        await send_long(update, report)

    elif msg == "🗓 За місяць":
        start_date = now.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )

        if now.month == 12:
            end_date = start_date.replace(
                year=now.year + 1, month=1
            )
        else:
            end_date = start_date.replace(month=now.month + 1)

        report = make_report(
            user_id, start_date, end_date, "Статистика за місяць"
        )
        await send_long(update, report)

    elif msg == "📈 За квартал":
        quarter_month = ((now.month - 1) // 3) * 3 + 1
        start_date = now.replace(
            month=quarter_month, day=1,
            hour=0, minute=0, second=0, microsecond=0
        )

        if quarter_month == 10:
            end_date = start_date.replace(
                year=now.year + 1, month=1
            )
        else:
            end_date = start_date.replace(
                month=quarter_month + 3
            )

        report = make_report(
            user_id, start_date, end_date, "Статистика за квартал"
        )
        await send_long(update, report)

    elif msg == "📚 Історія":
        rows = db.execute("""
            SELECT start, end FROM sessions
            WHERE user_id=?
            ORDER BY start DESC LIMIT 30
        """, (user_id,)).fetchall()

        if not rows:
            await update.message.reply_text("Історія поки порожня.")
            return

        text = "📚 ОСТАННІ 30 СЕСІЙ\n\n"

        for s, e in rows:
            a = datetime.fromisoformat(s)
            b = datetime.fromisoformat(e) if e else now
            status = " 🟢 АКТИВНА" if not e else ""
            text += (
                f"📅 {DAYS[a.weekday()]}, {a:%d.%m.%Y}\n"
                f"🕒 {a:%H:%M} — {b:%H:%M}{status}\n"
                f"⏱ {fmt((b-a).total_seconds())}\n\n"
            )

        await send_long(update, text)


app = Application.builder().token(TOKEN).build()
app.add_handler(CommandHandler("start", start))
app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle))

print("PC Time Tracker запущений!")
app.run_polling()
