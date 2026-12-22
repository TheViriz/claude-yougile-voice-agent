import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx

from bot import handle, plan
from commands import parse, TZ
from yougile import YouGile, card, prepare, resolve

NOW = datetime(2026, 12, 31, 20, tzinfo=TZ)


class Tests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.task = {"id": "t", "columnId": "c", "title": "Отчёт"}
        self.api = YouGile("secret", "c", httpx.MockTransport(self.handler))
        self.addCleanup(self.api.client.close)
        self.state = {}

    def handler(self, req):
        self.assertEqual(req.headers["Authorization"], "Bearer secret")
        self.calls.append(req)
        if req.method != "GET":
            return httpx.Response(201, json={"id": "new"})
        if req.url.path == "/api-v2/tasks/t":
            return httpx.Response(200, json=self.task)
        if req.url.path == "/api-v2/users":
            data = [{"id": "i", "realName": "Иван Иванов"}]
        else:
            self.assertEqual(req.url.params["columnId"], "c")
            data = [self.task, dict(self.task, completed=True)]
        return httpx.Response(200, json={"paging": {"next": False}, "content": data})

    def run_cmd(self, text):
        return plan(self.api, self.state, parse(text, NOW))

    def test_create(self):
        preview, draft = self.run_cmd("Создай задачу собрание завтра в час дня.")
        self.assertIn("01.01.2027 13:00", preview)
        self.assertFalse(self.calls)
        self.api.save(draft)
        req = self.calls[-1]
        self.assertEqual((req.method, req.url.path), ("POST", "/api-v2/tasks"))
        data = json.loads(req.content)
        self.assertEqual(data["title"], "собрание")
        self.assertEqual(data["deadline"]["deadline"], 1798786800000)
        self.assertTrue(data["deadline"]["withTime"])

    def test_edit(self):
        self.run_cmd("покажи задачи")
        self.assertEqual(self.state["tasks"], ["t"])
        self.assertIn("Отчёт", self.run_cmd("покажи задачу один")[0])
        for cmd, expected in [
            ("назначь задачу 1 на Иван", {"assigned": ["i"]}),
            ("переименуй задачу 1 в Итоги", {"title": "Итоги"}),
            ("измени задачу 1 описание Проверить", {"description": "Проверить"}),
            ("закрой задачу 1", {"completed": True}),
        ]:
            _, draft = self.run_cmd(cmd)
            self.api.save(draft)
            self.assertEqual(self.calls[-1].method, "PUT")
            self.assertEqual(json.loads(self.calls[-1].content), expected)

    def test_dates(self):
        for when, value in [("в пятницу в 16:30", "01 16:30"), ("завтра", "01 18:00"),
                            ("02.01.2027 в пять вечера", "02 17:00")]:
            cmd = parse("Создай задачу Счёт " + when + " исполнитель Иван", NOW)
            self.assertEqual(cmd["due"].strftime("%d %H:%M"), value)
            self.assertEqual(cmd["person"], "Иван")
            self.assertEqual(cmd["title"], "Счёт")

    def test_stale(self):
        self.run_cmd("/tasks")
        _, draft = self.run_cmd("перенеси задачу 1 на завтра в 10:00")
        self.task["title"] = "Изменено"
        with self.assertRaises(ValueError):
            self.api.save(draft)
        self.assertTrue(all(r.method == "GET" for r in self.calls))

    def test_invalid(self):
        for text in ["Создай задачу завтра", "создай задачу Х в 29:00",
                     "создай задачу Х сегодня в 10:00", "закрой задачу 4", "удали всё"]:
            with self.assertRaises(ValueError):
                self.run_cmd(text)
        with self.assertRaises(ValueError):
            resolve("Иван", {"a": "Иван А", "b": "Иван Б"})


class RegressionTests(unittest.TestCase):
    def due(self, text):
        value = parse("Создай задачу " + text, NOW).get("due")
        return value and value.strftime("%d.%m %H:%M")

    def test_numbers_in_title(self):
        self.assertEqual(parse("Создай задачу Позвонить в 2 банка", NOW),
                         {"op": "create", "title": "Позвонить в 2 банка"})
        cmd = parse("Создай задачу Переезд в 3 офис завтра", NOW)
        self.assertEqual(cmd["title"], "Переезд в 3 офис")
        self.assertEqual(cmd["due"].hour, 18)

    def test_times(self):
        self.assertEqual(self.due("Х завтра в 10"), "01.01 10:00")
        self.assertEqual(self.due("Х в 10 завтра"), "01.01 10:00")
        self.assertEqual(self.due("Х в 9 вечера"), "31.12 21:00")
        self.assertEqual(self.due("Х в 12 вечера"), "01.01 00:00")
        self.assertEqual(self.due("Х завтра в 12 вечера"), "02.01 00:00")

    def test_unsupported_dates(self):
        for text in ["через 2 часа", "в следующую пятницу", "до пятницы",
                     "25 декабря", "в понедельник утром"]:
            with self.subTest(text), self.assertRaises(ValueError):
                self.due("Отчёт " + text)

    def test_words_kept(self):
        for title in ["Разобрать отчёт за сегодня", "Найти ответственный банк"]:
            self.assertEqual(parse("Создай задачу " + title, NOW), {"op": "create", "title": title})
        self.assertEqual(parse("Создай задачу Счёт ответственный Иван", NOW)["person"], "Иван")
        self.assertEqual(parse("Закрой задачу 1, пожалуйста", NOW)["completed"], True)
        self.assertEqual(parse("Покажи мои задачи", NOW), {"op": "list"})

    def test_names(self):
        users = {"1": "Иван Петров", "2": "Семён Ким", "3": "Мария Ли"}
        for name, uid in [("Ивана", "1"), ("Ивана Петрова", "1"), ("Семен", "2"), ("Марию", "3")]:
            self.assertEqual(resolve(name, users), [uid])
        with self.assertRaises(ValueError):
            resolve("Александра", {"a": "Александр", "b": "Александра"})

    def test_description_html(self):
        _, patch = prepare({"description": "если x<5 и y>3"}, None, {})
        self.assertEqual(patch["description"], "если x&lt;5 и y&gt;3")
        self.assertIn("если x<5 и y>3", card({"title": "t", **patch}, {}))
        self.assertIn("один\nдва", card({"title": "t", "description": "<p>один</p><p>два</p>"}, {}))


class TelegramTests(unittest.IsolatedAsyncioTestCase):
    async def test_confirm_once(self):
        api = Mock()
        ctx = SimpleNamespace(bot_data={"api": api, "allowed": {1}}, user_data={})
        msg = AsyncMock(text="Создай задачу Оплата", voice=None, date=NOW)
        user = SimpleNamespace(id=2)
        update = SimpleNamespace(effective_user=user, effective_message=msg,
                                 effective_chat=SimpleNamespace(type="private"), callback_query=None)
        await handle(update, ctx)
        self.assertFalse(ctx.user_data)
        user.id = 1
        await handle(update, ctx)
        api.save.assert_not_called()
        update.callback_query = AsyncMock(data="yes:" + ctx.user_data["pending"][0])
        await handle(update, ctx)
        await handle(update, ctx)
        api.save.assert_called_once()
