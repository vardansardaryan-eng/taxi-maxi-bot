"""Սակագներ, պատվերի բաշխում մոտակա վարորդներին (ալիքներով), մեքենայի հետևում քարտեզի վրա։"""
from __future__ import annotations

from datetime import datetime, timedelta
from urllib.parse import quote

from .common import (ACTIVE, Ctx, busy_driver_ids, get_driver, get_order, insert_row, log_error, now,
                     passenger_menu, tr, update_row)
from .geo import haversine_km, with_city
from .texts import T
from .tg import btn, esc, inline

DEFAULT_TARIFFS = [
    {"key": "econom", "name": "🚗 Էկոնոմ", "name_ru": "🚗 Эконом", "name_en": "🚗 Economy",
     "base": 500, "per_km": 100, "min_price": 600, "sort": 1},
    {"key": "comfort", "name": "🚙 Կոմֆորտ", "name_ru": "🚙 Комфорт", "name_en": "🚙 Comfort",
     "base": 700, "per_km": 150, "min_price": 1000, "sort": 2},
    {"key": "minivan", "name": "🚐 Մինիվեն", "name_ru": "🚐 Минивэн", "name_en": "🚐 Minivan",
     "base": 1000, "per_km": 200, "min_price": 1500, "sort": 3},
]


# ---------- Սակագներ ----------
async def seed_tariffs(ctx: Ctx) -> None:
    if not await ctx.db.fetchval("SELECT COUNT(*) FROM tariffs"):
        for t in DEFAULT_TARIFFS:
            await insert_row(ctx, "tariffs", dict(t, active=True))


async def tariffs(ctx: Ctx) -> dict[str, dict]:
    rows = await ctx.db.fetch("SELECT * FROM tariffs ORDER BY sort, key")
    if not rows:
        rows = [dict(t, active=True) for t in DEFAULT_TARIFFS]
    return {r["key"]: r for r in rows}


def tname(t: dict | None, lang: str, key: str = "") -> str:
    if not t:
        return key
    return t.get(f"name_{lang}") or t["name"] if lang != "hy" else t["name"]


def calc_price(t: dict | None, km: float | None) -> int | None:
    if not t or not km:
        return None
    raw = (t["base"] + t["per_km"] * km) / 100
    return max(int(t["min_price"]), int(raw + 0.5) * 100)


def driver_tariffs(ctx: Ctx, d: dict | None) -> list[str]:
    lst = [x.strip() for x in str((d or {}).get("tariffs") or "").split(",") if x.strip()]
    return lst or [x.strip() for x in ctx.cfg.default_driver_tariffs.split(",") if x.strip()]


def can_take(ctx: Ctx, d: dict, key: str | None) -> bool:
    return not key or key in driver_tariffs(ctx, d)


def tariff_names(tmap: dict, keys: list[str], lang: str) -> str:
    return ", ".join(tname(tmap.get(k), lang, k) for k in keys)


# ---------- Վարորդի դիրք ----------
def fresh_loc(ctx: Ctx, d: dict, at: datetime | None = None) -> bool:
    if d.get("lat") is None or not d.get("loc_at"):
        return False
    return (at or now()) - d["loc_at"] <= timedelta(minutes=ctx.cfg.loc_max_min)


def driver_km(ctx: Ctx, d: dict, o: dict, at: datetime | None = None) -> float | None:
    if not fresh_loc(ctx, d, at) or o.get("from_lat") is None:
        return None
    return haversine_km(d["lat"], d["lng"], o["from_lat"], o["from_lng"])


# ---------- Պատվերի քարտ ----------
async def order_card(ctx: Ctx, o: dict, lang: str, full: bool = False, km_to_driver: float | None = None,
                     tmap: dict | None = None) -> str:
    tmap = tmap or await tariffs(ctx)
    cur = ctx.cfg.cur
    if o.get("from_lat") is not None:
        url = f"https://maps.google.com/?q={o['from_lat']},{o['from_lng']}"
    else:
        url = "https://maps.google.com/?q=" + quote(with_city(o["from_text"], default_city=ctx.cfg.city_hint))
    s = (T(lang, "card_title", id=o["id"]) +
         f"\n\n📍 {esc(o['from_text'])} (<a href=\"{url}\">{T(lang, 'map')}</a>)\n🏁 {esc(o['to_text'])}\n"
         f"{esc(tname(tmap.get(o['tariff']), lang, o['tariff']))}")
    if o.get("km"):
        s += f"\n🛣 ~{o['km']:.1f} {T(lang, 'km')}"
    s += "\n💵 " + (f"{o['price']} {cur}" if o.get("price") else T(lang, "by_meter"))
    if km_to_driver is not None:
        s += "\n\n" + T(lang, "pax_from_you", km=f"{km_to_driver:.1f}")
    if full:
        s += f"\n\n👤 {esc(o.get('passenger_name'))}\n📞 {esc(o.get('passenger_phone'))}\n{T(lang, 'st_' + o['status'])}"
    return s


def accept_kb(lang: str, oid: int) -> dict:
    return inline([[btn(T(lang, "btn_accept"), f"accept:{oid}")]])


def driver_buttons(lang: str, oid: int, status: str = "accepted") -> dict:
    if status == "in_progress":
        return inline([[btn(T(lang, "btn_finish"), f"finish:{oid}")]])
    return inline([
        [btn(T(lang, "btn_arrived"), f"arrived:{oid}"), btn(T(lang, "btn_start"), f"start:{oid}")],
        [btn(T(lang, "btn_finish"), f"finish:{oid}")],
        [btn(T(lang, "btn_refuse"), f"dcancel:{oid}")],
    ])


# ---------- Բաշխում ալիքներով ----------
def _notified(o: dict) -> list[str]:
    return [x for x in str(o.get("notified") or "").split(",") if x]


async def _send_offer(ctx: Ctx, d: dict, o: dict, km: float | None, tmap: dict) -> None:
    from .common import lang_of
    lang = await lang_of(ctx, d["chat_id"])
    await ctx.tg.send(d["chat_id"], await order_card(ctx, o, lang, km_to_driver=km, tmap=tmap), accept_kb(lang, o["id"]))


async def dispatch_order(ctx: Ctx, o: dict | None) -> int:
    """Ուղարկում է պատվերը հաջորդ ալիքի վարորդներին։ Վերադարձնում է ծանուցվածների քանակը։"""
    if not o or o["status"] != "new":
        return 0
    at = now()
    waves = ctx.cfg.waves
    busy = await busy_driver_ids(ctx)
    notified = _notified(o)
    online = await ctx.db.fetch("SELECT * FROM drivers WHERE status='online'")
    free = [d for d in online if int(d["chat_id"]) not in busy and str(d["chat_id"]) not in notified
            and can_take(ctx, d, o["tariff"])]
    has_coords = o.get("from_lat") is not None
    wave = int(o.get("wave") or 0)
    if not has_coords:
        wave = max(wave, len(waves))

    picked: list[tuple[dict, float | None]] = []
    if has_coords:
        near = sorted(((d, driver_km(ctx, d, o, at)) for d in free), key=lambda x: (x[1] is None, x[1] or 0))
        near = [x for x in near if x[1] is not None]
        while wave < len(waves) and not picked:
            radius, mx = waves[wave]
            wave += 1
            picked = [x for x in near if x[1] <= radius][:mx]
    if not picked and wave >= len(waves):
        wave = len(waves) + 1                               # վերջնական փուլ՝ բոլոր ազատներին
        if ctx.cfg.fallback_all or not has_coords:
            picked = [(d, driver_km(ctx, d, o, at) if has_coords else None) for d in free]

    tmap = await tariffs(ctx)
    for d, km in picked:
        await _send_offer(ctx, d, o, km, tmap)
        notified.append(str(d["chat_id"]))
    o["wave"], o["notified"], o["last_dispatch"] = wave, ",".join(notified), at
    await update_row(ctx, "orders", "id", o["id"], {"wave": wave, "notified": o["notified"], "last_dispatch": at})
    return len(picked)


async def escalate_orders(ctx: Ctx) -> None:
    """Կանչվում է ֆոնային ցիկլից՝ ընդլայնում է որոնումը և չեղարկում հին պատվերները։"""
    at = now()
    for o in await ctx.db.fetch("SELECT * FROM orders WHERE status='new'"):
        try:
            if at - o["created"] > timedelta(minutes=ctx.cfg.order_timeout_min):
                n = await ctx.db.execute("UPDATE orders SET status='cancelled' WHERE id=$1 AND status='new'", o["id"])
                if n:
                    _ = await tr(ctx, o["passenger_id"])
                    await passenger_menu(ctx, o["passenger_id"], _("no_driver_found", id=o["id"]))
                    for did in _notified(o):
                        __ = await tr(ctx, int(did))
                        await ctx.tg.send(int(did), __("order_inactive", id=o["id"]))
                continue
            last = o.get("last_dispatch")
            if not last or at - last >= timedelta(seconds=ctx.cfg.wave_sec):
                await dispatch_order(ctx, o)
        except Exception as e:
            await log_error(ctx, e, f"escalate #{o['id']}")


async def offer_waiting_orders(ctx: Ctx, d: dict | None) -> None:
    """Վարորդը միացավ՝ առաջարկում ենք նրա շրջանի և սակագնի սպասող պատվերները։"""
    if not d:
        return
    at = now()
    max_km = ctx.cfg.waves[-1][0]
    tmap = await tariffs(ctx)
    for o in await ctx.db.fetch("SELECT * FROM orders WHERE status='new' ORDER BY id"):
        notified = _notified(o)
        if str(d["chat_id"]) in notified or not can_take(ctx, d, o["tariff"]):
            continue
        has_coords = o.get("from_lat") is not None
        km = driver_km(ctx, d, o, at) if has_coords else None
        ok = km <= max_km if km is not None else (not has_coords or int(o["wave"] or 0) > len(ctx.cfg.waves))
        if not ok:
            continue
        await _send_offer(ctx, d, o, km, tmap)
        notified.append(str(d["chat_id"]))
        await update_row(ctx, "orders", "id", o["id"], {"notified": ",".join(notified)})


# ---------- Տեղադրություն և հետևում ----------
async def update_driver_location(ctx: Ctx, cid: int, lat: float, lng: float, force: bool = False) -> None:
    at = now()
    last = ctx.throttle.get(cid)
    if not force and last and (at - last).total_seconds() < ctx.cfg.track_throttle_sec:
        return
    d = await get_driver(ctx, cid)
    if not d:
        return
    ctx.throttle[cid] = at
    await update_row(ctx, "drivers", "chat_id", cid, {"lat": lat, "lng": lng, "loc_at": at})
    d.update(lat=lat, lng=lng, loc_at=at)
    o = await ctx.db.fetchrow("SELECT * FROM orders WHERE driver_id=$1 AND status IN ('accepted','in_progress') "
                              "ORDER BY id DESC LIMIT 1", cid)
    if o:
        await update_tracking(ctx, o, d)


def track_label(ctx: Ctx, o: dict, lat: float, lng: float, lang: str) -> str:
    def eta(tlat: float, tlng: float) -> tuple[float, int]:
        km = haversine_km(lat, lng, tlat, tlng) * ctx.cfg.road_factor
        return km, max(1, round(km / ctx.cfg.speed_kmh * 60))

    if o["status"] == "accepted":
        if o.get("arrived_at"):
            return T(lang, "trk_arrived")
        if o.get("from_lat") is None:
            return T(lang, "trk_on_way")
        km, mins = eta(o["from_lat"], o["from_lng"])
        if km <= ctx.cfg.near_km:
            return T(lang, "trk_near")
        return T(lang, "trk_eta", km=f"{km:.1f}", min=mins)
    if o.get("to_lat") is None:
        return T(lang, "trk_riding")
    km, mins = eta(o["to_lat"], o["to_lng"])
    return T(lang, "trk_left", km=f"{km:.1f}", min=mins)


async def update_tracking(ctx: Ctx, o: dict, d: dict | None) -> None:
    """Ուղևորի մոտ ստեղծում/թարմացնում է «կենդանի» քարտեզը՝ մեքենայի դիրքով։"""
    from .common import lang_of
    if not o or not d or o["status"] not in ("accepted", "in_progress") or not fresh_loc(ctx, d):
        return
    lang = await lang_of(ctx, o["passenger_id"])
    markup = inline([[btn(track_label(ctx, o, d["lat"], d["lng"], lang), f"track:{o['id']}")]])
    if o.get("track_msg_id"):
        r = await ctx.tg.call("editMessageLiveLocation", chat_id=o["passenger_id"], message_id=int(o["track_msg_id"]),
                              latitude=d["lat"], longitude=d["lng"], reply_markup=markup)
        if r.get("ok"):
            return
        if "not modified" in str(r.get("description", "")).lower():
            await ctx.tg.call("editMessageReplyMarkup", chat_id=o["passenger_id"],
                              message_id=int(o["track_msg_id"]), reply_markup=markup)
            return
    r = await ctx.tg.call("sendLocation", chat_id=o["passenger_id"], latitude=d["lat"], longitude=d["lng"],
                          live_period=ctx.cfg.live_period, reply_markup=markup)
    if r.get("ok"):
        o["track_msg_id"] = r["result"]["message_id"]
        await update_row(ctx, "orders", "id", o["id"], {"track_msg_id": o["track_msg_id"]})


async def stop_tracking(ctx: Ctx, o: dict, remove: bool, label_key: str = "trk_done") -> None:
    if not o or not o.get("track_msg_id"):
        return
    from .common import lang_of
    p = {"chat_id": o["passenger_id"], "message_id": int(o["track_msg_id"])}
    if remove:
        await ctx.tg.call("deleteMessage", **p)
    else:
        lang = await lang_of(ctx, o["passenger_id"])
        await ctx.tg.call("stopMessageLiveLocation", **p,
                          reply_markup=inline([[btn(T(lang, label_key), "noop")]]))
    o["track_msg_id"] = None
    await update_row(ctx, "orders", "id", o["id"], {"track_msg_id": None})


async def reassign_order(ctx: Ctx, o: dict, notice_key: str) -> None:
    """Վարորդը հրաժարվեց կամ արգելափակվեց՝ պատվերը վերադարձնում ենք հերթ և փնտրում նորին։"""
    await stop_tracking(ctx, o, remove=True)
    await update_row(ctx, "orders", "id", o["id"],
                     {"status": "new", "driver_id": None, "accepted_at": None, "arrived_at": None})
    _ = await tr(ctx, o["passenger_id"])
    await ctx.tg.send(o["passenger_id"], _(notice_key))
    await dispatch_order(ctx, await get_order(ctx, o["id"]))


__all__ = ["seed_tariffs", "tariffs", "tname", "calc_price", "driver_tariffs", "can_take", "tariff_names",
           "fresh_loc", "driver_km", "order_card", "accept_kb", "driver_buttons", "dispatch_order",
           "escalate_orders", "offer_waiting_orders", "update_driver_location", "update_tracking",
           "stop_tracking", "reassign_order", "ACTIVE"]
