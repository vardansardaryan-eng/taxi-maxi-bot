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
