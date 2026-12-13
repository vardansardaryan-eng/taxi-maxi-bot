"""Վեբ սերվեր (Telegram webhook) և ֆոնային ցիկլ։

Գործարկում՝  uvicorn taximaxi.app:app --host 0.0.0.0 --port $PORT
Տեղական փորձարկում առանց հանրային URL-ի՝  python -m taximaxi polling
"""
from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
from datetime import timedelta

from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

from .admin import daily_backup, process_broadcasts
from .common import Ctx, log_error, now
from .config import Config
from .db import make_database
from .dispatch import escalate_orders, seed_tariffs
from .geo import Maps
from .router import handle_update
from .tg import TG

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("taximaxi.app")
# httpx-ը INFO մակարդակում գրում է հարցման ամբողջ URL-ը, որի մեջ Telegram-ի տոկենն է։ Թաքցնում ենք։
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

ALLOWED_UPDATES = ["message", "edited_message", "callback_query"]
_tasks: set[asyncio.Task] = set()


async def build_ctx(cfg: Config) -> Ctx:
    import httpx

    db = make_database(cfg.database_url)
    await db.connect()
    await db.migrate()
    tg = TG(cfg.bot_token)
    maps = Maps(cfg.google_maps_key, httpx.AsyncClient(timeout=15))
    ctx = Ctx(cfg=cfg, db=db, tg=tg, maps=maps)
    await seed_tariffs(ctx)
    await ctx.load_admins()
    return ctx


async def ensure_webhook(ctx: Ctx) -> None:
    """Տեղադրում է webhook-ը, եթե այն բացակայում է կամ այլ հասցե ունի (օր.՝ հին բոտը փոխել է)։"""
    cfg = ctx.cfg
    if not cfg.public_url:
        log.warning("PUBLIC_URL չկա․ webhook-ը չի տեղադրվել")
        return
    want = cfg.public_url + "/webhook"
    info = (await ctx.tg.call("getWebhookInfo")).get("result") or {}
    if info.get("url") == want:
        return
    r = await ctx.tg.call("setWebhook", url=want, secret_token=cfg.webhook_secret,
                          allowed_updates=ALLOWED_UPDATES, drop_pending_updates=False)
    if r.get("ok"):
        log.info("Webhook set → %s", want)
    else:
        await log_error(ctx, f"setWebhook failed: {r.get('description')}", want)


async def background_loop(ctx: Ctx, webhook: bool = True) -> None:
    """Ամեն 15 վրկ՝ որոնման ալիքներ, ժամկետանց պատվերներ, ծանուցումներ, մաքրում։"""
    last_cleanup = now()
    last_hook_check = now()
    while True:
        try:
            if webhook and now() - last_hook_check > timedelta(minutes=5):
                await ensure_webhook(ctx)
                last_hook_check = now()
            await escalate_orders(ctx)
            await process_broadcasts(ctx, budget_sec=10)
            await daily_backup(ctx)
            if now() - last_cleanup > timedelta(hours=6):
                await ctx.db.execute("DELETE FROM updates WHERE time < $1", now() - timedelta(days=2))
                await ctx.db.execute("DELETE FROM states WHERE updated < $1", now() - timedelta(days=7))
                last_cleanup = now()
        except Exception as e:
            await log_error(ctx, e, "background_loop")
        await asyncio.sleep(15)


def _spawn(coro) -> None:
    t = asyncio.create_task(coro)
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)


def create_app() -> Starlette:
    cfg = Config.from_env()
    state: dict = {}

    async def webhook(request: Request) -> Response:
        secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(secret, cfg.webhook_secret):
            return Response(status_code=403)
        try:
            update = await request.json()
        except Exception:
            return Response(status_code=400)
        _spawn(handle_update(state["ctx"], update))       # պատասխանում ենք անմիջապես, մշակում՝ ֆոնում
        return Response(status_code=200)

    dashboard_html = (Path(__file__).parent / "static" / "dashboard.html").read_text(encoding="utf-8")

    async def mini_app(_: Request) -> Response:
        return HTMLResponse(dashboard_html, headers={"Cache-Control": "no-cache"})

    async def api_dashboard(request: Request) -> Response:
        from .webapp import dashboard_data, validate_init_data
        user = validate_init_data(request.headers.get("X-Init-Data", ""), cfg.bot_token)
        if not user:
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        ctx = state["ctx"]
        if not ctx.is_admin(int(user["id"])):
            return JSONResponse({"error": "forbidden"}, status_code=403)
        try:
            data = await dashboard_data(ctx, int(user["id"]), request.query_params.get("from"), request.query_params.get("to"))
        except Exception as e:
            await log_error(ctx, e, "api_dashboard")
            return JSONResponse({"error": "server"}, status_code=500)
        return JSONResponse(json.loads(json.dumps(data, default=str)))

    async def health(_: Request) -> Response:
        return PlainTextResponse(f"🚕 {cfg.bot_name} bot is running")

    async def info(_: Request) -> Response:
        r = await state["ctx"].tg.call("getWebhookInfo")
        res = r.get("result") or {}
        out = {k: res.get(k) for k in ("url", "pending_update_count", "last_error_date", "last_error_message")}
        out["expected_url"] = (cfg.public_url + "/webhook") if cfg.public_url else None
        errors = await state["ctx"].db.fetch("SELECT time, error FROM logs ORDER BY id DESC LIMIT 3")
        out["recent_errors"] = [f"{e['time']}: {str(e['error'])[:300]}" for e in errors]
        return JSONResponse(out)

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette):
        ctx = await build_ctx(cfg)
        state["ctx"] = ctx
        await ensure_webhook(ctx)
        loop = asyncio.create_task(background_loop(ctx))
        try:
            yield
        finally:
            loop.cancel()
            await ctx.tg.close()
            await ctx.db.close()

    return Starlette(routes=[
        Route("/", health),
        Route("/health", health),
        Route("/webhook-info", info),
        Route("/webhook", webhook, methods=["POST"]),
        Route("/app", mini_app),
        Route("/api/dashboard", api_dashboard),
    ], lifespan=lifespan)


async def run_polling() -> None:
    """Տեղական ռեժիմ՝ առանց հանրային URL-ի (getUpdates)։"""
    cfg = Config.from_env()
    ctx = await build_ctx(cfg)
    await ctx.tg.call("deleteWebhook")
    asyncio.create_task(background_loop(ctx, webhook=False))
    log.info("Polling started. Ctrl+C to stop.")
    offset = None
    while True:
        r = await ctx.tg.call("getUpdates", offset=offset, timeout=25, allowed_updates=ALLOWED_UPDATES)
        for upd in r.get("result") or []:
            offset = upd["update_id"] + 1
            _spawn(handle_update(ctx, upd))
        if not r.get("ok"):
            await asyncio.sleep(3)


def __getattr__(name: str):
    # «uvicorn taximaxi.app:app»՝ app-ը ստեղծվում է միայն պահանջելիս (թեստերում Config պետք չէ)
    if name == "app":
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
