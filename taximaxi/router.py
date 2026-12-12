"""Մուտքային update-ների բաշխում՝ հաղորդագրություններ, քայլեր, inline կոճակներ։"""
from __future__ import annotations

import json

from . import admin, driver, passenger
from .common import (Ctx, clear_state, get_driver, get_driver_row, get_order, get_state, home_menu, log_error,
                     now, passenger_menu, driver_menu, save_user, set_lang, set_state, tr)
from .dispatch import calc_price, fresh_loc, tariffs, update_driver_location, update_tracking
from .texts import LANG_NAMES, LANGS, button_action
from .tg import btn, esc, inline


async def handle_update(ctx: Ctx, upd: dict) -> None:
    uid = upd.get("update_id")
    if uid is not None:   # կրկնվող update-ներից պաշտպանություն
        n = await ctx.db.execute("INSERT INTO updates(update_id, time) VALUES ($1, $2) ON CONFLICT DO NOTHING",
                                 int(uid), now())
        if not n:
            return
    try:
        if "message" in upd:
            m = upd["message"]
            if m.get("chat", {}).get("type") == "private":
                await handle_message(ctx, m)
        elif "edited_message" in upd:
            m = upd["edited_message"]
            if m.get("location") and m.get("chat", {}).get("type") == "private":   # Live Location
                await update_driver_location(ctx, m["chat"]["id"], m["location"]["latitude"],
                                             m["location"]["longitude"])
        elif "callback_query" in upd:
            await handle_callback(ctx, upd["callback_query"])
    except Exception as e:
        await log_error(ctx, e, json.dumps(upd, ensure_ascii=False)[:2000])


async def language_picker(ctx: Ctx, cid: int) -> None:
    await ctx.tg.send(cid, "🌐 Ընտրեք լեզուն / Выберите язык / Choose language",
                      inline([[btn(LANG_NAMES[l], f"lang:{l}") for l in LANGS]]))


# ---------- Հաղորդագրություններ ----------
async def handle_message(ctx: Ctx, m: dict) -> None:
    cid = m["chat"]["id"]
    text = (m.get("text") or "").strip()
    await save_user(ctx, m["from"])
    _ = await tr(ctx, cid)
    action = button_action(text)

    if text.startswith("/start") or text == "/cancel" or action == "cancel":
        await clear_state(ctx, cid)
        hello = text.startswith("/start")
        if await get_driver(ctx, cid):
            return await driver_menu(ctx, cid, _("welcome_back") if hello else _("cancelled_text"))
        return await passenger_menu(ctx, cid, _("greeting", bot=ctx.cfg.bot_name) if hello else _("cancelled_text"))
    if text in ("/language", "/lang") or action == "lang":
        return await language_picker(ctx, cid)
    if text.startswith("/driver"):
        parts = text.split()
        if len(parts) < 2 or parts[1] != ctx.cfg.driver_code:
            return await ctx.tg.send(cid, _("bad_code"))
        return await driver.start_driver_application(ctx, cid, via_code=True)
    if action == "become":
        await clear_state(ctx, cid)
        return await driver.start_driver_application(ctx, cid)
    if ctx.is_admin(cid):
        if text == "/pending":
            return await driver.show_pending_applications(ctx, cid)
        if text == "/stats":
            return await ctx.tg.send(cid, await admin.stats_text(ctx, cid, 1), inline([[btn(_("a_home"), "adm")]]))
        if text == "/admin" or action == "admin":
            await clear_state(ctx, cid)
            return await admin.admin_panel(ctx, cid)

    st = await get_state(ctx, cid)
    if st:
        return await handle_step(ctx, m, st)

    d = await get_driver(ctx, cid)
    if d:
        loc = m.get("location")
        if loc:
            await update_driver_location(ctx, cid, loc["latitude"], loc["longitude"], force=True)
            if not loc.get("live_period"):
                from .common import driver_active_order
                await ctx.tg.send(cid, _("loc_updated_ride" if await driver_active_order(ctx, cid) else "loc_updated"))
            return
        if action == "online":
            return await driver.go_online(ctx, cid, d)
        if action == "offline":
            return await driver.go_offline(ctx, cid)
        if action == "current":
            return await driver.show_current(ctx, cid)
        if action == "earn":
            return await driver.show_earnings(ctx, cid)

    if action == "order":
        return await passenger.start_order(ctx, cid)
    if action == "pcancel":
        return await passenger.ask_passenger_cancel(ctx, cid)
    if action == "favs":
        return await passenger.show_favs(ctx, cid)
    if action == "my":
        return await passenger.show_my_orders(ctx, cid)
    if action == "prices":
        return await passenger.show_prices(ctx, cid)
    await home_menu(ctx, cid)


async def handle_step(ctx: Ctx, m: dict, st: dict) -> None:
    cid = m["chat"]["id"]
    _ = await tr(ctx, cid)
    text = (m.get("text") or "").strip()
    step = st.get("step", "")
    if step.startswith("drv_"):
        return await driver.driver_reg_step(ctx, m, st)
    if step.startswith("adm_"):
        return await admin.admin_step(ctx, m, st)
    if step == "ord_phone":
        phone = (m.get("contact") or {}).get("phone_number") or text
        if not phone:
            return await ctx.tg.send(cid, _("ask_phone"))
        await passenger.save_phone(ctx, cid, phone)
        return await passenger.ask_from(ctx, cid)
    if step in ("ord_from", "ord_from_pick"):
        return await passenger.handle_addr_input(ctx, m, st, "from")
    if step in ("ord_to", "ord_to_pick"):
        return await passenger.handle_addr_input(ctx, m, st, "to")
    if step == "fav_name":
        return await passenger.fav_name_step(ctx, cid, st, text)
    if step in ("fav_addr", "fav_pick"):
        return await passenger.handle_addr_input(ctx, m, st, "fav")
    if step in ("ord_tariff", "ord_confirm"):
        return await ctx.tg.send(cid, _("use_buttons_above"))
    await clear_state(ctx, cid)
    await home_menu(ctx, cid)


# ---------- Inline կոճակներ ----------
async def handle_callback(ctx: Ctx, q: dict) -> None:
    cid = q["from"]["id"]
    _ = await tr(ctx, cid)
    answer = ""
    try:
        msg = q.get("message") or {}
        answer = await route_callback(ctx, cid, (q.get("data") or "").split(":"),
                                      msg.get("chat", {}).get("id", cid), msg.get("message_id"))
    except Exception as e:
        await log_error(ctx, e, q.get("data"))
        answer = _("error_retry")
    await ctx.tg.answer(q["id"], answer or "")


async def route_callback(ctx: Ctx, cid: int, parts: list[str], chat: int, mid: int) -> str:
    _ = await tr(ctx, cid)
    act = parts[0]
    arg = parts[1] if len(parts) > 1 else ""
    extra = parts[2] if len(parts) > 2 else ""

    if act in admin.ADMIN_ACTS:
        if not ctx.is_admin(cid):
            return _("admins_only")
        return await admin.admin_callback(ctx, cid, parts, chat, mid)

    if act == "lang" and arg in LANGS:
        await set_lang(ctx, cid, arg)
        __ = await tr(ctx, cid)
        await ctx.tg.edit(chat, mid, __("lang_set"))
        await home_menu(ctx, cid)
        return ""
    if act == "tariff":
        st = await get_state(ctx, cid)
        if not st or st.get("step") != "ord_tariff":
            return _("stale")
        t = (await tariffs(ctx)).get(arg)
        if not t or not t["active"]:
            return _("tariff_unavailable")
        st.update(tariff=arg, price=calc_price(t, st.get("km")), step="ord_confirm")
        await set_state(ctx, cid, st)
        await ctx.tg.edit(chat, mid, await passenger.draft_summary(ctx, cid, st),
                          inline([[btn(_("btn_confirm"), "confirm"), btn(_("btn_cancel"), "new_cancel")]]))
        return ""
    if act == "new_cancel":
        await clear_state(ctx, cid)
        await ctx.tg.edit(chat, mid, _("order_draft_cancelled"))
        await passenger_menu(ctx, cid)
        return ""
    if act == "confirm":
        return await passenger.confirm_order(ctx, cid, chat, mid)
    if act == "accept":
        return await driver.accept_order(ctx, cid, arg, chat, mid)
    if act in ("arrived", "start", "finish", "dcancel"):
        return await driver.driver_action(ctx, cid, act, arg, chat, mid)
    if act == "pcancel":
        return await passenger.passenger_cancel(ctx, cid, arg, chat, mid)
    if act == "keep":
        await ctx.tg.edit(chat, mid, _("order_kept"))
        return ""
    if act == "track":
        o = await get_order(ctx, arg)
        if not o or int(o["passenger_id"]) != int(cid):
            return ""
        if o["status"] not in ("accepted", "in_progress"):
            return _("ride_inactive")
        d = await get_driver_row(ctx, o["driver_id"]) if o.get("driver_id") else None
        if not d or not fresh_loc(ctx, d):
            return _("driver_loc_unavailable")
        await update_tracking(ctx, o, d)
        return _("refreshed")
    if act == "noop":
        return ""
    if act == "rate":
        return await driver.rate_order(ctx, cid, arg, extra, chat, mid)
    if act == "addr":
        st = await get_state(ctx, cid)
        which = next((k for k, v in passenger.PICK_STEP.items() if st and v == st.get("step")), None)
        if not which or not st.get("cands"):
            return _("stale_addr")
        if arg == "retry":
            st["step"] = passenger.INPUT_STEP[which]
            st.pop("cands", None)
            st.pop("raw", None)
            await set_state(ctx, cid, st)
            await ctx.tg.edit(chat, mid, _("retry_addr_hint"))
            return ""
        if arg == "raw":
            p = {"label": st["raw"]}
        else:
            try:
                p = st["cands"][int(arg)]
            except (ValueError, IndexError):
                return ""
        await ctx.tg.edit(chat, mid, "✅ " + esc(p["label"]))
        await passenger.apply_place(ctx, cid, st, which, p)
        return ""
    if act == "favadd":
        await passenger.ask_fav_name(ctx, cid)
        return ""
    if act == "favdel":
        if arg.isdigit():
            await ctx.db.execute("DELETE FROM favorites WHERE id=$1 AND chat_id=$2", int(arg), int(cid))
        text, markup = await passenger.fav_list(ctx, cid)
        await ctx.tg.edit(chat, mid, text, markup)
        return _("deleted")
    if act == "favsave":
        o = await get_order(ctx, arg)
        if not o or int(o["passenger_id"]) != int(cid):
            return ""
        label = str(o["to_text"])
        await passenger.ask_fav_name(ctx, cid, {"label": label, "lat": o.get("to_lat"), "lng": o.get("to_lng")})
        return ""
    if act in ("dapprove", "dreject"):
        return await driver.review_driver(ctx, cid, arg, act == "dapprove", chat, mid)
    if act == "earn":
        if not await get_driver_row(ctx, cid):
            return ""
        text, markup = await driver.earnings_content(ctx, cid, arg, extra)
        await ctx.tg.edit(chat, mid, text, markup)
        return ""
    return ""
