"""Telegram Bot API-ի բարակ հաճախորդ և ստեղնաշարերի օգնականներ։"""
from __future__ import annotations

import asyncio
import html
import logging
from typing import Any

log = logging.getLogger("taximaxi.tg")


class TG:
    def __init__(self, token: str):
        import httpx  # արտադրությունում

        self.base = f"https://api.telegram.org/bot{token}/"
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0))

    async def close(self) -> None:
        await self.client.aclose()

    async def call(self, method: str, **payload: Any) -> dict:
        payload = {k: v for k, v in payload.items() if v is not None}
        for attempt in range(3):
            try:
                r = await self.client.post(self.base + method, json=payload)
                data = r.json()
            except Exception as e:  # ցանցային սխալ
                log.warning("TG %s error: %s", method, e)
                data = {"ok": False, "description": str(e)}
                await asyncio.sleep(1 + attempt)
                continue
            if not data.get("ok") and data.get("error_code") == 429:   # չափից շատ հարցումներ
                wait = (data.get("parameters") or {}).get("retry_after", 1)
                await asyncio.sleep(min(int(wait), 30) + 0.5)
                continue
            if not data.get("ok"):
                log.info("TG %s: %s", method, data.get("description"))
            return data
        return data

    async def send_document(self, chat_id: int, filename: str, data: bytes, caption: str = "") -> dict:
        try:
            r = await self.client.post(self.base + "sendDocument",
                                       data={"chat_id": str(chat_id), "caption": caption[:1024], "parse_mode": "HTML"},
                                       files={"document": (filename, data, "application/gzip")})
            return r.json()
        except Exception as e:
            log.warning("sendDocument error: %s", e)
            return {"ok": False, "description": str(e)}

    async def download(self, file_id: str, max_bytes: int = 20 * 1024 * 1024) -> bytes | None:
        """Telegram-ից ֆայլի ներբեռնում (բոտերի համար՝ մինչև 20 ՄԲ)։"""
        r = await self.call("getFile", file_id=file_id)
        path = (r.get("result") or {}).get("file_path")
        if not path:
            return None
        resp = await self.client.get(self.base.replace("/bot", "/file/bot") + path)
        if resp.status_code != 200 or len(resp.content) > max_bytes:
            return None
        return resp.content

    # --- հաճախ օգտագործվող կանչեր ---
    async def send(self, chat_id: int, text: str, markup: dict | None = None, html_mode: bool = True) -> dict:
        return await self.call("sendMessage", chat_id=chat_id, text=text, reply_markup=markup,
                               parse_mode="HTML" if html_mode else None, disable_web_page_preview=True)

    async def edit(self, chat_id: int, message_id: int, text: str, markup: dict | None = None) -> dict:
        return await self.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text,
                               reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)

    async def answer(self, callback_id: str, text: str = "") -> dict:
        return await self.call("answerCallbackQuery", callback_query_id=callback_id, text=text or None)


def esc(s: Any) -> str:
    return html.escape("" if s is None else str(s), quote=False)


# Կոճակների գույներ (Bot API 9.4, «style»)։ Հին Telegram հավելվածներում կոճակները կլինեն սովորական։
SUCCESS, DANGER, PRIMARY = "success", "danger", "primary"
_INLINE_STYLE = [
    (("accept:", "finish:", "confirm", "dapprove:", "aunblock:", "abcsend", "favadd", "aplcadd", "aaddadm",
      "atarnew", "aimpdone", "favsave:"), SUCCESS),
    (("dcancel:", "pcancel:", "new_cancel", "abccancel", "dreject:", "ablock:", "favdel:", "aplcdel:", "adeladm:"), DANGER),
    (("arrived:", "start:"), PRIMARY),
]
_REPLY_STYLE = {"order": PRIMARY, "pcancel": DANGER, "cancel": DANGER, "online": SUCCESS, "offline": DANGER,
                "admin": PRIMARY}


def btn(text: str, data: str, style: str | None = None) -> dict:
    b = {"text": text, "callback_data": data}
    if style is None:
        style = next((st for prefixes, st in _INLINE_STYLE if data.startswith(prefixes)), None)
    if style:
        b["style"] = style
    return b


def inline(rows: list[list[dict]]) -> dict:
    return {"inline_keyboard": [r for r in rows if r]}


def _reply_button(b):
    if isinstance(b, dict):
        return b
    from .texts import button_action
    style = _REPLY_STYLE.get(button_action(b) or "")
    return {"text": b, "style": style} if style else b


def kb(rows: list[list]) -> dict:
    return {"keyboard": [[_reply_button(b) for b in r] for r in rows], "resize_keyboard": True}


def loc_btn(text: str) -> dict:
    return {"text": text, "request_location": True, "style": PRIMARY}


def contact_btn(text: str) -> dict:
    return {"text": text, "request_contact": True, "style": PRIMARY}
