import csv
import io
import os

import pytest

from monitor.logger import EVENT_FIELDS, SAMPLE_FIELDS, SESSION_FIELDS
from monitor.web import StatsRunner, create_app


class FakeWorker:
    def __init__(self, settings):
        self.settings = settings
        self.commands = []
        self.stopped = False

    def start(self):
        pass

    def snapshot(self):
        return {
            "frame": None,
            "frame_version": 0,
            "metrics": {},
            "message": "Running",
            "error": "",
            "finished": self.stopped,
            "session_id": "S01",
        }

    def stop(self):
        self.stopped = True

    def command(self, key):
        self.commands.append(key)


def setup_admin(client):
    assert client.post("/api/setup", json={"username": "Test Driver", "email": "admin@example.org",
                                           "password": "test password 123"}).status_code == 200


@pytest.fixture
def client(tmp_path):
    workers = []

    def create_worker(settings):
        worker = FakeWorker(settings)
        workers.append(worker)
        return worker

    app = create_app(create_worker, {"driver": "D01"}, data_dir=tmp_path)
    app.testing = True
    with app.test_client() as test_client:
        setup_admin(test_client)
        yield test_client, workers


@pytest.mark.skipif(not StatsRunner.find_rscript(), reason="Requires R")
def test_driver_statistics(client, tmp_path):
    test_client, _ = client
    for name, fields in [("sessions", SESSION_FIELDS), ("events", EVENT_FIELDS),
                         ("samples", SAMPLE_FIELDS)]:
        with (tmp_path / f"{name}.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fields, extrasaction="ignore")
            writer.writeheader()
            for session, driver, behavior in [("S01", "001", "Normal"), ("S02", "002", "Drowsy")]:
                writer.writerow(dict(Session_ID=session, Driver_ID=driver, Behavior=behavior,
                                     Test_Mode=0, Duration_s=30, Time_s=1, Confidence=0.9))

    original = test_client.get("/api/stats").get_json()
    assert original["drivers"] == ["001", "002"]
    assert test_client.post("/api/stats/run?driver=unknown").status_code == 400
    for driver, session, behavior in [("001", "S01", "Normal"), ("002", "S02", "Drowsy")]:
        response = test_client.post("/api/stats/run", query_string={"driver": driver})
        assert response.status_code == 200, response.get_json()
        result = response.get_json()
        tables = result["tables"]
        assert len(result["overview"]) == 1
        trip = result["overview"][0]
        assert (trip["Driver"], trip["Session"], trip["Duration_s"]) == (driver, session, "30")
        assert trip["Score"] is None  # Short trips count toward time, not average risk.
        assert [r["Session"] for r in tables["stat6_session_comparison"]] == [session]
        assert [r["Behavior"] for r in tables["stat1_frequency"] if r["Seconds"] != "0"] == [behavior]
    assert test_client.get("/api/stats").get_json() == original


def valid_settings(**changes):
    settings = {
        "driver": "D01",
        "camera": 0,
        "lighting": "bright",
        "camera_position": "front",
        "glasses": "no",
        "test_mode": True,
        "objects": True,
        "audio": True,
    }
    settings.update(changes)
    return settings


def write_history_file(data_dir, filename, fields, rows):
    with (data_dir / filename).open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def seed_history(data_dir):
    sessions = [
        {
            "Session_ID": "S01",
            "Driver_ID": "D01",
            "Start_Time": "2025-01-01 10:00:00.000",
            "Duration_s": "75.0",
            "Events": "2",
            "Risky_Events": "1",
            "Calibrated": "1",
            "Source": "camera",
            "Lighting": "bright",
            "Camera_Position": "front",
            "Glasses": "no",
        },
        {
            "Session_ID": "S02",
            "Driver_ID": "D02",
            "Start_Time": "2025-01-02 10:00:00.000",
            "Duration_s": "30.0",
            "Events": "1",
            "Risky_Events": "0",
            "Calibrated": "0",
            "Source": "video",
        },
    ]
    events = [
        {
            "Session_ID": session_id,
            "Timestamp": "2025-01-01 10:00:05.000",
            "Duration_s": "5.0",
            "Behavior": behavior,
            "Trigger": "EAR",
            "Alert": alert,
        }
        for session_id, behavior, alert in (
            ("S01", "Drowsy", "ON"),
            ("S02", "Normal", "OFF"),
        )
    ]
    samples = [
        {"Session_ID": session_id, "Driver_ID": driver_id}
        for session_id, driver_id in (("S01", "D01"), ("S02", "D02"))
    ]
    write_history_file(data_dir, "sessions.csv", SESSION_FIELDS, sessions)
    write_history_file(data_dir, "events.csv", EVENT_FIELDS, events)
    write_history_file(data_dir, "samples.csv", SAMPLE_FIELDS, samples)


def test_dashboard_is_served_with_local_privacy_headers(client):
    test_client, _workers = client
    response = test_client.get("/employee")
    assert response.status_code == 200
    assert b"stay on this computer" in response.data
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert test_client.get("/assets/app.css").status_code == 200
    assert test_client.get("/assets/app.js").status_code == 200
    assert test_client.get("/assets/stats.js").status_code == 200


def test_web_app_rejects_non_local_hosts(client):
    test_client, _workers = client
    response = test_client.get("/", headers={"Host": "remote.example"})
    assert response.status_code == 403


def test_start_validates_settings_and_reports_running_status(client):
    test_client, workers = client
    response = test_client.post("/api/start", json=valid_settings())
    assert response.status_code == 202
    assert workers[0].settings["driver"] == "D01"
    assert test_client.get("/api/status").json["running"] is True


def test_face_options_reach_the_worker(client):
    test_client, workers = client
    test_client.post("/api/start", json=valid_settings(recognize_face=True, register_face=False))
    assert workers[0].settings["recognize_face"] is True
    assert workers[0].settings["register_face"] is False


def test_registered_faces_can_be_listed_and_removed(client, tmp_path):
    from monitor.identity import FaceBook
    test_client, _workers = client
    FaceBook(tmp_path).add("D02", [[1.0] + [0.0] * 127])
    assert test_client.get("/api/drivers").json["drivers"][0]["driver"] == "D02"
    response = test_client.delete("/api/drivers", json={"driver": "D02"})
    assert response.status_code == 200 and response.json["drivers"] == []
    assert test_client.delete("/api/drivers", json={"driver": "D02"}).status_code == 404
    assert test_client.delete("/api/drivers", json={}).status_code == 400


def test_start_rejects_invalid_camera_index(client):
    test_client, workers = client
    response = test_client.post("/api/start", json=valid_settings(camera=-1))
    assert response.status_code == 400
    assert not workers


def test_cli_video_is_used_when_no_upload_is_selected(tmp_path):
    workers = []

    def create_worker(settings):
        worker = FakeWorker(settings)
        workers.append(worker)
        return worker

    app = create_app(create_worker, data_dir=tmp_path, initial_video="C:\\clips\\drive.mp4")
    app.testing = True
    test_client = app.test_client()
    setup_admin(test_client)
    response = test_client.post("/api/start", json=valid_settings())
    assert response.status_code == 202
    assert workers[0].settings["video"] == "C:\\clips\\drive.mp4"


def test_duplicate_start_is_rejected(client):
    test_client, _workers = client
    test_client.post("/api/start", json=valid_settings())
    response = test_client.post("/api/start", json=valid_settings())
    assert response.status_code == 409


def test_commands_are_limited_to_supported_controls(client):
    test_client, workers = client
    test_client.post("/api/start", json=valid_settings())
    response = test_client.post("/api/command", json={
        "action": "true_label", "label": "Using Phone",
    })
    assert response.status_code == 200
    assert workers[0].commands == [ord("3")]

    invalid = test_client.post("/api/command", json={"action": "arbitrary"})
    assert invalid.status_code == 400


def test_cross_origin_session_starts_are_rejected(client):
    test_client, workers = client
    response = test_client.post(
        "/api/start",
        json=valid_settings(),
        headers={"Origin": "https://untrusted.example"},
    )
    assert response.status_code == 403
    assert not workers


def test_video_upload_rejects_unexpected_file_types(client):
    test_client, _workers = client
    response = test_client.post(
        "/api/upload-video",
        data={"video": (io.BytesIO(b"not a video"), "payload.exe")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 400


def test_video_upload_is_passed_to_the_worker_and_cleaned_up(client):
    test_client, workers = client
    uploaded = test_client.post(
        "/api/upload-video",
        data={"video": (io.BytesIO(b"local test video"), "clip.mp4")},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 200

    started = test_client.post(
        "/api/start",
        json=valid_settings(video_upload=uploaded.json["upload_id"]),
    )
    assert started.status_code == 202
    path = workers[0].settings["video"]
    assert os.path.isfile(path)
    assert workers[0].settings["temporary_video"] == path
    os.remove(path)


def test_history_lists_pages_and_returns_session_events(client, tmp_path):
    test_client, _workers = client
    seed_history(tmp_path)

    page = test_client.get("/api/history?offset=0&limit=1")
    assert page.status_code == 200
    assert page.json["total"] == 2
    assert [row["Session_ID"] for row in page.json["items"]] == ["S02"]
    next_page = test_client.get("/api/history?offset=1&limit=1")
    assert [row["Session_ID"] for row in next_page.json["items"]] == ["S01"]

    detail = test_client.get("/api/history/S01")
    assert detail.status_code == 200
    assert detail.json["session"]["Driver_ID"] == "D01"
    assert detail.json["events"][0]["Behavior"] == "Drowsy"
    assert isinstance(detail.json["timeline"], list)
    assert all(point.keys() == {"t", "behavior"} for point in detail.json["timeline"])


def test_history_delete_removes_selected_session_from_all_csvs(client, tmp_path):
    test_client, _workers = client
    seed_history(tmp_path)

    response = test_client.delete("/api/history", json={"session_ids": ["S01"]})
    assert response.status_code == 200
    assert response.json["deleted_sessions"] == ["S01"]
    for filename in ("sessions.csv", "events.csv", "samples.csv"):
        with (tmp_path / filename).open(newline="", encoding="utf-8") as source:
            rows = list(csv.DictReader(source))
        assert [row["Session_ID"] for row in rows] == ["S02"]


def test_history_delete_rejects_active_session_and_invalid_ids(client, tmp_path):
    test_client, _workers = client
    seed_history(tmp_path)
    test_client.post("/api/start", json=valid_settings())

    active = test_client.delete("/api/history", json={"session_ids": ["S01"]})
    assert active.status_code == 409

    invalid = test_client.delete("/api/history", json={"session_ids": []})
    assert invalid.status_code == 400
    test_client.post("/api/stop")
    unknown = test_client.delete("/api/history", json={"session_ids": ["S99"]})
    assert unknown.status_code == 404


def test_history_detail_reports_unknown_session(client):
    test_client, _workers = client
    response = test_client.get("/api/history/unknown")
    assert response.status_code == 404


def test_bootstrap_and_credentials(tmp_path):
    app = create_app(None, data_dir=tmp_path)
    visitor = app.test_client()
    assert visitor.get("/").location == "/login"
    assert visitor.get("/video-feed").status_code == 401
    assert visitor.get("/api/status").status_code == 401
    assert visitor.get("/assets/index.html").status_code == 404
    assert visitor.get("/assets/driver-sense-logo.png").mimetype == "image/png"
    assert visitor.get("/assets/driver-sense.svg").mimetype == "image/svg+xml"
    account = {"username": "Test Driver", "email": "admin@example.org", "password": "test password 123"}
    for invalid in ({"email": "bad@"}, {"password": "short"}, {"password": 123}):
        assert visitor.post("/api/setup", json=account | invalid).status_code == 400
    setup_admin(visitor)
    assert visitor.post("/api/setup", json=account).status_code == 409
    assert visitor.get("/").location == "/admin"
    assert visitor.post("/api/accounts/1/toggle").status_code == 400
    assert visitor.post("/api/logout").status_code == 200
    assert visitor.get("/api/history").status_code == 401
    assert visitor.post("/api/login", json=account | {"email": "ADMIN@example.org"}).status_code == 200
    assert account["password"].encode() not in (tmp_path / "accounts.sqlite3").read_bytes()


def test_personal_history_and_revocation(client, tmp_path):
    admin, _ = client
    seed_history(tmp_path)
    account = {"username": "Test Driver", "email": "user@example.org", "password": "sample passphrase", "role": "user", "driver": "D01"}
    assert admin.post("/api/accounts", json=account).status_code == 201
    assert admin.post("/api/accounts", json=account).status_code == 409
    user = admin.application.test_client()
    assert user.post("/api/login", json=account | {"role": "admin"}).status_code == 200
    assert user.get("/").location == "/user"
    page = user.get("/user?driver=D02")
    assert b"S01" in page.data and b"S02" not in page.data
    for url in ["/admin", "/employee", "/api/history", "/api/history/S02", "/api/stats",
                "/api/status", "/api/drivers", "/video-feed"]:
        assert user.get(url).status_code == 403
    for url in ["/api/start", "/api/stats/run", "/api/accounts", "/api/accounts/1/toggle"]:
        assert user.post(url, json=account).status_code == 403
    assert admin.post("/api/accounts/2/toggle").status_code == 200
    assert user.get("/user").location == "/login"
    assert user.post("/api/login", json=account).status_code == 401


def test_employee_permissions(client):
    admin, _ = client
    account = {"username": "Test Driver", "email": "employee@example.org", "password": "sample passphrase", "role": "employee"}
    assert admin.post("/api/accounts", json=account).status_code == 201
    employee = admin.application.test_client()
    assert employee.post("/api/login", json=account).status_code == 200
    assert employee.get("/").location == "/employee"
    assert employee.get("/employee").status_code == 200
    assert employee.get("/admin").status_code == 403
    assert employee.post("/api/accounts", json=account).status_code == 403
    assert employee.post("/api/accounts/1/toggle").status_code == 403
    assert employee.delete("/api/history").status_code == 403
    assert employee.delete("/api/drivers").status_code == 403
    assert employee.get("/api/stats").status_code == 200
    assert employee.post("/api/start", json=valid_settings(register_face=True)).status_code == 403
    for path, payload in [
        ("/api/start", valid_settings()),
        ("/api/upload-video", {}),
        ("/api/stop", {}),
        ("/api/command", {"action": "toggle_audio"}),
        ("/api/command", {"action": "true_label", "label": "Drowsy"}),
    ]:
        assert employee.post(path, json=payload).status_code == 403


def test_self_registration_is_personal_and_cannot_claim_history(tmp_path):
    seed_history(tmp_path)
    app = create_app(None, data_dir=tmp_path)
    visitor = app.test_client()
    account = {"username": "Test Driver", "email": "new@example.org", "password": "local user password"}
    assert visitor.post("/api/register", json=account).status_code == 403
    setup_admin(app.test_client())
    assert b'href="/register"' in visitor.get("/login").data
    assert b'href="/login"' in visitor.get("/register").data
    assert visitor.post("/api/register", json=account | {"password": "short"}).status_code == 400
    response = visitor.post("/api/register", json=account | {"role": "admin", "driver": "D01"})
    assert response.status_code == 200
    assert visitor.get("/").location == "/user"
    assert visitor.get("/admin").status_code == 403
    page = visitor.get("/user").data
    assert b"Test Driver" in page and b"&#34;D-" in page
    assert b"S01" not in page and b"S02" not in page
    visitor.post("/api/logout")
    assert visitor.post("/api/register", json=account).status_code == 409
    assert visitor.post("/api/login", json=account).status_code == 200
    assert visitor.get("/user").data == page


def test_personal_monitoring_is_owned_by_the_starting_account(client):
    admin, workers = client
    first, second = (admin.application.test_client() for _ in range(2))
    for index, visitor in enumerate((first, second)):
        account = {"username": "Test Driver", "email": f"user{index}@example.org", "password": "sample passphrase",
                   "role": "user", "driver": f"D0{index}"}
        assert admin.post("/api/accounts", json=account).status_code == 201
        assert visitor.post("/api/login", json=account).status_code == 200
    assert b"Start monitoring" in first.get("/user").data
    for changes in [{"driver": "D01"}, {"recognize_face": True}, {"video_upload": "x"}]:
        assert first.post("/api/start", json=changes).status_code == 403
    assert first.post("/api/start", json={"voice": True}).status_code == 202
    assert workers[0].settings["verify_identity"] and workers[0].settings["voice"]
    assert workers[0].settings["driver"] == "D00"
    assert not workers[0].settings["recognize_face"]
    assert b"Stop monitoring" in first.get("/user").data
    assert first.get("/api/status").json["running"]
    assert second.post("/api/start", json={}).status_code == 409
    assert second.get("/api/status").status_code == 403
    assert second.get("/video-feed").status_code == 403
    assert second.post("/api/stop").status_code == 403
    assert second.post("/api/command", json={"action": "recalibrate"}).status_code == 403
    assert first.post("/api/command", json={"action": "recalibrate"}).status_code == 200
    assert first.post("/api/stop").status_code == 200
    assert workers[0].stopped
    assert second.post("/api/start", json={}).status_code == 202
    assert first.get("/api/status").status_code == 403
    assert first.post("/api/logout").status_code == 200
    assert not workers[1].stopped
    assert second.post("/api/logout").status_code == 200
    assert workers[1].stopped


@pytest.mark.parametrize("count", [3, 75])
def test_personal_recording_playback_and_deletion(tmp_path, monkeypatch, count):
    import cv2
    import numpy as np
    import yaml
    import main
    from unittest.mock import Mock
    from pathlib import Path

    config = yaml.safe_load((Path(main.HERE) / "config.yaml").read_text(encoding="utf8"))
    config["logging"]["data_dir"] = str(tmp_path)
    camera = Mock()
    camera.read.side_effect = [(np.full((240, 320, 3), i, np.uint8), i / 10)
                               for i in range(count)] + [(None, None)]
    face = Mock()
    face.process.return_value = None
    monkeypatch.setattr(main, "ensure_face_model", lambda *_: None)
    monkeypatch.setattr(main, "FaceAnalyzer", lambda *_: face)
    monkeypatch.setattr(main, "FrameSource", lambda *_: camera)
    monkeypatch.setattr("monitor.identity.ensure_models", lambda *_: None)
    monkeypatch.setattr("monitor.identity.FaceIdentifier", lambda *_: Mock())
    app = create_app(lambda settings: main.MonitorWorker(config, settings),
                     {"objects": False, "audio": False}, data_dir=tmp_path)
    admin = app.test_client()
    setup_admin(admin)
    user, other = app.test_client(), app.test_client()
    for i, visitor in enumerate([user, other]):
        assert visitor.post("/api/register", json={"username": "Test Driver", "email": f"test{i}@example.org",
                                                    "password": "sample password"}).status_code == 200
    started = user.post("/api/start", json={})
    assert started.status_code == 202
    worker = app.extensions["monitor_controller"].drives[started.json["session_id"]].worker
    worker.thread.join(timeout=10)
    result = worker.snapshot()
    assert result["finished"] and result["saved"], result["error"]
    assert not result["video_error"]
    assert np.all(result["driver_frame"] == count - 1)
    assert not np.array_equal(result["driver_frame"], result["frame"])
    path, = (tmp_path / "recordings").glob("*.webm")
    if count == 75:
        assert float(path.with_suffix(".offset").read_text()) == pytest.approx(config["calibration"]["seconds"], abs=.15)
    video = cv2.VideoCapture(str(path))
    try:
        assert video.read()[0]
        assert video.get(cv2.CAP_PROP_FRAME_COUNT) / video.get(cv2.CAP_PROP_FPS) == pytest.approx(count/10, abs=.15)
    finally:
        video.release()
    url = "/user/recordings/S01"
    assert url.encode() in user.get("/user").data
    assert other.get(url).status_code == 404
    assert admin.get(url).status_code == 403
    with user.get(url, headers={"Range": "bytes=0-15"}) as clip:
        assert clip.status_code == 206
        assert clip.mimetype == "video/webm"
        assert clip.data == path.read_bytes()[:16]
    assert admin.delete("/api/history", json={"session_ids": ["S01"]}).status_code == 200
    assert not path.exists()
    assert user.get(url).status_code == 404


def test_admin_role_changes_preserve_history_and_revoke_access(client, tmp_path):
    admin, _ = client
    seed_history(tmp_path)
    visitor = admin.application.test_client()
    login = {"username": "Test Driver", "email": "driver@example.org", "password": "sample password"}
    assert admin.post("/api/accounts", json=login | {"role": "user", "driver": "D01"}).status_code == 201
    url = "/api/accounts/2/role"
    assert visitor.post(url, json={"role": "admin"}).status_code == 401
    assert visitor.post("/api/login", json=login).status_code == 200
    assert visitor.post(url, json={"role": "admin"}).status_code == 403
    assert admin.post("/api/accounts/1/role", json={"role": "user"}).status_code == 400
    assert admin.post(url, json={"role": "other"}).status_code == 400
    assert admin.post("/api/accounts/99/role", json={"role": "user"}).status_code == 404
    assert visitor.post("/api/start", json={}).status_code == 202
    assert admin.post(url, json={"role": "employee"}).status_code == 409
    assert visitor.post("/api/stop").status_code == 200
    for role in ("employee", "admin", "user"):
        assert admin.post(url, json={"role": role}).status_code == 200
        assert visitor.get("/").location == "/login"
        assert visitor.post("/api/login", json=login).status_code == 200
        assert visitor.get("/").location == "/" + role
        if role == "employee":
            assert visitor.post(url, json={"role": "admin"}).status_code == 403
        if role == "admin":
            assert visitor.get("/admin").status_code == 200
    page = visitor.get("/user").data
    assert b"S01" in page and b"S02" not in page
    assert visitor.get("/admin").status_code == 403


def test_staff_to_user_allocates_id_and_preserves_disabled_state(client):
    admin, _ = client
    visitor = admin.application.test_client()
    login = {"username": "Test Driver", "email": "staff@example.org", "password": "sample password"}
    assert admin.post("/api/accounts", json=login | {"role": "employee"}).status_code == 201
    assert admin.post("/api/accounts/2/toggle").status_code == 200
    assert admin.post("/api/accounts/2/role", json={"role": "user"}).status_code == 200
    assert visitor.post("/api/login", json=login).status_code == 401
    assert admin.post("/api/accounts/2/toggle").status_code == 200
    assert visitor.post("/api/login", json=login).status_code == 200
    page = visitor.get("/user").data
    assert b"Test Driver" in page and b"&#34;D-" in page


class PreviewWorker(FakeWorker):
    """Two distinguishable camera previews without accessing physical devices."""

    def snapshot(self):
        import numpy as np
        state = super().snapshot()
        import time
        camera = self.settings["camera"]
        state.update(frame=np.full((90, 160, 3), 40 + 160 * camera, dtype=np.uint8),
                     driver_frame=np.full((90, 160, 3), 120, dtype=np.uint8),
                     frame_version=time.monotonic_ns(), metrics={"driver": self.settings["driver"], "confidence": 0.92,
                                              "behavior": "Normal" if not camera else "Distracted"})
        return state


def test_employee_switches_live_drives_without_crossing_controls(tmp_path):
    import cv2
    import numpy as np

    app = create_app(PreviewWorker, data_dir=tmp_path)
    admin, staff = app.test_client(), app.test_client()
    setup_admin(admin)
    login = {"username": "Test Driver", "email": "staff@example.org", "password": "sample password"}
    admin.post("/api/accounts", json=login | {"role": "employee"})
    staff.post("/api/login", json=login)
    first = admin.post("/api/start", json=valid_settings(camera=0)).json["session_id"]
    second = admin.post("/api/start", json=valid_settings(camera=1, driver="D02")).json["session_id"]
    assert first != second
    assert staff.post("/api/stop").status_code == 403
    assert staff.post("/api/command", json={"action": "recalibrate"}).status_code == 403
    assert staff.get("/video-feed").status_code == 409
    for sid, driver, shade in [(second, "D02", 200), (first, "D01", 40)]:
        state = staff.get(f"/api/status?session={sid}").json
        assert state["metrics"]["driver"] == driver
        assert [item["session_id"] for item in state["live_sessions"]] == [first, second]
        with staff.get(f"/video-feed?session={sid}", buffered=False) as response:
            jpeg = next(response.response).split(b"\r\n\r\n")[1]
            frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            assert frame.mean() == pytest.approx(shade, abs=2)
    for action in ("recalibrate", "toggle_audio", "true_label"):
        assert staff.post(f"/api/command?session={second}", json={"action": action}).status_code == 403
    assert staff.post(f"/api/stop?session={second}").status_code == 403
    assert admin.post(f"/api/command?session={second}", json={"action": "recalibrate"}).status_code == 200
    drives = app.extensions["monitor_controller"].drives
    assert drives[first].worker.commands == []
    assert drives[second].worker.commands == [ord("c")]
    assert admin.post(f"/api/stop?session={second}").status_code == 200
    assert admin.post(f"/api/stop?session={second}").status_code == 409
    assert staff.get(f"/api/status?session={second}").json["finished"]
    assert staff.get("/api/status").json["session_id"] == first
    assert staff.get("/api/status").json["running"]


def test_two_personal_cameras_visible_to_staff_only(client):
    admin, workers = client
    users = [admin.application.test_client() for _ in range(2)]
    ids = []
    for i, user in enumerate(users):
        user.post("/api/register", json={"username": "Test Driver", "email": f"person{i}@example.org", "password": "sample password"})
        ids.append(user.post("/api/start", json={"camera": i}).json["session_id"])
    assert len(admin.get("/api/status").json["live_sessions"]) == 2
    for i, user in enumerate(users):
        state = user.get("/api/status").json
        assert "live_sessions" not in state and state["session_id"] == ids[i]
        other = ids[1-i]
        assert user.get(f"/api/status?session={other}").status_code == 403
        assert user.get(f"/video-feed?session={other}").status_code == 403
        assert user.post(f"/api/stop?session={other}").status_code == 403
        assert user.post("/api/start", json={"camera": 2}).status_code == 409
    users[0].post("/api/logout")
    assert workers[0].stopped and not workers[1].stopped
    assert users[1].get("/api/status").json["running"]


def test_simultaneous_csv_writers_keep_rows_separate(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from monitor.logger import SessionLogger
    from threading import Barrier

    barrier = Barrier(2)

    def write_drive(sid):
        logger = SessionLogger(tmp_path, sid, "driver-" + sid)
        barrier.wait()
        for second in range(30):
            logger.log_sample(second, {"Behavior": "Normal"})
        logger.log_session(30, {})
        logger.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(write_drive, ["S01", "S02"]))
    for filename, count in [("samples.csv", 30), ("sessions.csv", 1)]:
        with (tmp_path / filename).open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == count * 2
        for sid in ["S01", "S02"]:
            assert sum(row["Session_ID"] == sid and row["Driver_ID"] == "driver-" + sid
                       for row in rows) == count


def test_driver_gets_clean_preview_staff_gets_overlays(tmp_path):
    import cv2
    import numpy as np

    app = create_app(PreviewWorker, data_dir=tmp_path)
    admin, driver, employee = (app.test_client() for _ in range(3))
    setup_admin(admin)
    login = {"username": "Staff", "email": "staff@example.org", "password": "sample password"}
    admin.post("/api/accounts", json=login | {"role": "employee"})
    employee.post("/api/login", json=login)
    driver.post("/api/register", json=login | {"email": "driver@example.org"})
    sid = driver.post("/api/start", json={"camera": 0, "guided": True}).json["session_id"]
    for client, shade in [(driver, 120), (employee, 40), (admin, 40)]:
        status = client.get(f"/api/status?session={sid}").json
        assert status["has_frame"] and "driver_frame" not in status
        with client.get(f"/video-feed?session={sid}", buffered=False) as response:
            jpeg = next(response.response).split(b"\r\n\r\n")[1]
            frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            assert frame.mean() == pytest.approx(shade, abs=2)
