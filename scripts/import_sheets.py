"""Տվյալների տեղափոխում Google Sheets-ից (Apps Script տարբերակից) PostgreSQL։

1. Google Sheets-ում բացեք ամեն թերթը և File → Download → Comma-separated values (.csv)։
   Անհրաժեշտ թերթեր՝ Users, Drivers, Orders, Favorites, Places, Tariffs (որոնք կան)։
2. Բոլոր .csv ֆայլերը դրեք մեկ թղթապանակում (օր.՝ export/)։
3. Գործարկեք՝
       DATABASE_URL=postgres://... python scripts/import_sheets.py export/

Կրկնակի գործարկումն անվտանգ է. արդեն եղած գրառումները չեն կրկնապատկվում։
"""
from __future__ import annotations

import asyncio
import csv
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from taximaxi.db import make_database  # noqa: E402

TZ = ZoneInfo(os.environ.get("TZ_NAME", "Asia/Yerevan"))
DATE_FORMATS = ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
                "%m/%d/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def find_csv(folder: Path, name: str) -> Path | None:
    for p in folder.glob("*.csv"):
        stem = p.stem.strip()
        if stem.lower() == name.lower() or stem.lower().endswith("- " + name.lower()):
            return p
    return None


def read_rows(folder: Path, name: str) -> list[dict]:
    p = find_csv(folder, name)
    if not p:
        print(f"  – {name}.csv չի գտնվել, բաց եմ թողնում")
        return []
    with open(p, encoding="utf-8-sig", newline="") as f:
        rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(f)]
    print(f"  • {p.name}: {len(rows)} տող")
    return rows


def dt(v: str) -> datetime | None:
    v = (v or "").strip()
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=TZ)).astimezone(timezone.utc)
    except ValueError:
        pass
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(v, f).replace(tzinfo=TZ).astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def num(v: str, cast=float):
    v = (v or "").replace(" ", "").replace(" ", "").replace("֏", "")
    if not v:
        return None
    try:
        return cast(float(v.replace(",", ".")))
    except ValueError:
        return None


def boolv(v: str) -> bool:
    return (v or "").strip().lower() not in ("false", "0", "no", "ոչ", "ложь")


def phone(v: str) -> str:
    return (v or "").lstrip("'")


async def insert(db, table: str, data: dict, conflict: str = "DO NOTHING", target: str = "") -> int:
    cols = list(data)
    sql = (f"INSERT INTO {table}({', '.join(cols)}) VALUES ({', '.join(f'${i + 1}' for i in range(len(cols)))}) "
           f"ON CONFLICT {target} {conflict}")
    return await db.execute(sql, *[data[c] for c in cols])


async def main(folder: Path) -> None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL փոփոխականը սահմանված չէ")
    db = make_database(url)
    await db.connect()
    await db.migrate()
    print("Ներմուծում…")

    n = 0
    for r in read_rows(folder, "Users"):
        cid = num(r.get("chat_id"), int)
        if cid:
            n += await insert(db, "users", {"chat_id": cid, "name": r.get("name"), "username": r.get("username"),
                                            "phone": phone(r.get("phone")), "created": dt(r.get("created")), "lang": "hy"})
    print(f"    users: +{n}")

    n = 0
    for r in read_rows(folder, "Drivers"):
        cid = num(r.get("chat_id"), int)
        if not cid:
            continue
        n += await insert(db, "drivers", {
            "chat_id": cid, "name": r.get("name"), "phone": phone(r.get("phone")), "car": r.get("car"),
            "plate": r.get("plate"), "status": r.get("status") or "offline",
            "rating_sum": num(r.get("rating_sum"), int) or 0, "rating_count": num(r.get("rating_count"), int) or 0,
            "created": dt(r.get("created")), "lat": num(r.get("lat")), "lng": num(r.get("lng")),
            "loc_at": dt(r.get("loc_at")), "car_photo": r.get("car_photo") or None,
            "license_photo": r.get("license_photo") or None, "applied_at": dt(r.get("applied_at")),
            "reviewed_by": r.get("reviewed_by") or None, "block_reason": r.get("block_reason") or None,
            "blocked_at": dt(r.get("blocked_at")), "blocked_by": r.get("blocked_by") or None,
            "tariffs": r.get("tariffs") or None})
    print(f"    drivers: +{n}")

    n = 0
    for r in read_rows(folder, "Orders"):
        oid = num(r.get("id"), int)
        if not oid:
            continue
        status = r.get("status") or "done"
        if status in ("new", "accepted", "in_progress"):      # հին ակտիվ պատվերները փակում ենք
            status = "cancelled"
        n += await insert(db, "orders", {
            "id": oid, "created": dt(r.get("created")), "passenger_id": num(r.get("passenger_id"), int),
            "passenger_name": r.get("passenger_name"), "passenger_phone": phone(r.get("passenger_phone")),
            "from_text": r.get("from_text"), "from_lat": num(r.get("from_lat")), "from_lng": num(r.get("from_lng")),
            "to_text": r.get("to_text"), "to_lat": num(r.get("to_lat")), "to_lng": num(r.get("to_lng")),
            "tariff": r.get("tariff"), "km": num(r.get("km")), "price": num(r.get("price"), int), "status": status,
            "driver_id": num(r.get("driver_id"), int), "accepted_at": dt(r.get("accepted_at")),
            "arrived_at": dt(r.get("arrived_at")), "finished_at": dt(r.get("finished_at")),
            "rating": num(r.get("rating"), int), "wave": 0, "notified": ""})
    print(f"    orders: +{n}")
    if db.dialect == "pg":
        await db.execute("SELECT setval(pg_get_serial_sequence('orders', 'id'), GREATEST((SELECT MAX(id) FROM orders), 1000))")
    else:
        mx = await db.fetchval("SELECT MAX(id) FROM orders")
        if mx:
            await db.execute("UPDATE sqlite_sequence SET seq=$1 WHERE name='orders' AND seq < $1", int(mx))

    n = 0
    for r in read_rows(folder, "Favorites"):
        cid = num(r.get("chat_id"), int)
        if cid and r.get("name"):
            exists = await db.fetchval("SELECT COUNT(*) FROM favorites WHERE chat_id=$1 AND name=$2", cid, r["name"])
            if not exists:
                n += await insert(db, "favorites", {"chat_id": cid, "name": r["name"], "address": r.get("address"),
                                                    "lat": num(r.get("lat")), "lng": num(r.get("lng")),
                                                    "created": dt(r.get("created"))})
    print(f"    favorites: +{n}")

    n = 0
    for r in read_rows(folder, "Places"):
        if r.get("name") and num(r.get("lat")) is not None:
            exists = await db.fetchval("SELECT COUNT(*) FROM places WHERE name=$1", r["name"])
            if not exists:
                n += await insert(db, "places", {"name": r["name"], "aliases": r.get("aliases"), "address": r.get("address"),
                                                 "lat": num(r.get("lat")), "lng": num(r.get("lng")),
                                                 "active": boolv(r.get("active")), "created_by": r.get("created_by"),
                                                 "created": dt(r.get("created"))})
    print(f"    places: +{n}")

    tariffs = [r for r in read_rows(folder, "Tariffs") if r.get("key") and r.get("name")]
    for i, r in enumerate(tariffs):
        data = {"key": r["key"], "name": r["name"], "base": num(r.get("base"), int) or 0,
                "per_km": num(r.get("per_km"), int) or 0, "min_price": num(r.get("min"), int) or 0,
                "active": boolv(r.get("active")), "sort": i + 1}
        await insert(db, "tariffs", data, "DO UPDATE SET name=excluded.name, base=excluded.base, per_km=excluded.per_km, "
                     "min_price=excluded.min_price, active=excluded.active, sort=excluded.sort", "(key)")
    print(f"    tariffs: {len(tariffs)} թարմացված")

    await db.close()
    print("✅ Պատրաստ է")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Օգտագործում՝ python scripts/import_sheets.py <թղթապանակ_csv-ներով>")
    asyncio.run(main(Path(sys.argv[1])))
