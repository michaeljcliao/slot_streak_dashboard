"""Local Flask app for rack and slot streaks."""
import csv
import os
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from threading import Lock

from flask import Flask, jsonify, render_template, request

from repairs import RepairConflict, RepairStore
from streaks import StreakHistory
from config import (STREAK_CSV, STREAK_TIMEZONE, STREAK_REPAIR_DB)


def create_app(csv_path=None, timezone_name=None, repair_db_path=None):
    app = Flask(__name__)
    fn = csv_path or STREAK_CSV
    path = Path(__file__).parent / fn
    zone = timezone_name or STREAK_TIMEZONE
    db_file = repair_db_path or STREAK_REPAIR_DB
    repairstore = RepairStore(Path(__file__).resolve().parent / db_file)
    # Cache the source snapshot and reload when the export is replaced or updated.
    history = None
    signature = None
    cache_lock = Lock()

    def get_history():
        nonlocal history, signature
        with cache_lock:
            stat = path.stat()
            current_signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns)
            if history is None or current_signature != signature:
                history = StreakHistory(path, zone)
                signature = current_signature
            return history

    @app.get("/")
    def index():
        return render_template("index.html", timezone_name=zone)

    @app.get("/api/streaks")
    def streaks():
        try:
            day = date.fromisoformat(request.args.get("date", ""))
        except ValueError:
            return jsonify(error="Choose a date in YYYY-MM-DD format."), 400
        try:
            source = get_history()
        except FileNotFoundError:
            return jsonify(error="Streak CSV is missing. Export df_streaks or set STREAK_CSV."), 503
        except csv.Error as exc:
            return jsonify(error=f"Could not parse the streak CSV: {exc}"), 503
        except (OSError, ValueError) as exc:
            app.logger.error("Could not load streak CSV: %s", exc)
            return jsonify(error=str(exc) if isinstance(exc, ValueError) else "Could not read the streak CSV."), 503
        try:
            now = datetime.now(timezone.utc)
            cutoff = now
            if day < now.astimezone(source.zone).date():
                cutoff = datetime.combine(day + timedelta(days=1), time.min, source.zone)
                cutoff = cutoff.astimezone(timezone.utc) - timedelta(microseconds=1)
            return jsonify(source.snapshot(day, now, repairstore.latest_before(cutoff)))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

        except sqlite3.Error:
            app.logger.exception("Could not read repair history")
            return jsonify(error="Could not read repair history."), 503

    @app.get("/api/repairs")
    def repair_history():
        try:
            return jsonify(records=repairstore.history())
        except sqlite3.Error:
            app.logger.exception("Could not read repair history")
            return jsonify(error="Could not read repair history."), 503

    @app.post("/api/repairs")
    def confirm_repair():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(error="Expected a JSON repair confirmation."), 400
        rack, slot = payload.get("rack"), payload.get("slot")
        episode_id = payload.get("episode_id")
        note = payload.get("note", "")
        try:
            day = date.fromisoformat(payload.get("date", ""))
        except (TypeError, ValueError):
            return jsonify(error="Choose a date in YYYY-MM-DD format."), 400
        if (
            type(rack) is not int or type(slot) is not int
            or not isinstance(episode_id, str) or len(episode_id) != 64
            or not isinstance(note, str) or len(note) > 1000
        ):
            return jsonify(error="Invalid slot, alert episode, or repair note."), 400
        try:
            return jsonify(repairstore.confirm(get_history(), rack, slot, episode_id, day, note.strip()))
        except RepairConflict as exc:
            return jsonify(error=str(exc)), 409
        except (OSError, ValueError, csv.Error, sqlite3.Error):
            app.logger.exception("Could not confirm slot repair")
            return jsonify(error="Could not save the repair confirmation."), 503

    return app


if __name__ == "__main__":
    create_app().run()
