"""Վարորդ՝ հայտ, հաստատում, պատվերի ընդունում և ընթացք, եկամուտ։"""
from __future__ import annotations

from datetime import timedelta

from .common import (Ctx, busy_driver_ids, clear_state, driver_active_order, driver_menu, get_driver,
                     get_driver_row, get_order, get_user, home_menu, insert_row, lang_of, now, passenger_menu,
                     rating_text, set_state, tr, update_row)
from .dispatch import (can_take, driver_buttons, driver_tariffs, fresh_loc, offer_waiting_orders, order_card,
                       reassign_order, stop_tracking, tariff_names, tariffs, update_tracking)
from .texts import T, WEEKDAYS, WD_SHORT, MONTHS, MONTHS_NOM
from .tg import btn, contact_btn, esc, inline, kb


async def driver_menu_for(ctx: Ctx, did: int, key: str, **kw) -> None:
    _ = await tr(ctx, did)
    await driver_menu(ctx, did, _(key, **kw))


# ---------- Հայտ ----------
async def start_driver_application(ctx: Ctx, cid: int, via_code: bool = False) -> None:
    _ = await tr(ctx, cid)
    row = await get_driver_row(ctx, cid)
    if row and row["status"] in ("online", "offline"):
        return await driver_menu(ctx, cid, _("already_driver"))
    if row and row["status"] == "pending" and not via_code:
        return await ctx.tg.send(cid, _("app_pending"))
    if row and row["status"] == "blocked":
        return await ctx.tg.send(cid, _("app_blocked"))
    await set_state(ctx, cid, {"step": "drv_name", "viaCode": via_code})
    await ctx.tg.send(cid, _("app_start"), kb([[_("btn_cancel")]]))


async def driver_reg_step(ctx: Ctx, m: dict, st: dict) -> None:
    cid = m["chat"]["id"]
    _ = await tr(ctx, cid)
    text = (m.get("text") or "").strip()
    step = st["step"]
    if step == "drv_name":
        if not text:
            return await ctx.tg.send(cid, _("need_text"))
        st.update(name=text, step="drv_phone")
        await set_state(ctx, cid, st)
        return await ctx.tg.send(cid, _("drv_ask_phone"), kb([[contact_btn(_("btn_share_phone"))], [_("btn_cancel")]]))
    if step == "drv_phone":
        phone = (m.get("contact") or {}).get("phone_number") or text
        if not phone:
            return await ctx.tg.send(cid, _("drv_ask_phone"))
        st.update(phone=phone, step="drv_car")
        await set_state(ctx, cid, st)
        return await ctx.tg.send(cid, _("drv_ask_car"), kb([[_("btn_cancel")]]))
    if step == "drv_car":
        if not text:
            return await ctx.tg.send(cid, _("need_text"))
        st.update(car=text, step="drv_plate")
        await set_state(ctx, cid, st)
        return await ctx.tg.send(cid, _("drv_ask_plate"))
    if step == "drv_plate":
        if not text:
            return await ctx.tg.send(cid, _("need_text"))
        st["plate"] = text
        if ctx.cfg.driver_photos and not st.get("viaCode"):
            st["step"] = "drv_car_photo"
            await set_state(ctx, cid, st)
            return await ctx.tg.send(cid, _("drv_ask_car_photo"))
        return await finish_driver_registration(ctx, cid, st)
    if step in ("drv_car_photo", "drv_license"):
        if not m.get("photo"):
            return await ctx.tg.send(cid, _("need_photo"))
        fid = m["photo"][-1]["file_id"]
        if step == "drv_car_photo":
            st.update(carPhoto=fid, step="drv_license")
            await set_state(ctx, cid, st)
            return await ctx.tg.send(cid, _("drv_ask_license"))
        st["licensePhoto"] = fid
        return await finish_driver_registration(ctx, cid, st)


async def finish_driver_registration(ctx: Ctx, cid: int, st: dict) -> None:
    _ = await tr(ctx, cid)
    await clear_state(ctx, cid)
    approved = bool(st.get("viaCode"))
    ex = await get_driver_row(ctx, cid)
    data = {
        "name": st["name"], "phone": st["phone"], "car": st["car"], "plate": st["plate"],
        "car_photo": st.get("carPhoto"), "license_photo": st.get("licensePhoto"),
        "status": "offline" if approved else "pending", "applied_at": now(),
        "reviewed_by": "code" if approved else None,
        "tariffs": (ex or {}).get("tariffs") or ctx.cfg.default_driver_tariffs,
    }
    if ex:
        await update_row(ctx, "drivers", "chat_id", int(cid), data)
    else:
        await insert_row(ctx, "drivers", dict(data, chat_id=int(cid), rating_sum=0, rating_count=0, created=now()))
    if approved:
        return await driver_menu(ctx, cid, _("reg_done"))
    if not ctx.cfg.admin_ids:
        from .common import log_error
        await log_error(ctx, "Driver application but ADMIN_IDS is empty", cid)
        return await passenger_menu(ctx, cid, _("app_no_admin"))
    await send_application_to_admins(ctx, await get_driver_row(ctx, cid))
    await passenger_menu(ctx, cid, _("app_sent"))


async def application_card(ctx: Ctx, d: dict, lang: str) -> str:
    u = await get_user(ctx, d["chat_id"]) or {}
    tmap = await tariffs(ctx)
    return (T(lang, "app_card_title") + f"\n\n👤 {esc(d['name'])}" + (f" ({esc(u['username'])})" if u.get("username") else "") +
            f"\n📞 {esc(d['phone'])}\n🚗 {esc(d['car'])}\n🔢 {esc(d['plate'])}\n🆔 {d['chat_id']}\n\n" +
            T(lang, "app_card_tariffs", t=esc(tariff_names(tmap, driver_tariffs(ctx, d), lang))))


async def tariff_toggle_rows(ctx: Ctx, d: dict, mode: str, lang: str) -> list[list[dict]]:
    from .dispatch import tname
    tmap = await tariffs(ctx)
    mine = driver_tariffs(ctx, d)
    keys = [k for k, t in tmap.items() if t["active"] or k in mine]
    btns = [btn(("✅ " if k in mine else "⬜ ") + tname(tmap[k], lang, k), f"atog:{d['chat_id']}:{k}:{mode}") for k in keys]
    return [btns[i:i + 2] for i in range(0, len(btns), 2)]


async def application_buttons(ctx: Ctx, d: dict, lang: str) -> dict:
    rows = await tariff_toggle_rows(ctx, d, "a", lang)
    rows.append([btn(T(lang, "btn_approve"), f"dapprove:{d['chat_id']}"),
                 btn(T(lang, "btn_reject"), f"dreject:{d['chat_id']}")])
    return inline(rows)


async def send_application_to_admins(ctx: Ctx, d: dict, only: int | None = None) -> None:
    for a in ([only] if only else ctx.cfg.admin_ids):
        lang = await lang_of(ctx, a)
        media = []
        if d.get("car_photo"):
            media.append({"type": "photo", "media": d["car_photo"], "caption": T(lang, "cap_car")})
        if d.get("license_photo"):
            media.append({"type": "photo", "media": d["license_photo"], "caption": T(lang, "cap_license")})
        if len(media) > 1:
            await ctx.tg.call("sendMediaGroup", chat_id=a, media=media)
        elif media:
            await ctx.tg.call("sendPhoto", chat_id=a, photo=media[0]["media"], caption=media[0]["caption"])
        await ctx.tg.send(a, await application_card(ctx, d, lang), await application_buttons(ctx, d, lang))


async def review_driver(ctx: Ctx, admin_id: int, did: str, approve: bool, chat: int, mid: int) -> str:
    _ = await tr(ctx, admin_id)
    if not ctx.is_admin(admin_id):
        return _("admins_only")
    d = await get_driver_row(ctx, did)
    if not d:
        return _("app_not_found")
    admin = await get_user(ctx, admin_id) or {}
    who = f"{admin.get('name') or admin_id} • {ctx.fmt(now(), '%d.%m %H:%M')}"
    n = await ctx.db.execute("UPDATE drivers SET status=$1, reviewed_by=$2 WHERE chat_id=$3 AND status='pending'",
                             "offline" if approve else "rejected", who, int(did))
    if not n:
        await ctx.tg.edit(chat, mid, await application_card(ctx, d, _.lang) + "\n\n" + _("already_processed", s=d["status"]))
        return _("already_processed_short")
    await ctx.tg.edit(chat, mid, await application_card(ctx, d, _.lang) + "\n\n" +
                      _("approved_by" if approve else "rejected_by", name=esc(admin.get("name") or "")))
    for a in ctx.cfg.admin_ids:
        if a != int(admin_id):
            __ = await tr(ctx, a)
            await ctx.tg.send(a, __("admin_reviewed_approve" if approve else "admin_reviewed_reject",
                                    admin=esc(admin.get("name") or ""), name=esc(d["name"])))
    __ = await tr(ctx, did)
    if approve:
        tmap = await tariffs(ctx)
        await driver_menu(ctx, int(did), __("app_approved", t=esc(tariff_names(tmap, driver_tariffs(ctx, d), __.lang))))
    else:
        await passenger_menu(ctx, int(did), __("app_rejected"))
    return _("approved_short" if approve else "rejected_short")


async def show_pending_applications(ctx: Ctx, cid: int) -> None:
    _ = await tr(ctx, cid)
    rows = await ctx.db.fetch("SELECT * FROM drivers WHERE status='pending' ORDER BY applied_at")
    if not rows:
        return await ctx.tg.send(cid, _("no_pending"))
    for d in rows:
        await send_application_to_admins(ctx, d, only=cid)


# ---------- Առցանց / անցանց ----------
async def go_online(ctx: Ctx, cid: int, d: dict) -> None:
    _ = await tr(ctx, cid)
    await update_row(ctx, "drivers", "chat_id", int(cid), {"status": "online"})
    tmap = await tariffs(ctx)
    text = _("online_now", t=esc(tariff_names(tmap, driver_tariffs(ctx, d), _.lang)))
    if not fresh_loc(ctx, d):
        text += "\n\n" + _("enable_live")
    await ctx.tg.send(cid, text)
    await offer_waiting_orders(ctx, await get_driver(ctx, cid))


async def go_offline(ctx: Ctx, cid: int) -> None:
    _ = await tr(ctx, cid)
    await update_row(ctx, "drivers", "chat_id", int(cid), {"status": "offline"})
    await ctx.tg.send(cid, _("offline_now"))


async def show_current(ctx: Ctx, cid: int) -> None:
    _ = await tr(ctx, cid)
    o = await driver_active_order(ctx, cid)
    if not o:
        return await ctx.tg.send(cid, _("no_active"))
    await ctx.tg.send(cid, await order_card(ctx, o, _.lang, full=True), driver_buttons(_.lang, o["id"], o["status"]))


# ---------- Պատվերի ընթացք ----------
async def accept_order(ctx: Ctx, did: int, oid: str, chat: int, mid: int) -> str:
    _ = await tr(ctx, did)
    d = await get_driver(ctx, did)
    if not d:
        return _("not_driver")
    o = await get_order(ctx, oid)
    if not o:
        return _("order_not_found")
    if not can_take(ctx, d, o["tariff"]):
        return _("tariff_not_yours")
    if int(did) in await busy_driver_ids(ctx):
        return _("you_have_active")
    # Ատոմար՝ միայն առաջին սեղմողը կստանա պատվերը
    n = await ctx.db.execute("UPDATE orders SET status='accepted', driver_id=$1, accepted_at=$2 "
                             "WHERE id=$3 AND status='new'", int(did), now(), o["id"])
    if not n:
        await ctx.tg.edit(chat, mid, _("order_taken", id=o["id"]))
        return _("too_late")
    o = await get_order(ctx, o["id"])
    await ctx.tg.edit(chat, mid, await order_card(ctx, o, _.lang, full=True), driver_buttons(_.lang, o["id"]))
    if o.get("from_lat") is not None:
        await ctx.tg.call("sendLocation", chat_id=did, latitude=o["from_lat"], longitude=o["from_lng"])
    __ = await tr(ctx, o["passenger_id"])
    has_loc = fresh_loc(ctx, d)
    await ctx.tg.send(o["passenger_id"], __("driver_found", name=esc(d["name"]), car=esc(d["car"]), plate=esc(d["plate"]),
                                            phone=esc(d["phone"]), rating=rating_text(__, d)) +
                      "\n\n" + __("follow_map" if has_loc else "map_later"))
    if has_loc:
        await update_tracking(ctx, o, d)
    else:
        await ctx.tg.send(did, _("enable_live_for_pax"))
    return _("accepted_ok")


async def own_order(ctx: Ctx, did: int, oid: str, statuses: tuple) -> dict | None:
    o = await get_order(ctx, oid)
    if not o or o.get("driver_id") is None or int(o["driver_id"]) != int(did) or o["status"] not in statuses:
        return None
    return o


async def driver_action(ctx: Ctx, did: int, act: str, oid: str, chat: int, mid: int) -> str:
    _ = await tr(ctx, did)
    if act == "arrived":
        o = await own_order(ctx, did, oid, ("accepted",))
        if not o:
            return _("order_inactive_short")
        o["arrived_at"] = now()
        await update_row(ctx, "orders", "id", o["id"], {"arrived_at": o["arrived_at"]})
        __ = await tr(ctx, o["passenger_id"])
        await ctx.tg.send(o["passenger_id"], __("driver_arrived"))
        await update_tracking(ctx, o, await get_driver_row(ctx, did))
        return _("pax_notified")
    if act == "start":
        o = await own_order(ctx, did, oid, ("accepted",))
        if not o:
            return _("order_inactive_short")
        o["status"] = "in_progress"
        await update_row(ctx, "orders", "id", o["id"], {"status": "in_progress"})
        __ = await tr(ctx, o["passenger_id"])
        await ctx.tg.send(o["passenger_id"], __("ride_started"))
        await passenger_menu(ctx, o["passenger_id"], __("ride_menu"))
        await ctx.tg.edit(chat, mid, await order_card(ctx, o, _.lang, full=True), driver_buttons(_.lang, o["id"], "in_progress"))
        await update_tracking(ctx, o, await get_driver_row(ctx, did))
        return _("started")
    if act == "finish":
        o = await own_order(ctx, did, oid, ("accepted", "in_progress"))
        if not o:
            return _("order_inactive_short")
        await update_row(ctx, "orders", "id", o["id"], {"status": "done", "finished_at": now()})
        o["status"] = "done"
        await ctx.tg.edit(chat, mid, await order_card(ctx, o, _.lang, full=True))
        await stop_tracking(ctx, o, remove=False)
        __ = await tr(ctx, o["passenger_id"])
        pay = "\n" + __("to_pay", price=o["price"], cur=ctx.cfg.cur) if o.get("price") else ""
        await passenger_menu(ctx, o["passenger_id"], __("arrived_thanks") + pay)
        rows = [[btn(f"{n}⭐", f"rate:{o['id']}:{n}") for n in range(1, 6)]]
        if not str(o["to_text"]).startswith("⭐ "):
            rows.append([btn(__("btn_save_fav"), f"favsave:{o['id']}")])
        await ctx.tg.send(o["passenger_id"], __("rate_driver"), inline(rows))
        return _("finished")
    if act == "dcancel":
        o = await own_order(ctx, did, oid, ("accepted",))
        if not o:
            return _("impossible")
        await ctx.tg.edit(chat, mid, _("you_refused", id=o["id"]))
        await reassign_order(ctx, o, "driver_refused")
        return ""
    return ""


async def rate_order(ctx: Ctx, pid: int, oid: str, n: str, chat: int, mid: int) -> str:
    _ = await tr(ctx, pid)
    o = await get_order(ctx, oid)
    try:
        n = int(n)
    except (TypeError, ValueError):
        return ""
    if not o or int(o["passenger_id"]) != int(pid) or o["status"] != "done" or o.get("rating") or not 1 <= n <= 5:
        return _("already_rated")
    await update_row(ctx, "orders", "id", o["id"], {"rating": n})
    await ctx.db.execute("UPDATE drivers SET rating_sum=rating_sum+$1, rating_count=rating_count+1 WHERE chat_id=$2",
                         n, int(o["driver_id"]))
    await ctx.tg.edit(chat, mid, _("thanks_rating", stars="⭐" * n))
    __ = await tr(ctx, o["driver_id"])
    await ctx.tg.send(int(o["driver_id"]), __("you_were_rated", id=o["id"], n=n))
    return ""


# ---------- Եկամուտ՝ օր / շաբաթ / ամիս ----------
EARN_MAX_BACK = {"d": 365, "w": 52, "m": 24}


async def earnings_content(ctx: Ctx, cid: int, mode: str, off) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    lang = _.lang
    cur = ctx.cfg.cur
    mode = mode if mode in EARN_MAX_BACK else "d"
    try:
        off = min(max(0, int(off)), EARN_MAX_BACK[mode])
    except (TypeError, ValueError):
        off = 0
    done = await ctx.db.fetch("SELECT * FROM orders WHERE driver_id=$1 AND status='done' AND finished_at IS NOT NULL",
                              int(cid))
    local_now = ctx.local(now())
    day = lambda dt: ctx.local(dt).date()  # noqa: E731
    total = lambda lst: sum(int(o.get("price") or 0) for o in lst)  # noqa: E731

    if mode == "d":
        d = (local_now - timedelta(days=off)).date()
        lst = sorted((o for o in done if day(o["finished_at"]) == d), key=lambda o: o["finished_at"])
        s = total(lst)
        tag = _("tag_today") if off == 0 else _("tag_yesterday") if off == 1 else ""
        text = (f"💰 <b>{WEEKDAYS[lang][d.weekday()]}, {d.day} {MONTHS[lang][d.month - 1]}</b>{tag}\n\n" +
                _("e_trips", n=len(lst)) + "\n" + _("e_income", s=s, cur=cur))
        if lst:
            km = sum(float(o.get("km") or 0) for o in lst)
            text += "\n" + _("e_avg", s=round(s / len(lst)), cur=cur) + f"\n🛣 ~{round(km)} {_('km')}"
            rated = [o for o in lst if o.get("rating")]
            if rated:
                text += "\n" + _("e_rating", r=f"{sum(o['rating'] for o in rated) / len(rated):.1f}")
            def short(x: str, n: int = 22) -> str:
                x = str(x or "").removeprefix("⭐ ")
                return x if len(x) <= n else x[: n - 1] + "…"
            text += "\n\n" + "\n".join(
                f"{ctx.fmt(o['finished_at'], '%H:%M')} • {esc(short(o['from_text']))} → {esc(short(o['to_text']))} • "
                f"{o.get('price') or '—'} {cur}" for o in lst[-15:])
            if len(lst) > 15:
                text += "\n" + _("e_more", n=len(lst) - 15)
    elif mode == "w":
        monday = (local_now - timedelta(days=local_now.weekday() + 7 * off)).date()
        days = [monday + timedelta(days=i) for i in range(7)]
        lst = [o for o in done if day(o["finished_at"]) in days]
        s = total(lst)
        worked = len({day(o["finished_at"]) for o in lst})
        lines = []
        for d in days:
            dl = [o for o in lst if day(o["finished_at"]) == d]
            val = "·" if d > local_now.date() else (f"{len(dl)} • {total(dl)} {cur}" if dl else "0")
            lines.append(f"{WD_SHORT[lang][d.weekday()]} {d:%d.%m} — {val}")
        tag = _("tag_this_week") if off == 0 else _("tag_last_week") if off == 1 else ""
        text = (f"📆 <b>{days[0]:%d.%m} – {days[6]:%d.%m}</b>{tag}\n\n" + _("e_trips", n=len(lst)) + "\n" +
                _("e_income", s=s, cur=cur) + ("\n" + _("e_avg_day", s=round(s / worked), cur=cur) if worked else "") +
                "\n\n" + "\n".join(lines))
    else:
        y, mth = local_now.year, local_now.month - off
        while mth < 1:
            mth += 12
            y -= 1
        lst = [o for o in done if (lambda x: (x.year, x.month))(ctx.local(o["finished_at"])) == (y, mth)]
        s = total(lst)
        by_day: dict = {}
        for o in lst:
            by_day[day(o["finished_at"])] = by_day.get(day(o["finished_at"]), 0) + int(o.get("price") or 0)
        best = max(by_day, key=by_day.get) if by_day else None
        tag = _("tag_this_month") if off == 0 else _("tag_last_month") if off == 1 else ""
        text = (f"🗓 <b>{MONTHS_NOM[lang][mth - 1]} {y}</b>{tag}\n\n" + _("e_trips", n=len(lst)) + "\n" +
                _("e_income", s=s, cur=cur) + "\n" + _("e_worked", n=len(by_day)) +
                ("\n" + _("e_avg_day", s=round(s / len(by_day)), cur=cur) if by_day else "") +
                ("\n" + _("e_best", d=f"{best:%d.%m}", s=by_day[best], cur=cur) if best else ""))

    nav = []
    if off < EARN_MAX_BACK[mode]:
        nav.append(btn("◀️", f"earn:{mode}:{off + 1}"))
    if off > 0:
        nav.append(btn("▶️", f"earn:{mode}:{off - 1}"))
    labels = {"d": "e_day", "w": "e_week", "m": "e_month"}
    rows = [nav, [btn(("• " if k == mode else "") + _(labels[k]), f"earn:{k}:0") for k in ("d", "w", "m")]]
    if off > 1:
        rows.append([btn(_("e_back_now_" + mode), f"earn:{mode}:0")])
    return text, inline(rows)


async def show_earnings(ctx: Ctx, cid: int) -> None:
    text, markup = await earnings_content(ctx, cid, "d", 0)
    await ctx.tg.send(cid, text, markup)


__all__ = ["start_driver_application", "driver_reg_step", "review_driver", "show_pending_applications", "go_online",
           "go_offline", "show_current", "accept_order", "driver_action", "rate_order", "earnings_content",
           "show_earnings", "driver_menu_for", "application_card", "application_buttons", "tariff_toggle_rows",
           "home_menu"]
