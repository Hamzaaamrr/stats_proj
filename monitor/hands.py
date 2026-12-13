"""Hand gestures and chewing: clues that work even when YOLO can't see the object.

MediaPipe Hand Landmarker finds 21 points on each hand. We compare them with the
face (from the face landmarks) and look for three gestures:

    gripping hand held at the ear for 3 s     -> phone call   (Using Phone)
    gripping hand at the mouth + head back    -> drinking     (any cup, can or bottle)
    short gripping hand-to-mouth visit,
      then chewing                            -> eating       (any food)

"Gripping" means the fingers are bent around something. An open hand (fingers
straight, e.g. showing an empty palm or touching the face) never counts.

Chewing = repeated lip or jaw movement, including chewing with closed lips.
It is only measured while no hand covers the mouth (a hand over the
lips makes them look like they move). Talking looks similar, so chewing alone
never counts as eating: a bite (short visit with a gripping hand) must come first.

All distances are in "face widths", so the rules work near or far from the camera.
"""
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

HAND_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
                  "hand_landmarker/float16/latest/hand_landmarker.task")

# Face landmark indices (MediaPipe face mesh, 478 points)
LEFT_EAR, RIGHT_EAR = 234, 454           # outer edges of the face, at ear height
NOSE, CHIN = 1, 152
LIP_TOP, LIP_BOTTOM, LIP_LEFT, LIP_RIGHT = 13, 14, 61, 291
# Hand landmark indices (21 points)
PALM = [0, 5, 9, 13, 17]                 # wrist + finger knuckles
TIPS = [4, 8, 12]                        # thumb, index and middle finger tips
WRIST = 0
FINGERS = [(5, 8), (9, 12), (13, 16), (17, 20)]  # (knuckle, tip) of index..pinky


def fingers_straight(hand, ratio=1.6):
    """How many of the 4 fingers are straight. A finger is straight when its tip is
    much further from the wrist than its knuckle; bent around an object, it isn't."""
    hand = np.asarray(hand, dtype=float)
    straight = 0
    for knuckle, tip in FINGERS:
        base = np.linalg.norm(hand[knuckle] - hand[WRIST])
        if base > 1e-6 and np.linalg.norm(hand[tip] - hand[WRIST]) / base >= ratio:
            straight += 1
    return straight


def is_gripping(hand):
    """True when most fingers are bent, as when holding a phone, bottle or food."""
    return fingers_straight(hand) <= 1


@dataclass
class FaceGeometry:
    mouth: np.ndarray
    ears: tuple
    width: float
    mouth_open: float  # lip gap divided by mouth width (0 = closed)
    jaw_ratio: float   # nose-to-chin distance divided by face width


def face_geometry(landmarks):
    """Turns the 478 face points into the few things the gesture rules need."""
    pts = np.asarray(landmarks, dtype=float)
    width = float(np.linalg.norm(pts[LEFT_EAR] - pts[RIGHT_EAR]))
    mouth = pts[[LIP_TOP, LIP_BOTTOM, LIP_LEFT, LIP_RIGHT]].mean(axis=0)
    mouth_width = float(np.linalg.norm(pts[LIP_LEFT] - pts[LIP_RIGHT])) or 1.0
    mouth_open = float(np.linalg.norm(pts[LIP_TOP] - pts[LIP_BOTTOM])) / mouth_width
    width = max(width, 1.0)
    jaw_ratio = float(np.linalg.norm(pts[CHIN] - pts[NOSE])) / width
    return FaceGeometry(mouth, (pts[LEFT_EAR], pts[RIGHT_EAR]), width, mouth_open, jaw_ratio)


def hand_key_points(hand):
    """Palm center plus three fingertips, as a (4, 2) array."""
    hand = np.asarray(hand, dtype=float)
    return np.vstack([hand[PALM].mean(axis=0), hand[TIPS]])


def distance_to(hand, point, width):
    """Closest key point of the hand to a face point, in face widths."""
    return float(np.min(np.linalg.norm(hand_key_points(hand) - point, axis=1))) / width


def hand_at_ear(hand, geo, radius):
    palm = hand_key_points(hand)[0]
    for ear in geo.ears:
        level = abs(palm[1] - ear[1]) / geo.width < 0.8   # roughly at ear height
        if level and distance_to(hand, ear, geo.width) < radius:
            return True
    return False


def hand_at_mouth(hand, geo, radius):
    return distance_to(hand, geo.mouth, geo.width) < radius


class ChewingDetector:
    """Counts open-close cycles of the mouth over the last few seconds."""

    def __init__(self, window=4.0, min_amplitude=0.06, min_cycles=3, max_hz=3.5):
        self.window, self.min_amplitude = window, min_amplitude
        self.min_cycles, self.max_hz = min_cycles, max_hz
        self.values = deque()

    def update(self, t, mouth_open):
        if mouth_open is None:
            self.values.clear()
            return False
        self.values.append((t, mouth_open))
        while self.values and t - self.values[0][0] > self.window:
            self.values.popleft()
        if len(self.values) < 8:
            return False
        v = np.array([x for _, x in self.values])
        if v.max() - v.min() < self.min_amplitude:
            return False                       # mouth barely moving
        middle = (v.max() + v.min()) / 2
        above = v > middle
        crossings = int(np.count_nonzero(above[1:] != above[:-1]))
        cycles = crossings / 2
        span = self.values[-1][0] - self.values[0][0]
        return cycles >= self.min_cycles and (span <= 0 or cycles / span <= self.max_hz)


class JawDetector:
    """Count repeated chin movements while the head is relatively still."""

    def __init__(self, cfg):
        self.window = cfg["chew_window"]
        self.cycles = cfg["chew_min_cycles"]
        self.amplitude = cfg.get("jaw_min_amplitude", 0.012)
        self.pose_limit = cfg.get("jaw_pose_limit", 5)
        self.values = deque()

    def update(self, t, ratio, pitch, yaw):
        # Nodding and turning can change the apparent nose-to-chin distance.
        if not self.values or t - self.values[-1][0] > 0.4:
            self.values.clear()
            self.pitch, self.yaw = pitch, yaw
        for angle, baseline in ((pitch, self.pitch), (yaw, self.yaw)):
            if angle is not None and baseline is not None and abs(angle - baseline) > self.pose_limit:
                self.values.clear()
                self.pitch, self.yaw = pitch, yaw
                break

        self.values.append((t, ratio))
        while self.values and t - self.values[0][0] > self.window:
            self.values.popleft()
        if len(self.values) < 8:
            return False

        # Smooth isolated landmark jumps. Count a reversal only after the chin
        # travels the minimum distance, so a single large movement plus jitter
        # cannot stand in for several chews.
        values = np.array([value for _, value in self.values])
        smooth = np.median(np.lib.stride_tricks.sliding_window_view(values, 3), axis=1)
        low = high = smooth[0]
        direction = 0
        turns = []
        for (when, _), value in zip(list(self.values)[1:-1], smooth):
            low, high = min(low, value), max(high, value)
            if direction != 1 and value - low >= self.amplitude:
                direction, high = 1, value
                turns.append(when)
            elif direction != -1 and high - value >= self.amplitude:
                direction, low = -1, value
                turns.append(when)
        if len(turns) < 2 * self.cycles or t - turns[-1] > 0.8:
            return False
        # Two reversals per chew. Measure the rate during motion, not pauses.
        recent = turns[-2 * self.cycles:]
        span = recent[-1] - recent[0]
        return span > 0 and 0.75 <= (len(recent) - 1) / (2 * span) <= 3.5


@dataclass
class GestureStatus:
    candidates: dict = field(default_factory=dict)  # group -> (confidence, trigger)
    hand_near_face: bool = False                     # lets YOLO accept weaker detections
    hands: list = field(default_factory=list)
    chewing: bool = False


class GestureTracker:
    """Turns hands + face over time into phone / drink / food clues."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.chewing = ChewingDetector(cfg["chew_window"], cfg["chew_min_amplitude"], cfg["chew_min_cycles"])
        self.jaw = JawDetector(cfg)
        self.ear_since = None
        self.ear_last = -1e9
        self.drink_since = None
        self.visit_start = None        # when a hand arrived at the mouth
        self.visit_frames = 0
        self.visit_grip_frames = 0
        self.last_bite = -1e9          # end of the last short gripping visit
        self.last = GestureStatus()

    def update(self, t, hands, landmarks, pitch=None, yaw=None):
        """hands: list of (21, 2) pixel arrays. landmarks: face points or None.
        pitch: head pitch relative to calibration (negative = tilted back)."""
        cfg = self.cfg
        status = GestureStatus(hands=hands or [])
        if landmarks is None:
            self.chewing.update(t, None)
            self.jaw.values.clear()
            self.ear_since = self.drink_since = self.visit_start = None
            self.last = status
            return status
        geo = face_geometry(landmarks)
        at_ear = [h for h in status.hands if hand_at_ear(h, geo, cfg["ear_radius"])]
        at_mouth = [h for h in status.hands if hand_at_mouth(h, geo, cfg["mouth_radius"])]
        status.hand_near_face = bool(at_ear or at_mouth) or any(
            distance_to(h, geo.mouth, geo.width) < cfg["near_face_radius"] for h in status.hands)
        # A hand covering the mouth makes both measurements unreliable.
        status.chewing = self.chewing.update(t, None if at_mouth else geo.mouth_open)

        # Phone call: a GRIPPING hand held at the ear. An open hand resets the timer
        # at once; a hand briefly lost by the tracker (under 0.5 s) is forgiven.
        if any(is_gripping(h) for h in at_ear):
            self.ear_last = t
            if self.ear_since is None:
                self.ear_since = t
        elif at_ear or t - self.ear_last > 0.5:
            self.ear_since = None
        if self.ear_since is not None and t - self.ear_since >= cfg["ear_seconds"]:
            held = t - self.ear_since
            status.candidates["phone"] = (round(min(0.85, 0.55 + 0.05 * held), 3), "hand_at_ear")

        # Bites: a short visit to the mouth with a gripping hand. Resting a hand on
        # the mouth for a long time, or touching it with an open hand, is not a bite.
        if at_mouth:
            if self.visit_start is None:
                self.visit_start, self.visit_frames, self.visit_grip_frames = t, 0, 0
            self.visit_frames += 1
            self.visit_grip_frames += any(is_gripping(h) for h in at_mouth)
        elif self.visit_start is not None:
            length = t - self.visit_start
            gripped = self.visit_grip_frames >= 0.5 * self.visit_frames
            if cfg["bite_min_seconds"] <= length <= cfg["bite_max_seconds"] and gripped:
                self.last_bite = t
            self.visit_start = None

        # Drinking: a gripping hand at the mouth while the head tilts back.
        tilted = pitch is not None and pitch <= -cfg["drink_tilt"]
        if tilted and any(is_gripping(h) for h in at_mouth):
            if self.drink_since is None:
                self.drink_since = t
        else:
            self.drink_since = None
        if self.drink_since is not None and t - self.drink_since >= cfg["drink_seconds"]:
            status.candidates["drink"] = (0.7, "hand_to_mouth+head_tilt")

        # Only look for subtle jaw motion after a bite, once the hand is gone.
        recent_bite = t - self.last_bite <= cfg["chew_after_visit"]
        if at_mouth or not recent_bite:
            self.jaw.values.clear()
        else:
            jaw_chewing = self.jaw.update(t, geo.jaw_ratio, pitch, yaw)
            if status.chewing or jaw_chewing:
                trigger = "bite+chewing" if status.chewing else "bite+jaw_chewing"
                status.chewing = True
                status.candidates["food"] = (0.65, trigger)

        self.last = status
        return status


class HandTracker:
    """Runs the MediaPipe Hand Landmarker. detect(frame) -> list of (21, 2) pixel arrays."""

    def __init__(self, model_path):
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision
        self.mp = mp
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=2,
            min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self.landmarker = vision.HandLandmarker.create_from_options(options)
        self._last_ms = -1

    def detect(self, frame_bgr):
        import cv2
        h, w = frame_bgr.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb)
        ms = max(int(time.monotonic() * 1000), self._last_ms + 1)  # must keep increasing
        self._last_ms = ms
        result = self.landmarker.detect_for_video(image, ms)
        return [np.array([(p.x * w, p.y * h) for p in hand]) for hand in result.hand_landmarks]

    def close(self):
        self.landmarker.close()


def ensure_hand_model(path):
    import os
    import urllib.request
    if os.path.exists(path):
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    print("Downloading the MediaPipe hand model (first run only)...")
    urllib.request.urlretrieve(HAND_MODEL_URL, path + ".part")
    os.replace(path + ".part", path)


def draw_hands(frame, hands, color=(255, 170, 60)):
    """Dots on each hand plus "grip" or "open", so you can see what the rules see."""
    import cv2
    for hand in hands:
        for x, y in hand:
            cv2.circle(frame, (int(x), int(y)), 2, color, -1)
        x, y = hand[WRIST]
        label = "grip" if is_gripping(hand) else "open"
        cv2.putText(frame, label, (int(x) - 15, int(y) + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                    (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(frame, label, (int(x) - 15, int(y) + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                    color, 1, cv2.LINE_AA)
