import asyncio
import logging
import os
import secrets
import sys
import time
from pathlib import Path
from datetime import timedelta

import httpx
from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CallbackQueryHandler, MessageHandler, filters

from agent import model, transcribe, understand
from commands import TZ
from yougile import YouGile, card, prepare

load_dotenv(Path(__file__).with_name(".env"), interpolate=False)
HELP = """Напишите или скажите одну команду.

• Создай задачу Собрание завтра в час дня
• Создай задачу Счёт в пятницу в 16:30 исполнитель Иван
• Покажи задачи  /tasks
• Покажи задачу 2
• Перенеси задачу 2 на завтра в 10:00
• Назначь задачу 2 на Иван
• Переименуй задачу 2 в Оплата
• Измени задачу 2 описание Согласовать с отделом
• Закрой задачу 2

Номера берутся из последнего /tasks. Имена — из /users. Время по Бишкеку. Без времени дата означает 18:00. Назначение заменяет всех исполнителей.
/cancel отменяет черновик. /id показывает ваш ID."""


class Redact(logging.Formatter):
    """Убирает ключи из сообщений и трассировок."""
    def format(self, record):
        text = super().format(record)
        for name in ("TELEGRAM_BOT_TOKEN", "YOUGILE_API_KEY"):
            if os.getenv(name):
                text = text.replace(os.getenv(name), "***")
        return text


def setup_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(Redact("%(asctime)s %(levelname)s %(name)s %(message)s"))
    logging.basicConfig(level=logging.WARNING, handlers=[handler])


async def send_lines(msg, lines):
    buf = ""
    for line in lines:
        if len(buf) + len(line) > 3200:
            await msg.reply_text(buf)
            buf = ""
        buf += line[:3000] + "\n"
    if buf:
        await msg.reply_text(buf)


def plan(api, state, command):
    op = command["op"]
    if op == "users":
        return [f"{name} — {uid}" for uid, name in api.users().items()] or ["Нет исполнителей."]
    if op == "list":
        tasks = api.tasks()
        users = api.users() if tasks else {}
        state["tasks"] = [item["id"] for item in tasks]
        return ["Активные задачи · Бишкек"] + [
            f"{i}. {card(task, users, False)}" for i, task in enumerate(tasks, 1)
        ] if tasks else ["В колонке нет активных задач."]
    old = None
    if op != "create":
        i = command["index"] - 1
        if not 0 <= i < len(state.get("tasks", [])):
            raise ValueError("Получите список /tasks и проверьте номер.")
        old = api.get(state["tasks"][i])
    users = api.users() if command.get("person") or (old and old.get("assigned")) else {}
    if op == "show":
        return [card(old, users)]
    draft = prepare(command, old, users)
    patch = draft[1]
    if old:
        header = f"Изменить №{i + 1} «{old['title']}»?"
    else:
        header = "Создать задачу?"
    if patch.get("completed"):
        header = f"Завершить №{i + 1} «{old['title']}»?"
    if old and "assigned" in patch:
        header += "\nТекущий список исполнителей будет заменён."
    preview = header + "\n\n" + card({**(old or {}), **patch}, users)
    if len(preview) > 3500 or len(patch.get("description", "")) > 1800:
        raise ValueError("Слишком длинный текст для подтверждения.")
    return preview, draft


async def handle(update, context):
    msg, user, chat = update.effective_message, update.effective_user, update.effective_chat
    query = update.callback_query
    if not msg or not user or not chat or chat.type != "private":
        return
    if msg.text == "/id" and not query:
        await msg.reply_text(f"Telegram ID — {user.id}")
        return
    if user.id not in context.bot_data["allowed"]:
        await msg.reply_text("Нет доступа. Узнать свой ID можно через /id.")
        return
    state, api = context.user_data, context.bot_data["api"]
    try:
        if query:
            await query.answer()
            action, _, key = query.data.partition(":")
            pending = state.get("pending")
            if not pending or pending[0] != key or pending[1] < time.monotonic():
                await query.edit_message_text("Черновик устарел. Повторите команду.")
                return
            del state["pending"]
            await query.edit_message_reply_markup(reply_markup=None)
            if action != "yes":
                await query.edit_message_text("Отменено.")
                return
            uid = await asyncio.to_thread(api.save, pending[2])
            await query.edit_message_text(f"Сохранено в YouGile ✓\n{uid}\nОбновить список — /tasks")
            return
        text = (msg.text or "").strip()
        if text in ("/start", "/help"):
            await msg.reply_text(HELP)
            return
        state.pop("pending", None)
        if text == "/cancel":
            await msg.reply_text("Черновик сброшен.")
            return
        if msg.voice:
            seconds = msg.voice.duration
            if isinstance(seconds, timedelta):
                seconds = seconds.total_seconds()
            if seconds > 90 or (msg.voice.file_size or 0) > 8_000_000:
                raise ValueError("Пришлите голосовое до 90 секунд и 8 МБ.")
            await msg.reply_text("Распознаю речь…")
            audio = await msg.voice.get_file()
            data = await audio.download_as_bytearray()
            try:
                text = await asyncio.to_thread(transcribe, data)
            except Exception:
                raise ValueError("Не удалось распознать речь. Проверьте загрузку Whisper через bot.py model.") from None
            await msg.reply_text("Распознано — " + text[:3000])
        command, normalized = await asyncio.to_thread(understand, text, msg.date.astimezone(TZ))
        if normalized:
            await msg.reply_text("Понял как — " + normalized[:3000])
        result = await asyncio.to_thread(plan, api, state, command)
        if isinstance(result, list):
            await send_lines(msg, result)
            return
        preview, draft = result
        key = secrets.token_hex(8)
        state["pending"] = key, time.monotonic() + 300, draft
        buttons = [InlineKeyboardButton(label, callback_data=f"{action}:{key}")
                   for label, action in [("Подтвердить", "yes"), ("Отмена", "no")]]
        await msg.reply_text(preview, reply_markup=InlineKeyboardMarkup([buttons]))
    except httpx.HTTPError as exc:
        code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else "сеть"
        await msg.reply_text(f"Ошибка YouGile ({code}). Перед повтором проверьте /tasks.")
    except ValueError as exc:
        await msg.reply_text(str(exc)[:500] or "Проверьте команду.")


async def report(update, context):
    logging.error("Ошибка обработки", exc_info=context.error)
    if update and update.effective_message:
        await update.effective_message.reply_text("Ошибка обработки. Перед повтором проверьте /tasks.")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "model":
        model()
        print("Whisper готов.")
        return
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    key = os.getenv("YOUGILE_API_KEY")
    column = os.getenv("YOUGILE_COLUMN_ID")
    api = YouGile(key, column)
    if mode == "columns" and key:
        boards = {b["id"]: b["title"] for b in api.rows("boards")}
        for item in api.rows("columns"):
            print(boards.get(item["boardId"]), "/", item["title"], item["id"])
        return
    if mode == "check" and key and column:
        print("Колонка", api.request("GET", "columns/" + column)["title"])
        print("Активных задач", len(api.tasks()), "пользователей", len(api.users()))
        return
    if mode != "run" or not token:
        sys.exit("Проверьте режим и ключи в .env. См. README.md.")
    ids = os.getenv("TELEGRAM_ALLOWED_IDS", "")
    allowed = {int(x.strip()) for x in ids.split(",") if x.strip()}
    if allowed and not (key and column):
        sys.exit("Заполните YOUGILE_API_KEY и YOUGILE_COLUMN_ID.")
    setup_logging()
    app = Application.builder().token(token).concurrent_updates(False).build()
    app.bot_data.update(api=api, allowed=allowed)
    app.add_handler(CallbackQueryHandler(handle))
    app.add_handler(MessageHandler(filters.UpdateType.MESSAGE & (filters.TEXT | filters.VOICE), handle))
    app.add_error_handler(report)
    print("Запускаю бота. Остановка — Ctrl+C." if allowed else "Закрытый режим. Отправьте /id боту.")
    app.run_polling(allowed_updates=["message", "callback_query"], drop_pending_updates=False)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Запуск не удался.", type(error).__name__)
        if isinstance(error, httpx.HTTPStatusError):
            print("HTTP", error.response.status_code)
        sys.exit(1)
