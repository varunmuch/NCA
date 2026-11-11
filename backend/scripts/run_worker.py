"""
Run the background job worker on its own (the app also runs it in its lifespan).

Usage (from backend/):  .venv/bin/python -m scripts.run_worker [--once]
--once drains the queue and exits (cron, backfills, tests).
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import AsyncSessionLocal  # noqa: E402
from app.memory import worker  # noqa: E402
from app.services.job_queue import JobQueue  # noqa: E402


async def main(once: bool) -> None:
    queue = JobQueue(AsyncSessionLocal)

    if once:
        handled = 0
        while await worker.run_once(queue, AsyncSessionLocal):
            handled += 1
        print(f"Ran {handled} job(s).")
    else:
        await worker.run_forever(queue, AsyncSessionLocal)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.once))
    except KeyboardInterrupt:
        pass
