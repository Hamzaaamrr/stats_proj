"""Tests for the hand-gesture and chewing rules (no camera or models needed)."""
import math
import os
import sys

import numpy as np
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from monitor.hands import (CHIN, NOSE, FINGERS, LEFT_EAR, LIP_BOTTOM, LIP_LEFT, LIP_RIGHT, LIP_TOP, RIGHT_EAR,
                           WRIST, ChewingDetector, GestureTracker, face_geometry, fingers_straight,
                           is_gripping)
from monitor.objects import Detection, ObjectTracker

CONFIG = yaml.safe_load(open(os.path.join(ROOT, "config.yaml")))
CFG = CONFIG["gestures"]


def face(mouth_open=0.1):
    """A fake face 200 px wide: ears at x=100 and x=300, mouth at (200, 285)."""
    pts = np.zeros((478, 2))
    pts[LEFT_EAR], pts[RIGHT_EAR] = (100, 200), (300, 200)
    pts[NOSE], pts[CHIN] = (200, 250), (200, 340)
    pts[LIP_LEFT], pts[LIP_RIGHT] = (180, 285), (220, 285)
    gap = mouth_open * 40  # mouth width is 40 px
    pts[LIP_TOP], pts[LIP_BOTTOM] = (200, 285 - gap / 2), (200, 285 + gap / 2)
    return pts


def hand(x, y, gripping=True):
    """A fake hand around (x, y): wrist below, knuckles at (x, y), fingertips either
    far above the knuckles (open hand) or curled back near the wrist (gripping)."""
    pts = np.tile([x, y], (21, 1)).astype(float)
    pts[WRIST] = (x, y + 20)
    for knuckle, tip in FINGERS:
        pts[knuckle] = (x, y)
        pts[tip] = (x, y + 10) if gripping else (x, y - 25)
    return pts


GRIP_AT_EAR = hand(95, 205)
OPEN_AT_EAR = hand(95, 205, gripping=False)
GRIP_AT_MOUTH = hand(205, 290)
OPEN_AT_MOUTH = hand(205, 290, gripping=False)
ON_WHEEL = hand(200, 600)


def run(tracker, seconds, hands, pitch=0.0, start=0.0, mouth=lambda t: 0.1, step=0.1):
    status = None
    t = start
    while t < start + seconds - 1e-9:
        status = tracker.update(t, hands, face(mouth(t)), pitch)
        t += step
    return status, t


def chew(t):
    return 0.1 + 0.15 * (math.sin(2 * math.pi * 1.5 * t) > 0)  # 1.5 chews per second


def test_hand_shape():
    assert fingers_straight(OPEN_AT_EAR) == 4 and not is_gripping(OPEN_AT_EAR)
    assert fingers_straight(GRIP_AT_EAR) == 0 and is_gripping(GRIP_AT_EAR)


def test_face_geometry_measures_width_and_mouth():
    geo = face_geometry(face(0.5))
    assert geo.width == 200
    assert np.allclose(geo.mouth, (200, 285))
    assert math.isclose(geo.mouth_open, 0.5)


# ---- phone ----
def test_gripping_hand_held_at_ear_becomes_phone_call():
    tracker = GestureTracker(CFG)
    status, t = run(tracker, 2.0, [GRIP_AT_EAR])
    assert "phone" not in status.candidates          # not long enough yet
    status, _ = run(tracker, 1.5, [GRIP_AT_EAR], start=t)
    assert status.candidates["phone"][1] == "hand_at_ear"


def test_empty_open_hand_at_ear_is_not_a_phone():
    status, _ = run(GestureTracker(CFG), 6.0, [OPEN_AT_EAR])
    assert "phone" not in status.candidates


def test_opening_the_hand_resets_the_phone_timer():
    tracker = GestureTracker(CFG)
    _, t = run(tracker, 2.5, [GRIP_AT_EAR])
    _, t = run(tracker, 0.2, [OPEN_AT_EAR], start=t)  # shows an empty palm
    status, _ = run(tracker, 2.5, [GRIP_AT_EAR], start=t)
    assert "phone" not in status.candidates


def test_hands_on_the_wheel_flag_nothing():
    status, _ = run(GestureTracker(CFG), 5.0, [ON_WHEEL])
    assert status.candidates == {} and not status.hand_near_face


# ---- drinking ----
def test_drinking_needs_gripping_hand_and_head_tilted_back():
    status, _ = run(GestureTracker(CFG), 1.0, [GRIP_AT_MOUTH], pitch=0.0)
    assert "drink" not in status.candidates          # head level
    status, _ = run(GestureTracker(CFG), 1.0, [OPEN_AT_MOUTH], pitch=-15.0)
    assert "drink" not in status.candidates          # open hand over the mouth
    status, _ = run(GestureTracker(CFG), 1.0, [GRIP_AT_MOUTH], pitch=-15.0)
    assert status.candidates["drink"][1] == "hand_to_mouth+head_tilt"


# ---- eating ----
def test_bite_then_chewing_means_eating():
    tracker = GestureTracker(CFG)
    _, t = run(tracker, 0.6, [GRIP_AT_MOUTH])                  # short bite
    status, _ = run(tracker, 4.0, [ON_WHEEL], start=t, mouth=chew)
    assert status.chewing
    assert status.candidates["food"][1] == "bite+chewing"


def jaw_frames(tracker, start=0.6, seconds=4, fps=20, amplitude=2, head_motion=0, hz=1.5):
    for i in range(int(seconds * fps)):
        wave = math.sin(2 * math.pi * hz * i / fps)
        pts = face(0)
        pts[CHIN, 1] += amplitude * wave
        # Include camera distance changes and translation.
        pts = pts * (1 + 0.05 * wave) + 10
        yield tracker.update(start + i / fps, [], pts, pitch=head_motion * wave, yaw=0)


def test_closed_mouth_chewing_after_a_bite():
    for fps in (10, 20, 30):
        tracker = GestureTracker(CFG)
        run(tracker, 0.6, [GRIP_AT_MOUTH])
        statuses = list(jaw_frames(tracker, fps=fps))
        assert not any(s.chewing for s in statuses[:fps])
        assert statuses[-1].chewing
        assert statuses[-1].candidates["food"][1] == "bite+jaw_chewing"


def test_jaw_motion_needs_a_recent_bite():
    tracker = GestureTracker(CFG)
    assert not any(s.candidates for s in jaw_frames(tracker))
    run(tracker, 0.6, [GRIP_AT_MOUTH], start=5)
    tracker.update(5.6, [], face(0))
    assert not any(s.candidates for s in jaw_frames(tracker, start=16))


def test_jaw_rejects_nods_jitter_and_fast_vibration():
    for motion in (dict(head_motion=10), dict(amplitude=0.6), dict(hz=5, fps=40)):
        tracker = GestureTracker(CFG)
        run(tracker, 0.6, [GRIP_AT_MOUTH])
        assert not any(s.candidates for s in jaw_frames(tracker, **motion))


def test_jaw_motion_resets_when_face_is_lost_or_covered():
    for hands, landmarks in [([], None), ([GRIP_AT_MOUTH], face(0))]:
        tracker = GestureTracker(CFG)
        run(tracker, 0.6, [GRIP_AT_MOUTH])
        assert not any(s.chewing for s in jaw_frames(tracker, seconds=1.2))
        tracker.update(1.8, hands, landmarks)
        assert not any(s.chewing for s in jaw_frames(tracker, start=1.9, seconds=1.2))


def test_hand_resting_on_mouth_is_not_eating():
    tracker = GestureTracker(CFG)
    status, t = run(tracker, 5.0, [GRIP_AT_MOUTH], mouth=chew)  # 5 s: too long for a bite
    assert "food" not in status.candidates and not status.chewing
    status, _ = run(tracker, 4.0, [ON_WHEEL], start=t, mouth=chew)
    assert "food" not in status.candidates


def test_touching_mouth_with_open_hand_is_not_a_bite():
    tracker = GestureTracker(CFG)
    _, t = run(tracker, 0.6, [OPEN_AT_MOUTH])
    status, _ = run(tracker, 4.0, [ON_WHEEL], start=t, mouth=chew)
    assert "food" not in status.candidates


def test_repeated_hand_to_mouth_without_chewing_is_not_eating():
    tracker = GestureTracker(CFG)
    t = 0.0
    for _ in range(4):
        _, t = run(tracker, 0.5, [GRIP_AT_MOUTH], start=t)
        status, t = run(tracker, 1.5, [ON_WHEEL], start=t)
    assert "food" not in status.candidates


def test_talking_without_a_bite_is_not_eating():
    status, _ = run(GestureTracker(CFG), 5.0, [ON_WHEEL], mouth=chew)
    assert status.chewing and "food" not in status.candidates


def test_still_mouth_is_not_chewing():
    detector = ChewingDetector()
    assert not any(detector.update(i * 0.1, 0.1) for i in range(40))


def test_no_face_resets_everything():
    tracker = GestureTracker(CFG)
    run(tracker, 2.0, [GRIP_AT_EAR])
    status = tracker.update(2.5, [GRIP_AT_EAR], None)
    assert status.candidates == {}


# ---- YOLO help ----
def test_lower_bar_applies_to_drinks_only():
    face_box = (100, 100, 300, 300)
    weak_bottle = Detection("bottle", "drink", 0.3, (180, 250, 230, 330))
    weak_phone = Detection("cell phone", "phone", 0.3, (60, 150, 110, 260))
    weak_food = Detection("hot dog", "food", 0.3, (180, 250, 230, 330))
    plain, helped = ObjectTracker(CONFIG["objects"]), ObjectTracker(CONFIG["objects"])
    for _ in range(15):
        a = plain.update([weak_bottle], face_box)
        b = helped.update([weak_bottle, weak_phone, weak_food], face_box, assist=True)
    assert "drink" not in a.active
    assert "drink" in b.active
    assert "phone" not in b.active and "food" not in b.active
