"""Turns approved observations into one reading per area."""
import statistics
from collections import defaultdict
from datetime import datetime, timedelta


def night_of(observed_at):
    """Photos taken after midnight belong to the previous evening."""
    return (datetime.fromisoformat(observed_at[:19]) - timedelta(hours=12)).date()


def summarise(rows, min_photos=5, min_people=3, min_nights=2):
    groups = defaultdict(list)
    for r in rows:
        if r["status"] == "approved" and r["kind"] == "sky" and int(r["counts"]) and r["nelm"] is not None:
            groups[r["area_id"]].append(r)
    out = {}
    for area_id, items in groups.items():
        people = len({r["observer"].strip().lower() for r in items})
        nights = len({night_of(r["observed_at"]) for r in items})
        ready = len(items) >= min_photos and people >= min_people and nights >= min_nights
        out[area_id] = {
            "photos": len(items), "people": people, "nights": nights, "ready": ready,
            "nelm": statistics.median(float(r["nelm"]) for r in items) if ready else None,
            "stars": statistics.median(int(r["stars"]) for r in items) if ready else None,
        }
    return out
