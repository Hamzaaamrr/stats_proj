"""Admin reporting over completed sessions and the three research CSVs."""
import csv
from collections import Counter, defaultdict
from io import BytesIO, StringIO
from statistics import mean
from zipfile import ZIP_DEFLATED, ZipFile

from flask import abort, send_file

from monitor.logger import EVENT_FIELDS, SAMPLE_FIELDS, SESSION_FIELDS, _write_lock
from monitor.personal_stats import WEIGHTS, duration, safety, seconds

DATASETS = {"sessions.csv": SESSION_FIELDS, "events.csv": EVENT_FIELDS, "samples.csv": SAMPLE_FIELDS}


def completed_rows(history):
    # Copy while writers are idle. Do the aggregation and ZIP compression outside the locks.
    with history.lock, _write_lock:
        data = {name: history._read_csv(name, fields)[1] for name, fields in DATASETS.items()}
    sessions = [r for r in data["sessions.csv"] if r.get("Session_ID") and r.get("Driver_ID")]
    keys = {(r["Session_ID"], r["Driver_ID"]) for r in sessions}
    data["sessions.csv"] = sessions
    for name in ("events.csv", "samples.csv"):
        data[name] = [r for r in data[name] if (r.get("Session_ID"), r.get("Driver_ID")) in keys]
    return data


def overview(history, accounts):
    data = completed_rows(history)
    linked = {r["driver"]: dict(r) for r in accounts if r["driver"]}
    sessions = defaultdict(list)
    for driver in linked:
        sessions[driver] = []
    sample_counts = defaultdict(Counter)
    event_counts = defaultdict(Counter)
    for name, target in [("samples.csv", sample_counts), ("events.csv", event_counts)]:
        for row in data[name]:
            if row.get("Behavior") in WEIGHTS:
                target[row["Driver_ID"], row["Session_ID"]][row["Behavior"]] += 1

    for row in data["sessions.csv"]:
        sessions[row["Driver_ID"]].append(row)
    people = []
    totals = Counter()
    events = Counter()
    time = risky = tests = 0
    for driver, drives in sessions.items():
        account = linked.get(driver)
        eligible = Counter()
        counts = Counter()
        details = []
        for row in sorted(drives, key=lambda r: r["Start_Time"], reverse=True):
            key = (driver, row["Session_ID"])
            test = row.get("Test_Mode") == "1"
            score = None
            if not test:
                counts.update(sample_counts[key])
                events.update(event_counts[key])
                score = safety(sample_counts[key])
                if score:
                    eligible.update(sample_counts[key])
            details.append(dict(id=row["Session_ID"], date=row["Start_Time"][:16],
                                seconds=seconds(row.get("Duration_s")), test=test,
                                risky=int(seconds(row.get("Risky_Events"))), safety=score))
        real = [d for d in details if not d["test"]]
        elapsed = sum(d["seconds"] for d in real)
        risks = sum(d["risky"] for d in real)
        time += elapsed
        risky += risks
        tests += len(details) - len(real)
        totals.update(counts)
        people.append(dict(driver=driver, name=account["username"] if account else driver,
                           account=account, sessions=details, drives=len(real), time=duration(elapsed),
                           risky=risks, counts=counts, safety=safety(eligible),
                           scored=sum(bool(d["safety"]) for d in real)))
    people.sort(key=lambda p: (p["safety"] is None, -p["safety"]["score"] if p["safety"] else 0,
                               p["name"].casefold()))
    scores = [p["safety"]["score"] for p in people if p["safety"]]
    return dict(people=people, behaviors=list(WEIGHTS), time=duration(time), risky=risky,
                tests=tests, samples=totals, events=events, scored=len(scores),
                average=round(mean(scores), 1) if scores else None,
                employees=sum(a["role"] == "employee" and a["enabled"] for a in accounts),
                files={name: len(rows) for name, rows in data.items()})


def export_dataset(history, filename):
    if filename not in DATASETS and filename != "dataset.zip":
        abort(404)
    data = completed_rows(history)

    def encode(name):
        output = StringIO(newline="")
        writer = csv.DictWriter(output, DATASETS[name], extrasaction="ignore")
        writer.writeheader()
        writer.writerows(data[name])
        return output.getvalue().encode("utf-8")

    if filename == "dataset.zip":
        output = BytesIO()
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            for name in DATASETS:
                archive.writestr(name, encode(name))
        output.seek(0)
        mime = "application/zip"
    else:
        output = BytesIO(encode(filename))
        mime = "text/csv"
    return send_file(output, mimetype=mime, as_attachment=True, download_name=filename)
