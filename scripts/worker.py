#!/usr/bin/env python3
"""Independent worker entrypoint.

With Redis configured this process can consume durable queue jobs through the
same task table; without Redis it performs one pass over queued tasks and exits.
The web process also uses FastAPI BackgroundTasks in local mode.
"""
from __future__ import annotations

import argparse
import time

from sqlalchemy import select

from app.database import SessionLocal
from app.models import QueryTask
from app.services.nlq_service import execute_nlq


def run_once(limit: int = 20) -> int:
    processed = 0
    db = SessionLocal()
    try:
        tasks = list(db.scalars(select(QueryTask).where(QueryTask.status.in_(["queued", "planned"]))
                                .order_by(QueryTask.created_at).limit(limit)))
        for task in tasks:
            execute_nlq(db, task)
            processed += 1
    finally:
        db.close()
    return processed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--interval", type=float, default=2.0)
    args = parser.parse_args()
    while True:
        count = run_once()
        print(f"worker processed {count} task(s)", flush=True)
        if not args.loop:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
