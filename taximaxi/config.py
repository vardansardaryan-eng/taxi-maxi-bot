"""Կարգավորումներ՝ միջավայրի փոփոխականներից (environment variables)։

Գաղտնի արժեքները (տոկեն, բազայի հասցե, API key) կոդում չեն գրվում.
Render/Railway-ում դրանք լրացվում են Environment բաժնում, իսկ տեղում՝ .env ֆայլում։
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field


def _ids(v: str | None) -> list[int]:
    return [int(x) for x in (v or "").replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()]


def _bool(v: str | None, default: bool) -> bool:
    if v is None or v == "":
        return default
    return v.strip().lower() in ("1", "true", "yes", "on", "այո")


def _load_dotenv(path: str = ".env") -> None:
    """Պարզ .env ընթերցում (առանց լրացուցիչ գրադարանի)։ Արդեն սահմանված փոփոխականները չի փոխում։"""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


@dataclass
class Config:
    bot_token: str
    database_url: str
    public_url: str = ""                 # https://taxi-maxi.onrender.com
    webhook_secret: str = ""
    admin_ids: list[int] = field(default_factory=list)      # սուպերադմիններ (Render-ի ADMIN_IDS)
    driver_code: str = "2468"
    google_maps_key: str = ""
    bot_name: str = "TaxiMaxi"
    city_hint: str = "Երևան"
    tz: str = "Asia/Yerevan"
    cur: str = "֏"
    default_driver_tariffs: str = "econom"
    driver_photos: bool = True
    max_favs: int = 6
    daily_backup: bool = True          # ամեն օր backup սուպերադմիններին
    backup_hour: int = 3               # տեղական ժամով

    # Մոտակա վարորդների որոնում ալիքներով՝ (շառավիղ կմ, առավելագույն վարորդներ)
    waves: tuple = ((3, 3), (7, 5), (15, 10))
    wave_sec: int = 45
    fallback_all: bool = True
    loc_max_min: int = 30
    order_timeout_min: int = 20

    # Մեքենայի հետևում քարտեզի վրա
    track_throttle_sec: int = 20
    speed_kmh: float = 25.0
    road_factor: float = 1.3
    live_period: int = 3 * 3600
    near_km: float = 0.15

    @classmethod
    def from_env(cls) -> "Config":
        _load_dotenv()
        e = os.environ.get
        token = e("BOT_TOKEN", "")
        if not token:
            raise RuntimeError("BOT_TOKEN փոփոխականը սահմանված չէ")
        db = e("DATABASE_URL", "")
        if not db:
            raise RuntimeError("DATABASE_URL փոփոխականը սահմանված չէ")
        public = (e("PUBLIC_URL") or e("RENDER_EXTERNAL_URL") or
                  (("https://" + e("RAILWAY_PUBLIC_DOMAIN")) if e("RAILWAY_PUBLIC_DOMAIN") else "")).rstrip("/")
        secret = e("WEBHOOK_SECRET") or token
        # Telegram-ը թույլ է տալիս միայն A-Z a-z 0-9 _ - (մինչև 256 նիշ)։ Render-ի generateValue-ը կարող է
        # պարունակել «+ / =», ուստի այլ նիշերի դեպքում օգտագործում ենք դրա hash-ը։
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", secret) or secret == token:
            secret = hashlib.sha256(secret.encode()).hexdigest()[:48]
        return cls(
            bot_token=token,
            database_url=db,
            public_url=public,
            webhook_secret=secret,
            admin_ids=_ids(e("ADMIN_IDS")),
            driver_code=e("DRIVER_CODE", "2468") or "2468",
            google_maps_key=e("GOOGLE_MAPS_API_KEY", ""),
            bot_name=e("BOT_NAME", "TaxiMaxi") or "TaxiMaxi",
            city_hint=e("CITY_HINT", "Երևան") or "Երևան",
            tz=e("TZ_NAME", "Asia/Yerevan") or "Asia/Yerevan",
            default_driver_tariffs=e("DEFAULT_DRIVER_TARIFFS", "econom") or "econom",
            driver_photos=_bool(e("DRIVER_PHOTOS"), True),
            max_favs=int(e("MAX_FAVS", "6") or 6),
            daily_backup=_bool(e("DAILY_BACKUP"), True),
            backup_hour=int(e("BACKUP_HOUR", "3") or 3),
            wave_sec=int(e("WAVE_SEC", "45") or 45),
            order_timeout_min=int(e("ORDER_TIMEOUT_MIN", "20") or 20),
        )
