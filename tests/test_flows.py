import re
from datetime import timedelta
from pathlib import Path

import pytest

from taximaxi import texts
from taximaxi.common import get_order, insert_row, now, update_row
from taximaxi.dispatch import escalate_orders
from taximaxi.texts import T

from .conftest import ADMIN

pytestmark = pytest.mark.anyio
PAX, D1, D2 = 100, 200, 300


async def make_driver(bot, cid, lat=40.181, lng=44.511, tariffs="econom", online=True):
    await bot.msg(cid, "/driver 2468")
    await bot.msg(cid, f"Driver {cid}")
    await bot.contact(cid, f"+37499{cid}")
    await bot.msg(cid, "Toyota Prius")
    await bot.msg(cid, f"35 OO {cid}")
    await update_row(bot.ctx, "drivers", "chat_id", cid, {"tariffs": tariffs})
    await bot.location(cid, lat, lng)
    if online:
        await bot.msg(cid, T("hy", "btn_online"))


async def make_order(bot, pid=PAX, tariff="econom"):
    bot.ctx.maps.places = {"Աբովյան": [{"label": "Աբովյան 10, Երևան", "lat": 40.185, "lng": 44.52}]}
    await bot.msg(pid, "/start")
    await bot.msg(pid, T("hy", "btn_order"))
    if (await bot.ctx.db.fetchval("SELECT phone FROM users WHERE chat_id=$1", pid)) is None:
        await bot.contact(pid, "+37491000000")
    await bot.location(pid, 40.18, 44.51)
    await bot.msg(pid, "Աբովյան 10")
    assert ("📍 Աբովյան 10, Երևան", "addr:0") in bot.tg.buttons(pid)
    await bot.cb(pid, "addr:0")
    await bot.cb(pid, f"tariff:{tariff}")
    await bot.cb(pid, "confirm")
    return await bot.ctx.db.fetchrow("SELECT * FROM orders WHERE passenger_id=$1 ORDER BY id DESC LIMIT 1", pid)


async def test_full_ride(bot):
    await make_driver(bot, D1)
    o = await make_order(bot)
    assert o["id"] == 1001 and o["status"] == "new" and o["km"] and o["price"] >= 600
    assert ("✅ Ընդունել", f"accept:{o['id']}") in bot.tg.buttons(D1)

    assert await bot.cb(D1, f"accept:{o['id']}") == T("hy", "accepted_ok")
    assert any("Driver 200" in t for t in bot.tg.texts(PAX))
    assert bot.tg.to(PAX, "sendLocation"), "passenger should get live map"

    await bot.cb(D1, f"arrived:{o['id']}")
    await bot.cb(D1, f"start:{o['id']}")
    await bot.location(D1, 40.183, 44.515, edited=True)
    await bot.cb(D1, f"finish:{o['id']}")
    assert (await get_order(bot.ctx, o["id"]))["status"] == "done"
    assert bot.tg.to(PAX, "stopMessageLiveLocation")

    await bot.cb(PAX, f"rate:{o['id']}:5")
    d = await bot.ctx.db.fetchrow("SELECT * FROM drivers WHERE chat_id=$1", D1)
    assert d["rating_sum"] == 5 and d["rating_count"] == 1

    bot.tg.reset()
    await bot.msg(D1, T("hy", "btn_earn"))
    assert "<b>1</b>" in bot.tg.last_text(D1) and str(o["price"]) in bot.tg.last_text(D1)
    await bot.cb(D1, "earn:d:1")
    await bot.cb(D1, "earn:w:0")
    assert str(o["price"]) in bot.tg.last_text(D1)
    await bot.cb(D1, "earn:m:0")


async def test_tariff_filter_and_race(bot):
    await make_driver(bot, D1, tariffs="econom")
    await make_driver(bot, D2, tariffs="econom,minivan", lat=40.182)
    o = await make_order(bot, tariff="minivan")
    assert o["notified"] == str(D2)
    assert not any(f"accept:{o['id']}" in str(p) for p in bot.tg.to(D1))
    assert await bot.cb(D1, f"accept:{o['id']}") == T("hy", "tariff_not_yours")

    o2 = await make_order(bot, pid=101, tariff="econom")
    assert set(o2["notified"].split(",")) == {str(D1), str(D2)}
    assert await bot.cb(D1, f"accept:{o2['id']}") == T("hy", "accepted_ok")
    assert await bot.cb(D2, f"accept:{o2['id']}") == T("hy", "too_late")


async def test_passenger_cancel(bot):
    await make_driver(bot, D1)
    o = await make_order(bot)
    await bot.cb(D1, f"accept:{o['id']}")
    await bot.msg(PAX, T("hy", "btn_pcancel"))
    assert (T("hy", "btn_yes_cancel"), f"pcancel:{o['id']}") in bot.tg.buttons(PAX)
    await bot.cb(PAX, f"pcancel:{o['id']}")
    assert (await get_order(bot.ctx, o["id"]))["status"] == "cancelled"
    assert any(T("hy", "pax_cancelled", id=o["id"]) in t for t in bot.tg.texts(D1))


async def test_driver_refuses_then_reassigned(bot):
    await make_driver(bot, D1)
    await make_driver(bot, D2, lat=40.19)
    o = await make_order(bot)
    await bot.cb(D1, f"accept:{o['id']}")
    await bot.cb(D1, f"dcancel:{o['id']}")
    o = await get_order(bot.ctx, o["id"])
    assert o["status"] == "new" and o["driver_id"] is None
    assert await bot.cb(D2, f"accept:{o['id']}") == T("hy", "accepted_ok")


async def test_application_and_approval(bot):
    cid = 400
    await bot.msg(cid, "/start")
    await bot.msg(cid, T("hy", "btn_become"))
    await bot.msg(cid, "Aram")
    await bot.contact(cid, "+37455")
    await bot.msg(cid, "Kia Rio")
    await bot.msg(cid, "01 AA 001")
    d = await bot.ctx.db.fetchrow("SELECT * FROM drivers WHERE chat_id=$1", cid)
    assert d["status"] == "pending"
    assert ("✅ 🚗 Էկոնոմ", f"atog:{cid}:econom:a") in bot.tg.buttons(ADMIN)
    await bot.cb(ADMIN, f"atog:{cid}:comfort:a")
    await bot.cb(ADMIN, f"dapprove:{cid}")
    d = await bot.ctx.db.fetchrow("SELECT * FROM drivers WHERE chat_id=$1", cid)
    assert d["status"] == "offline" and d["tariffs"] == "econom,comfort"
    assert await bot.cb(ADMIN, f"dapprove:{cid}") == T("hy", "already_processed_short")


async def test_admin_block_reassigns(bot):
    await make_driver(bot, D1)
    await make_driver(bot, D2, lat=40.19)
    o = await make_order(bot)
    await bot.cb(D1, f"accept:{o['id']}")
    await bot.cb(ADMIN, f"ablock:{D1}")
    await bot.msg(ADMIN, "Ուղևորների բողոքներ")
    d = await bot.ctx.db.fetchrow("SELECT * FROM drivers WHERE chat_id=$1", D1)
    assert d["status"] == "blocked" and d["block_reason"] == "Ուղևորների բողոքներ"
    assert (await get_order(bot.ctx, o["id"]))["status"] == "new"
    assert any("Ուղևորների բողոքներ" in t for t in bot.tg.texts(D1))
    await bot.cb(ADMIN, f"aunblock:{D1}")
    assert (await bot.ctx.db.fetchval("SELECT status FROM drivers WHERE chat_id=$1", D1)) == "offline"


async def test_admin_panel_and_stats(bot):
    await make_driver(bot, D1)
    await make_order(bot)
    await bot.msg(ADMIN, T("hy", "btn_admin"))
    assert "Ադմինի վահանակ" in bot.tg.last_text(ADMIN)
    for data in ("astat:1", "astat:7", "astat:30", "alist:0", f"adrv:{D1}", "aorders", "atar", "aplc"):
        assert await bot.cb(ADMIN, data) in ("", None), data
    assert await bot.cb(PAX, "astat:1") == T("hy", "admins_only")


async def test_broadcast(bot):
    await make_driver(bot, D1)
    await bot.msg(PAX, "/start")
    await bot.msg(101, "/start", lang="ru")
    await bot.cb(ADMIN, "abc:passengers")
    await bot.msg(ADMIN, "Զեղչ 20%")
    await bot.cb(ADMIN, "abcsend")
    job = await bot.ctx.db.fetchrow("SELECT * FROM broadcasts")
    assert job["status"] == "done" and job["sent"] == job["recipients"] == 3   # PAX, 101, ADMIN (ոչ վարորդը)
    assert any("Сообщение от службы" in t for t in bot.tg.texts(101))
    assert not any("Զեղչ" in t for t in bot.tg.texts(D1))


async def test_languages(bot):
    await bot.msg(500, "/start", lang="ru")
    assert "Здравствуйте" in bot.tg.texts(500)[-1]
    await bot.msg(500, T("ru", "btn_prices"))
    assert "Тарифы" in bot.tg.last_text(500) and "Эконом" in bot.tg.last_text(500)
    await bot.msg(500, T("ru", "btn_lang"))
    await bot.cb(500, "lang:en")
    assert "Language: English" in " ".join(bot.tg.texts(500))
    await bot.msg(500, T("en", "btn_order"))
    assert "phone" in bot.tg.last_text(500)


async def test_local_places_and_favorites(bot):
    await insert_row(bot.ctx, "places", {"name": "Դաչա Թեժ լեռ", "aliases": "Dacha Tezh Ler, Дача Теж Лер",
                                         "address": "", "lat": 40.5, "lng": 44.6, "active": True, "created": now()})
    await bot.msg(PAX, "/start")
    await bot.msg(PAX, T("hy", "btn_order"))
    await bot.contact(PAX, "+374")
    await bot.msg(PAX, "теж лер")
    assert ("📌 Դաչա Թեժ լեռ", "addr:0") in bot.tg.buttons(PAX)

    await bot.msg(PAX, T("hy", "btn_cancel"))
    await bot.msg(PAX, T("hy", "btn_favs"))
    await bot.cb(PAX, "favadd")
    await bot.msg(PAX, "Տուն")
    await bot.location(PAX, 40.18, 44.51)
    assert await bot.ctx.db.fetchval("SELECT COUNT(*) FROM favorites WHERE chat_id=$1", PAX) == 1
    await bot.msg(PAX, T("hy", "btn_order"))
    await bot.msg(PAX, "⭐ Տուն")
    st = await bot.ctx.db.fetchval("SELECT data FROM states WHERE chat_id=$1", PAX)
    assert '"fromLat": 40.18' in st and "ord_to" in st


async def test_admin_tariff_edit(bot):
    await bot.cb(ADMIN, "atarf:econom:base")
    await bot.msg(ADMIN, "800")
    assert await bot.ctx.db.fetchval("SELECT base FROM tariffs WHERE key='econom'") == 800
    await bot.cb(ADMIN, "atarnew")
    for v in ("vip", "💎 VIP", "2000", "300", "3000"):
        await bot.msg(ADMIN, v)
    t = await bot.ctx.db.fetchrow("SELECT * FROM tariffs WHERE key='vip'")
    assert t and t["min_price"] == 3000 and t["active"]
    await bot.cb(ADMIN, "atart:vip")
    assert not await bot.ctx.db.fetchval("SELECT active FROM tariffs WHERE key='vip'")


async def test_timeout_cancels(bot):
    o = await make_order(bot)
    await update_row(bot.ctx, "orders", "id", o["id"], {"created": now() - timedelta(minutes=30)})
    await escalate_orders(bot.ctx)
    assert (await get_order(bot.ctx, o["id"]))["status"] == "cancelled"


async def test_duplicate_update_ignored(bot):
    from taximaxi.router import handle_update
    upd = {"update_id": 999, "message": {"message_id": 1, "chat": {"id": 7, "type": "private"},
                                         "from": {"id": 7}, "text": "/start"}}
    await handle_update(bot.ctx, upd)
    n = len(bot.tg.calls)
    await handle_update(bot.ctx, upd)
    assert len(bot.tg.calls) == n


def test_all_text_keys_exist():
    src = "\n".join(p.read_text(encoding="utf-8") for p in Path("taximaxi").glob("*.py"))
    used = set(re.findall(r'(?:\b_{1,3}|T\([\w.]+,\s*)\(?"([a-z][a-z0-9_]+)"', src))
    dynamic_prefixes = ("btn_", "st_", "ds_", "bct_", "tariff_ask_", "e_back_now_")
    keys = texts.all_keys()
    missing = sorted(k for k in used if k not in keys and k not in dynamic_prefixes)
    assert not missing, missing
    for k, row in texts._T.items():
        assert len(row) == 3 and all(row), k


async def test_ensure_webhook_sets_url(bot):
    from taximaxi.app import ensure_webhook
    bot.ctx.cfg.public_url = "https://x.onrender.com"
    bot.ctx.cfg.webhook_secret = "abc_123"
    await ensure_webhook(bot.ctx)
    calls = [p for m, p in bot.tg.calls if m == "setWebhook"]
    assert calls and calls[0]["url"] == "https://x.onrender.com/webhook" and calls[0]["secret_token"] == "abc_123"


def test_nearest_city():
    from taximaxi.geo import nearest_city
    assert nearest_city(40.81, 44.48) == "Վանաձոր"
    assert nearest_city(40.18, 44.51) == "Երևան"
    assert nearest_city(45.0, 30.0) == ""


async def test_find_places_stops_after_first_hit():
    from taximaxi.geo import Maps

    class Resp:
        def __init__(self, data): self.data = data
        def json(self): return self.data

    class Http:
        def __init__(self): self.calls = []
        async def get(self, url, params=None, **kw):
            self.calls.append(params["address"])
            loc = {"lat": 40.81, "lng": 44.49}
            return Resp({"status": "OK", "results": [{"place_id": "x", "formatted_address": "Աղայան 80, Վանաձոր 2001, Հայաստան",
                                                       "types": ["street_address"], "geometry": {"location": loc}}]})
    http = Http()
    m = Maps("key", http)
    res = await m.find_places("Աղայան 80", {"city": "Վանաձոր"}, "Երևան")
    assert res and res[0]["label"] == "Աղայան 80, Վանաձոր"
    assert http.calls == ["Աղայան 80, Վանաձոր, Հայաստան"]          # միայն 1 հարցում
    await m.geocode("Աղայան 80, Վանաձոր, Հայաստան")                 # նույն հարցումը՝ քեշից
    assert len(http.calls) == 1


def _sample_xlsx() -> bytes:
    import io
    from datetime import datetime as D
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    def sheet(name, header, *rows):
        ws = wb.create_sheet(name)
        ws.append(header)
        for r in rows:
            ws.append(list(r))
    sheet("Users", ["chat_id", "name", "username", "phone", "created"],
          (297089284, "Vardan", "@vardan", "+37499111222", D(2026, 12, 7, 21, 28)),
          (777, "Old pax", "", 37491000000, D(2026, 12, 8, 10, 0)))
    sheet("Drivers", ["chat_id", "name", "phone", "car", "plate", "status", "rating_sum", "rating_count", "created",
                      "lat", "lng", "loc_at", "car_photo", "license_photo", "applied_at", "reviewed_by",
                      "block_reason", "blocked_at", "blocked_by", "tariffs"],
          (888, "Aram", "+37455", "Prius", "35OO123", "online", 9, 2, D(2026, 12, 7), 40.18, 44.51, None,
           "", "", None, "code", "", None, "", "econom,comfort"))
    sheet("Orders", ["id", "created", "passenger_id", "passenger_name", "passenger_phone", "from_text", "from_lat",
                     "from_lng", "to_text", "tariff", "km", "price", "status", "driver_id", "accepted_at",
                     "finished_at", "rating", "wave", "notified", "last_dispatch", "to_lat", "to_lng", "arrived_at",
                     "track_msg_id"],
          (1001, D(2026, 12, 8, 15, 52), 777, "Old pax", "+374", "A", 40.81, 44.48, "B", "econom", 3.2, 1100, "done",
           888, D(2026, 12, 8, 15, 53), D(2026, 12, 8, 16, 5), 5, 1, "888", None, 40.8, 44.49, None, None),
          (1050, D(2026, 12, 9, 10, 0), 777, "Old pax", "+374", "A", None, None, "B", "comfort", None, None, "new",
           None, None, None, None, 0, "", None, None, None, None, None))
    sheet("Tariffs", ["key", "name", "base", "per_km", "min", "active"],
          ("econom", "🚗 Էկոնոմ", 600, 120, 700, True), ("vip", "💎 VIP", 2000, 300, 3000, False))
    sheet("Places", ["id", "name", "aliases", "address", "lat", "lng", "active", "created_by", "created"],
          ("abc", "Դաչա Թեժ լեռ", "Dacha Tezh Ler", "", 40.5, 44.6, True, "Vardan", D(2026, 12, 9)))
    sheet("Favorites", ["id", "chat_id", "name", "address", "lat", "lng", "created"],
          ("x1", 777, "Տուն", "Աբովյան 10", 40.18, 44.51, D(2026, 12, 9)))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def test_import_xlsx_via_bot(bot):
    bot.tg.files["F1"] = _sample_xlsx()
    await bot.cb(ADMIN, "aimp")
    await bot.msg(ADMIN, document={"file_id": "F1", "file_name": "taxi v27.12.2026.xlsx"})
    db = bot.ctx.db
    assert await db.fetchval("SELECT COUNT(*) FROM users WHERE chat_id IN (297089284, 777)") == 2
    assert await db.fetchval("SELECT phone FROM users WHERE chat_id=777") == "37491000000"
    d = await db.fetchrow("SELECT * FROM drivers WHERE chat_id=888")
    assert d["tariffs"] == "econom,comfort" and d["rating_sum"] == 9
    o = await get_order(bot.ctx, 1001)
    assert o["price"] == 1100 and o["status"] == "done" and o["finished_at"].hour == 12   # 16:05 Երևան = 12:05 UTC
    assert (await get_order(bot.ctx, 1050))["status"] == "cancelled"
    assert await db.fetchval("SELECT base FROM tariffs WHERE key='econom'") == 600
    assert await db.fetchval("SELECT active FROM tariffs WHERE key='vip'") is False
    assert await db.fetchval("SELECT COUNT(*) FROM places") == 1
    assert await db.fetchval("SELECT COUNT(*) FROM favorites WHERE chat_id=777") == 1
    assert "Orders" in bot.tg.last_text(ADMIN) and "+2" in bot.tg.last_text(ADMIN)

    # կրկնակի ներմուծում՝ առանց կրկնօրինակների, նոր պատվերը՝ 1051-ից
    await bot.msg(ADMIN, document={"file_id": "F1", "file_name": "taxi.xlsx"})
    assert await db.fetchval("SELECT COUNT(*) FROM orders") == 2
    assert await db.fetchval("SELECT COUNT(*) FROM favorites") == 1
    await bot.cb(ADMIN, "aimpdone")
    o = await make_order(bot, pid=PAX)
    assert o["id"] == 1051


async def test_import_csv_via_bot(bot):
    bot.tg.files["C1"] = "chat_id,name,phone,car,plate,status,rating_sum,rating_count,tariffs\n901,Gor,'+374,Kia,01AA01,offline,0,0,econom\n".encode()
    await bot.cb(ADMIN, "aimp")
    await bot.msg(ADMIN, document={"file_id": "C1", "file_name": "taxi v27 - Drivers.csv"})
    assert await bot.ctx.db.fetchval("SELECT phone FROM drivers WHERE chat_id=901") == "+374"
    assert "Users" in bot.tg.last_text(ADMIN)          # հուշում՝ մնացած թերթերի մասին
    await bot.msg(ADMIN, document={"file_id": "C1", "file_name": "photo.png"})
    assert T("hy", "imp_bad_type") in bot.tg.last_text(ADMIN)


async def test_superadmin_and_regular_admin(bot):
    ADM2 = 600
    await bot.msg(ADM2, "/start")
    # սուպերադմինը ավելացնում է ադմին՝ կոնտակտներից ընտրելով
    await bot.cb(ADMIN, "aadm")
    await bot.cb(ADMIN, "aaddadm")
    await bot.msg(ADMIN, users_shared={"request_id": 1, "users": [{"user_id": ADM2}]})
    assert bot.ctx.is_admin(ADM2) and not bot.ctx.is_super(ADM2)
    assert any(T("hy", "you_are_admin") in t for t in bot.tg.texts(ADM2))

    # սովորական ադմինը՝ վահանակ, բայց առանց սակագների/ծանուցումների/արգելափակման
    bot.tg.reset()
    await bot.msg(ADM2, T("hy", "btn_admin"))
    datas = [d for _, d in bot.tg.buttons(ADM2)]
    assert "astat:1" in datas and "atar" not in datas and "abc:passengers" not in datas and "aadm" not in datas
    for act in ("atar", "abc:drivers", "aimp", "aadm", f"ablock:{ADM2}", "atarf:econom:base"):
        assert await bot.cb(ADM2, act) == T("hy", "super_only"), act
    assert await bot.cb(ADM2, "astat:7") == ""

    # @username-ով ավելացում և հեռացում
    await bot.msg(700, "/start")
    await bot.ctx.db.execute("UPDATE users SET username='@gor' WHERE chat_id=700")
    await bot.cb(ADMIN, "aaddadm")
    await bot.msg(ADMIN, "@Gor")
    assert bot.ctx.is_admin(700)
    await bot.cb(ADMIN, f"adeladm:{ADM2}")
    assert not bot.ctx.is_admin(ADM2)
    assert any(T("hy", "you_not_admin") in t for t in bot.tg.texts(ADM2))
    # սուպերադմինին հեռացնել հնարավոր չէ բոտից
    await bot.cb(ADMIN, f"adeladm:{ADMIN}")
    assert bot.ctx.is_super(ADMIN)


async def test_new_order_notifies_regular_admins(bot):
    await insert_row(bot.ctx, "admins", {"chat_id": 650, "added_by": "x", "created": now()})
    await bot.ctx.load_admins()
    await make_order(bot)
    assert any("Նոր պատվեր" in t for t in bot.tg.texts(650))


def _signed_init_data(token: str, user: dict, auth_date: int | None = None) -> str:
    import hashlib, hmac, json, time
    from urllib.parse import urlencode
    fields = {"auth_date": str(auth_date or int(time.time())), "query_id": "AAH", "user": json.dumps(user)}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def test_validate_init_data():
    from taximaxi.webapp import validate_init_data
    good = _signed_init_data("123:ABC", {"id": 1, "first_name": "A"})
    assert validate_init_data(good, "123:ABC")["id"] == 1
    assert validate_init_data(good, "123:WRONG") is None
    assert validate_init_data(good.replace("first_name", "first_namX"), "123:ABC") is None
    old = _signed_init_data("123:ABC", {"id": 1}, auth_date=1000)
    assert validate_init_data(old, "123:ABC") is None
    assert validate_init_data("", "123:ABC") is None


async def test_dashboard_data(bot):
    import json
    from taximaxi.webapp import dashboard_data
    await make_driver(bot, D1)
    o = await make_order(bot)
    await bot.cb(D1, f"accept:{o['id']}")
    await bot.cb(D1, f"finish:{o['id']}")
    await bot.cb(PAX, f"rate:{o['id']}:4")
    await make_order(bot, pid=101)
    data = await dashboard_data(bot.ctx, ADMIN, None, None)
    json.dumps(data, default=str)
    k = data["kpi"]
    assert k["orders"] == 2 and k["done"] == 1 and k["revenue"] == o["price"] and k["rating"] == 4.0
    assert len(data["daily"]) == 7 and sum(x["orders"] for x in data["daily"]) == 2
    assert sum(data["hours"]) == 2 and data["ratings"][3] == 1
    assert data["drivers"][0]["trips"] == 1 and data["drivers"][0]["lat"] is not None
    assert len(data["active"]) == 1 and data["me"]["super"] is True
    assert data["top_to"][0][0] == "Աբովյան 10, Երևան"
    d = await dashboard_data(bot.ctx, ADMIN, "2026-01-01", "2025-01-01")    # սխալ հերթականություն՝ ուղղվում է
    assert d["period"]["from"] <= d["period"]["to"]


async def test_city_only_result_shows_full_address():
    from taximaxi.geo import Maps

    class Resp:
        def __init__(self, d): self.d = d
        def json(self): return self.d

    class Http:
        async def get(self, url, params=None, **kw):
            return Resp({"status": "OK", "results": [
                {"place_id": "v", "formatted_address": "Վանաձոր, Հայաստան", "types": ["locality", "political"],
                 "geometry": {"location": {"lat": 40.81, "lng": 44.49}}}]})
    m = Maps("key", Http())
    res = await m.find_places("Տիգրան Մեծ 65", {"city": "Վանաձոր", "lat": 40.8, "lng": 44.48}, "Երևան")
    assert res == [{"label": "Տիգրան Մեծ 65, Վանաձոր", "lat": 40.81, "lng": 44.49, "approx": True}]
    res = await m.find_places("Վանաձոր, Տիգրան Մեծ 65", {}, "Երևան")
    assert res[0]["label"] == "Վանաձոր, Տիգրան Մեծ 65"


async def test_raw_destination_gets_city(bot):
    bot.ctx.maps.places = {"Տիգրան": [{"label": "Տիգրան Մեծ 65, Վանաձոր", "lat": 40.81, "lng": 44.49, "approx": True}]}
    await bot.msg(PAX, "/start")
    await bot.msg(PAX, T("hy", "btn_order"))
    await bot.contact(PAX, "+374")
    await bot.location(PAX, 40.812, 44.488)            # Վանաձոր
    await bot.msg(PAX, "Տիգրան Մեծ 65")
    assert ("📍 Տիգրան Մեծ 65, Վանաձոր", "addr:0") in bot.tg.buttons(PAX)
    await bot.cb(PAX, "addr:raw")
    st = await bot.ctx.db.fetchval("SELECT data FROM states WHERE chat_id=$1", PAX)
    assert "Տիգրան Մեծ 65, Վանաձոր" in st


def test_button_styles():
    from taximaxi.tg import btn, kb
    assert btn("✅", "accept:1")["style"] == "success"
    assert btn("↩️", "dcancel:1")["style"] == "danger"
    assert "style" not in btn("x", "tariff:econom")
    k = kb([[T("hy", "btn_order")], [T("ru", "btn_cancel")], [T("en", "btn_my")]])["keyboard"]
    assert k[0][0]["style"] == "primary" and k[1][0]["style"] == "danger" and k[2][0] == T("en", "btn_my")


async def test_backup_and_restore(bot):
    db = bot.ctx.db
    await make_driver(bot, D1)
    o = await make_order(bot)
    await bot.cb(D1, f"accept:{o['id']}")
    await bot.cb(D1, f"finish:{o['id']}")
    await insert_row(bot.ctx, "admins", {"chat_id": 650, "added_by": "x", "created": now()})
    await bot.ctx.load_admins()

    # ձեռքով backup
    assert await bot.cb(ADMIN, "abkp") == T("hy", "bk_sent")
    doc = [p for m, p in bot.tg.calls if m == "sendDocument"][-1]
    assert doc["chat_id"] == ADMIN and doc["filename"].startswith("taximaxi-backup-") and doc["filename"].endswith(".json.gz")
    backup_id = doc["file_id"]

    # «վթար»՝ տվյալները կորել են
    for t in ("orders", "drivers", "admins", "places"):
        await db.execute(f"DELETE FROM {t}")
    await update_row(bot.ctx, "tariffs", "key", "econom", {"base": 9999})
    await bot.ctx.load_admins()

    # վերականգնում
    await bot.cb(ADMIN, "arst")
    await bot.msg(ADMIN, document={"file_id": "X", "file_name": "photo.jpg"})
    assert T("hy", "rs_need_file") in bot.tg.last_text(ADMIN) or T("hy", "imp_download_failed") in bot.tg.last_text(ADMIN)
    bot.tg.files["BAD"] = b"hello"
    await bot.msg(ADMIN, document={"file_id": "BAD", "file_name": "x.json.gz"})
    assert T("hy", "rs_bad_file") in bot.tg.last_text(ADMIN)
    await bot.msg(ADMIN, document={"file_id": backup_id, "file_name": "taximaxi-backup.json.gz"})
    assert ("⚠️ Այո, վերականգնել", "arstok") in bot.tg.buttons(ADMIN)
    n_docs = len([1 for m, _ in bot.tg.calls if m == "sendDocument"])
    await bot.cb(ADMIN, "arstok")
    assert len([1 for m, _ in bot.tg.calls if m == "sendDocument"]) == n_docs + 1        # backup՝ վերականգնումից առաջ

    r = await get_order(bot.ctx, o["id"])
    assert r and r["status"] == "done" and r["finished_at"] is not None
    assert await db.fetchval("SELECT status FROM drivers WHERE chat_id=$1", D1) == "online"
    assert await db.fetchval("SELECT base FROM tariffs WHERE key='econom'") != 9999
    assert bot.ctx.is_admin(650)
    o2 = await make_order(bot, pid=101)
    assert o2["id"] == o["id"] + 1


async def test_daily_backup_once(bot):
    from taximaxi.admin import daily_backup
    bot.ctx.cfg.backup_hour = 0
    await daily_backup(bot.ctx)
    await daily_backup(bot.ctx)
    docs = [p for m, p in bot.tg.calls if m == "sendDocument"]
    assert len(docs) == 1 and docs[0]["chat_id"] == ADMIN


async def test_backup_super_only(bot):
    await insert_row(bot.ctx, "admins", {"chat_id": 650, "added_by": "x", "created": now()})
    await bot.ctx.load_admins()
    assert await bot.cb(650, "abkp") == T("hy", "super_only")
    assert await bot.cb(650, "arst") == T("hy", "super_only")
