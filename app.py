"""Local Flask app for rack and slot streaks."""
import csv
import os
from datetime import date, datetime, timezone
from pathlib import Path
from threading import Lock

from flask import Flask, jsonify, render_template, request

from streaks import StreakHistory
from config import (STREAK_CSV, STREAK_TIMEZONE)


def create_app(csv_path=None, timezone_name=None):
    app = Flask(__name__)
    path = Path(csv_path or STREAK_CSV)
    zone = timezone_name or STREAK_TIMEZONE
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
            return jsonify(source.snapshot(day, datetime.now(timezone.utc)))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400

    return app


if __name__ == "__main__":
    create_app().run()
