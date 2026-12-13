"""Backup և վերականգնում։

Backup-ը բոլոր կարևոր աղյուսակների պատճենն է՝ մեկ .json.gz ֆայլով, որը բոտն ուղարկում է սուպերադմինին Telegram-ում։
Այսպես պատճենը պահվում է բազայից դուրս. եթե բազան կորի (օր.՝ Render-ի անվճար բազայի ժամկետը լրանա),
տվյալները կարելի է վերականգնել նոր բազայում՝ ֆայլը բոտին ուղարկելով։
"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime, timezone

from . import __version__

# Վերականգնման հերթականությունը կարևոր չէ (արտաքին բանալիներ չկան), բայց պահում ենք տրամաբանականը
TABLES = ("tariffs", "users", "drivers", "admins", "places", "favorites", "orders", "broadcasts")
IDENTITY_TABLES = ("orders", "favorites", "places", "broadcasts")
FORMAT = "taximaxi-backup"


def _is_time_col(col: str) -> bool:
    return col in ("created", "time", "loc_at", "last_dispatch") or col.endswith("_at")


def _encode(v):
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).isoformat()
    if isinstance(v, date):
        return v.isoformat()
    return v


def _decode(col: str, v):
    if v is None or not _is_time_col(col) or isinstance(v, datetime):
        return v
    try:
        d = datetime.fromisoformat(str(v))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


async def create_backup(db) -> tuple[bytes, dict]:
    """Վերադարձնում է (gzip ֆայլի բայթերը, քանակները ըստ աղյուսակի)։"""
    tables, counts = {}, {}
    for t in TABLES:
        rows = await db.fetch(f"SELECT * FROM {t}")
        tables[t] = [{k: _encode(v) for k, v in r.items()} for r in rows]
        counts[t] = len(rows)
    payload = {"format": FORMAT, "version": __version__, "created": datetime.now(timezone.utc).isoformat(),
               "dialect": db.dialect, "tables": tables}
    data = gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return data, counts


def read_backup(data: bytes) -> dict:
    """Ստուգում և կարդում է backup ֆայլը։ Սխալի դեպքում՝ ValueError։"""
    try:
        raw = gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
        payload = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise ValueError("not a backup file") from e
    if not isinstance(payload, dict) or payload.get("format") != FORMAT or not isinstance(payload.get("tables"), dict):
        raise ValueError("not a TaxiMaxi backup")
    return payload


def backup_counts(payload: dict) -> dict:
    return {t: len(payload["tables"].get(t) or []) for t in TABLES if t in payload["tables"]}


async def restore_backup(db, payload: dict) -> dict:
    """Փոխարինում է աղյուսակների տվյալները backup-ի տվյալներով՝ մեկ տրանզակցիայում։"""
    stmts: list[tuple] = []
    counts = {}
    for t in TABLES:
        if t not in payload["tables"]:
            continue
        cols_now = set(await db.columns(t))
        stmts.append((f"DELETE FROM {t}",))
        n = 0
        for row in payload["tables"][t]:
            data = {k: _decode(k, v) for k, v in row.items() if k in cols_now}
            if not data:
                continue
            cols = list(data)
            stmts.append((f"INSERT INTO {t}({', '.join(cols)}) VALUES ({', '.join(f'${i + 1}' for i in range(len(cols)))})",
                          *[data[c] for c in cols]))
            n += 1
        counts[t] = n
    # Ընթացիկ վիճակները (կիսատ պատվերների քայլեր) այլևս համապատասխան չեն
    stmts.append(("DELETE FROM states",))
    await db.execute_tx(stmts)

    # Ավտոմատ համարները շարունակվեն վերականգնված տվյալներից հետո
    for t in IDENTITY_TABLES:
        if db.dialect == "pg":
            floor = 1000 if t == "orders" else 1
            await db.execute(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), "
                             f"GREATEST((SELECT COALESCE(MAX(id), 0) FROM {t}), {floor}))")
        else:
            mx = await db.fetchval(f"SELECT MAX(id) FROM {t}")
            if mx:
                n = await db.execute("UPDATE sqlite_sequence SET seq=$1 WHERE name=$2", int(mx), t)
                if not n:
                    await db.execute("INSERT INTO sqlite_sequence(name, seq) VALUES ($1, $2)", t, int(mx))
    return counts


def backup_filename(local_now: datetime) -> str:
    return f"taximaxi-backup-{local_now:%Y-%m-%d_%H-%M}.json.gz"
