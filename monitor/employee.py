"""Staff reporting for completed drives. Never run on the camera thread."""
from collections import Counter, defaultdict
from datetime import datetime

from monitor.admin import completed_rows
from monitor.personal_stats import WEIGHTS, safety, seconds
from monitor.recording import video_path


def session_catalog(history, db):
    data = completed_rows(history)
    names = dict(db.execute("SELECT driver, username FROM accounts WHERE driver IS NOT NULL"))
    reviews = {(sid, driver, start): stamp for sid, driver, start, stamp in
               db.execute("SELECT session_id, driver, started, reviewed FROM session_reviews")}
    counts = defaultdict(Counter)
    for sample in data["samples.csv"]:
        behavior = sample.get("Behavior")
        if behavior in WEIGHTS:
            counts[sample["Session_ID"], sample["Driver_ID"]][behavior] += 1
    behaviors = defaultdict(set)
    incidents = []
    for event in data["events.csv"]:
        name = event.get("Behavior")
        if name not in WEIGHTS:
            continue
        key = event["Session_ID"], event["Driver_ID"]
        behaviors[key].add(name)
        length = seconds(event.get("Duration_s"))
        if name != "Normal" and length > 20:
            incidents.append(dict(id=key[0], driver=key[1], name=name,
                                  time=event["Timestamp"], length=length))
    sessions = data["sessions.csv"]
    for row in sessions:
        sid, driver, start = row["Session_ID"], row["Driver_ID"], row["Start_Time"]
        samples = counts[sid, driver]
        row.update(name=names.get(driver, driver), counts=samples,
                   behaviors=sorted(behaviors[sid, driver].union(samples)),
                   safety=None if row.get("Test_Mode") == "1" else safety(samples),
                   reviewed=reviews.get((sid, driver, start)),
                   video=video_path(history.data_dir, sid, driver, start).is_file())
    return dict(names=names, sessions=sorted(sessions, key=lambda r: r["Start_Time"], reverse=True),
                incidents=sorted(incidents, key=lambda e: e["time"], reverse=True)[:20])


def evidence(history, detail):
    row = detail["session"]
    path = video_path(history.data_dir, row["Session_ID"], row["Driver_ID"], row["Start_Time"])
    row.update(has_video=path.is_file(), offset=None, incidents=[])
    if row["has_video"]:
        try:
            row["offset"] = seconds(path.with_suffix(".offset").read_text(encoding="ascii"))
        except (OSError, UnicodeError):
            pass
    for event in detail["events"]:
        name = event.get("Behavior")
        if name not in WEIGHTS or name == "Normal" or event.get("Driver_ID") != row["Driver_ID"]:
            continue
        try:
            start = datetime.fromisoformat(event["Timestamp"]) - datetime.fromisoformat(row["Start_Time"])
        except (KeyError, TypeError, ValueError):
            continue
        confidence = event.get("Confidence")
        row["incidents"].append(dict(name=name, start=max(0, start.total_seconds()),
                                     length=seconds(event.get("Duration_s")),
                                     confidence=round(seconds(confidence) * 100) if confidence else None))
    return row
