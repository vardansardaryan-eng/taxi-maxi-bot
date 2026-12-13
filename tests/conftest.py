import itertools
from datetime import datetime, timezone

import pytest

from taximaxi import texts
from taximaxi.common import Ctx
from taximaxi.config import Config
from taximaxi.db import SqliteDatabase
from taximaxi.dispatch import seed_tariffs
from taximaxi.geo import Maps
from taximaxi.router import handle_update

texts.STRICT = True   # բացակայող թարգմանությունը՝ սխալ

ADMIN = 1


class FakeTG:
    """Գրանցում է Telegram-ի կանչերը՝ առանց ցանցի։"""

    def __init__(self):
        self.calls = []
        self._mid = itertools.count(100)
        self.files = {}      # file_id → bytes

    async def download(self, file_id, max_bytes=20 * 1024 * 1024):
        return self.files.get(file_id)

    async def send_document(self, chat_id, filename, data, caption=""):
        fid = f"DOC{len(self.files)}"
        self.files[fid] = data
        return await self.call("sendDocument", chat_id=chat_id, filename=filename, file_id=fid, caption=caption)

    async def call(self, method, **p):
        p = {k: v for k, v in p.items() if v is not None}
        self.calls.append((method, p))
        return {"ok": True, "result": {"message_id": next(self._mid)}}

    async def send(self, chat_id, text, markup=None, html_mode=True):
        return await self.call("sendMessage", chat_id=chat_id, text=text, reply_markup=markup)

    async def edit(self, chat_id, message_id, text, markup=None):
        return await self.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text, reply_markup=markup)

    async def answer(self, cid, text=""):
        return await self.call("answerCallbackQuery", callback_query_id=cid, text=text)

    async def close(self):
        pass

    # --- օգնականներ թեստերի համար ---
    def to(self, chat_id, method=None):
        return [p for m, p in self.calls if p.get("chat_id") == chat_id and (method is None or m == method)]

    def texts(self, chat_id):
        return [p.get("text") or p.get("caption") or "" for m, p in self.calls if p.get("chat_id") == chat_id]

    def last_text(self, chat_id):
        t = self.texts(chat_id)
        return t[-1] if t else ""

    def buttons(self, chat_id):
        """Վերջին inline կոճակները՝ [(text, data)]"""
        for m, p in reversed(self.calls):
            if p.get("chat_id") == chat_id and (p.get("reply_markup") or {}).get("inline_keyboard"):
                return [(b["text"], b.get("callback_data")) for row in p["reply_markup"]["inline_keyboard"] for b in row]
        return []

    def answers(self):
        return [p.get("text", "") for m, p in self.calls if m == "answerCallbackQuery"]

    def reset(self):
        self.calls.clear()


class FakeMaps(Maps):
    def __init__(self):
        super().__init__("", None)
        self.places = {}     # query substring → [ {label, lat, lng} ]

    async def find_places(self, q, ctx, default_city, lang="hy"):
        for k, v in self.places.items():
            if k in q:
                return v
        return []

    async def city_at(self, lat, lng):
        return "Վանաձոր" if lat > 40.7 else "Երևան"


class Bot:
    def __init__(self, ctx):
        self.ctx = ctx
        self.tg = ctx.tg
        self._uid = itertools.count(1)
        self._cq = itertools.count(1)

    async def msg(self, chat_id, text=None, lang="hy", **extra):
        m = {"message_id": 1, "chat": {"id": chat_id, "type": "private"},
             "from": {"id": chat_id, "first_name": f"U{chat_id}", "language_code": lang}}
        if text is not None:
            m["text"] = text
        m.update(extra)
        await handle_update(self.ctx, {"update_id": next(self._uid), "message": m})

    async def cb(self, chat_id, data, mid=55):
        q = {"id": str(next(self._cq)), "from": {"id": chat_id}, "data": data,
             "message": {"message_id": mid, "chat": {"id": chat_id}}}
        await handle_update(self.ctx, {"update_id": next(self._uid), "callback_query": q})
        return self.tg.answers()[-1]

    async def location(self, chat_id, lat, lng, live=None, edited=False):
        m = {"message_id": 2, "chat": {"id": chat_id, "type": "private"}, "from": {"id": chat_id},
             "location": {"latitude": lat, "longitude": lng, **({"live_period": live} if live else {})}}
        await handle_update(self.ctx, {"update_id": next(self._uid), ("edited_message" if edited else "message"): m})

    async def contact(self, chat_id, phone):
        await self.msg(chat_id, contact={"phone_number": phone})


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def bot():
    cfg = Config(bot_token="x", database_url="sqlite://", admin_ids=[ADMIN], driver_photos=False)
    db = SqliteDatabase(":memory:")
    await db.migrate()
    ctx = Ctx(cfg=cfg, db=db, tg=FakeTG(), maps=FakeMaps())
    await seed_tariffs(ctx)
    yield Bot(ctx)
    errors = await db.fetch("SELECT error, context FROM logs")
    await db.close()
    assert not errors, "handler errors:\n" + "\n".join(e["error"] + " | " + e["context"] for e in errors)


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)
