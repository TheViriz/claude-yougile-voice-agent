import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Bishkek")
DAYS = "понедельник вторник среду четверг пятницу субботу воскресенье".split()
HOURS = "ноль час два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать".split()
NUM = {word: i for i, word in enumerate(HOURS)} | {"один": 1, "одну": 1, "две": 2}
DATE = re.compile(r"\b(?:(?:на|к|в|до|во)\s+)?(послезавтра|завтра|сегодня|" +
                  "|".join(DAYS) + r"|\d{1,2}\.\d{1,2}(?:\.\d{4})?)\b", re.I)
TIME = re.compile(r"\b(?:(?:в|к|до)\s+(\d{1,2}|" + "|".join(NUM) +
                  r")(?:(?::|\s+)(\d{2}))?|(\d{1,2}):(\d{2}))"
                  r"(?:\s+час(?:а|ов)?)?(?:\s+(утра|дня|вечера|ночи))?\b", re.I)


def number(s):
    return int(s) if s.isdigit() else NUM[s.lower()]


def extract_due(text, now):
    day = DATE.search(text)
    clock_text = DATE.sub(lambda m: " " * len(m[0]), text)
    hour = TIME.search(clock_text)
    if len(DATE.findall(text)) > 1 or len(TIME.findall(clock_text)) > 1:
        raise ValueError("Укажите один срок для одной задачи.")
    if not (day or hour):
        return text, None
    target = now.replace(hour=18, minute=0, second=0, microsecond=0)
    try:
        if day:
            label = day[1].lower()
            if "." in label:
                parts = list(map(int, label.split(".")))
                target = target.replace(day=parts[0], month=parts[1],
                                        year=parts[2] if len(parts) == 3 else now.year)
                if len(parts) == 2 and target.date() < now.date():
                    target = target.replace(year=now.year + 1)
            else:
                delta = ((DAYS.index(label) - now.weekday()) % 7 if label in DAYS
                         else ["сегодня", "завтра", "послезавтра"].index(label))
                target += timedelta(days=delta)
        if hour:
            h, m = number(hour[1] or hour[3]), int(hour[2] or hour[4] or 0)
            period = (hour[5] or "").lower()
            if period and h > 12:
                raise ValueError
            if period in ("дня", "вечера") and h < 12:
                h += 12
            if period == "ночи" and h == 12:
                h = 0
            target = target.replace(hour=h, minute=m)
            if not day and target <= now:
                target += timedelta(days=1)
        if target <= now:
            raise ValueError
    except (ValueError, OverflowError):
        raise ValueError("Укажите корректный будущий срок по Бишкеку, например завтра в 13:00.") from None
    for match in sorted([x for x in (day, hour) if x], key=lambda x: -x.start()):
        text = text[:match.start()] + " " + text[match.end():]
    text = re.sub(r"\b(?:дедлайн|срок)(?:ом)?\b\s*[:—-]?", "", text, flags=re.I)
    return " ".join(text.split()).strip(" ,"), target


def parse(text, now=None):
    now = now or datetime.now(TZ)
    t = " ".join(text.split()).strip(" ,.!?")
    t = re.sub(r"^(?:пожалуйста|бот)[, ]+", "", t, flags=re.I)
    if re.fullmatch(r"(?:/tasks|(?:(?:покажи|выведи|открой) )?(?:все |список )?задач[и]?)", t, re.I):
        return {"op": "list"}
    if re.fullmatch(r"/users|(?:покажи )?исполнител(?:и|ей)", t, re.I):
        return {"op": "users"}
    m = re.match(r"(создай|создать|добавь|поставь|заведи|/add|покажи|открой|/show|"
                 r"перенеси|измени|назначь|переименуй|закрой|заверши|/edit|установи|поменяй)"
                 r"\s+(?:(?:новую |для )?задач[уеыа]\b[ :,-]*)?(.*)$", t, re.I)
    if not m:
        raise ValueError("Не понял команду. Примеры в /help.")
    verb, rest = m[1].lower(), m[2]
    creating = verb in ("создай", "создать", "добавь", "поставь", "заведи", "/add")
    result = {"op": "create" if creating else "edit"}
    if not creating:
        ref = re.match(r"(?:номер\s*|№\s*|#)?(\d+|" + "|".join(NUM) + r")\b[ ,:—-]*(.*)", rest, re.I)
        if not ref or not number(ref[1]):
            raise ValueError("Сначала вызовите /tasks и укажите номер из списка.")
        result["index"] = number(ref[1])
        rest = ref[2]
        if verb in ("покажи", "открой", "/show") and not rest:
            return result | {"op": "show"}
        if verb in ("закрой", "заверши") and not rest:
            return result | {"completed": True}
        if rest.lower().startswith("описание"):
            desc = rest[8:].strip(" :")
            if not desc:
                raise ValueError("Укажите новое описание.")
            return result | {"description": desc}
    rest, due = extract_due(rest, now)
    if due:
        result["due"] = due
    rest = rest.strip(" ,:")
    if verb == "назначь":
        rest = "исполнитель " + rest
    person = re.search(r"\b(?:назначь|исполнитель|ответственный)\s*:?\s+(?:на\s+)?(.+)$", rest, re.I)
    if person:
        result["person"] = person[1].strip(" ,")
        rest = rest[:person.start()].strip(" ,")
    if creating or verb == "переименуй" or rest.lower().startswith("название"):
        title = re.sub(r"^(?:на|в|название)[: ]+", "", rest, flags=re.I) if not creating else rest
        title = title.strip(' «»"')
        if not title or len(title) > 250:
            raise ValueError("Укажите название длиной до 250 символов.")
        result["title"] = title
    elif rest or len(result) == 2:
        raise ValueError("Не удалось разобрать изменение. Примеры в /help.")
    return result
