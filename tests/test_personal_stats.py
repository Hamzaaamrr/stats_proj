import csv
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from monitor.logger import EVENT_FIELDS, SAMPLE_FIELDS, SESSION_FIELDS, SessionLogger
from monitor.personal_stats import dashboard, safety
from monitor.recording import DriveRecorder
from monitor.web import SessionHistory, StatsRunner, create_app


def sample_dashboard(folder):
    folder = Path(folder)
    sessions, events, samples = [], [], []
    for i, risky in enumerate([20, 8, 13, 7, 10, 6], 1):
        start = datetime(2026, 1, i, 12)
        sid = f"S{i:02d}"
        logger = SessionLogger(folder, sid, "D01", start)
        base = dict(Session_ID=sid, Driver_ID="D01")
        sessions.append(dict(base, Start_Time=logger.stamp(0), Duration_s=60, Test_Mode=0,
                             Risky_Events=2, Events=4, Lighting="bright", Camera_Position="front"))
        for t in range(60):
            name = "Normal"
            if 5 <= t < 5 + risky:
                name = "Using Phone"
            elif 32 <= t < 36:
                name = "Distracted"
            samples.append(dict(base, Time_s=t, Behavior=name, Confidence=.89))
        for t, name, length in [(5, "Using Phone", risky), (32, "Distracted", 4)]:
            events.append(dict(base, Timestamp=logger.stamp(t), Duration_s=length,
                               Behavior=name, Confidence=.89))
    for filename, fields, rows in [("sessions", SESSION_FIELDS, sessions), ("events", EVENT_FIELDS, events),
                                   ("samples", SAMPLE_FIELDS, samples)]:
        with (folder / (filename + ".csv")).open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fields)
            writer.writeheader()
            writer.writerows(rows)
    return logger


def recorded_dashboard(folder):
    logger = sample_dashboard(folder)
    recorder = DriveRecorder(folder)
    for t in range(66):
        recorder.write(np.full((90, 160, 3), t * 3, dtype=np.uint8), t + .25)
    recorder.finish(logger, log_start=5.25)
    assert not recorder.error
    app = create_app(None, data_dir=folder)
    admin = app.test_client()
    admin.post("/api/setup", json={"username": "Test Driver", "email": "admin@example.org", "password": "test passphrase"})
    admin.post("/api/accounts", json={"username": "Test Driver", "email": "drive@example.org", "password": "test passphrase",
                                      "role": "user", "driver": "D01"})
    return app, admin


def test_user_video_offset_and_events(tmp_path):
    app, admin = recorded_dashboard(tmp_path)
    user = app.test_client()
    user.post("/api/login", json={"email": "drive@example.org", "password": "test passphrase"})
    page = user.get("/user").get_data(as_text=True)
    assert 'data-offset="5.0"' in page and 'data-start="5.0"' in page
    assert 'data-start="32.0"' in page and "89% confidence" in page
    assert admin.delete("/api/history", json={"session_ids": ["S06"]}).status_code == 200
    assert not list((tmp_path / "recordings").iterdir())


def test_user_stats_filtering_and_pagination(tmp_path):
    sample_dashboard(tmp_path)
    history = SessionHistory(tmp_path)
    with (tmp_path / "sessions.csv").open("a", newline="") as handle:
        writer = csv.DictWriter(handle, SESSION_FIELDS)
        for sid, driver, mode in [("Test", "D01", 1), ("Foreign", "D02", 0), ("Short", "D01", 0)]:
            writer.writerow(dict(Session_ID=sid, Driver_ID=driver, Test_Mode=mode, Duration_s=10))
    with (tmp_path / "samples.csv").open("a", newline="") as handle:
        writer = csv.DictWriter(handle, SAMPLE_FIELDS)
        for sid, driver in [("Foreign", "D02"), ("Test", "D01"), ("Live", "D01"),
                            ("S01", "D02"), ("Short", "D01")]:
            for _ in range(10 if sid == "Short" else 60):
                writer.writerow(dict(Session_ID=sid, Driver_ID=driver, Behavior="Drowsy"))
    drives, stats = dashboard(history, "D01", 2, limit=2)
    assert [row["Session_ID"] for row in drives["items"]] == ["S04", "S03"]
    assert stats["drives"] == 7 and stats["scored"] == 6
    assert stats["breakdown"][1]["time"] == "10s"
    assert stats["safety"] == safety({"Using Phone": 64, "Distracted": 24, "Normal": 272})
    assert stats["trend"][0]["page"] == 3
    assert dashboard(history, "Unknown", 1)[1]["safety"] is None


@pytest.mark.skipif(not StatsRunner.find_rscript(), reason="Requires R")
def test_safety_matches_r(tmp_path):
    sample_dashboard(tmp_path)
    runner = StatsRunner(Path(__file__).resolve().parents[1] / "R_Stats", tmp_path)
    tables = runner.run(driver="D01")["tables"]
    _, stats = dashboard(SessionHistory(tmp_path), "D01", 1)
    assert stats["safety"]["score"] == pytest.approx(100 - float(tables["stat8_driver_scores"][0]["Risk_Score"]))
    scores = {row["Session"]: float(row["Risk_Score"]) for row in tables["stat8_session_scores"]}
    for point in stats["trend"]:
        assert point["score"] == pytest.approx(100 - scores[point["sid"]])


def test_score_boundaries():
    assert safety({"Normal": 59}) is None
    assert safety({"Normal": 60})["score"] == 100
    assert safety({"Normal": 54, "Drowsy": 6})["band"] == "Medium"
    assert safety({"Normal": 45, "Using Phone": 15})["band"] == "High"
    assert safety({"Drowsy": 60})["score"] == 0


def test_report_and_best_across_pages(tmp_path):
    sample_dashboard(tmp_path)
    history = SessionHistory(tmp_path)
    drives, stats = dashboard(history, "D01", 1, limit=1)
    assert stats["best"]["sid"] == "S06"
    report = drives["items"][0]["report"]
    assert report["previous"]["sid"] == "S05"
    assert report["previous"]["delta"] == pytest.approx(6.7)
    assert report["deductions"][0]["points"] == 10
    assert report["normal"] == 83.3
    drives, stats = dashboard(history, "D01", 6, limit=1)
    assert drives["items"][0]["report"]["previous"] is None
    assert stats["best"]["page"] == 1


def test_provisional_only_while_live():
    assert safety({}, provisional=True) is None
    assert safety({"Drowsy": 1}) is None
    assert safety({"Drowsy": 1}, provisional=True)["score"] == 0
    assert safety({"Normal": 60}, provisional=True) == safety({"Normal": 60})


def test_background_recorder_stays_bounded_and_preserves_timing(tmp_path, monkeypatch):
    from threading import Event
    from monitor.recording import BackgroundRecorder, video_path
    import cv2

    busy, release = Event(), Event()
    recorder = BackgroundRecorder(tmp_path)
    original = recorder.encoder.write

    def slow_write(frame, timestamp):
        busy.set()
        assert release.wait(4)
        original(frame, timestamp)

    monkeypatch.setattr(recorder.encoder, "write", slow_write)
    logger = SessionLogger(tmp_path, "S20", "D01")
    try:
        recorder.submit(np.zeros((90, 160, 3), np.uint8), 5)
        assert busy.wait(2)
        for i in range(1, 61):
            recorder.submit(np.full((90, 160, 3), i * 3, np.uint8), 5 + i / 30)
        assert len(recorder.pending) <= 8
        assert recorder.last_slot == 30
    finally:
        release.set()
        recorder.finish(logger, 5)
    assert not recorder.thread.is_alive()
    assert not recorder.error
    video = cv2.VideoCapture(str(video_path(tmp_path, "S20", "D01", logger.stamp(0))))
    try:
        assert video.get(cv2.CAP_PROP_FRAME_COUNT) == 31
        assert video.read()[1].mean() < 5
        for _ in range(30):
            ok, last = video.read()
        assert ok and last.mean() > 160
    finally:
        video.release()

def test_employee_catalog_review_and_evidence(tmp_path):
    app, admin = recorded_dashboard(tmp_path)
    login = dict(username="Reviewer", email="staff@example.org", password="test passphrase")
    admin.post("/api/accounts", json=dict(login, role="employee"))
    staff, user = app.test_client(), app.test_client()
    staff.post("/api/login", json=login)
    user.post("/api/login", json=dict(login, email="drive@example.org"))
    catalog = "/api/employee/sessions"
    review = "/api/employee/review/S06"
    clip = "/employee/recordings/S06?driver=D01"
    assert user.get(catalog).status_code == user.get(clip).status_code == 403
    assert user.post(review, json={"reviewed": True}).status_code == 403
    data = staff.get(catalog).json
    assert data["names"]["D01"] == "Test Driver"
    latest = data["sessions"][0]
    assert latest["video"] and latest["safety"]["score"] == 85.6
    assert latest["counts"]["Distracted"] == 4
    assert not latest["reviewed"]
    assert staff.get(clip, headers={"Range": "bytes=0-10"}).status_code == 206
    assert staff.get("/employee/recordings/S06?driver=D02").status_code == 404
    html = staff.get("/api/history/S06?evidence=1").json["evidence"]
    assert 'data-offset="5.0"' in html and 'data-start="32.0"' in html and clip in html
    assert staff.post(review, json={"reviewed": True, "start": "old"}).status_code == 404
    for flag in (True, False):
        assert staff.post(review, json={"reviewed": flag, "start": latest["Start_Time"]}).status_code == 200
        assert bool(admin.get(catalog).json["sessions"][0]["reviewed"]) == flag



def test_employee_activity_excludes_short_incidents(tmp_path):
    import sqlite3
    from monitor.employee import session_catalog
    sample_dashboard(tmp_path)
    db = sqlite3.connect(":memory:")
    try:
        db.executescript("CREATE TABLE accounts(driver,username);"
                        "CREATE TABLE session_reviews(session_id,driver,started,reviewed);")
        history = SessionHistory(tmp_path)
        assert session_catalog(history, db)["incidents"] == []
        path = tmp_path / "events.csv"
        with path.open(newline="") as source:
            rows = list(csv.DictReader(source))
        rows[0]["Duration_s"] = "20.1"
        with path.open("w", newline="") as target:
            writer = csv.DictWriter(target, EVENT_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        events = session_catalog(history, db)["incidents"]
        assert len(events) == 1
        assert events[0]["id"] == "S01" and events[0]["length"] == 20.1
    finally:
        db.close()
