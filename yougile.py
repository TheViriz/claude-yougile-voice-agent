import re
from datetime import datetime
from html import escape, unescape

import httpx

from commands import TZ


class YouGile:
    def __init__(self, token, column, transport=None):
        self.column = column
        self.client = httpx.Client(base_url="https://yougile.com/api-v2/",
                                   headers={"Authorization": f"Bearer {token}"},
                                   timeout=20, transport=transport)

    def request(self, method, path, **kwargs):
        response = self.client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json() if response.content else {}

    def rows(self, path, **params):
        result = []
        while True:
            page = self.request("GET", path, params=dict(params, limit=100, offset=len(result)))
            batch = page["content"]
            result.extend(batch)
            if not page["paging"]["next"]:
                return result
            if not batch or len(result) >= 3000:
                raise ValueError("Слишком много записей. Выберите меньшую колонку или проверьте API.")

    def tasks(self):
        return [x for x in self.rows("tasks", columnId=self.column) if self.active(x)]

    def active(self, x):
        return x.get("columnId") == self.column and not any(
            x.get(k) for k in ("archived", "deleted", "completed"))

    def get(self, uid):
        task = self.request("GET", "tasks/" + uid)
        if not self.active(task):
            raise ValueError("Задача уже не в списке активных. Обновите /tasks.")
        return task

    def users(self):
        return {x["id"]: x.get("realName") or x.get("email") or x["id"]
                for x in self.rows("users")}

    def save(self, draft):
        old, patch = draft
        if old is None:
            return self.request("POST", "tasks", json=dict(patch, columnId=self.column))["id"]
        uid = old["id"]
        if self.get(uid) != old:
            raise ValueError("Карточка изменилась. Обновите /tasks и повторите команду.")
        self.request("PUT", "tasks/" + uid, json=patch)
        return uid


def normalize(s):
    return s.casefold().replace("ё", "е")


def forms(word):
    """Именительный падеж и основные окончания косвенных."""
    stem, last = word[:-1], word[-1:]
    if last == "а":
        return {word, *(stem + e for e in ("ы", "и", "е", "у", "ой"))}
    if last == "я":
        return {word, *(stem + e for e in ("и", "е", "ю", "ей"))}
    if last in ("й", "ь"):
        return {word, *(stem + e for e in ("я", "ю", "ем", "е", "и"))}
    return {word, *(word + e for e in ("а", "у", "ом", "е"))}


def resolve(name, users):
    words = normalize(name).split()
    matches = []
    for uid, full in users.items():
        known = set().union(*(forms(part) for part in normalize(full).split()))
        if name.casefold() == uid.casefold() or (words and all(w in known for w in words)):
            matches.append(uid)
    if len(matches) != 1:
        raise ValueError("Не нашёл одного совпадения. Укажите полное имя или UUID из /users.")
    return matches


def prepare(command, old, users):
    patch = {k: command[k] for k in ("title", "description", "completed") if k in command}
    if "description" in patch:
        patch["description"] = escape(patch["description"], quote=False).replace("\n", "<br>")
    if "person" in command:
        patch["assigned"] = resolve(command["person"], users)
    if "due" in command:
        prev = (old or {}).get("deadline") or {}
        deadline = int(command["due"].timestamp() * 1000)
        if prev.get("links") or prev.get("blockedPoints") or (prev.get("startDate") or 0) > deadline:
            raise ValueError("Проверьте связанные сроки или дату начала в YouGile.")
        patch["deadline"] = {**prev, "deadline": deadline, "withTime": True,
                             "blockedPoints": [], "links": []}
    return old, patch


def card(task, users, details=True):
    due = (task.get("deadline") or {}).get("deadline")
    date = datetime.fromtimestamp(due / 1000, TZ).strftime("%d.%m.%Y %H:%M") if due else "без срока"
    people = ", ".join(users.get(uid, uid) for uid in task.get("assigned") or [])
    title = task["title"].replace("\n", " ")
    if not details:
        return f"{title[:100]} · {date} · {people[:60] or 'не назначен'}"
    desc = re.sub(r"<br\s*/?>|</(?:p|div|li)>", "\n", task.get("description") or "", flags=re.I)
    desc = unescape(re.sub(r"</?[a-zA-Z][^>]*>", "", desc)).strip()
    return f"{title}\nСрок (Бишкек) — {date}\nИсполнители — {people or 'нет'}\n{desc[:1800]}".strip()
