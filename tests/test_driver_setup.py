from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import yaml

from monitor.alerts import AlertManager, MESSAGES, TONES
from monitor.calibration import GuidedCalibrator, camera_checks


def test_setup_pauses_for_bad_frames():
    face = SimpleNamespace(bbox=(25, 20, 75, 80), ear=.3)
    frame = np.full((100, 100, 3), 120, np.uint8)
    pose = (0, 0, 0)
    checks = camera_checks(frame, face, pose)
    assert set(checks.values()) == {"Ready"}
    assert camera_checks(frame, None, None)["face"] != "Ready"
    assert camera_checks(frame, face, (40, 0, 0))["position"] != "Ready"
    dark = camera_checks(frame * 0, face, pose)
    assert dark["lighting"] != "Ready"
    calibration = GuidedCalibrator(5, .75, .21)
    for i in range(7):
        assert not calibration.observe(i / 2, checks, face.ear, pose)
    assert not calibration.observe(10, dark, .1, pose)
    assert not calibration.observe(20, checks, face.ear, pose)
    assert calibration.progress(20) == .6
    for i in range(1, 5):
        calibration.observe(20 + i / 2, checks, face.ear, pose)
    assert calibration.done and calibration.result()["ear_threshold"] == .225


def test_warning_patterns_and_cooldown(monkeypatch):
    assert set(TONES) == set(MESSAGES)
    assert len(set(TONES.values())) == len(MESSAGES)
    thread = Mock()
    monkeypatch.setattr("monitor.alerts.threading.Thread", thread)
    alerts = AlertManager(cooldown=4)
    alerts.trigger("Drowsy")
    alerts.trigger("Eating")
    assert thread.call_count == 1
    assert thread.call_args.kwargs["args"] == ("Drowsy",)
    alerts.audio = False
    alerts.cooldown = 0
    alerts.trigger("Eating")
    assert thread.call_count == 1


def test_guided_drive_calibrates_then_scores(tmp_path, monkeypatch):
    import main
    from pathlib import Path
    from monitor.web import SessionHistory
    from monitor.personal_stats import dashboard

    cfg = yaml.safe_load(Path("config.yaml").read_text(encoding="utf8"))
    cfg["logging"]["data_dir"] = str(tmp_path)
    args = SimpleNamespace(driver="D01", test_mode=False, guided=True, video=None,
                           lighting="", camera_position="", glasses="", notes="", dashboard=True)
    analyzer = Mock()
    analyzer.process.return_value = None
    monkeypatch.setattr(main, "draw_face", lambda *args: None)
    monkeypatch.setattr(main, "pose_from_matrix", lambda *args: (0, 0, 0))
    args.verify_identity = True
    identifier = Mock()
    identifier.face_print.return_value = np.ones(128) / np.sqrt(128)
    runner = main.Runner(cfg, args, "S01", analyzer, None, AlertManager(audio=False), identifier)
    frame = np.full((240, 320, 3), 120, np.uint8)
    runner.step(frame.copy(), 0)
    runner.step(frame.copy(), 9)
    assert runner.logger is None
    analyzer.process.return_value = SimpleNamespace(bbox=(80, 40, 240, 200), ear=.3,
                                                     matrix=True, landmarks=None)
    for i in range(11):
        runner.step(frame.copy(), 10 + i / 2)
        if runner.driver_check and runner.driver_check.pending:
            runner.driver_check.pending.result(timeout=2)
    assert runner.calib["ok"]
    for i in range(60):
        runner.step(frame.copy(), 15.1 + i)
    live = runner.snapshot()
    assert live["samples"] == 60
    assert live["driver_status"] == "enrolled" and live["driver"] == "D01"
    assert identifier.face_print.call_count <= 8
    runner.finish()
    drives, stats = dashboard(SessionHistory(tmp_path), "D01", 1)
    assert drives["items"][0]["Verification"] == "enrolled"
    assert live["live_safety"] == drives["items"][0]["safety"]
