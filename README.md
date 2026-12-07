# Rack & Slot Streaks

A local Flask dashboard for daily snapshots of open rack-related failure streaks.

## Run

Requires Python 3.10 or newer. From the extracted project folder, install the dependencies.

```sh
python -m pip install -r requirements.txt
```

Export your notebook dataframe after applying the recovery transform.

```python
df_streaks.to_csv("streaks.csv", index=False)
```

Then run `python app.py` and open http://127.0.0.1:5000. To try the UI with fictional data, copy `sample_streaks.csv` to `streaks.csv` and select Dec 4, 2026.

The default CSV path is `streaks.csv`. Override it with the `STREAK_CSV` environment variable. `STREAK_TIMEZONE` defaults to `America/Chicago`. Offset-aware timestamps preserve their original instant. Naive timestamps are interpreted in the configured time zone.

The required columns are `rack`, `slot`, `start_datetime`, and `rack_related_failure_streak`. Include `serial_number`, `test_step`, `symptom_label`, `symptom_message`, and `status` for full drill-down details. For recovery, also export `slot_status` and `recovery_passed_sn_count`. Include `event_at` to use result time and `is_rack_related_failure` to preserve the exact failure classification. With no explicit failure flag in a recovery export, the loader treats a FAILED row with a positive streak count as rack-related. Export all test rows and available prior history so alerts and recovery can carry across midnight. Older exports without recovery columns still show the original warning and alert states.

## Snapshot rules

- Today shows the latest available state through the current time. A historical date shows the state immediately before the next local midnight.
- The latest recorded state determines whether a slot appears. Recovery progress counts distinct completed products and remains visible from 0/3 until the third product clears the alert. The ongoing total includes warnings, alerts, and recovering slots.
- Open alerts and recovery carry across dates until the exported state clears. The last recorded test timestamp is shown so users can see how current the export is.
- The dashboard uses the supplied counter. It flags a partial history if the available sequence begins above 1.

## Project files

| File | Purpose |
| --- | --- |
| `app.py` | Flask routes and CSV reload |
| `streaks.py` | CSV parsing and as-of streak selection |
| `templates/index.html` | Dashboard layout |
| `static/dashboard.js` | Date selection and slot and test drill-down |
| `static/dashboard.css` | Styling and responsive layout |

## Confirm Repaired

On today's snapshot, select an alerting or recovering slot and click **Confirm Repaired**. An optional note is stored with the server's UTC timestamp and the alert episode ID. This local app has no sign-in, so confirmations do not record an operator identity.

The app creates `slot_repairs.sqlite3` in its working directory. Set `STREAK_REPAIR_DB` to use another file. Keep that database when replacing the CSV or updating the app. The CSV is left untouched. Historical snapshots apply only the confirmations already recorded at their cutoff.

After a repair, new failures build a fresh streak. For reliable recovery on new alerts after a manual reset, export `is_product_pass` from the same notebook mask that identifies completed passing products. Export `is_rack_related_failure` to preserve the exact failure classification. Older recovery exports can infer completion credits from increases in `recovery_passed_sn_count` when available.

Open **Repair History** to see all saved confirmations, newest first, including the rack, slot, confirmation time in the dashboard time zone, and optional repair note. This tab reads the same SQLite database used by **Confirm Repaired** and is independent of the snapshot date.
