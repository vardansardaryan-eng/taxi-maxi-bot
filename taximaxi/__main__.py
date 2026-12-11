"""python -m taximaxi            → վեբ սերվեր (webhook)
python -m taximaxi polling    → տեղական ռեժիմ՝ getUpdates
"""
import asyncio
import os
import sys


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "polling":
        from .app import run_polling
        asyncio.run(run_polling())
        return
    import uvicorn
    uvicorn.run("taximaxi.app:app", host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), proxy_headers=True)


if __name__ == "__main__":
    main()
