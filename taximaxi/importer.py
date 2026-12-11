"""Տվյալների ներմուծում Google Sheets-ից (Apps Script տարբերակի աղյուսակից)։

Աջակցվում է՝ ամբողջ աղյուսակը որպես .xlsx (բոլոր թերթերը միանգամից) կամ առանձին .csv ֆայլեր։
Թերթերի անունները՝ Users, Drivers, Orders, Favorites, Places, Tariffs։
Կրկնակի ներմուծումն անվտանգ է. եղած գրառումները չեն կրկնապատկվում։
"""
from __future__ import annotations

import csv
import io
import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

SHEETS = ("Users", "Drivers", "Orders", "Favorites", "Places", "Tariffs")
DATE_FORMATS = ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%d.%m.%Y", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M",
                "%m/%d/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def _tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("TZ_NAME", "Asia/Yerevan"))


# ---------- Ֆայլերի ընթերցում ----------
def sheet_name_of(filename: str) -> str | None:
    """«taxi v27.12.2026 - Drivers.csv» → "Drivers"։"""
    stem = filename.rsplit(".", 1)[0].strip()
    for name in SHEETS:
        if stem.lower() == name.lower() or stem.lower().endswith("- " + name.lower()):
            return name
    return None


def _clean(v):
    return v.strip() if isinstance(v, str) else v


def parse_csv(data: bytes) -> list[dict]:
    text = data.decode("utf-8-sig", errors="replace")
    rows = [{k.strip(): _clean(v) for k, v in r.items() if k} for r in csv.DictReader(io.StringIO(text))]
    return [r for r in rows if next(iter(r.values()), None) not in (None, "")]


def parse_xlsx(data: bytes) -> dict[str, list[dict]]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    out: dict[str, list[dict]] = {}
    for ws in wb.worksheets:
        name = next((s for s in SHEETS if s.lower() == ws.title.strip().lower()), None)
        if not name:
            continue
        rows = ws.iter_rows(values_only=True)
        header = next(rows, None)
        if not header:
            continue
        keys = [str(h).strip() if h is not None else "" for h in header]
        lst = []
        for r in rows:
            if r is None or r[0] in (None, ""):      # դատարկ տող (կամ միայն վանդակ)՝ բաց ենք թողնում
                continue
            lst.append({k: _clean(v) for k, v in zip(keys, r) if k})
        out[name] = lst
    return out


# ---------- Արժեքների փոխարկում ----------
def dt(v) -> datetime | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=_tz())).astimezone(timezone.utc)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=_tz()).astimezone(timezone.utc)
    v = str(v).strip()
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=_tz())).astimezone(timezone.utc)
    except ValueError:
        pass
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(v, f).replace(tzinfo=_tz()).astimezone(timezone.utc)
        except ValueError:
            continue
    return None


def num(v, cast=float):
    if v in (None, ""):
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return cast(v)
    s = str(v).replace(" ", "").replace(" ", "").replace("֏", "").lstrip("'")
    try:
        return cast(float(s.replace(",", ".")))
    except ValueError:
        return None


def txt(v) -> str | None:
    if v in (None, ""):
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip().lstrip("'") or None


def boolv(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v or "").strip().lower() not in ("false", "0", "no", "ոչ", "ложь")


# ---------- Ներմուծում բազա ----------
async def _insert(db, table: str, data: dict, conflict: str = "DO NOTHING", target: str = "") -> int:
    cols = list(data)
    sql = (f"INSERT INTO {table}({', '.join(cols)}) VALUES ({', '.join(f'${i + 1}' for i in range(len(cols)))}) "
           f"ON CONFLICT {target} {conflict}")
    return await db.execute(sql, *[data[c] for c in cols])


async def import_tables(db, tables: dict[str, list[dict]]) -> dict[str, int]:
    """Ներմուծում է թերթերը։ Վերադարձնում է ավելացված գրառումների քանակը ըստ թերթի։"""
    res: dict[str, int] = {}

    if "Users" in tables:
        n = 0
        for r in tables["Users"]:
            cid = num(r.get("chat_id"), int)
            if cid:
                n += await _insert(db, "users", {"chat_id": cid, "name": txt(r.get("name")), "username": txt(r.get("username")),
                                                 "phone": txt(r.get("phone")), "created": dt(r.get("created")), "lang": "hy"})
        res["Users"] = n

    if "Drivers" in tables:
        n = 0
        for r in tables["Drivers"]:
            cid = num(r.get("chat_id"), int)
            if not cid:
                continue
            n += await _insert(db, "drivers", {
                "chat_id": cid, "name": txt(r.get("name")), "phone": txt(r.get("phone")), "car": txt(r.get("car")),
                "plate": txt(r.get("plate")), "status": txt(r.get("status")) or "offline",
                "rating_sum": num(r.get("rating_sum"), int) or 0, "rating_count": num(r.get("rating_count"), int) or 0,
                "created": dt(r.get("created")), "lat": num(r.get("lat")), "lng": num(r.get("lng")),
                "loc_at": dt(r.get("loc_at")), "car_photo": txt(r.get("car_photo")),
                "license_photo": txt(r.get("license_photo")), "applied_at": dt(r.get("applied_at")),
                "reviewed_by": txt(r.get("reviewed_by")), "block_reason": txt(r.get("block_reason")),
                "blocked_at": dt(r.get("blocked_at")), "blocked_by": txt(r.get("blocked_by")),
                "tariffs": txt(r.get("tariffs"))})
        res["Drivers"] = n

    if "Orders" in tables:
        n = 0
        for r in tables["Orders"]:
            oid = num(r.get("id"), int)
            if not oid:
                continue
            status = txt(r.get("status")) or "done"
            if status in ("new", "accepted", "in_progress"):     # հին ակտիվ պատվերները փակում ենք
                status = "cancelled"
            n += await _insert(db, "orders", {
                "id": oid, "created": dt(r.get("created")), "passenger_id": num(r.get("passenger_id"), int),
                "passenger_name": txt(r.get("passenger_name")), "passenger_phone": txt(r.get("passenger_phone")),
                "from_text": txt(r.get("from_text")), "from_lat": num(r.get("from_lat")), "from_lng": num(r.get("from_lng")),
                "to_text": txt(r.get("to_text")), "to_lat": num(r.get("to_lat")), "to_lng": num(r.get("to_lng")),
                "tariff": txt(r.get("tariff")), "km": num(r.get("km")), "price": num(r.get("price"), int),
                "status": status, "driver_id": num(r.get("driver_id"), int), "accepted_at": dt(r.get("accepted_at")),
                "arrived_at": dt(r.get("arrived_at")), "finished_at": dt(r.get("finished_at")),
                "rating": num(r.get("rating"), int), "wave": 0, "notified": ""})
        res["Orders"] = n
        if db.dialect == "pg":
            await db.execute("SELECT setval(pg_get_serial_sequence('orders', 'id'), "
                             "GREATEST((SELECT MAX(id) FROM orders), 1000))")
        else:
            mx = await db.fetchval("SELECT MAX(id) FROM orders")
            if mx:
                await db.execute("UPDATE sqlite_sequence SET seq=$1 WHERE name='orders' AND seq < $1", int(mx))

    if "Favorites" in tables:
        n = 0
        for r in tables["Favorites"]:
            cid, name = num(r.get("chat_id"), int), txt(r.get("name"))
            if cid and name and not await db.fetchval(
                    "SELECT COUNT(*) FROM favorites WHERE chat_id=$1 AND name=$2", cid, name):
                n += await _insert(db, "favorites", {"chat_id": cid, "name": name, "address": txt(r.get("address")),
                                                     "lat": num(r.get("lat")), "lng": num(r.get("lng")),
                                                     "created": dt(r.get("created"))})
        res["Favorites"] = n

    if "Places" in tables:
        n = 0
        for r in tables["Places"]:
            name = txt(r.get("name"))
            if name and num(r.get("lat")) is not None and not await db.fetchval(
                    "SELECT COUNT(*) FROM places WHERE name=$1", name):
                n += await _insert(db, "places", {"name": name, "aliases": txt(r.get("aliases")),
                                                  "address": txt(r.get("address")), "lat": num(r.get("lat")),
                                                  "lng": num(r.get("lng")), "active": boolv(r.get("active")),
                                                  "created_by": txt(r.get("created_by")), "created": dt(r.get("created"))})
        res["Places"] = n

    if "Tariffs" in tables:
        rows = [r for r in tables["Tariffs"] if txt(r.get("key")) and txt(r.get("name"))]
        for i, r in enumerate(rows):
            await _insert(db, "tariffs", {
                "key": txt(r["key"]), "name": txt(r["name"]), "base": num(r.get("base"), int) or 0,
                "per_km": num(r.get("per_km"), int) or 0, "min_price": num(r.get("min"), int) or 0,
                "active": boolv(r.get("active")), "sort": i + 1},
                "DO UPDATE SET name=excluded.name, base=excluded.base, per_km=excluded.per_km, "
                "min_price=excluded.min_price, active=excluded.active, sort=excluded.sort", "(key)")
        res["Tariffs"] = len(rows)
    return res


def parse_upload(filename: str, data: bytes) -> dict[str, list[dict]]:
    """Ֆայլ → {թերթի անուն: տողեր}։ Անհայտ ֆայլի դեպքում՝ {}։"""
    name = (filename or "").lower()
    if name.endswith(".xlsx"):
        return parse_xlsx(data)
    if name.endswith(".csv"):
        sheet = sheet_name_of(filename)
        return {sheet: parse_csv(data)} if sheet else {}
    return {}
