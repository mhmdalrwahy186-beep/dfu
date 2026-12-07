"""Check every configured news feed / calendar / API endpoint once and print its status.

    python -m scripts.verify_sources
"""
import asyncio

from app.config import get_settings
from app.core.db import Database
from app.services.container import build_news


async def main():
    s = get_settings()
    eng = build_news(s, Database(":memory:"))
    for a in eng.news_adapters + eng.calendar_adapters + ([eng.actuals] if eng.actuals else []):
        if not a.configured:
            print(f"SKIP  {a.key:22} not configured")
            continue
        items = await a.run()
        status = "OK  " if a.state.last_error is None else "FAIL"
        print(f"{status}  {a.key:22} {len(items):4} items  {a.state.last_error or ''}  {getattr(a, 'url', '')}")


asyncio.run(main())
