"""Account-scoped statistics from completed drives, matching R_Stats/Stat8_risk_score.R."""
import csv
from collections import Counter, defaultdict
from datetime import datetime
from math import isfinite

from monitor.recording import video_path


WEIGHTS = {"Normal": 0, "Drowsy": 3, "Using Phone": 3, "Distracted": 2, "Drinking": 1, "Eating": 1}
MIN_SAMPLES = 60


def safety(counts, *, provisional=False):
    total = sum(counts.values())
    if not total or (total < MIN_SAMPLES and not provisional):
        return None
    risk = round(sum(WEIGHTS[name] * count for name, count in counts.items()) / (3 * total) * 100, 1)
    return {"score": round(100 - risk, 1), "band": "Low" if risk < 10 else "Medium" if risk < 25 else "High"}


def seconds(value):
    try:
        n = float(value)
        return max(0, n) if isfinite(n) else 0
    except (ValueError, TypeError):
        return 0


def duration(value):
    minutes, sec = divmod(round(value), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    return f"{minutes}m {sec:02d}s" if minutes else f"{sec}s"


def driver_rows(path, driver, ids):
    if ids and path.is_file():
        with path.open(newline="", encoding="utf-8-sig") as source:
            for row in csv.DictReader(source):
                if row.get("Driver_ID") == driver and row.get("Session_ID") in ids:
                    yield row


FEEDBACK = {
    "Using Phone": "Set up navigation and silence notifications before the next session.",
    "Distracted": "Check the video for stretches looking away or losing face tracking.",
    "Drowsy": "Review the flagged eye closures. If you feel tired, stop and rest.",
    "Eating": "Plan a break for food before the next drive.",
    "Drinking": "Plan a break for drinks before the next drive.",
}


def drive_report(row, counts, previous):
    n = sum(counts.values())
    deductions = []
    for name, weight in WEIGHTS.items():
        if weight and counts[name]:
            deductions.append(dict(name=name, time=duration(counts[name]),
                                   points=round(100 * counts[name] * weight / (3 * n), 1),
                                   advice=FEEDBACK[name]))
    deductions.sort(key=lambda item: item["points"], reverse=True)
    comparison = None
    if previous:
        delta = None
        if row["safety"] and previous["safety"]:
            delta = round(row["safety"]["score"] - previous["safety"]["score"], 1)
        comparison = dict(sid=previous["Session_ID"], delta=delta,
                          events=int(seconds(row.get("Risky_Events")) - seconds(previous.get("Risky_Events"))),
                          length=duration(seconds(previous.get("Duration_s"))))
    return dict(samples=n, needed=max(0, MIN_SAMPLES - n), deductions=deductions,
                normal=round(100 * counts["Normal"] / n, 1) if n else None,
                previous=comparison)


def dashboard(history, driver, page, limit=20):
    with history.lock:
        drives = history.list_sessions(limit=None, driver=driver)
        rows = drives["items"]
        visible = rows[(page - 1) * limit:page * limit]
        real = {row["Session_ID"]: row for row in rows if row.get("Test_Mode") != "1"}
        counts = defaultdict(Counter)
        for sample in driver_rows(history.data_dir / "samples.csv", driver, real):
            name = sample.get("Behavior")
            if name in WEIGHTS:
                counts[sample["Session_ID"]][name] += 1

        by_id = {}
        for row in visible:
            sid = row["Session_ID"]
            by_id[sid] = row
            path = video_path(history.data_dir, sid, driver, row["Start_Time"])
            row.update(has_video=path.is_file(), offset=None, incidents=[],
                       length=duration(seconds(row.get("Duration_s"))))
            if row["has_video"]:
                try:
                    row["offset"] = seconds(path.with_suffix(".offset").read_text(encoding="ascii"))
                except (OSError, UnicodeError):
                    pass
        for event in driver_rows(history.data_dir / "events.csv", driver, by_id):
            row = by_id[event["Session_ID"]]
            name = event.get("Behavior")
            if name not in WEIGHTS or name == "Normal":
                continue
            try:
                start = datetime.fromisoformat(event["Timestamp"]) - datetime.fromisoformat(row["Start_Time"])
            except (ValueError, TypeError, KeyError):
                continue
            confidence = event.get("Confidence")
            row["incidents"].append(dict(name=name, start=max(0, start.total_seconds()),
                                         length=seconds(event.get("Duration_s")),
                                         confidence=round(seconds(confidence) * 100) if confidence else None))
        for row in visible:
            row["incidents"].sort(key=lambda event: event["start"])

    total = Counter()
    eligible = Counter()
    trend = []
    for index, row in enumerate(rows):
        sid = row["Session_ID"]
        samples = counts[sid]
        total.update(samples)
        row["safety"] = safety(samples)
        if row["safety"]:
            eligible.update(samples)
            trend.append(dict(sid=sid, score=row["safety"]["score"], page=index // limit + 1,
                              date=row["Start_Time"][:10]))
    previous = None
    for row in reversed(rows):
        sid = row["Session_ID"]
        if sid in real:
            if sid in by_id:
                row["report"] = drive_report(row, counts[sid], previous)
            previous = row
    n = sum(total.values())
    distribution = [dict(name=name, time=duration(total[name]), percent=round(100 * total[name] / n, 1))
                    for name in WEIGHTS] if n else []
    drives["items"] = visible
    stats = dict(best=max(trend, key=lambda point: point["score"], default=None),
                 safety=safety(eligible), trend=trend[:6][::-1], scored=len(trend),
                 drives=len(real), breakdown=distribution,
                 duration=duration(sum(seconds(r.get("Duration_s")) for r in real.values())),
                 risky=int(sum(seconds(r.get("Risky_Events")) for r in real.values())))
    return drives, stats
