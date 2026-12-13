"""Ադմինի վահանակ՝ վերլուծություն, վարորդներ, արգելափակում, ծանուցումներ, սակագներ, վայրեր։"""
from __future__ import annotations

import re
from datetime import timedelta

from .common import (Ctx, clear_state, get_driver_row, get_state, get_user, home_menu, insert_row, lang_of,
                     now, passenger_menu, driver_menu, set_state, tr, update_row)
from .dispatch import (driver_tariffs, reassign_order, tariff_names, tariffs, tname)
from .driver import application_buttons, application_card, show_pending_applications, tariff_toggle_rows
from .geo import in_armenia, short_addr
from .texts import T
from .tg import btn, esc, inline, kb, loc_btn

ADMIN_ACTS = {"adm", "astat", "alist", "adrv", "ablock", "aunblock", "amsg", "abc", "abcsend", "abccancel",
              "aorders", "apend", "atog", "atar", "atare", "atarf", "atart", "atarnew", "aplc", "aplcadd", "aplcdel", "aimp", "aimpdone", "aadm", "aaddadm", "adeladm", "abkv", "abkp", "arst", "arstok", "arstno"}
# Միայն սուպերադմինի համար (Render-ի ADMIN_IDS)
SUPER_ACTS = {"ablock", "aunblock", "abc", "abcsend", "abccancel", "atar", "atare", "atarf", "atart", "atarnew",
              "aimp", "aimpdone", "aadm", "aaddadm", "adeladm", "abkv", "abkp", "arst", "arstok", "arstno"}
SUPER_STEPS = {"adm_block_reason", "adm_bc", "adm_bc_confirm", "adm_tar_field", "adm_tar_new", "adm_import",
               "adm_add_admin", "adm_restore"}
BC_TARGETS = ("drivers", "online", "passengers")
DSTATUS_ICON = {"online": "🟢", "offline": "⚪", "pending": "⏳", "blocked": "⛔", "rejected": "❌"}
PAGE = 8


# ---------- Գլխավոր էկրան ----------
async def panel_content(ctx: Ctx, cid: int) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    start = ctx.today_start()
    today = await ctx.db.fetch("SELECT status, price FROM orders WHERE created >= $1", start)
    revenue = sum(int(o["price"] or 0) for o in today if o["status"] == "done")
    active = await ctx.db.fetchval("SELECT COUNT(*) FROM orders WHERE status IN ('new','accepted','in_progress')")
    online = await ctx.db.fetchval("SELECT COUNT(*) FROM drivers WHERE status='online'")
    pending = await ctx.db.fetchval("SELECT COUNT(*) FROM drivers WHERE status='pending'")
    text = _("panel", n=len(today), rev=revenue, cur=ctx.cfg.cur, active=active, online=online, pending=pending,
             time=ctx.fmt(now(), "%d.%m %H:%M"))
    rows = []
    if ctx.cfg.public_url:   # Telegram Mini App՝ մանրամասն վերլուծություն գրաֆիկներով
        rows.append([{"text": _("a_miniapp"), "web_app": {"url": ctx.cfg.public_url + "/app"}, "style": "primary"}])
    rows += [
        [btn(_("a_today"), "astat:1"), btn(_("a_7d"), "astat:7"), btn(_("a_30d"), "astat:30")],
        [btn(_("a_drivers"), "alist:0"), btn(_("a_active"), "aorders")],
        [btn(_("a_apps", n=pending), "apend"), btn(_("a_places"), "aplc")],
    ]
    if ctx.is_super(cid):
        text = _("role_super") + "\n" + text
        rows += [
            [btn(_("a_tariffs"), "atar"), btn(_("a_admins"), "aadm")],
            [btn(_("a_bc_drivers"), "abc:drivers"), btn(_("a_bc_online"), "abc:online")],
            [btn(_("a_bc_pax"), "abc:passengers"), btn(_("a_import"), "aimp")],
            [btn(_("a_backup"), "abkv")],
        ]
    rows.append([btn(_("a_refresh"), "adm")])
    return text, inline(rows)


async def admin_panel(ctx: Ctx, cid: int) -> None:
    text, markup = await panel_content(ctx, cid)
    await ctx.tg.send(cid, text, markup)


# ---------- Վերլուծություն ----------
async def stats_text(ctx: Ctx, cid: int, days: int) -> str:
    _ = await tr(ctx, cid)
    cur = ctx.cfg.cur
    if days == 1:
        start = ctx.today_start()
        label = _("today")
    else:
        start = now() - timedelta(days=days)
        label = _("last_n_days", n=days)
    orders = await ctx.db.fetch("SELECT * FROM orders WHERE created >= $1", start)
    done = [o for o in orders if o["status"] == "done"]
    cancelled = [o for o in orders if o["status"] == "cancelled"]
    revenue = sum(int(o["price"] or 0) for o in done)
    rated = [o for o in done if o.get("rating")]
    waits = [(o["accepted_at"] - o["created"]).total_seconds() / 60 for o in orders if o.get("accepted_at")]
    km = sum(float(o["km"] or 0) for o in done)
    tmap = await tariffs(ctx)
    by_tariff = " • ".join(f"{tname(t, _.lang, k)}: {sum(1 for o in done if o['tariff'] == k)}" for k, t in tmap.items())
    hours: dict = {}
    for o in orders:
        h = ctx.local(o["created"]).hour
        hours[h] = hours.get(h, 0) + 1
    peak = ", ".join(f"{h:02d}:00 ({n})" for h, n in sorted(hours.items(), key=lambda x: -x[1])[:3]) or "—"
    drivers = await ctx.db.fetch("SELECT * FROM drivers")
    names = {int(d["chat_id"]): d["name"] for d in drivers}
    per: dict = {}
    for o in done:
        p = per.setdefault(int(o["driver_id"]), [0, 0])
        p[0] += 1
        p[1] += int(o["price"] or 0)
    top = "\n".join(f"{i + 1}. {esc(names.get(k, k))} — {_('trips_n', n=v[0])} • {v[1]} {cur}"
                    for i, (k, v) in enumerate(sorted(per.items(), key=lambda x: -x[1][0])[:5])) or "—"
    new_users = await ctx.db.fetchval("SELECT COUNT(*) FROM users WHERE created >= $1", start)
    new_apps = sum(1 for d in drivers if d.get("applied_at") and d["applied_at"] >= start and d.get("reviewed_by") != "code")
    stc = lambda s: sum(1 for d in drivers if d["status"] == s)  # noqa: E731
    conv = round(len(done) / len(orders) * 100) if orders else 0
    return _("stats",
             label=label, total=len(orders), done=len(done), conv=conv, cancelled=len(cancelled),
             open=len(orders) - len(done) - len(cancelled), rev=revenue, cur=cur,
             avg=round(revenue / len(done)) if done else 0, km=round(km),
             rating=f"{sum(o['rating'] for o in rated) / len(rated):.1f}" if rated else "—", rated=len(rated),
             wait=(f"{sum(waits) / len(waits):.1f} " + _("min")) if waits else "—",
             by_tariff=by_tariff, peak=peak, top=top, new_users=new_users, new_apps=new_apps,
             on=stc("online"), off=stc("offline"), pend=stc("pending"), blk=stc("blocked"))


# ---------- Վարորդներ ----------
async def drivers_list(ctx: Ctx, cid: int, page: int) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    order = {"online": 0, "offline": 1, "pending": 2, "blocked": 3, "rejected": 4}
    all_ = sorted(await ctx.db.fetch("SELECT * FROM drivers"), key=lambda d: (order.get(d["status"], 9), d["name"] or ""))
    pages = max(1, -(-len(all_) // PAGE))
    page = min(max(0, page), pages - 1)
    rows = []
    for d in all_[page * PAGE:(page + 1) * PAGE]:
        r = f"{d['rating_sum'] / d['rating_count']:.1f}" if d["rating_count"] else "—"
        rows.append([btn(f"{DSTATUS_ICON.get(d['status'], '?')} {d['name']} • {d['plate']} • ⭐{r}", f"adrv:{d['chat_id']}")])
    nav = []
    if page > 0:
        nav.append(btn("⬅️", f"alist:{page - 1}"))
    if page < pages - 1:
        nav.append(btn("➡️", f"alist:{page + 1}"))
    rows += [nav, [btn(_("a_home"), "adm")]]
    text = _("drivers_list", n=len(all_), p=page + 1, pages=pages) if all_ else _("no_drivers")
    return text, inline(rows)


async def driver_card(ctx: Ctx, cid: int, d: dict) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    cur = ctx.cfg.cur
    did = int(d["chat_id"])
    orders = await ctx.db.fetch("SELECT * FROM orders WHERE driver_id=$1", did)
    done = [o for o in orders if o["status"] == "done"]
    since = now() - timedelta(days=30)
    d30 = [o for o in done if o.get("finished_at") and o["finished_at"] >= since]
    active = next((o for o in orders if o["status"] in ("accepted", "in_progress")), None)
    tmap = await tariffs(ctx)
    from .common import rating_text
    text = (f"{DSTATUS_ICON.get(d['status'], '')} {_('ds_' + d['status'])}\n\n👤 <b>{esc(d['name'])}</b>\n📞 {esc(d['phone'])}\n"
            f"🚗 {esc(d['car'])} • {esc(d['plate'])}\n⭐ {rating_text(_, d)}\n🆔 <code>{did}</code>\n\n" +
            _("dcard_stats", total=len(done), n30=len(d30), r30=sum(int(o["price"] or 0) for o in d30), cur=cur,
              loc=ctx.fmt(d.get("loc_at"), "%d.%m %H:%M"), reg=ctx.fmt(d.get("created"), "%d.%m.%Y")) +
            "\n\n" + _("dcard_tariffs", t=esc(tariff_names(tmap, driver_tariffs(ctx, d), _.lang))))
    if active:
        text += "\n\n" + _("dcard_active", id=active["id"], st=_("st_" + active["status"]))
    if d["status"] == "blocked":
        text += "\n\n" + _("dcard_blocked", at=ctx.fmt(d.get("blocked_at"), "%d.%m %H:%M"),
                           by=esc(d.get("blocked_by") or ""), reason=esc(d.get("block_reason") or ""))
    rows = []
    if d["status"] == "pending":
        rows.append([btn(_("btn_approve"), f"dapprove:{did}"), btn(_("btn_reject"), f"dreject:{did}")])
    elif ctx.is_super(cid):
        rows.append([btn(_("btn_unblock"), f"aunblock:{did}")] if d["status"] == "blocked"
                    else [btn(_("btn_block"), f"ablock:{did}")])
    rows += await tariff_toggle_rows(ctx, d, "c", _.lang)
    rows.append([btn(_("btn_msg_driver"), f"amsg:{did}")])
    rows.append([btn(_("a_back_drivers"), "alist:0"), btn(_("a_home"), "adm")])
    return text, inline(rows)


async def toggle_driver_tariff(ctx: Ctx, cid: int, did: str, key: str, mode: str, chat: int, mid: int) -> str:
    _ = await tr(ctx, cid)
    d = await get_driver_row(ctx, did)
    tmap = await tariffs(ctx)
    if not d:
        return _("driver_not_found")
    if key not in tmap:
        return _("tariff_not_found")
    mine = driver_tariffs(ctx, d)
    if key in mine:
        if len(mine) == 1:
            return _("keep_one_tariff")
        mine.remove(key)
    else:
        mine.append(key)
    d["tariffs"] = ",".join(mine)
    await update_row(ctx, "drivers", "chat_id", int(did), {"tariffs": d["tariffs"]})
    if mode == "a" and d["status"] == "pending":
        await ctx.tg.edit(chat, mid, await application_card(ctx, d, _.lang), await application_buttons(ctx, d, _.lang))
    else:
        await ctx.tg.edit(chat, mid, *(await driver_card(ctx, cid, d)))
    return "🏷 " + tariff_names(tmap, mine, _.lang)


# ---------- Արգելափակում ----------
async def block_driver(ctx: Ctx, admin_id: int, did: int, reason: str) -> None:
    _ = await tr(ctx, admin_id)
    d = await get_driver_row(ctx, did)
    if not d:
        return await home_menu(ctx, admin_id, _("driver_not_found"))
    admin = await get_user(ctx, admin_id) or {}
    aname = admin.get("name") or str(admin_id)
    await update_row(ctx, "drivers", "chat_id", int(did),
                     {"status": "blocked", "block_reason": reason, "blocked_at": now(), "blocked_by": aname})
    note = ""
    o = await ctx.db.fetchrow("SELECT * FROM orders WHERE driver_id=$1 AND status IN ('accepted','in_progress') "
                              "ORDER BY id DESC LIMIT 1", int(did))
    if o and o["status"] == "accepted":
        await reassign_order(ctx, o, "driver_replaced")
        note = "\n" + _("block_reassigned", id=o["id"])
    elif o:
        note = "\n" + _("block_can_finish", id=o["id"])
    __ = await tr(ctx, did)
    await passenger_menu(ctx, int(did), __("you_are_blocked", reason=esc(reason)))
    for a in ctx.all_admins():
        if a != int(admin_id):
            ___ = await tr(ctx, a)
            await ctx.tg.send(a, ___("admin_blocked_info", admin=esc(aname), name=esc(d["name"]),
                                     plate=esc(d["plate"]), reason=esc(reason)))
    await home_menu(ctx, admin_id, _("blocked_done", name=esc(d["name"])) + note)
    await ctx.tg.send(admin_id, *(await driver_card(ctx, admin_id, await get_driver_row(ctx, did))))


async def unblock_driver(ctx: Ctx, admin_id: int, did: str, chat: int, mid: int) -> str:
    _ = await tr(ctx, admin_id)
    d = await get_driver_row(ctx, did)
    if not d or d["status"] != "blocked":
        return _("not_blocked")
    admin = await get_user(ctx, admin_id) or {}
    await update_row(ctx, "drivers", "chat_id", int(did), {"status": "offline"})
    __ = await tr(ctx, did)
    await driver_menu(ctx, int(did), __("you_are_unblocked"))
    for a in ctx.all_admins():
        if a != int(admin_id):
            ___ = await tr(ctx, a)
            await ctx.tg.send(a, ___("admin_unblocked_info", admin=esc(admin.get("name") or admin_id), name=esc(d["name"])))
    await ctx.tg.edit(chat, mid, *(await driver_card(ctx, admin_id, await get_driver_row(ctx, did))))
    return _("unblocked_short")


# ---------- Ակտիվ պատվերներ ----------
async def active_orders(ctx: Ctx, cid: int) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    names = {int(d["chat_id"]): d["name"] for d in await ctx.db.fetch("SELECT chat_id, name FROM drivers")}
    lst = await ctx.db.fetch("SELECT * FROM orders WHERE status IN ('new','accepted','in_progress') ORDER BY id")
    at = now()
    if lst:
        parts = []
        for o in lst:
            s = (f"#{o['id']} • {_('st_' + o['status'])} • {_('min_ago', n=round((at - o['created']).total_seconds() / 60))}\n"
                 f"📍 {esc(o['from_text'])}\n🏁 {esc(o['to_text'])}\n👤 {esc(o['passenger_name'])} {esc(o['passenger_phone'])}")
            if o.get("driver_id"):
                s += f"\n🚖 {esc(names.get(int(o['driver_id']), o['driver_id']))}"
            parts.append(s)
        text = _("active_title", n=len(lst)) + "\n\n" + "\n\n".join(parts)
    else:
        text = _("no_active_orders")
    return text[:4000], inline([[btn(_("a_refresh"), "aorders"), btn(_("a_home"), "adm")]])


# ---------- Ծանուցումներ ----------
async def bc_recipients(ctx: Ctx, target: str) -> list[int]:
    if target == "drivers":
        rows = await ctx.db.fetch("SELECT chat_id FROM drivers WHERE status IN ('online','offline') ORDER BY chat_id")
    elif target == "online":
        rows = await ctx.db.fetch("SELECT chat_id FROM drivers WHERE status='online' ORDER BY chat_id")
    else:
        rows = await ctx.db.fetch(
            "SELECT u.chat_id FROM users u WHERE NOT EXISTS (SELECT 1 FROM drivers d WHERE d.chat_id=u.chat_id "
            "AND d.status NOT IN ('rejected','pending')) ORDER BY u.chat_id")
    return [int(r["chat_id"]) for r in rows]


async def deliver(ctx: Ctx, chat_id: int, text: str, photo: str | None) -> dict:
    header = T(await lang_of(ctx, chat_id), "bc_header") + "\n\n"
    if photo:
        cap = header + (text or "")
        if len(cap) <= 1024:
            return await ctx.tg.call("sendPhoto", chat_id=chat_id, photo=photo, caption=cap)
        r = await ctx.tg.call("sendPhoto", chat_id=chat_id, photo=photo)
        if not r.get("ok"):
            return r
    return await ctx.tg.call("sendMessage", chat_id=chat_id, text=header + (text or ""), disable_web_page_preview=True)


async def process_broadcasts(ctx: Ctx, budget_sec: float = 20) -> None:
    """Ֆոնային ցիկլից՝ ուղարկում է ընթացիկ ծանուցումները մասերով։"""
    start = now()
    for job in await ctx.db.fetch("SELECT * FROM broadcasts WHERE status='running' ORDER BY id"):
        ids = await bc_recipients(ctx, job["target"])
        pos, sent, failed = job["pos"], job["sent"], job["failed"]
        while pos < len(ids) and (now() - start).total_seconds() < budget_sec:
            r = await deliver(ctx, ids[pos], job["text"], job["photo"])
            sent, failed, pos = sent + (1 if r.get("ok") else 0), failed + (0 if r.get("ok") else 1), pos + 1
            if pos % 25 == 0:
                await update_row(ctx, "broadcasts", "id", job["id"], {"pos": pos, "sent": sent, "failed": failed})
        done = pos >= len(ids)
        await update_row(ctx, "broadcasts", "id", job["id"], {"pos": pos, "sent": sent, "failed": failed,
                                                              "recipients": len(ids), "status": "done" if done else "running"})
        if done:
            _ = await tr(ctx, job["admin_id"])
            await ctx.tg.send(job["admin_id"], _("bc_done", target=_("bct_" + job["target"]), sent=sent, failed=failed))
        if (now() - start).total_seconds() >= budget_sec:
            return


# ---------- Սակագների խմբագրում ----------
TARIFF_FIELDS = {"name": "name", "name_ru": "name_ru", "name_en": "name_en", "base": "base", "per_km": "per_km",
                 "min_price": "min_price"}


async def tariffs_view(ctx: Ctx, cid: int) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    tmap = await tariffs(ctx)
    lines = [f"{'✅' if t['active'] else '🚫'} {esc(tname(t, _.lang, k))} <code>{esc(k)}</code>\n   " +
             _("price_line", base=t["base"], km=t["per_km"], min=t["min_price"], cur=ctx.cfg.cur) for k, t in tmap.items()]
    rows = [[btn("✏️ " + tname(t, _.lang, k), f"atare:{k}")] for k, t in tmap.items()]
    rows += [[btn(_("btn_tariff_new"), "atarnew")], [btn(_("a_home"), "adm")]]
    return _("tariffs_admin") + "\n\n" + "\n\n".join(lines) + "\n\n" + _("tariffs_admin_hint"), inline(rows)


async def tariff_card(ctx: Ctx, cid: int, key: str) -> tuple[str, dict] | None:
    _ = await tr(ctx, cid)
    t = (await tariffs(ctx)).get(key)
    if not t:
        return None
    text = (f"💳 <b>{esc(t['name'])}</b> <code>{esc(key)}</code>\n\n🇦🇲 {esc(t['name'])}\n🇷🇺 {esc(t.get('name_ru') or '—')}\n"
            f"🇬🇧 {esc(t.get('name_en') or '—')}\n\n" +
            _("price_line", base=t["base"], km=t["per_km"], min=t["min_price"], cur=ctx.cfg.cur) + "\n" +
            (_("tariff_on") if t["active"] else _("tariff_off")))
    return text, inline([
        [btn("✏️ 🇦🇲", f"atarf:{key}:name"), btn("✏️ 🇷🇺", f"atarf:{key}:name_ru"), btn("✏️ 🇬🇧", f"atarf:{key}:name_en")],
        [btn(_("f_base"), f"atarf:{key}:base"), btn(_("f_per_km"), f"atarf:{key}:per_km"),
         btn(_("f_min"), f"atarf:{key}:min_price")],
        [btn(_("btn_tariff_hide") if t["active"] else _("btn_tariff_show"), f"atart:{key}",
             "danger" if t["active"] else "success")],
        [btn(_("a_back_tariffs"), "atar")],
    ])


async def tariff_step(ctx: Ctx, cid: int, st: dict, text: str) -> None:
    _ = await tr(ctx, cid)
    step = st["step"]
    if step == "adm_tar_field":
        field, key = st["field"], st["key"]
        if field in ("base", "per_km", "min_price"):
            v = re.sub(r"[\s,֏]", "", text)
            if not v.isdigit():
                return await ctx.tg.send(cid, _("need_number"))
            value: object = int(v)
        else:
            if not text or len(text) > 40:
                return await ctx.tg.send(cid, _("need_short_text"))
            value = text
        await update_row(ctx, "tariffs", "key", key, {field: value})
        await clear_state(ctx, cid)
        await home_menu(ctx, cid, _("saved"))
        card = await tariff_card(ctx, cid, key)
        if card:
            await ctx.tg.send(cid, *card)
        return
    # Նոր սակագին՝ key → name → base → per_km → min
    order = ["key", "name", "base", "per_km", "min_price"]
    cur_field = st.get("field", "key")
    if cur_field == "key":
        if not re.fullmatch(r"[a-z0-9_]{2,20}", text or ""):
            return await ctx.tg.send(cid, _("tariff_key_bad"))
        if text in await tariffs(ctx):
            return await ctx.tg.send(cid, _("tariff_key_exists"))
        st["new"] = {"key": text}
    elif cur_field == "name":
        if not text or len(text) > 40:
            return await ctx.tg.send(cid, _("need_short_text"))
        st["new"]["name"] = text
    else:
        v = re.sub(r"[\s,֏]", "", text or "")
        if not v.isdigit():
            return await ctx.tg.send(cid, _("need_number"))
        st["new"][cur_field] = int(v)
    nxt = order.index(cur_field) + 1
    if nxt < len(order):
        st["field"] = order[nxt]
        await set_state(ctx, cid, st)
        return await ctx.tg.send(cid, _("tariff_ask_" + order[nxt]))
    n = st["new"]
    sort = int(await ctx.db.fetchval("SELECT COALESCE(MAX(sort), 0) FROM tariffs") or 0) + 1
    await insert_row(ctx, "tariffs", dict(n, active=True, sort=sort))
    await clear_state(ctx, cid)
    await home_menu(ctx, cid, _("tariff_created", name=esc(n["name"])))
    card = await tariff_card(ctx, cid, n["key"])
    if card:
        await ctx.tg.send(cid, *card)


# ---------- Վայրեր ----------
async def places_view(ctx: Ctx, cid: int) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    all_ = await ctx.db.fetch("SELECT * FROM places ORDER BY id DESC")
    shown = all_[:15]
    if all_:
        body = "\n".join(f"• <b>{esc(p['name'])}</b>" + (f" <i>({esc(p['aliases'])})</i>" if p.get("aliases") else "") +
                         (f"\n   {esc(short_addr(p['address']))}" if p.get("address") else "") for p in shown)
        if len(all_) > 15:
            body += "\n" + _("e_more", n=len(all_) - 15)
    else:
        body = _("places_empty")
    rows = [[btn(_("btn_place_add"), "aplcadd")]]
    rows += [[btn("🗑 " + p["name"], f"aplcdel:{p['id']}")] for p in shown[:10]]
    rows.append([btn(_("a_home"), "adm")])
    return _("places_title", n=len(all_)) + "\n\n" + body + "\n\n" + _("places_hint"), inline(rows)


async def place_step(ctx: Ctx, m: dict, st: dict) -> None:
    cid = m["chat"]["id"]
    _ = await tr(ctx, cid)
    text = (m.get("text") or "").strip()
    if st["step"] == "adm_plc_name":
        if not text or len(text) > 60:
            return await ctx.tg.send(cid, _("place_name_bad"))
        st.update(name=text, step="adm_plc_alias")
        await set_state(ctx, cid, st)
        return await ctx.tg.send(cid, _("place_ask_alias"), kb([[_("btn_skip")], [_("btn_cancel")]]))
    if st["step"] == "adm_plc_alias":
        st.update(aliases="" if text == _("btn_skip") else text, step="adm_plc_loc")
        await set_state(ctx, cid, st)
        return await ctx.tg.send(cid, _("place_ask_loc"), kb([[loc_btn(_("btn_here_now"))], [_("btn_cancel")]]))
    # adm_plc_loc
    from .geo import coords_from_text, is_maps_link
    loc = m.get("location") or (m.get("venue") or {}).get("location")
    c = (loc["latitude"], loc["longitude"]) if loc else (
        coords_from_text(text) or (await ctx.maps.resolve_link(text) if is_maps_link(text) else None))
    if not c:
        return await ctx.tg.send(cid, _("place_loc_bad"))
    if not in_armenia(*c):
        return await ctx.tg.send(cid, _("place_outside"))
    admin = await get_user(ctx, cid) or {}
    address = await ctx.maps.reverse_label(c[0], c[1], "hy") or ""
    await insert_row(ctx, "places", {"name": st["name"], "aliases": st.get("aliases") or "", "address": address,
                                     "lat": c[0], "lng": c[1], "active": True,
                                     "created_by": admin.get("name") or str(cid), "created": now()})
    await clear_state(ctx, cid)
    await home_menu(ctx, cid, _("place_saved", name=esc(st["name"]), addr=esc(address)))
    await ctx.tg.call("sendLocation", chat_id=cid, latitude=c[0], longitude=c[1])


# ---------- Ադմինների կառավարում (սուպերադմին) ----------
def contact_btn_user(text: str) -> dict:
    """Կոճակ՝ Telegram-ի կոնտակտներից օգտատեր ընտրելու համար (request_users)։"""
    return {"text": text, "request_users": {"request_id": 1, "user_is_bot": False, "max_quantity": 1}}


async def admins_view(ctx: Ctx, cid: int) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    names = {int(u["chat_id"]): (u["name"] or "") + (f" ({u['username']})" if u.get("username") else "")
             for u in await ctx.db.fetch("SELECT chat_id, name, username FROM users")}
    lines = [f"👑 {esc(names.get(a, a))} — {_('role_super_short')}" for a in ctx.cfg.admin_ids]
    rows = []
    for r in await ctx.db.fetch("SELECT * FROM admins ORDER BY created"):
        a = int(r["chat_id"])
        if a in ctx.cfg.admin_ids:
            continue
        lines.append(f"🛠 {esc(names.get(a, a))} — {_('role_admin_short')}"
                     + (f" <i>({esc(r['added_by'])})</i>" if r.get("added_by") else ""))
        rows.append([btn("🗑 " + (names.get(a) or str(a)), f"adeladm:{a}")])
    rows.append([btn(_("btn_add_admin"), "aaddadm")])
    rows.append([btn(_("a_home"), "adm")])
    return _("admins_title") + "\n\n" + "\n".join(lines) + "\n\n" + _("admins_hint"), inline(rows)


async def add_admin_step(ctx: Ctx, m: dict, st: dict) -> None:
    cid = m["chat"]["id"]
    _ = await tr(ctx, cid)
    text = (m.get("text") or "").strip()
    target = None
    shared = (m.get("users_shared") or {}).get("users") or []
    if shared:
        target = int(shared[0]["user_id"])
    elif (m.get("contact") or {}).get("user_id"):
        target = int(m["contact"]["user_id"])
    elif (m.get("forward_origin") or {}).get("sender_user"):
        target = int(m["forward_origin"]["sender_user"]["id"])
    elif m.get("forward_from"):
        target = int(m["forward_from"]["id"])
    elif text.lstrip("-").isdigit():
        target = int(text)
    elif text.startswith("@"):
        target = await ctx.db.fetchval("SELECT chat_id FROM users WHERE LOWER(username)=$1", text.lower())
    if not target:
        return await ctx.tg.send(cid, _("adm_add_not_found"))
    u = await get_user(ctx, target)
    if not u:
        return await ctx.tg.send(cid, _("adm_add_no_start"))
    if ctx.is_admin(target):
        await clear_state(ctx, cid)
        return await home_menu(ctx, cid, _("adm_add_already", name=esc(u["name"] or target)))
    me = await get_user(ctx, cid) or {}
    await insert_row(ctx, "admins", {"chat_id": int(target), "added_by": me.get("name") or str(cid), "created": now()})
    await ctx.load_admins()
    await clear_state(ctx, cid)
    __ = await tr(ctx, target)
    await home_menu(ctx, int(target), __("you_are_admin"))
    await home_menu(ctx, cid, _("adm_added", name=esc(u["name"] or target)))
    await ctx.tg.send(cid, *(await admins_view(ctx, cid)))


# ---------- Backup և վերականգնում (սուպերադմին) ----------
async def backup_view(ctx: Ctx, cid: int) -> tuple[str, dict]:
    from .common import get_kv
    _ = await tr(ctx, cid)
    last = await get_kv(ctx, "last_backup")
    auto = _("bk_auto_on", hour=f"{ctx.cfg.backup_hour:02d}:00") if ctx.cfg.daily_backup else _("bk_auto_off")
    text = _("bk_title") + "\n\n" + _("bk_last", t=esc(last or "—")) + "\n" + auto + "\n\n" + _("bk_hint")
    return text, inline([
        [btn(_("btn_bk_now"), "abkp", "success")],
        [btn(_("btn_restore"), "arst", "danger")],
        [btn(_("a_home"), "adm")],
    ])


async def send_backup(ctx: Ctx, to: list[int], caption_key: str) -> bool:
    """Ստեղծում է backup և ուղարկում նշված սուպերադմիններին։"""
    from .backup import backup_filename, create_backup
    from .common import log_error, set_kv
    try:
        data, counts = await create_backup(ctx.db)
    except Exception as e:
        await log_error(ctx, e, "create_backup")
        return False
    name = backup_filename(ctx.local(now()))
    ok = False
    for a in to:
        _ = await tr(ctx, a)
        lines = ", ".join(f"{k}: {v}" for k, v in counts.items())
        r = await ctx.tg.send_document(a, name, data, _(caption_key) + "\n" + esc(lines))
        ok = ok or bool(r.get("ok"))
    if ok:
        await set_kv(ctx, "last_backup", ctx.fmt(now(), "%d.%m.%Y %H:%M"))
    return ok


async def daily_backup(ctx: Ctx) -> None:
    """Ֆոնային ցիկլից՝ օրը մեկ անգամ, BACKUP_HOUR-ից հետո։"""
    from .common import get_kv, set_kv
    if not ctx.cfg.daily_backup or not ctx.cfg.admin_ids:
        return
    local = ctx.local(now())
    today = local.date().isoformat()
    if local.hour < ctx.cfg.backup_hour or await get_kv(ctx, "auto_backup_date") == today:
        return
    await set_kv(ctx, "auto_backup_date", today)
    await send_backup(ctx, list(ctx.cfg.admin_ids), "bk_auto_caption")


async def restore_file_step(ctx: Ctx, m: dict, st: dict) -> None:
    from .backup import backup_counts, read_backup
    cid = m["chat"]["id"]
    _ = await tr(ctx, cid)
    doc = m.get("document")
    if not doc:
        return await ctx.tg.send(cid, _("rs_need_file"))
    data = await ctx.tg.download(doc["file_id"])
    if not data:
        return await ctx.tg.send(cid, _("imp_download_failed"))
    try:
        payload = read_backup(data)
    except ValueError:
        return await ctx.tg.send(cid, _("rs_bad_file"))
    counts = backup_counts(payload)
    created = payload.get("created", "")
    try:
        from datetime import datetime as _dt
        created = ctx.fmt(_dt.fromisoformat(created), "%d.%m.%Y %H:%M")
    except ValueError:
        pass
    st.update(file_id=doc["file_id"], file_name=doc.get("file_name") or "backup")
    await set_state(ctx, cid, st)
    lines = "\n".join(f"• {k}: {v}" for k, v in counts.items())
    await ctx.tg.send(cid, _("rs_confirm", created=esc(created), lines=lines),
                      inline([[btn(_("btn_rs_yes"), "arstok", "danger")], [btn(_("btn_cancel"), "arstno", "primary")]]))


async def restore_confirmed(ctx: Ctx, cid: int, chat: int, mid: int) -> str:
    from .backup import read_backup, restore_backup
    from .common import get_state, log_error
    _ = await tr(ctx, cid)
    st = await get_state(ctx, cid)
    if not st or st.get("step") != "adm_restore" or not st.get("file_id"):
        return _("stale")
    data = await ctx.tg.download(st["file_id"])
    if not data:
        return _("imp_download_failed")
    payload = read_backup(data)
    await ctx.tg.edit(chat, mid, _("rs_running"))
    # Ապահովության համար՝ նախ ընթացիկ տվյալների backup
    await send_backup(ctx, [cid], "bk_before_restore")
    try:
        counts = await restore_backup(ctx.db, payload)
    except Exception as e:
        await log_error(ctx, e, "restore_backup")
        await ctx.tg.send(cid, _("rs_failed"))
        return ""
    ctx.langs.clear()
    await ctx.load_admins()
    lines = "\n".join(f"• {k}: {v}" for k, v in counts.items())
    await home_menu(ctx, cid, _("rs_done", lines=lines))
    return ""


# ---------- Ներմուծում Google Sheets-ից ----------
async def import_step(ctx: Ctx, m: dict, st: dict) -> None:
    from .importer import SHEETS, import_tables, parse_upload
    cid = m["chat"]["id"]
    _ = await tr(ctx, cid)
    doc = m.get("document")
    if not doc:
        return await ctx.tg.send(cid, _("imp_need_file"))
    name = doc.get("file_name") or ""
    if not name.lower().endswith((".xlsx", ".csv")):
        return await ctx.tg.send(cid, _("imp_bad_type"))
    data = await ctx.tg.download(doc["file_id"])
    if not data:
        return await ctx.tg.send(cid, _("imp_download_failed"))
    try:
        tables = parse_upload(name, data)
    except Exception as e:
        from .common import log_error
        await log_error(ctx, e, f"import parse {name}")
        return await ctx.tg.send(cid, _("imp_parse_failed"))
    if not tables:
        return await ctx.tg.send(cid, _("imp_no_sheets", sheets=", ".join(SHEETS)))
    res = await import_tables(ctx.db, tables)
    ctx.langs.clear()
    lines = "\n".join(_("imp_line", sheet=k, rows=len(tables[k]), added=v) for k, v in res.items())
    done = dict(st.get("done") or {}, **{k: True for k in res})
    st["done"] = done
    await set_state(ctx, cid, st)
    missing = [x for x in SHEETS if x not in done]
    text = _("imp_result", file=esc(name)) + "\n\n" + lines
    if missing and name.lower().endswith(".csv"):
        text += "\n\n" + _("imp_more_csv", sheets=", ".join(missing))
    await ctx.tg.send(cid, text, inline([[btn(_("btn_imp_done"), "aimpdone")]]))


# ---------- Ադմինի քայլեր (տեքստային մուտք) ----------
async def admin_step(ctx: Ctx, m: dict, st: dict) -> None:
    cid = m["chat"]["id"]
    _ = await tr(ctx, cid)
    text = (m.get("text") or "").strip()
    if not ctx.is_admin(cid):
        await clear_state(ctx, cid)
        return await home_menu(ctx, cid)
    step = st["step"]
    if step in SUPER_STEPS and not ctx.is_super(cid):
        await clear_state(ctx, cid)
        return await home_menu(ctx, cid, _("super_only"))
    if step == "adm_add_admin":
        return await add_admin_step(ctx, m, st)
    if step == "adm_block_reason":
        if not text:
            return await ctx.tg.send(cid, _("need_text"))
        await clear_state(ctx, cid)
        return await block_driver(ctx, cid, int(st["driverId"]), text)
    if step == "adm_msg":
        if not text and not m.get("photo"):
            return await ctx.tg.send(cid, _("need_text_or_photo"))
        await clear_state(ctx, cid)
        photo = m["photo"][-1]["file_id"] if m.get("photo") else None
        r = await deliver(ctx, int(st["driverId"]), (m.get("caption") or "") if photo else text, photo)
        return await home_menu(ctx, cid, _("msg_sent" if r.get("ok") else "msg_failed"))
    if step == "adm_bc":
        if not text and not m.get("photo"):
            return await ctx.tg.send(cid, _("need_text_or_photo"))
        st["photo"] = m["photo"][-1]["file_id"] if m.get("photo") else None
        st["text"] = (m.get("caption") or "") if st["photo"] else text
        st["step"] = "adm_bc_confirm"
        await set_state(ctx, cid, st)
        n = len(await bc_recipients(ctx, st["target"]))
        await ctx.tg.send(cid, _("bc_preview"), kb([[_("btn_cancel")]]))
        await deliver(ctx, cid, st["text"], st["photo"])
        return await ctx.tg.send(cid, _("bc_confirm", target=_("bct_" + st["target"]), n=n),
                                 inline([[btn(_("btn_send_n", n=n), "abcsend"), btn(_("btn_cancel"), "abccancel")]]))
    if step == "adm_bc_confirm":
        return await ctx.tg.send(cid, _("bc_press_button"))
    if step == "adm_restore":
        return await restore_file_step(ctx, m, st)
    if step == "adm_import":
        return await import_step(ctx, m, st)
    if step in ("adm_tar_field", "adm_tar_new"):
        return await tariff_step(ctx, cid, st, text)
    if step.startswith("adm_plc_"):
        return await place_step(ctx, m, st)


# ---------- Կոճակներ ----------
async def admin_callback(ctx: Ctx, cid: int, parts: list[str], chat: int, mid: int) -> str:
    _ = await tr(ctx, cid)
    act = parts[0]
    arg = parts[1] if len(parts) > 1 else ""
    extra = parts[2] if len(parts) > 2 else ""
    mode = parts[3] if len(parts) > 3 else ""
    edit = ctx.tg.edit
    if act in SUPER_ACTS and not ctx.is_super(cid):
        return _("super_only")

    if act == "adm":
        await edit(chat, mid, *(await panel_content(ctx, cid)))
    elif act == "astat":
        days = int(arg) if arg.isdigit() else 1
        await edit(chat, mid, await stats_text(ctx, cid, days), inline([
            [btn(_("a_today"), "astat:1"), btn(_("a_7d"), "astat:7"), btn(_("a_30d"), "astat:30")],
            [btn(_("a_home"), "adm")]]))
    elif act == "alist":
        await edit(chat, mid, *(await drivers_list(ctx, cid, int(arg) if arg.isdigit() else 0)))
    elif act == "adrv":
        d = await get_driver_row(ctx, arg)
        if not d:
            return _("driver_not_found")
        await edit(chat, mid, *(await driver_card(ctx, cid, d)))
    elif act == "atog":
        return await toggle_driver_tariff(ctx, cid, arg, extra, mode, chat, mid)
    elif act == "aorders":
        await edit(chat, mid, *(await active_orders(ctx, cid)))
    elif act == "apend":
        await show_pending_applications(ctx, cid)
    elif act == "ablock":
        d = await get_driver_row(ctx, arg)
        if not d:
            return _("driver_not_found")
        if d["status"] == "blocked":
            return _("already_blocked")
        await set_state(ctx, cid, {"step": "adm_block_reason", "driverId": int(d["chat_id"])})
        await ctx.tg.send(cid, _("block_ask_reason", name=esc(d["name"]), plate=esc(d["plate"])),
                          kb([[_("reason_rules")], [_("reason_complaints")], [_("reason_docs")], [_("btn_cancel")]]))
    elif act == "aunblock":
        return await unblock_driver(ctx, cid, arg, chat, mid)
    elif act == "amsg":
        d = await get_driver_row(ctx, arg)
        if not d:
            return _("driver_not_found")
        await set_state(ctx, cid, {"step": "adm_msg", "driverId": int(d["chat_id"])})
        await ctx.tg.send(cid, _("msg_ask", name=esc(d["name"])), kb([[_("btn_cancel")]]))
    elif act == "abc":
        if arg not in BC_TARGETS:
            return ""
        await set_state(ctx, cid, {"step": "adm_bc", "target": arg})
        n = len(await bc_recipients(ctx, arg))
        await ctx.tg.send(cid, _("bc_ask", target=_("bct_" + arg), n=n), kb([[_("btn_cancel")]]))
    elif act == "abccancel":
        await clear_state(ctx, cid)
        await edit(chat, mid, _("bc_cancelled"))
        await home_menu(ctx, cid)
    elif act == "abcsend":
        st = await get_state(ctx, cid)
        if not st or st.get("step") != "adm_bc_confirm":
            return _("stale")
        await clear_state(ctx, cid)
        if await ctx.db.fetchval("SELECT COUNT(*) FROM broadcasts WHERE status='running'"):
            await ctx.tg.send(cid, _("bc_busy"))
            return ""
        admin = await get_user(ctx, cid) or {}
        await insert_row(ctx, "broadcasts", {"time": now(), "admin_id": int(cid), "admin": admin.get("name") or "",
                                             "target": st["target"], "text": st.get("text") or "",
                                             "photo": st.get("photo"), "status": "running"})
        await edit(chat, mid, _("bc_sending", target=_("bct_" + st["target"])))
        await home_menu(ctx, cid, _("bc_started"))
        await process_broadcasts(ctx)
    elif act == "atar":
        await edit(chat, mid, *(await tariffs_view(ctx, cid)))
    elif act == "atare":
        card = await tariff_card(ctx, cid, arg)
        if not card:
            return _("tariff_not_found")
        await edit(chat, mid, *card)
    elif act == "atarf":
        if extra not in TARIFF_FIELDS or not (await tariffs(ctx)).get(arg):
            return ""
        await set_state(ctx, cid, {"step": "adm_tar_field", "key": arg, "field": extra})
        await ctx.tg.send(cid, _("tariff_ask_" + extra), kb([[_("btn_cancel")]]))
    elif act == "atart":
        t = (await tariffs(ctx)).get(arg)
        if not t:
            return _("tariff_not_found")
        await update_row(ctx, "tariffs", "key", arg, {"active": not t["active"]})
        await edit(chat, mid, *(await tariff_card(ctx, cid, arg)))
    elif act == "atarnew":
        await set_state(ctx, cid, {"step": "adm_tar_new", "field": "key"})
        await ctx.tg.send(cid, _("tariff_ask_key"), kb([[_("btn_cancel")]]))
    elif act == "aadm":
        await edit(chat, mid, *(await admins_view(ctx, cid)))
    elif act == "aaddadm":
        await set_state(ctx, cid, {"step": "adm_add_admin"})
        await ctx.tg.send(cid, _("adm_add_ask"), kb([[contact_btn_user(_("btn_pick_user"))], [_("btn_cancel")]]))
    elif act == "adeladm":
        if not arg.lstrip("-").isdigit():
            return ""
        n = await ctx.db.execute("DELETE FROM admins WHERE chat_id=$1", int(arg))
        await ctx.load_admins()
        if n:
            __ = await tr(ctx, int(arg))
            await home_menu(ctx, int(arg), __("you_not_admin"))
        await edit(chat, mid, *(await admins_view(ctx, cid)))
        return _("deleted") if n else ""
    elif act == "abkv":
        await edit(chat, mid, *(await backup_view(ctx, cid)))
    elif act == "abkp":
        ok = await send_backup(ctx, [cid], "bk_manual")
        return _("bk_sent") if ok else _("bk_failed")
    elif act == "arst":
        await set_state(ctx, cid, {"step": "adm_restore"})
        await ctx.tg.send(cid, _("rs_ask"), kb([[_("btn_cancel")]]))
    elif act == "arstno":
        await clear_state(ctx, cid)
        await edit(chat, mid, _("rs_cancelled"))
        await home_menu(ctx, cid)
    elif act == "arstok":
        return await restore_confirmed(ctx, cid, chat, mid)
    elif act == "aimp":
        await set_state(ctx, cid, {"step": "adm_import", "done": {}})
        await ctx.tg.send(cid, _("imp_ask"), kb([[_("btn_cancel")]]))
    elif act == "aimpdone":
        await clear_state(ctx, cid)
        await home_menu(ctx, cid, _("imp_finished"))
    elif act == "aplc":
        await edit(chat, mid, *(await places_view(ctx, cid)))
    elif act == "aplcadd":
        await set_state(ctx, cid, {"step": "adm_plc_name"})
        await ctx.tg.send(cid, _("place_ask_name"), kb([[_("btn_cancel")]]))
    elif act == "aplcdel":
        n = await ctx.db.execute("DELETE FROM places WHERE id=$1", int(arg)) if arg.isdigit() else 0
        await edit(chat, mid, *(await places_view(ctx, cid)))
        return _("deleted") if n else ""
    return ""
