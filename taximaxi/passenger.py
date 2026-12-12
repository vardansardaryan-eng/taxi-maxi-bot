"""Ուղևոր՝ պատվերի քայլեր, հասցեներ, սիրելի հասցեներ, չեղարկում, պատմություն։"""
from __future__ import annotations

from .common import (Ctx, active_order_of_passenger, clear_state, get_order, get_user, insert_row, now,
                     passenger_menu, set_state, tr, update_row)
from .dispatch import calc_price, dispatch_order, tariffs, tname
from .geo import coords_from_text, is_maps_link, norm_name, short_addr, city_in, with_city
from .tg import btn, contact_btn, esc, inline, kb, loc_btn

PICK_STEP = {"from": "ord_from_pick", "to": "ord_to_pick", "fav": "fav_pick"}
INPUT_STEP = {"from": "ord_from", "to": "ord_to", "fav": "fav_addr"}


# ---------- Պատվերի սկիզբ ----------
async def start_order(ctx: Ctx, cid: int) -> None:
    _ = await tr(ctx, cid)
    if await active_order_of_passenger(ctx, cid):
        return await passenger_menu(ctx, cid, _("have_active"))
    u = await get_user(ctx, cid)
    if not u or not u.get("phone"):
        await set_state(ctx, cid, {"step": "ord_phone"})
        return await ctx.tg.send(cid, _("ask_phone"), kb([[contact_btn(_("btn_share_phone"))], [_("btn_cancel")]]))
    await ask_from(ctx, cid)


async def ask_from(ctx: Ctx, cid: int) -> None:
    _ = await tr(ctx, cid)
    await set_state(ctx, cid, {"step": "ord_from"})
    await ctx.tg.send(cid, _("ask_from"), await addr_kb(ctx, cid, True))


async def get_favs(ctx: Ctx, cid: int) -> list[dict]:
    return await ctx.db.fetch("SELECT * FROM favorites WHERE chat_id=$1 ORDER BY id", int(cid))


async def addr_kb(ctx: Ctx, cid: int, with_location: bool) -> dict:
    _ = await tr(ctx, cid)
    rows: list[list] = []
    if with_location:
        rows.append([loc_btn(_("btn_share_loc"))])
    favs = await get_favs(ctx, cid)
    for i in range(0, len(favs), 2):
        rows.append(["⭐ " + f["name"] for f in favs[i:i + 2]])
    rows.append([_("btn_cancel")])
    return kb(rows)


# ---------- Անվանված վայրեր (places) ----------
async def find_local_places(ctx: Ctx, q: str) -> list[dict]:
    nq = norm_name(q)
    tokens = [t for t in nq.split(" ") if len(t) >= 2]
    if not tokens:
        return []
    scored = []
    for r in await ctx.db.fetch("SELECT * FROM places WHERE active=$1 AND lat IS NOT NULL", True):
        names = [norm_name(x) for x in [r["name"]] + str(r.get("aliases") or "").split(",") if norm_name(x)]
        hay = " " + " ".join(names) + " "
        score = 0
        if nq in names:
            score = 100
        elif any(n.startswith(nq) for n in names):
            score = 80
        elif all(t in hay for t in tokens):
            score = 60
        else:
            hit = sum(1 for t in tokens if len(t) >= 3 and t in hay)
            if hit and hit >= -(-len(tokens) // 2):
                score = 20 + hit
        if score:
            scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    return [{"label": "📌 " + r["name"] + (" — " + short_addr(r["address"]) if r.get("address") else ""),
             "lat": r["lat"], "lng": r["lng"], "local": True} for _, r in scored[:5]]


# ---------- Հասցեի մուտք ----------
async def handle_addr_input(ctx: Ctx, m: dict, st: dict, which: str) -> None:
    cid = m["chat"]["id"]
    _ = await tr(ctx, cid)
    text = (m.get("text") or "").strip()
    loc = m.get("location") or (m.get("venue") or {}).get("location")
    if loc:
        lat, lng = loc["latitude"], loc["longitude"]
        label = (await ctx.maps.reverse_label(lat, lng, _.lang) or _("my_location")) if which == "fav" else _("sent_location")
        return await apply_place(ctx, cid, st, which, {"label": label, "lat": lat, "lng": lng})
    if not text:
        return await ctx.tg.send(cid, _("addr_need_text"))

    if which != "fav" and text.startswith("⭐ "):
        f = next((x for x in await get_favs(ctx, cid) if "⭐ " + x["name"] == text), None)
        if f:
            return await apply_place(ctx, cid, st, which,
                                     {"label": f"⭐ {f['name']} — {f['address']}", "lat": f["lat"], "lng": f["lng"]})

    c = coords_from_text(text) or (await ctx.maps.resolve_link(text) if is_maps_link(text) else None)
    if c:
        label = await ctx.maps.reverse_label(c[0], c[1], _.lang) or f"📍 {c[0]:.5f}, {c[1]:.5f}"
        return await apply_place(ctx, cid, st, which, {"label": label, "lat": c[0], "lng": c[1]})

    raw = text
    if which == "to" and st.get("fromCity") and not city_in(text):    # «Տիգրան Մեծ 65» → «Տիգրան Մեծ 65, Վանաձոր»
        raw = f"{text}, {st['fromCity']}"
    near = {"city": st.get("fromCity", ""), "lat": st.get("fromLat"), "lng": st.get("fromLng")} if which == "to" else {}
    places = (await find_local_places(ctx, text) +
              await ctx.maps.find_places(text, near, ctx.cfg.city_hint, _.lang))[:6]
    if not places:
        if ctx.maps.enabled:
            await ctx.tg.send(cid, _("addr_not_found"))
        return await apply_place(ctx, cid, st, which, {"label": raw})
    st.update(step=PICK_STEP[which], raw=raw, cands=places)
    await set_state(ctx, cid, st)
    rows = [[btn(("" if p.get("local") else "📍 ") + p["label"], f"addr:{i}")] for i, p in enumerate(places)]
    rows.append([btn(_("btn_keep_raw"), "addr:raw")])
    rows.append([btn(_("btn_retry_addr"), "addr:retry")])
    await ctx.tg.send(cid, _("pick_addr", q=esc(text)), inline(rows))


async def apply_place(ctx: Ctx, cid: int, st: dict, which: str, p: dict) -> None:
    st.pop("cands", None)
    st.pop("raw", None)
    _ = await tr(ctx, cid)
    if which == "fav":
        return await save_fav(ctx, cid, st, p)
    if which == "from":
        st.update(fromText=p["label"], fromLat=p.get("lat"), fromLng=p.get("lng"), step="ord_to")
        city = ""
        if p.get("lat") is not None:
            city = await ctx.maps.city_at(p["lat"], p["lng"])
        st["fromCity"] = city or city_in(p["label"])
        await set_state(ctx, cid, st)
        return await ctx.tg.send(cid, _("ask_to"), await addr_kb(ctx, cid, False))
    st.update(toText=p["label"], toLat=p.get("lat"), toLng=p.get("lng"))
    await show_tariffs(ctx, cid, st)


async def show_tariffs(ctx: Ctx, cid: int, st: dict) -> None:
    _ = await tr(ctx, cid)
    city_hint = ctx.cfg.city_hint
    if st.get("fromLat") is None:
        g = await ctx.maps.geocode(with_city(st["fromText"], default_city=city_hint))
        if g:
            st["fromLat"], st["fromLng"] = g
    if st.get("toLat") is None:
        g = await ctx.maps.geocode(with_city(st["toText"], st.get("fromCity", ""), city_hint))
        if g:
            st["toLat"], st["toLng"] = g
    a = (st["fromLat"], st["fromLng"]) if st.get("fromLat") is not None else with_city(st["fromText"], default_city=city_hint)
    b = (st["toLat"], st["toLng"]) if st.get("toLat") is not None else with_city(st["toText"], st.get("fromCity", ""), city_hint)
    st["km"] = await ctx.maps.route_km(a, b, ctx.cfg.road_factor)
    st["step"] = "ord_tariff"
    await set_state(ctx, cid, st)
    km = f"\n🛣 ~{st['km']:.1f} {_('km')}" if st.get("km") else ""
    await ctx.tg.send(cid, f"📍 {esc(st['fromText'])}\n🏁 {esc(st['toText'])}{km}", kb([[_("btn_cancel")]]))
    tmap = await tariffs(ctx)
    keys = [k for k, t in tmap.items() if t["active"]]
    if not keys:
        await clear_state(ctx, cid)
        return await passenger_menu(ctx, cid, _("no_tariffs"))
    rows = []
    for k in keys:
        p = calc_price(tmap[k], st.get("km"))
        rows.append([btn(f"{tname(tmap[k], _.lang, k)} — " + (f"~{p} {ctx.cfg.cur}" if p else _("meter")), f"tariff:{k}")])
    rows.append([btn(_("btn_cancel"), "new_cancel")])
    await ctx.tg.send(cid, _("choose_tariff"), inline(rows))


async def draft_summary(ctx: Ctx, cid: int, st: dict) -> str:
    _ = await tr(ctx, cid)
    tmap = await tariffs(ctx)
    s = (_("your_order") + f"\n\n📍 {esc(st['fromText'])}\n🏁 {esc(st['toText'])}\n"
         f"{esc(tname(tmap.get(st['tariff']), _.lang, st['tariff']))}")
    if st.get("km"):
        s += f"\n🛣 ~{st['km']:.1f} {_('km')}"
    s += "\n💵 " + (f"~{st['price']} {ctx.cfg.cur}" if st.get("price") else _("by_meter"))
    return s


async def create_order(ctx: Ctx, cid: int, st: dict) -> dict:
    u = await get_user(ctx, cid) or {}
    data = {
        "created": now(), "passenger_id": int(cid), "passenger_name": u.get("name") or "",
        "passenger_phone": u.get("phone") or "", "from_text": st["fromText"], "from_lat": st.get("fromLat"),
        "from_lng": st.get("fromLng"), "to_text": st["toText"], "to_lat": st.get("toLat"), "to_lng": st.get("toLng"),
        "tariff": st["tariff"], "km": round(st["km"], 1) if st.get("km") else None, "price": st.get("price"),
        "status": "new", "wave": 0, "notified": "",
    }
    oid = await insert_row(ctx, "orders", data, returning="id")
    return await get_order(ctx, oid)


async def confirm_order(ctx: Ctx, cid: int, chat: int, mid: int) -> str:
    from .common import get_state
    _ = await tr(ctx, cid)
    st = await get_state(ctx, cid)
    if not st or st.get("step") != "ord_confirm":
        return _("stale")
    if await active_order_of_passenger(ctx, cid):
        return _("have_active")
    o = await create_order(ctx, cid, st)
    await clear_state(ctx, cid)
    await ctx.tg.edit(chat, mid, await draft_summary(ctx, cid, st) + "\n\n" + _("order_searching", id=o["id"]),
                      inline([[btn(_("btn_cancel_order"), f"pcancel:{o['id']}")]]))
    await passenger_menu(ctx, cid, _("order_accepted"))
    n = await dispatch_order(ctx, o)
    if not n:
        tmap = await tariffs(ctx)
        await ctx.tg.send(cid, _("no_free_driver", tariff=esc(tname(tmap.get(o["tariff"]), _.lang, o["tariff"]))))
    for a in ctx.all_admins():
        __ = await tr(ctx, a)
        await ctx.tg.send(a, __("admin_new_order", id=o["id"], frm=esc(o["from_text"]), to=esc(o["to_text"])))
    return ""


# ---------- Չեղարկում ----------
async def ask_passenger_cancel(ctx: Ctx, cid: int) -> None:
    _ = await tr(ctx, cid)
    o = await active_order_of_passenger(ctx, cid)
    if not o:
        return await passenger_menu(ctx, cid, _("no_active"))
    if o["status"] == "in_progress":
        return await ctx.tg.send(cid, _("cant_cancel_started"))
    text = _("ask_cancel", id=o["id"], frm=esc(o["from_text"]), to=esc(o["to_text"]))
    if o["status"] == "accepted":
        text += "\n\n" + _("driver_on_way_warn")
    await ctx.tg.send(cid, text, inline([[btn(_("btn_yes_cancel"), f"pcancel:{o['id']}"), btn(_("btn_no"), "keep")]]))


async def passenger_cancel(ctx: Ctx, cid: int, oid: str, chat: int, mid: int) -> str:
    from .dispatch import stop_tracking
    from .driver import driver_menu_for
    _ = await tr(ctx, cid)
    o = await get_order(ctx, oid)
    if not o or int(o["passenger_id"]) != int(cid):
        return _("order_not_found")
    n = await ctx.db.execute("UPDATE orders SET status='cancelled' WHERE id=$1 AND status IN ('new','accepted')", o["id"])
    if not n:
        return _("cant_cancel_now")
    await stop_tracking(ctx, o, remove=True)
    await ctx.tg.edit(chat, mid, _("order_cancelled", id=o["id"]))
    await passenger_menu(ctx, cid, _("order_cancelled_menu"))
    if o.get("driver_id"):
        await driver_menu_for(ctx, o["driver_id"], "pax_cancelled", id=o["id"])
    return _("cancelled")


# ---------- Պատմություն, սակագներ ----------
async def show_my_orders(ctx: Ctx, cid: int) -> None:
    _ = await tr(ctx, cid)
    rows = await ctx.db.fetch("SELECT * FROM orders WHERE passenger_id=$1 ORDER BY id DESC LIMIT 5", int(cid))
    if not rows:
        return await ctx.tg.send(cid, _("no_orders"))
    lines = []
    for o in rows:
        price = f" • {o['price']} {ctx.cfg.cur}" if o.get("price") else ""
        lines.append(f"#{o['id']} • {ctx.fmt(o['created'], '%d.%m %H:%M')}\n{esc(o['from_text'])} → "
                     f"{esc(o['to_text'])}\n{_('st_' + o['status'])}{price}")
    await ctx.tg.send(cid, _("last_orders") + "\n\n" + "\n\n".join(lines))


async def show_prices(ctx: Ctx, cid: int) -> None:
    _ = await tr(ctx, cid)
    cur = ctx.cfg.cur
    lines = [f"{esc(tname(t, _.lang, k))}\n   " + _("price_line", base=t["base"], km=t["per_km"], min=t["min_price"], cur=cur)
             for k, t in (await tariffs(ctx)).items() if t["active"]]
    await ctx.tg.send(cid, _("prices_title") + "\n\n" + "\n\n".join(lines))


# ---------- Սիրելի հասցեներ ----------
async def fav_list(ctx: Ctx, cid: int) -> tuple[str, dict]:
    _ = await tr(ctx, cid)
    favs = await get_favs(ctx, cid)
    rows = [[btn(_("btn_fav_delete", name=f["name"]), f"favdel:{f['id']}")] for f in favs]
    if len(favs) < ctx.cfg.max_favs:
        rows.append([btn(_("btn_fav_add"), "favadd")])
    if favs:
        text = _("favs_title") + "\n\n" + "\n".join(f"⭐ <b>{esc(f['name'])}</b> — {esc(f['address'])}" for f in favs) \
            + "\n\n" + _("favs_hint")
    else:
        text = _("favs_empty")
    return text, inline(rows)


async def show_favs(ctx: Ctx, cid: int) -> None:
    text, markup = await fav_list(ctx, cid)
    await ctx.tg.send(cid, text, markup)


async def ask_fav_name(ctx: Ctx, cid: int, prefill: dict | None = None) -> None:
    _ = await tr(ctx, cid)
    if len(await get_favs(ctx, cid)) >= ctx.cfg.max_favs:
        return await ctx.tg.send(cid, _("favs_limit", n=ctx.cfg.max_favs))
    await set_state(ctx, cid, {"step": "fav_name", "prefill": prefill})
    head = f"⭐ {esc(prefill['label'])}\n\n" if prefill else ""
    await ctx.tg.send(cid, head + _("fav_ask_name"), kb([[_("fav_home"), _("fav_work")], [_("btn_cancel")]]))


async def save_fav(ctx: Ctx, cid: int, st: dict, p: dict) -> None:
    _ = await tr(ctx, cid)
    await clear_state(ctx, cid)
    await insert_row(ctx, "favorites", {"chat_id": int(cid), "name": st["favName"], "address": p["label"],
                                        "lat": p.get("lat"), "lng": p.get("lng"), "created": now()})
    await passenger_menu(ctx, cid, _("fav_saved", name=esc(st["favName"]), addr=esc(p["label"])))


async def fav_name_step(ctx: Ctx, cid: int, st: dict, text: str) -> None:
    _ = await tr(ctx, cid)
    if not text:
        return await ctx.tg.send(cid, _("need_text"))
    if len(text) > 20:
        return await ctx.tg.send(cid, _("fav_name_long"))
    if any(f["name"] == text for f in await get_favs(ctx, cid)):
        return await ctx.tg.send(cid, _("fav_name_exists"))
    st["favName"] = text
    if st.get("prefill"):
        return await save_fav(ctx, cid, st, st["prefill"])
    st["step"] = "fav_addr"
    await set_state(ctx, cid, st)
    await ctx.tg.send(cid, _("fav_ask_addr"), kb([[loc_btn(_("btn_share_loc"))], [_("btn_cancel")]]))


async def save_phone(ctx: Ctx, cid: int, phone: str) -> None:
    await update_row(ctx, "users", "chat_id", int(cid), {"phone": phone})

