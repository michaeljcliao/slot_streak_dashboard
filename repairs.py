"""Persistent repair confirmations for open slot alerts."""
from contextlib import closing
from datetime import datetime, timezone
import sqlite3
from uuid import uuid4


class RepairConflict(ValueError):
    pass


class RepairStore:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS slot_repairs (
                    repair_id TEXT PRIMARY KEY,
                    rack INTEGER NOT NULL,
                    slot INTEGER NOT NULL,
                    episode_id TEXT NOT NULL,
                    confirmed_at_utc TEXT NOT NULL,
                    note TEXT NOT NULL,
                    UNIQUE (rack, slot, episode_id)
                )
            """)

    def history(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute("""
                SELECT repair_id, rack, slot, confirmed_at_utc, note
                FROM slot_repairs
                ORDER BY confirmed_at_utc DESC, repair_id DESC
            """)
            return [dict(row) for row in rows]

    def latest_before(self, cutoff):
        with closing(sqlite3.connect(self.path)) as db:
            return self._latest_before(db, cutoff)

    @staticmethod
    def _latest_before(db, cutoff):
        rows = db.execute("""
            SELECT rack, slot, MAX(confirmed_at_utc)
            FROM slot_repairs WHERE confirmed_at_utc <= ?
            GROUP BY rack, slot
        """, (cutoff.astimezone(timezone.utc).isoformat(timespec="microseconds"),))
        return {(rack, slot): datetime.fromisoformat(stamp) for rack, slot, stamp in rows}

    def confirm(self, history, rack, slot, episode_id, day, note):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc)
            if day != now.astimezone(history.zone).date():
                raise RepairConflict("Confirm repairs from today's snapshot.")
            existing = db.execute("""
                SELECT repair_id, confirmed_at_utc FROM slot_repairs
                WHERE rack = ? AND slot = ? AND episode_id = ?
            """, (rack, slot, episode_id)).fetchone()
            if existing:
                return {"repair_id": existing[0], "confirmed_at": existing[1]}
            active = history.snapshot(day, now, self._latest_before(db, now))["slots"]
            if not any(
                item["rack"] == rack and item["slot"] == slot and item["episode_id"] == episode_id
                for item in active
            ):
                raise RepairConflict("This alert has changed. Refresh the snapshot and check the slot.")
            repair_id = uuid4().hex
            timestamp = now.isoformat(timespec="microseconds")
            db.execute("INSERT INTO slot_repairs VALUES (?, ?, ?, ?, ?, ?)",
                       (repair_id, rack, slot, episode_id, timestamp, note))
            return {"repair_id": repair_id, "confirmed_at": timestamp}
