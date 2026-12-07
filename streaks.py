"""Load precomputed streak counts and query their state at a daily cutoff."""
import csv
import sys
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

COUNT_COLUMN = "rack_related_failure_streak"
REQUIRED_COLUMNS = {"rack", "slot", "start_datetime", COUNT_COLUMN}
ALERT = 3
WARNING = 2
OPEN_ALERT_STATES = {"alert", "recovering"}
ACTIVE_STATES = OPEN_ALERT_STATES | {"warning"}
RECOVERY_COLUMNS = {"slot_status", "recovery_passed_sn_count"}

# Symptom messages can contain full logs. Older Python builds on Windows
# accept a C long here, which can be narrower than sys.maxsize.
try:
    csv.field_size_limit(sys.maxsize)
except OverflowError:
    csv.field_size_limit(2**31 - 1)


@dataclass(frozen=True)
class Event:
    timestamp: datetime
    count: int
    serial: str
    step: str
    symptom: str
    message: str
    status: str
    slot_status: str
    recovery_count: int
    rack_related_failure: bool


def load_events(path, local_zone):
    grouped = defaultdict(list)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = REQUIRED_COLUMNS.difference(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Missing CSV columns: {', '.join(sorted(missing))}")
        recovery_columns = RECOVERY_COLUMNS.intersection(reader.fieldnames or [])
        if recovery_columns and recovery_columns != RECOVERY_COLUMNS:
            raise ValueError("Recovery exports require slot_status and recovery_passed_sn_count.")
        for row in reader:
            try:
                rack, slot, count = (
                    Decimal(row[field].strip()) for field in ("rack", "slot", COUNT_COLUMN)
                )
                if any(not n.is_finite() or n < 0 or n != n.to_integral_value()
                       for n in (rack, slot, count)):
                    raise ValueError
                # Python 3.10 also accepts ISO timestamps once Z is normalized.
                raw_time = (row.get("event_at") or row["start_datetime"]).strip()
                status = (row.get("status") or "").strip()
                if recovery_columns:
                    slot_status = row["slot_status"].strip().lower()
                    recovery_count = Decimal(row["recovery_passed_sn_count"].strip())
                    if slot_status not in ACTIVE_STATES | {"normal"} or recovery_count not in (0, 1, 2, 3):
                        raise ValueError
                else:
                    slot_status = "alert" if count >= ALERT else "warning" if count == WARNING else "normal"
                    recovery_count = 0

                flag = (row.get("is_rack_related_failure") or "").strip().lower()
                if flag not in {"", "0", "1", "false", "true"}:
                    raise ValueError
                rack_failure = (
                    flag in {"1", "true"} if flag
                    else count > 0 and (not recovery_columns or status.upper() == "FAILED")
                )
                stamp = datetime.fromisoformat(raw_time.removesuffix("Z") + (
                    "+00:00" if raw_time.endswith("Z") else ""
                ))
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=local_zone)
            except (AttributeError, InvalidOperation, ValueError) as exc:
                raise ValueError(f"Invalid rack, slot, timestamp, count, or recovery state at CSV line {reader.line_num}") from exc

            grouped[int(rack), int(slot)].append(Event(
                timestamp=stamp.astimezone(timezone.utc),
                count=int(count),
                serial=row.get("serial_number") or "",
                step=row.get("test_step") or "",
                symptom=row.get("symptom_label") or "",
                message=row.get("symptom_message") or "",
                status=status,
                slot_status=slot_status,
                recovery_count=int(recovery_count),
                rack_related_failure=rack_failure,
            ))
    return grouped


class StreakHistory:
    def __init__(self, path, timezone_name):
        self.zone = ZoneInfo(timezone_name)
        self.slots = {}
        for key, events in load_events(path, self.zone).items():
            events.sort(key=lambda event: event.timestamp)
            self.slots[key] = ([event.timestamp for event in events], events)

    def _local_iso(self, stamp):
        return stamp.astimezone(self.zone).isoformat()

    def snapshot(self, day: date, now: datetime):
        today = now.astimezone(self.zone).date()
        if day > today:
            raise ValueError("Choose today or a past date.")
        is_today = day == today
        cutoff = now if is_today else datetime.combine(
            day + timedelta(days=1), time.min, self.zone
        ).astimezone(timezone.utc)

        active = []
        latest = None
        for (rack, slot), (timestamps, events) in self.slots.items():
            stop = (bisect_right if is_today else bisect_left)(timestamps, cutoff)
            if not stop:
                continue
            final = events[stop - 1]
            if latest is None or final.timestamp > latest:
                latest = final.timestamp
            if final.slot_status not in ACTIVE_STATES:
                continue

            start = stop - 1
            if final.slot_status in OPEN_ALERT_STATES:
                while start and events[start - 1].slot_status in OPEN_ALERT_STATES:
                    start -= 1

            # Include the failures leading up to the first warning or alert.
            while start and events[start].count > 1:
                previous = events[start - 1]
                if not previous.rack_related_failure or previous.count != events[start].count - 1:
                    break
                start -= 1
            sequence = events[start:stop]
            last_failure = next(
                (event for event in reversed(sequence) if event.rack_related_failure),
                None,
            )
            active.append({
                "rack": rack,
                "slot": slot,
                "count": final.count,
                "severity": final.slot_status,
                "recovery_count": final.recovery_count,
                "started_at": self._local_iso(sequence[0].timestamp),
                "last_failure_at": self._local_iso(last_failure.timestamp) if last_failure else None,
                "partial_history": sequence[0].count != 1,
                "events": [{
                    "time": self._local_iso(event.timestamp),
                    "number": event.count,
                    "serial": event.serial,
                    "step": event.step,
                    "symptom": event.symptom,
                    "message": event.message,
                    "status": event.status,
                    "slot_status": event.slot_status,
                    "recovery_count": event.recovery_count,
                    "rack_related_failure": event.rack_related_failure,
                } for event in sequence],
            })

        priority = {"alert": 0, "recovering": 1, "warning": 2}
        active.sort(key=lambda item: (
            priority[item["severity"]], -item["count"], item["rack"], item["slot"]
        ))
        return {
            "date": day.isoformat(),
            "timezone": self.zone.key,
            "is_today": is_today,
            "latest_recorded_at": self._local_iso(latest) if latest else None,
            "counts": {
                "ongoing": len(active),
                "alerts": sum(item["severity"] == "alert" for item in active),
                "recovering": sum(item["severity"] == "recovering" for item in active),
                "warnings": sum(item["severity"] == "warning" for item in active),
            },
            "slots": active,
        }
