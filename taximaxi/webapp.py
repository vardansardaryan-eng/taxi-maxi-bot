"""Telegram Mini App՝ ադմինի վերլուծական վահանակ։

Անվտանգություն՝ Mini App-ը ուղարկում է Telegram-ի initData-ն, որը ստուգվում է բոտի տոկենով (HMAC-SHA256)։
Տվյալները տրվում են միայն ադմիններին։
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qsl

from .common import Ctx, now
from .dispatch import driver_tariffs, fresh_loc, tariffs, tname

MAX_DAYS = 366


# ---------- initData ստուգում ----------
def validate_init_data(init_data: str, bot_token: str, max_age: int = 24 * 3600) -> dict | None:
    """Վերադարձնում է Telegram-ի user-ը, եթե initData-ն իսկական է և հին չէ։"""
    if not init_data:
        return None
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not received or not hmac.compare_digest(calc, received):
        return None
    try:
        if time.time() - int(pairs.get("auth_date", "0")) > max_age:
            return None
        return json.loads(pairs.get("user", "null"))
    except (ValueError, TypeError):
        return None


# ---------- Ժամանակահատված ----------
def parse_period(ctx: Ctx, frm: str | None, to: str | None) -> tuple[date, date]:
    today = ctx.local(now()).date()
    try:
        d2 = date.fromisoformat(to) if to else today
    except ValueError:
        d2 = today
    try:
        d1 = date.fromisoformat(frm) if frm else d2 - timedelta(days=6)
    except ValueError:
        d1 = d2 - timedelta(days=6)
    d2 = min(d2, today)
    if d1 > d2:
        d1, d2 = d2, d1
    if (d2 - d1).days >= MAX_DAYS:
        d1 = d2 - timedelta(days=MAX_DAYS - 1)
    return d1, d2


def _utc_start(ctx: Ctx, d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=ctx.zone()).astimezone(timezone.utc)


def _avg(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 1) if xs else None


def _mins(a: datetime | None, b: datetime | None) -> float | None:
    return (b - a).total_seconds() / 60 if a and b and b >= a else None


# ---------- Տվյալներ վահանակի համար ----------
async def dashboard_data(ctx: Ctx, uid: int, frm: str | None, to: str | None) -> dict:
    d1, d2 = parse_period(ctx, frm, to)
    start, end = _utc_start(ctx, d1), _utc_start(ctx, d2 + timedelta(days=1))
    db = ctx.db
    lang = (await db.fetchval("SELECT lang FROM users WHERE chat_id=$1", int(uid))) or "hy"
    me = await db.fetchrow("SELECT name FROM users WHERE chat_id=$1", int(uid)) or {}

    orders = await db.fetch("SELECT * FROM orders WHERE created >= $1 AND created < $2 ORDER BY id", start, end)
    drivers = await db.fetch("SELECT * FROM drivers")
    users = await db.fetch("SELECT chat_id, name, username, phone, created, lang FROM users")
    tmap = await tariffs(ctx)
    dname = {int(d["chat_id"]): d["name"] for d in drivers}
    uname = {int(u["chat_id"]): u["name"] for u in users}
    loc = ctx.local
    cur = ctx.cfg.cur

    done = [o for o in orders if o["status"] == "done"]
    cancelled = [o for o in orders if o["status"] == "cancelled"]
    revenue = sum(int(o["price"] or 0) for o in done)
    rated = [o for o in done if o.get("rating")]

    # --- օրական շարք ---
    days = [d1 + timedelta(days=i) for i in range((d2 - d1).days + 1)]
    daily = {d: {"date": d.isoformat(), "orders": 0, "done": 0, "cancelled": 0, "revenue": 0, "km": 0.0} for d in days}
    for o in orders:
        row = daily.get(loc(o["created"]).date())
        if not row:
            continue
        row["orders"] += 1
        if o["status"] == "done":
            row["done"] += 1
            row["revenue"] += int(o["price"] or 0)
            row["km"] += float(o["km"] or 0)
        elif o["status"] == "cancelled":
            row["cancelled"] += 1

    # --- ժամեր և շաբաթվա օրեր ---
    hours = [0] * 24
    heat = [[0] * 24 for _ in range(7)]
    for o in orders:
        t = loc(o["created"])
        hours[t.hour] += 1
        heat[t.weekday()][t.hour] += 1

    # --- սակագներ ---
    by_tariff = []
    for k, t in tmap.items():
        lst = [o for o in orders if o["tariff"] == k]
        dn = [o for o in lst if o["status"] == "done"]
        by_tariff.append({"key": k, "name": tname(t, lang, k), "orders": len(lst), "done": len(dn),
                          "revenue": sum(int(o["price"] or 0) for o in dn)})

    # --- ժամանակներ ---
    waits = [x for x in (_mins(o["created"], o.get("accepted_at")) for o in orders) if x is not None]
    pickups = [x for x in (_mins(o.get("accepted_at"), o.get("arrived_at")) for o in done) if x is not None]
    rides = [x for x in (_mins(o.get("accepted_at"), o.get("finished_at")) for o in done) if x is not None]

    # --- վարորդներ ---
    per_driver: dict = defaultdict(lambda: {"trips": 0, "revenue": 0, "km": 0.0, "ratings": []})
    for o in done:
        if o.get("driver_id") is None:
            continue
        p = per_driver[int(o["driver_id"])]
        p["trips"] += 1
        p["revenue"] += int(o["price"] or 0)
        p["km"] += float(o["km"] or 0)
        if o.get("rating"):
            p["ratings"].append(int(o["rating"]))
    at = now()
    busy = {int(o["driver_id"]) for o in await db.fetch(
        "SELECT driver_id FROM orders WHERE status IN ('accepted','in_progress') AND driver_id IS NOT NULL")}
    drivers_out = []
    for d in drivers:
        did = int(d["chat_id"])
        p = per_driver.get(did, {"trips": 0, "revenue": 0, "km": 0.0, "ratings": []})
        fresh = fresh_loc(ctx, d, at)
        drivers_out.append({
            "id": did, "name": d["name"], "phone": d["phone"], "car": d["car"], "plate": d["plate"],
            "status": d["status"], "busy": did in busy,
            "rating": round(d["rating_sum"] / d["rating_count"], 2) if d["rating_count"] else None,
            "rating_count": d["rating_count"], "tariffs": [tname(tmap.get(k), lang, k) for k in driver_tariffs(ctx, d)],
            "trips": p["trips"], "revenue": p["revenue"], "km": round(p["km"], 1),
            "period_rating": _avg(p["ratings"]),
            "lat": d["lat"] if fresh else None, "lng": d["lng"] if fresh else None,
            "last_loc": d["loc_at"].isoformat() if d.get("loc_at") else None,
            "created": d["created"].isoformat() if d.get("created") else None,
            "block_reason": d.get("block_reason"),
        })
    drivers_out.sort(key=lambda x: (-x["trips"], x["name"] or ""))

    # --- ուղևորներ ---
    pax_orders = Counter(int(o["passenger_id"]) for o in orders if o.get("passenger_id") is not None)
    pax_spent: Counter = Counter()
    for o in done:
        pax_spent[int(o["passenger_id"])] += int(o["price"] or 0)
    all_time_counts = {int(r["passenger_id"]): int(r["n"]) for r in await db.fetch(
        "SELECT passenger_id, COUNT(*) AS n FROM orders WHERE passenger_id IS NOT NULL GROUP BY passenger_id")}
    first_order = {int(r["passenger_id"]): r["f"] for r in await db.fetch(
        "SELECT passenger_id, MIN(created) AS f FROM orders WHERE passenger_id IS NOT NULL GROUP BY passenger_id")}
    new_pax = sum(1 for p in pax_orders if first_order.get(p) and _as_dt(first_order[p]) >= start)
    top_pax = [{"name": uname.get(p) or str(p), "orders": n, "spent": pax_spent.get(p, 0), "all_time": all_time_counts.get(p, n)}
               for p, n in pax_orders.most_common(10)]
    new_users_daily = {d.isoformat(): 0 for d in days}
    for u in users:
        if u.get("created") and start <= u["created"] < end:
            k = loc(u["created"]).date().isoformat()
            if k in new_users_daily:
                new_users_daily[k] += 1
    langs = Counter(u.get("lang") or "hy" for u in users)

    # --- հասցեներ ---
    def clean(s: str | None) -> str:
        s = str(s or "").strip()
        return s.split(" — ", 1)[-1] if s.startswith("⭐ ") else s
    top_from = Counter(clean(o["from_text"]) for o in orders if o.get("from_text") and "location" not in str(o["from_text"]).lower()
                       and "տեղադրություն" not in str(o["from_text"]) and "геопозиция" not in str(o["from_text"]).lower())
    top_to = Counter(clean(o["to_text"]) for o in orders if o.get("to_text"))

    # --- ակտիվ և վերջին պատվերներ ---
    def order_row(o: dict) -> dict:
        return {
            "id": o["id"], "created": o["created"].isoformat() if o.get("created") else None, "status": o["status"],
            "from": o["from_text"], "to": o["to_text"], "tariff": tname(tmap.get(o["tariff"]), lang, o["tariff"]),
            "price": o["price"], "km": o["km"], "rating": o["rating"],
            "driver": dname.get(int(o["driver_id"])) if o.get("driver_id") is not None else None,
            "passenger": o["passenger_name"] or uname.get(int(o["passenger_id"] or 0)), "phone": o["passenger_phone"],
            "from_lat": o["from_lat"], "from_lng": o["from_lng"], "to_lat": o["to_lat"], "to_lng": o["to_lng"],
            "wait_min": _round(_mins(o["created"], o.get("accepted_at"))),
            "ride_min": _round(_mins(o.get("accepted_at"), o.get("finished_at"))),
        }
    active = await db.fetch("SELECT * FROM orders WHERE status IN ('new','accepted','in_progress') ORDER BY id")
    recent = sorted(orders, key=lambda o: -o["id"])[:200]

    ratings_dist = [sum(1 for o in rated if int(o["rating"]) == n) for n in range(1, 6)]
    stc = Counter(d["status"] for d in drivers)
    totals = {
        "users": len(users), "orders": await db.fetchval("SELECT COUNT(*) FROM orders"),
        "orders_done": await db.fetchval("SELECT COUNT(*) FROM orders WHERE status='done'"),
        "revenue": int(await db.fetchval("SELECT COALESCE(SUM(price), 0) FROM orders WHERE status='done'") or 0),
        "drivers": dict(stc), "places": await db.fetchval("SELECT COUNT(*) FROM places"),
        "favorites": await db.fetchval("SELECT COUNT(*) FROM favorites"),
    }

    return {
        "me": {"id": uid, "name": me.get("name"), "lang": lang, "super": ctx.is_super(uid)},
        "bot": ctx.cfg.bot_name, "cur": cur, "tz": ctx.cfg.tz, "generated": ctx.local(now()).strftime("%d.%m.%Y %H:%M"),
        "period": {"from": d1.isoformat(), "to": d2.isoformat(), "days": len(days)},
        "kpi": {
            "orders": len(orders), "done": len(done), "cancelled": len(cancelled),
            "open": len(orders) - len(done) - len(cancelled),
            "conversion": round(len(done) / len(orders) * 100, 1) if orders else 0,
            "cancel_rate": round(len(cancelled) / len(orders) * 100, 1) if orders else 0,
            "cancelled_after_accept": sum(1 for o in cancelled if o.get("driver_id") is not None),
            "revenue": revenue, "avg_check": round(revenue / len(done)) if done else 0,
            "km": round(sum(float(o["km"] or 0) for o in done), 1),
            "avg_km": _avg([float(o["km"]) for o in done if o.get("km")]),
            "rating": _avg([int(o["rating"]) for o in rated]), "rated": len(rated),
            "avg_wait": _avg(waits), "avg_pickup": _avg(pickups), "avg_ride": _avg(rides),
            "passengers": len(pax_orders), "new_passengers": new_pax,
            "repeat_passengers": sum(1 for p in pax_orders if all_time_counts.get(p, 0) > 1),
            "new_users": sum(new_users_daily.values()),
            "new_driver_apps": sum(1 for d in drivers if d.get("applied_at") and start <= d["applied_at"] < end
                                   and d.get("reviewed_by") != "code"),
            "active_drivers": len(per_driver),
            "revenue_per_day": round(revenue / len(days)) if days else 0,
        },
        "daily": [dict(v, km=round(v["km"], 1), new_users=new_users_daily[v["date"]]) for v in daily.values()],
        "hours": hours, "heat": heat, "by_tariff": by_tariff, "ratings": ratings_dist,
        "drivers": drivers_out, "top_passengers": top_pax,
        "top_from": top_from.most_common(10), "top_to": top_to.most_common(10),
        "active": [order_row(o) for o in active], "recent": [order_row(o) for o in recent],
        "langs": dict(langs), "totals": totals,
    }


def _round(x: float | None) -> float | None:
    return round(x, 1) if x is not None else None


def _as_dt(v) -> datetime:
    if isinstance(v, datetime):
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    d = datetime.fromisoformat(str(v))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
