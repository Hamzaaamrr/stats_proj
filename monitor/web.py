"""Loopback-only web dashboard and local session API."""
import csv
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import cv2
from flask import Flask, Response, abort, g, jsonify, render_template, request, session, stream_with_context
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

from monitor.accounts import install_accounts
from monitor.employee import evidence
from monitor.recording import video_path
from monitor.logger import EVENT_FIELDS, SAMPLE_FIELDS, SESSION_FIELDS, next_session_id


ALLOWED_VIDEO_EXTENSIONS = {".avi", ".mkv", ".mov", ".mp4"}
TRUE_LABELS = ("Normal", "Drowsy", "Distracted", "Using Phone", "Eating", "Drinking")
HISTORY_FILES = (
    ("sessions.csv", SESSION_FIELDS),
    ("events.csv", EVENT_FIELDS),
    ("samples.csv", SAMPLE_FIELDS),
)


class StatsRunner:
    """Runs the R analysis (R_Stats/Run_all.R) and serves its CSV results."""

    def __init__(self, stats_dir, data_dir=None):
        self.stats_dir = Path(stats_dir)
        self.data_dir = Path(data_dir or self.stats_dir.parent / "data").resolve()
        self.output_dir = self.stats_dir / "output"
        self._lock = threading.Lock()

    @staticmethod
    def find_rscript():
        found = shutil.which("Rscript")
        if found:
            return found
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            candidates = sorted(Path(root, "R").glob("R-*/bin/Rscript.exe"),
                                key=lambda p: [int(n) if n.isdigit() else n
                                               for n in p.parent.parent.name[2:].split(".")])
            if candidates:
                return str(candidates[-1])
        return None

    def sessions(self):
        path = self.data_dir / "sessions.csv"
        if not path.exists():
            return []
        with path.open(newline="", encoding="utf-8-sig") as handle:
            return list(csv.DictReader(handle))

    def drivers(self):
        return sorted({row["Driver_ID"] for row in self.sessions() if row.get("Driver_ID")})

    def results(self, output_dir=None):
        output_dir = output_dir or self.output_dir
        tables = {}
        updated = None
        if output_dir.is_dir():
            for path in sorted(output_dir.glob("*.csv")):
                with path.open(newline="", encoding="utf-8-sig") as handle:
                    tables[path.stem] = list(csv.DictReader(handle))
                modified = path.stat().st_mtime
                updated = modified if updated is None else max(updated, modified)
        sessions = self.sessions()
        # Stat 6 rounds minutes and sorts by risk. Keep exact durations and trip order.
        trips = {row["Session_ID"]: row for row in sessions if row.get("Test_Mode") != "1"}
        scores = {row["Session"]: row["Risk_Score"] for row in tables.get("stat8_session_scores", [])}
        overview = []
        for row in tables.get("stat6_session_comparison", []):
            trip = trips.get(row["Session"])
            if trip and trip["Driver_ID"] == row["Driver"]:
                overview.append(dict(row, Duration_s=trip["Duration_s"], Start_Time=trip["Start_Time"],
                                     Score=scores.get(row["Session"])))
        return {
            "tables": tables,
            "overview": sorted(overview, key=lambda row: row["Start_Time"]),
            "drivers": sorted({row["Driver_ID"] for row in sessions if row.get("Driver_ID")}),
            "updated": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(updated)) if updated else None,
            "r_available": self.find_rscript() is not None,
        }

    def run(self, timeout=120, driver=""):
        rscript = self.find_rscript()
        if rscript is None:
            raise RuntimeError("R was not found. Install R or add Rscript to PATH.")
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("The analysis is already running.")
        try:
            # Run_all.R clears output before writing. Isolate filtered results.
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp) if driver else self.stats_dir
                if driver:
                    for script in self.stats_dir.glob("*.R"):
                        shutil.copyfile(script, work / script.name)
                completed = subprocess.run(
                    [rscript, "--vanilla", "Run_all.R"], cwd=str(work),
                    env=dict(os.environ, STATS_DATA_DIR=str(self.data_dir), STATS_DRIVER=driver),
                    capture_output=True, text=True, errors="replace", timeout=timeout)
                if completed.returncode == 0:
                    return self.results(work / "output")
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("The R analysis took too long and was stopped.") from exc
        finally:
            self._lock.release()
        if completed.returncode != 0:
            lines = [line for line in completed.stderr.splitlines() if line.strip()]
            raise RuntimeError("R stopped with an error: " + " ".join(lines[-4:]))


class SessionHistory:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)
        self.lock = threading.RLock()

    def list_sessions(self, offset=0, limit=25, driver=None):
        with self.lock:
            _fields, rows = self._read_csv("sessions.csv", SESSION_FIELDS)
            rows = [row for row in rows if row.get("Session_ID")]
            if driver is not None:
                rows = [row for row in rows if row["Driver_ID"] == driver]
            rows.sort(key=lambda row: row.get("Start_Time", ""), reverse=True)
            return {"items": rows[offset:None if limit is None else offset + limit], "total": len(rows)}

    def recording_for(self, session_id, driver):
        with self.lock:
            _, sessions = self._read_csv("sessions.csv", SESSION_FIELDS)
            for row in sessions:
                if row["Session_ID"] == session_id and row["Driver_ID"] == driver:
                    return video_path(self.data_dir, session_id, driver, row["Start_Time"])
        return None

    def get_session(self, session_id):
        with self.lock:
            _fields, sessions = self._read_csv("sessions.csv", SESSION_FIELDS)
            session = next(
                (row for row in sessions if row.get("Session_ID") == session_id),
                None,
            )
            if session is None:
                raise KeyError(session_id)
            _fields, events = self._read_csv("events.csv", EVENT_FIELDS)
            events = [row for row in events if row.get("Session_ID") == session_id]
            # One row per second: enough to draw the trip timeline.
            _fields, samples = self._read_csv("samples.csv", SAMPLE_FIELDS)
            timeline = [{"t": row.get("Time_s"), "behavior": row.get("Behavior")}
                        for row in samples if row.get("Session_ID") == session_id]
            return {"session": session, "events": events, "timeline": timeline}

    def delete_sessions(self, session_ids):
        selected = set(session_ids)
        if not selected:
            raise ValueError("Select at least one session to delete.")

        with self.lock:
            _fields, sessions = self._read_csv("sessions.csv", SESSION_FIELDS)
            existing = {row.get("Session_ID") for row in sessions if row.get("Session_ID")}
            missing = selected - existing
            if missing:
                raise KeyError(", ".join(sorted(missing)))

            staged = {}
            deleted_counts = {}
            for filename, default_fields in HISTORY_FILES:
                path = self.data_dir / filename
                if not path.exists():
                    continue
                fields, rows = self._read_csv(filename, default_fields)
                retained = [row for row in rows if row.get("Session_ID") not in selected]
                deleted_counts[filename] = len(rows) - len(retained)
                staged[path] = self._stage_csv(path, fields, retained)

            videos = [video_path(self.data_dir, row["Session_ID"], row["Driver_ID"], row["Start_Time"])
                      for row in sessions if row["Session_ID"] in selected]
            offsets = [clip.with_suffix(".offset") for clip in videos]
            self._replace_csvs(staged, videos + offsets)
            return {
                "deleted_sessions": sorted(selected),
                "deleted_counts": deleted_counts,
            }

    def _read_csv(self, filename, default_fields):
        path = self.data_dir / filename
        if not path.exists() or path.stat().st_size == 0:
            return list(default_fields), []
        with path.open("r", newline="", encoding="utf-8-sig") as source:
            reader = csv.DictReader(source)
            if reader.fieldnames is None or "Session_ID" not in reader.fieldnames:
                raise RuntimeError(f"History file has an invalid header: {path}")
            return reader.fieldnames, list(reader)

    def _stage_csv(self, path, fields, rows):
        descriptor, temporary = tempfile.mkstemp(
            prefix=".history-", suffix=".tmp", dir=str(self.data_dir))
        try:
            with os.fdopen(descriptor, "w", newline="", encoding="utf-8") as destination:
                writer = csv.DictWriter(destination, fieldnames=fields, extrasaction="ignore")
                writer.writeheader()
                writer.writerows(rows)
        except Exception:
            try:
                os.remove(temporary)
            except FileNotFoundError:
                pass
            raise
        return temporary

    def _replace_csvs(self, staged, videos=()):
        moved_videos = {}
        backups = {}
        replaced = []
        preserve_backups = set()
        try:
            for path in staged:
                descriptor, backup = tempfile.mkstemp(
                    prefix=".history-backup-", suffix=".tmp", dir=str(self.data_dir))
                os.close(descriptor)
                backups[path] = backup
                shutil.copy2(path, backup)

            # A playing clip may be locked on Windows. Fail before changing history.
            for clip in videos:
                if clip.is_file():
                    backup = clip.with_name(clip.name + ".deleting")
                    clip.rename(backup)
                    moved_videos[clip] = backup
            for path, temporary in staged.items():
                os.replace(temporary, path)
                replaced.append(path)
        except Exception as exc:
            rollback_errors = []
            for clip, backup in moved_videos.items():
                try:
                    backup.rename(clip)
                except OSError as rollback_exc:
                    preserve_backups.add(str(backup))
                    rollback_errors.append(rollback_exc)
            for path in reversed(replaced):
                try:
                    os.replace(backups[path], path)
                    backups.pop(path, None)
                except Exception as rollback_exc:
                    preserve_backups.add(backups[path])
                    rollback_errors.append(rollback_exc)
            if rollback_errors:
                raise RuntimeError(
                    "Session deletion failed and one or more files could not be restored. "
                    f"Recovery copies remain at: {', '.join(sorted(preserve_backups))}"
                ) from rollback_errors[0]
            raise RuntimeError(
                "Session deletion failed. Close any playing recordings and try again."
            ) from exc
        finally:
            temporary_files = list(staged.values()) + [
                backup for backup in backups.values() if backup not in preserve_backups
            ]
            for temporary in temporary_files:
                try:
                    os.remove(temporary)
                except FileNotFoundError:
                    pass

        for backup in moved_videos.values():
            backup.unlink(missing_ok=True)


@dataclass
class LiveDrive:
    session_id: str
    owner: int | None
    worker: object
    camera: int | None
    driver: str
    test_mode: bool

    def snapshot(self, *, driver_view=False):
        state = self.worker.snapshot()
        clean_frame = state.pop("driver_frame", None)
        if driver_view:
            state["frame"] = clean_frame
        state.update(session_id=self.session_id, running=not state["finished"],
                     has_frame=state["frame"] is not None, test_mode=self.test_mode)
        return state


class WebSessionController:
    def __init__(self, worker_factory, data_dir, initial_video=""):
        self.worker_factory = worker_factory
        self.initial_video = initial_video
        self.lock = threading.Lock()
        self.drives = {}
        self.completed = {}
        self.last_number = 0
        self.uploads = {}
        self.history = SessionHistory(data_dir)

    def add_video(self, uploaded_file):
        filename = secure_filename(uploaded_file.filename or "")
        extension = os.path.splitext(filename)[1].lower()
        if not filename or extension not in ALLOWED_VIDEO_EXTENSIONS:
            raise ValueError("Choose an AVI, MKV, MOV, or MP4 video.")

        descriptor, path = tempfile.mkstemp(prefix="driver-monitor-", suffix=extension)
        os.close(descriptor)
        try:
            uploaded_file.save(path)
        except Exception:
            os.remove(path)
            raise

        with self.lock:
            self._purge_expired_uploads()
            upload_id = uuid.uuid4().hex
            self.uploads[upload_id] = (path, time.monotonic())
        return upload_id

    def _collect(self):
        # Keep only lightweight completion notices for clients still polling.
        for sid, drive in list(self.drives.items()):
            state = drive.snapshot()
            if state["finished"]:
                state.update(frame=None, has_frame=False)
                self.completed[sid] = (drive.owner, state)
                del self.drives[sid]
        while len(self.completed) > 64:
            del self.completed[next(iter(self.completed))]

    def start(self, settings, owner=None):
        with self.lock:
            self._purge_expired_uploads()
            self._collect()
            upload_id = settings.pop("video_upload", "")
            camera = None if upload_id or (self.initial_video and owner is None) else settings["camera"]
            for drive in self.drives.values():
                if owner is not None and drive.owner == owner:
                    raise RuntimeError("Your drive is already running.")
                if camera is not None and drive.camera == camera:
                    raise RuntimeError(f"Camera {camera} is already in use. Choose another camera or video.")

            # Reserve the ID before a worker starts loading models or writing CSV rows.
            self.last_number = max(self.last_number + 1, int(next_session_id(self.history.data_dir)[1:]))
            sid = settings["session_id"] = f"S{self.last_number:02d}"
            if upload_id:
                upload = self.uploads.pop(upload_id, None)
                if upload is None:
                    raise ValueError("The uploaded video expired. Please select it again.")
                settings["video"] = settings["temporary_video"] = upload[0]
            elif self.initial_video and owner is None:
                settings["video"] = self.initial_video

            try:
                worker = self.worker_factory(settings)
                drive = LiveDrive(sid, owner, worker, camera, settings["driver"], settings["test_mode"])
                worker.start()
            except Exception:
                if settings.get("temporary_video"):
                    Path(settings["temporary_video"]).unlink(missing_ok=True)
                raise
            self.drives[sid] = drive
            return drive.snapshot()

    def monitoring(self, owner):
        with self.lock:
            self._collect()
            return any(d.owner == owner for d in self.drives.values())

    def _select(self, owner, sid, *, require_target=False):
        if sid:
            drive = self.drives.get(sid)
            if owner is not None and (not drive or drive.owner != owner):
                abort(403)
            return drive
        if owner is not None:
            return next((d for d in self.drives.values() if d.owner == owner), None)
        if require_target and len(self.drives) > 1:
            raise RuntimeError("Select a live session first.")
        return next(iter(self.drives.values()), None)

    def target(self, owner, sid, if_active=False):
        with self.lock:
            self._collect()
            drive = self._select(owner, sid, require_target=True)
            if not drive and not if_active:
                if owner is not None:
                    abort(403)
                raise RuntimeError("This session is no longer live.")
            return drive

    def stop(self, owner=None, if_active=False, sid=None):
        drive = self.target(owner, sid, if_active)
        if drive:
            drive.worker.stop()

    def command(self, action, label="", owner=None, sid=None):
        keys = {"recalibrate": ord("c"), "toggle_audio": ord("m"), "speech_failed": ord("v")}
        if action == "true_label":
            if label not in TRUE_LABELS:
                raise ValueError("Choose a valid true label.")
            key = ord("0") + TRUE_LABELS.index(label)
        elif action in keys:
            key = keys[action]
        else:
            raise ValueError("Unknown dashboard action.")
        self.target(owner, sid).worker.command(key)

    def delete_sessions(self, session_ids):
        with self.lock:
            self._collect()
            if self.drives:
                raise RuntimeError("Stop all live sessions before deleting history.")
            return self.history.delete_sessions(session_ids)

    def snapshot(self, owner=None, sid=None):
        with self.lock:
            self._collect()
            # A personal dashboard can only resolve its own current or recently finished drive.
            if owner is not None and not sid and not self.drives:
                sid = next(reversed(self.completed), None)
            if sid and sid in self.completed:
                previous_owner, state = self.completed[sid]
                if owner is not None and previous_owner != owner:
                    abort(403)
                result = state.copy()
            else:
                drive = self._select(owner, sid)
                if not drive and owner is not None:
                    abort(403)
                result = drive.snapshot() if drive else dict(
                    running=False, finished=bool(sid), message="Ready to start monitoring.",
                    error="", session_id=sid or "", saved=False, metrics={}, has_frame=False)
            if owner is None:
                result["live_sessions"] = []
                for item in self.drives.values():
                    metrics = item.worker.snapshot()["metrics"]
                    result["live_sessions"].append(dict(
                        session_id=item.session_id, driver=metrics.get("driver") or item.driver,
                        camera=item.camera, behavior=metrics.get("behavior") or "Starting",
                        elapsed=metrics.get("elapsed", 0), samples=metrics.get("samples", 0),
                        required=metrics.get("required", 60), safety=metrics.get("live_safety"),
                        face=metrics.get("face_detected"), test=item.test_mode,
                        started=metrics.get("started"), incident=metrics.get("incident_start"), recent=metrics.get("incidents", ())[:3]))
            return result

    def _purge_expired_uploads(self):
        cutoff = time.monotonic() - 3600
        expired = [key for key, (_path, created) in self.uploads.items() if created < cutoff]
        for key in expired:
            path, _created = self.uploads.pop(key)
            try:
                os.remove(path)
            except FileNotFoundError:
                pass


def _validated_settings(data):
    if not isinstance(data, dict):
        raise ValueError("Session settings must be provided as JSON.")

    driver = str(data.get("driver", "")).strip()
    if not driver or len(driver) > 40:
        raise ValueError("Driver ID must contain between 1 and 40 characters.")

    camera = data.get("camera", 0)
    if isinstance(camera, bool):
        raise ValueError("Camera index must be a non-negative integer.")
    try:
        camera = int(camera)
    except (TypeError, ValueError) as exc:
        raise ValueError("Camera index must be a non-negative integer.") from exc
    if camera < 0:
        raise ValueError("Camera index must be a non-negative integer.")

    lighting = str(data.get("lighting", ""))
    position = str(data.get("camera_position", ""))
    glasses = str(data.get("glasses", ""))
    if lighting not in ("", "bright", "dim", "night"):
        raise ValueError("Choose a valid lighting option.")
    if position not in ("", "front", "left-45", "right-45"):
        raise ValueError("Choose a valid camera position.")
    if glasses not in ("", "yes", "no"):
        raise ValueError("Choose a valid glasses option.")

    return {
        "driver": driver,
        "camera": camera,
        "video": "",
        "video_upload": str(data.get("video_upload", "")),
        "lighting": lighting,
        "camera_position": position,
        "glasses": glasses,
        "test_mode": data.get("test_mode") is True,
        "objects": data.get("objects") is True,
        "audio": data.get("audio") is True,
        "voice": data.get("voice") is True,
        "recognize_face": data.get("recognize_face") is True,
        "register_face": data.get("register_face") is True,
    }


def create_app(worker_factory, defaults=None, initial_video="", data_dir=None):
    web_dir = os.path.join(os.path.dirname(__file__), "web_ui")
    app = Flask(
        __name__,
        template_folder=web_dir,
        static_folder=web_dir,
        static_url_path="/assets",
    )
    app.config["MAX_CONTENT_LENGTH"] = 512 * 1024 * 1024
    if data_dir is None:
        data_dir = os.path.join(os.path.dirname(__file__), "..", "data")
    controller = WebSessionController(worker_factory, data_dir, initial_video)
    app.extensions["monitor_controller"] = controller
    stats = StatsRunner(Path(__file__).resolve().parent.parent / "R_Stats", data_dir)
    from monitor.identity import FaceBook
    faces = FaceBook(data_dir)
    defaults = defaults or {}

    @app.after_request
    def add_security_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; "
            "script-src 'self'; connect-src 'self'; object-src 'none'; "
            "base-uri 'self'; frame-ancestors 'none'; form-action 'self'"
        )
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def file_too_large(_error):
        return jsonify(error="Video upload is too large (maximum 512 MB)."), 413

    @app.before_request
    def allow_loopback_requests_only():
        if (request.endpoint == "static" and not request.path.endswith((".css", ".js"))
                and request.path not in ("/assets/driver-sense-logo.png", "/assets/driver-sense.svg")):
            abort(404)
        host = request.host.rsplit(":", 1)[0].strip("[]").lower()
        if host not in ("127.0.0.1", "localhost"):
            abort(403)

        origin = request.headers.get("Origin")
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and origin:
            if origin != request.host_url.rstrip("/"):
                abort(403)

    active_account = install_accounts(app, data_dir, controller, defaults.get("camera", 0))

    def personal_owner():
        return g.account["id"] if g.account["role"] == "user" else None

    @app.get("/employee")
    def index():
        return render_template("index.html", defaults=defaults)

    @app.get("/api/status")
    def status():
        current = controller.snapshot(personal_owner(), request.args.get("session"))
        if personal_owner() is not None:
            current["metrics"] = dict(current["metrics"])
            current["metrics"].pop("incidents", None)
        current.pop("frame", None)
        current.pop("frame_version", None)
        return jsonify(current)

    @app.get("/api/history")
    def history():
        try:
            limit = int(request.args.get("limit", 25))
            offset = int(request.args.get("offset", 0))
        except ValueError:
            return jsonify(error="History page must use numeric offset and limit values."), 400
        if not 1 <= limit <= 100 or offset < 0:
            return jsonify(error="History page is out of range."), 400
        return jsonify(controller.history.list_sessions(offset, limit))

    @app.get("/api/history/<session_id>")
    def session_detail(session_id):
        try:
            detail = controller.history.get_session(session_id)
            if request.args.get("evidence") == "1":
                detail["evidence"] = render_template("evidence.html", staff=True,
                                                    drive=evidence(controller.history, detail))
            return jsonify(detail)
        except KeyError:
            return jsonify(error="Session was not found."), 404

    @app.delete("/api/history")
    def delete_history():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("session_ids"), list):
            return jsonify(error="Provide session_ids as a JSON list."), 400
        session_ids = data["session_ids"]
        if (not session_ids or len(session_ids) > 100
                or any(not isinstance(value, str) or not value.strip() for value in session_ids)):
            return jsonify(error="Select between 1 and 100 valid sessions."), 400
        try:
            result = controller.delete_sessions(session_ids)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except KeyError:
            return jsonify(error="One or more selected sessions no longer exist."), 404
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 409
        return jsonify(result)

    @app.get("/api/drivers")
    def registered_drivers():
        return jsonify(drivers=faces.drivers())

    @app.delete("/api/drivers")
    def delete_driver_face():
        data = request.get_json(silent=True)
        driver = data.get("driver") if isinstance(data, dict) else None
        if not isinstance(driver, str) or not driver.strip():
            return jsonify(error="Choose a driver to remove."), 400
        try:
            faces.delete(driver)
        except KeyError:
            return jsonify(error=f"No saved face for {driver}."), 404
        return jsonify(drivers=faces.drivers())

    @app.get("/api/stats")
    def stats_results():
        return jsonify(stats.results())

    @app.post("/api/stats/run")
    def stats_run():
        driver = request.args.get("driver", "")
        if driver and driver not in stats.drivers():
            return jsonify(error="Unknown driver."), 400
        try:
            return jsonify(stats.run(driver=driver))
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 409

    @app.post("/api/upload-video")
    def upload_video():
        video = request.files.get("video")
        if video is None:
            return jsonify(error="Choose a video to upload."), 400
        try:
            upload_id = controller.add_video(video)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(upload_id=upload_id)

    @app.post("/api/start")
    def start():
        try:
            data = request.get_json(silent=True)
            if personal_owner() is not None:
                if not isinstance(data, dict) or set(data) - {"driver", "camera", "guided", "voice"} or (
                        "driver" in data and data["driver"] != g.account["driver"]):
                    abort(403)
                guided = data.get("guided") is True
                voice = data.get("voice") is True
                data = {"driver": g.account["driver"], "camera": data.get("camera", defaults.get("camera", 0)),
                        "objects": defaults.get("objects", True), "audio": defaults.get("audio", True)}
            settings = _validated_settings(data)
            if settings["register_face"] and g.account["role"] != "admin":
                abort(403)
            if personal_owner() is not None:
                settings["record_video"] = True
                settings["verify_identity"] = True
                settings["voice"] = voice
                settings["guided"] = guided
            state = controller.start(settings, personal_owner())
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 409
        state.pop("frame", None)
        state.pop("frame_version", None)
        return jsonify(state), 202

    @app.post("/api/stop")
    def stop():
        try:
            controller.stop(personal_owner(), sid=request.args.get("session"))
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 409
        return jsonify(message="Stopping session and saving data.")

    @app.post("/api/command")
    def command():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify(error="Command must be provided as JSON."), 400
        try:
            if personal_owner() is not None and data.get("action") not in ("recalibrate", "toggle_audio", "speech_failed"):
                abort(403)
            controller.command(data.get("action", ""), data.get("label", ""), personal_owner(),
                               request.args.get("session"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 409
        return jsonify(message="Command accepted.")

    @app.get("/video-feed")
    def video_feed():
        token = session["token"]
        owner = personal_owner()
        try:
            drive = controller.target(owner, request.args.get("session"))
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 409

        @stream_with_context
        def generate():
            check_at = 0
            last_version = -1
            next_send = 0
            wait_for_frame = getattr(drive.worker, "wait_for_frame", None)
            while True:
                if time.monotonic() >= check_at:
                    if not active_account(token):
                        break
                    check_at = time.monotonic() + 1
                # Wake on camera updates. Limit each viewer to 30 JPEGs per second.
                if wait_for_frame:
                    wait_for_frame(last_version)
                delay = next_send - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                # Bind the stream to this worker even if a different drive starts.
                current = drive.snapshot(driver_view=owner is not None)
                frame = current["frame"]
                version = current["frame_version"]
                next_send = time.monotonic() + 1 / 30
                if frame is not None and version != last_version:
                    encoded, jpeg = cv2.imencode(
                        ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 78])
                    if encoded:
                        last_version = version
                        yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n"
                               + jpeg.tobytes() + b"\r\n")
                if current["finished"]:
                    break


        return Response(
            generate(),
            mimetype="multipart/x-mixed-replace; boundary=frame",
            headers={"X-Accel-Buffering": "no"},
        )

    return app
