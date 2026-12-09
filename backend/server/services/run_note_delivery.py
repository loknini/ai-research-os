"""Deliver completed Agent reports independently of open chat windows."""
import asyncio
import logging

from .. import db


logger = logging.getLogger(__name__)


async def dispatch_run_notes(stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            ready = await db.database.list_ready_run_notes()
            for item in ready:
                if stop.is_set():
                    return
                try:
                    await db.database.save_run_note(item["space_id"], item["run_id"], manual=False)
                except Exception:
                    logger.exception("run_note.delivery_failed run_id=%s", item["run_id"])
        except Exception:
            logger.exception("run_note.dispatch_failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except asyncio.TimeoutError:
            pass
