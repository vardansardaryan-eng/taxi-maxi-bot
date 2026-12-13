"""Ընդհանուր՝ կոնտեքստ, լեզու, վիճակներ, տվյալների օգնականներ, մենյուներ։"""
from __future__ import annotations

import json
import logging
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .texts import LANGS, T, button_action
from .tg import btn, esc, inline, kb, loc_btn

log = logging.getLogger("taximaxi")

ACTIVE = ("new", "accepted", "in_progress")


def now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Ctx:
    cfg: Any
    db: Any
    tg: Any
    maps: Any
    langs: dict = field(default_factory=dict)          # chat_id → լեզու (քեշ)
    db_admins: set = field(default_factory=set)        # բոտից ավելացված (սովորական) ադմիններ
    throttle: dict = field(default_factory=dict)       # chat_id → վերջին տեղադրության ժամանակ

    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.cfg.tz)

    def local(self, dt: datetime) -> datetime:
        return dt.astimezone(self.zone())

    def fmt(self, dt: datetime | None, pattern: str) -> str:
        return self.local(dt).strftime(pattern) if dt else "—"

    def today_start(self) -> datetime:
        """Այսօրվա սկիզբը (տեղական ժամով)՝ UTC-ով, բազայի հետ համեմատելու համար։"""
        return self.local(now()).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    def is_super(self, cid: int) -> bool:
        """Սուպերադմին՝ Render-ի ADMIN_IDS փոփոխականում նշվածները։"""
        return int(cid) in self.cfg.admin_ids

    def is_admin(self, cid: int) -> bool:
        return self.is_super(cid) or int(cid) in self.db_admins

    def all_admins(self) -> list[int]:
        return list(dict.fromkeys(list(self.cfg.admin_ids) + sorted(self.db_admins)))

    async def load_admins(self) -> None:
        self.db_admins = {int(r["chat_id"]) for r in await self.db.fetch("SELECT chat_id FROM admins")}


# ---------- Լեզու ----------
def lang_from_code(code: str | None) -> str:
    """Telegram-ի լեզվի կոդից՝ բոտի լեզու (լռելյայն՝ հայերեն)։"""
    code = (code or "").lower()
    if code.startswith(("ru", "uk", "be", "kk")):
        return "ru"
    if code.startswith("en"):
        return "en"
    return "hy"


async def lang_of(ctx: Ctx, cid: int) -> str:
    cid = int(cid)
    if cid in ctx.langs:
        return ctx.langs[cid]
    lang = await ctx.db.fetchval("SELECT lang FROM users WHERE chat_id=$1", cid)
    lang = lang if lang in LANGS else "hy"
    ctx.langs[cid] = lang
    return lang


async def tr(ctx: Ctx, cid: int) -> Callable[..., str]:
    lang = await lang_of(ctx, cid)

    def _(key: str, **kw: Any) -> str:
        return T(lang, key, **kw)
    _.lang = lang  # type: ignore[attr-defined]
    return _


async def set_lang(ctx: Ctx, cid: int, lang: str) -> None:
    await ctx.db.execute("UPDATE users SET lang=$1 WHERE chat_id=$2", lang, int(cid))
    ctx.langs[int(cid)] = lang


# ---------- Վիճակ (զրույցի քայլ) ----------
async def get_state(ctx: Ctx, cid: int) -> dict | None:
    v = await ctx.db.fetchval("SELECT data FROM states WHERE chat_id=$1", int(cid))
    return json.loads(v) if v else None


async def set_state(ctx: Ctx, cid: int, st: dict) -> None:
    await ctx.db.execute(
        "INSERT INTO states(chat_id, data, updated) VALUES ($1, $2, $3) "
        "ON CONFLICT (chat_id) DO UPDATE SET data=excluded.data, updated=excluded.updated",
        int(cid), json.dumps(st, ensure_ascii=False), now())


async def clear_state(ctx: Ctx, cid: int) -> None:
    await ctx.db.execute("DELETE FROM states WHERE chat_id=$1", int(cid))


async def log_error(ctx: Ctx, err: Any, context: Any = "") -> None:
    text = "".join(traceback.format_exception(err)) if isinstance(err, BaseException) else str(err)
    log.error("%s | %s", text, context)
    try:
        await ctx.db.execute("INSERT INTO logs(time, error, context) VALUES ($1, $2, $3)",
                             now(), text[:4000], str(context)[:2000])
    except Exception:  # բազան անհասանելի է
        pass


# ---------- Պարզ «բանալի-արժեք» պահոց ----------
async def get_kv(ctx: Ctx, key: str) -> str | None:
    return await ctx.db.fetchval("SELECT value FROM kv WHERE key=$1", key)


async def set_kv(ctx: Ctx, key: str, value: str) -> None:
    await ctx.db.execute("INSERT INTO kv(key, value) VALUES ($1, $2) "
                         "ON CONFLICT (key) DO UPDATE SET value=excluded.value", key, value)


# ---------- Տվյալներ ----------
async def save_user(ctx: Ctx, frm: dict) -> None:
    cid = int(frm["id"])
    name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x)
    n = await ctx.db.execute(
        "INSERT INTO users(chat_id, name, username, created, lang) VALUES ($1, $2, $3, $4, $5) "
        "ON CONFLICT (chat_id) DO NOTHING",
        cid, name, ("@" + frm["username"]) if frm.get("username") else "", now(),
        lang_from_code(frm.get("language_code")))
    if n:
        ctx.langs.pop(cid, None)


async def get_user(ctx: Ctx, cid: int) -> dict | None:
    return await ctx.db.fetchrow("SELECT * FROM users WHERE chat_id=$1", int(cid))


async def get_driver_row(ctx: Ctx, cid: int) -> dict | None:
    return await ctx.db.fetchrow("SELECT * FROM drivers WHERE chat_id=$1", int(cid))


async def get_driver(ctx: Ctx, cid: int) -> dict | None:
    """Միայն հաստատված վարորդ (online/offline)։"""
    d = await get_driver_row(ctx, cid)
    return d if d and d["status"] in ("online", "offline") else None


async def get_order(ctx: Ctx, oid: Any) -> dict | None:
    try:
        oid = int(oid)
    except (TypeError, ValueError):
        return None
    return await ctx.db.fetchrow("SELECT * FROM orders WHERE id=$1", oid)


async def update_row(ctx: Ctx, table: str, key: str, key_val: Any, data: dict) -> int:
    cols = list(data)
    sets = ", ".join(f"{c}=${i + 1}" for i, c in enumerate(cols))
    return await ctx.db.execute(f"UPDATE {table} SET {sets} WHERE {key}=${len(cols) + 1}",
                                *[data[c] for c in cols], key_val)


async def insert_row(ctx: Ctx, table: str, data: dict, returning: str | None = None) -> Any:
    cols = list(data)
    sql = (f"INSERT INTO {table}({', '.join(cols)}) VALUES ({', '.join(f'${i + 1}' for i in range(len(cols)))})"
           + (f" RETURNING {returning}" if returning else ""))
    if returning:
        return await ctx.db.fetchval(sql, *[data[c] for c in cols])
    return await ctx.db.execute(sql, *[data[c] for c in cols])


async def active_order_of_passenger(ctx: Ctx, pid: int) -> dict | None:
    return await ctx.db.fetchrow(
        "SELECT * FROM orders WHERE passenger_id=$1 AND status IN ('new','accepted','in_progress') "
        "ORDER BY id DESC LIMIT 1", int(pid))


async def driver_active_order(ctx: Ctx, did: int) -> dict | None:
    return await ctx.db.fetchrow(
        "SELECT * FROM orders WHERE driver_id=$1 AND status IN ('accepted','in_progress') "
        "ORDER BY id DESC LIMIT 1", int(did))


async def busy_driver_ids(ctx: Ctx) -> set[int]:
    rows = await ctx.db.fetch(
        "SELECT DISTINCT driver_id FROM orders WHERE status IN ('accepted','in_progress') AND driver_id IS NOT NULL")
    return {int(r["driver_id"]) for r in rows}


def rating_text(_: Callable, d: dict) -> str:
    c = int(d.get("rating_count") or 0)
    return f"{d['rating_sum'] / c:.1f} ({c})" if c else _("new_driver")


# ---------- Մենյուներ ----------
async def passenger_menu(ctx: Ctx, cid: int, text: str | None = None) -> None:
    _ = await tr(ctx, cid)
    o = await active_order_of_passenger(ctx, cid)
    b = lambda k: _("btn_" + k)  # noqa: E731
    if not o:
        rows = [[b("order")], [b("favs"), b("my")], [b("prices"), b("become")]]
    elif o["status"] == "in_progress":
        rows = [[b("my"), b("prices")]]
    else:
        rows = [[b("pcancel")], [b("my"), b("prices")]]
    if ctx.is_admin(cid):
        rows.append([b("admin")])
    rows.append([_("btn_lang")])
    await ctx.tg.send(cid, text or _("choose_action"), kb(rows))


async def driver_menu(ctx: Ctx, cid: int, text: str | None = None) -> None:
    _ = await tr(ctx, cid)
    b = lambda k: _("btn_" + k)  # noqa: E731
    rows = [[b("online"), b("offline")], [loc_btn(b("loc"))], [b("current"), b("earn")]]
    if ctx.is_admin(cid):
        rows.append([b("admin")])
    rows.append([_("btn_lang")])
    await ctx.tg.send(cid, text or _("driver_menu"), kb(rows))


async def home_menu(ctx: Ctx, cid: int, text: str | None = None) -> None:
    if await get_driver(ctx, cid):
        await driver_menu(ctx, cid, text)
    else:
        await passenger_menu(ctx, cid, text)


async def cancel_kb(ctx: Ctx, cid: int) -> dict:
    _ = await tr(ctx, cid)
    return kb([[_("btn_cancel")]])


__all__ = ["Ctx", "ACTIVE", "now", "tr", "lang_of", "set_lang", "get_state", "set_state", "clear_state",
           "log_error", "save_user", "get_user", "get_driver", "get_driver_row", "get_order", "update_row",
           "insert_row", "active_order_of_passenger", "driver_active_order", "busy_driver_ids", "rating_text",
           "passenger_menu", "driver_menu", "home_menu", "cancel_kb", "button_action", "btn", "esc", "inline",
           "kb", "loc_btn", "T"]
