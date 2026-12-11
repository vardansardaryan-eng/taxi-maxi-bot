"""Տվյալների ներմուծում Google Sheets-ից համակարգչից (այլընտրանք՝ բոտով ներմուծմանը)։

Ամենահեշտը՝ ադմինի վահանակ → «📥 Ներմուծում» և ուղարկեք .xlsx ֆայլը բոտին։
Այս սկրիպտը նույնն է անում համակարգչից՝
    DATABASE_URL=postgres://... python scripts/import_sheets.py taxi.xlsx
    DATABASE_URL=postgres://... python scripts/import_sheets.py export/      # .csv ֆայլերով թղթապանակ
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from taximaxi.db import make_database  # noqa: E402
from taximaxi.importer import import_tables, parse_upload  # noqa: E402


async def main(src: Path) -> None:
    url = os.environ.get("DATABASE_URL")
    if not url:
        sys.exit("DATABASE_URL փոփոխականը սահմանված չէ")
    files = sorted(src.glob("*.csv")) + sorted(src.glob("*.xlsx")) if src.is_dir() else [src]
    tables: dict = {}
    for f in files:
        for name, rows in parse_upload(f.name, f.read_bytes()).items():
            tables[name] = rows
            print(f"  • {f.name} → {name}: {len(rows)} տող")
    if not tables:
        sys.exit("Ֆայլերում Users/Drivers/Orders/Favorites/Places/Tariffs թերթեր չգտնվեցին")
    db = make_database(url)
    await db.connect()
    await db.migrate()
    res = await import_tables(db, tables)
    await db.close()
    for k, v in res.items():
        print(f"    {k}: +{v}")
    print("✅ Պատրաստ է")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Օգտագործում՝ python scripts/import_sheets.py <ֆայլ.xlsx | թղթապանակ_csv-ներով>")
    asyncio.run(main(Path(sys.argv[1])))
