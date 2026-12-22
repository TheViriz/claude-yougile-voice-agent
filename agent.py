import io
import json
import os
from functools import lru_cache

import httpx

from commands import parse


@lru_cache(maxsize=1)
def model():
    from faster_whisper import WhisperModel
    return WhisperModel(os.getenv("WHISPER_MODEL") or "base", device="cpu", compute_type="int8")


def transcribe(data):
    segments, _ = model().transcribe(io.BytesIO(data), language="ru", beam_size=3,
                                    condition_on_previous_text=False)
    text = " ".join(s.text.strip() for s in segments).strip()
    if not text:
        raise ValueError("Не слышу речи. Попробуйте ещё раз.")
    return text


PROMPT = """Преобразуй одну просьбу в одну команду боту на русском.
Верни JSON с полем command. Если смысл неясен или несколько действий, верни пустую строку.
Возможные образцы:
Создай задачу Купить билеты завтра в 13:00 исполнитель Иван
Покажи задачи
Покажи задачу 2
Переименуй задачу 2 в Новый заголовок
Измени задачу 2 описание Текст описания
Назначь задачу 2 на Иван
Перенеси задачу 2 на пятницу в 17:00
Закрой задачу 2
Сохраняй все данные, имя в именительном падеже. Не придумывай номера, сроки и людей.
Время по Бишкеку. Дату оставь относительной либо ДД.ММ.ГГГГ."""


def understand(text, now=None):
    try:
        return parse(text, now), None
    except ValueError:
        llm = os.getenv("OLLAMA_MODEL")
        if not llm or text.startswith("/"):
            raise
    if llm.endswith(":cloud"):
        raise ValueError("Выберите локальную модель Ollama.")
    try:
        with httpx.Client(trust_env=False, timeout=90) as client:
            response = client.post("http://127.0.0.1:11434/api/generate", json={
                "model": llm, "system": PROMPT, "prompt": text, "stream": False,
                "format": "json", "options": {"temperature": 0, "num_predict": 250}})
            response.raise_for_status()
            normalized = json.loads(response.json()["response"])["command"]
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise ValueError("Проверьте запуск Ollama и имя модели или используйте команды /help.") from None
    if not isinstance(normalized, str) or not normalized:
        raise ValueError("Не понял команду. Примеры в /help.")
    return parse(normalized, now), normalized
