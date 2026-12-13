"""Calibration: learn this driver's normal open-eye EAR and forward head pose.

Everyone's eyes are a different shape, and the camera may sit at an angle. For
the first few seconds the driver looks at the road with eyes open; we take the
median of what we see and measure everything else against it.
"""
from statistics import median


class Calibrator:
    def __init__(self, seconds, ear_ratio, ear_fallback):
        self.seconds = seconds
        self.ear_ratio = ear_ratio
        self.ear_fallback = ear_fallback
        self.ears, self.yaws, self.pitches = [], [], []
        self.t_start = None
        self.done = False

    def add(self, t, ear, pose):
        if self.t_start is None:
            self.t_start = t
        if ear is not None and pose is not None:
            self.ears.append(ear)
            self.yaws.append(pose[0])
            self.pitches.append(pose[1])
        if t - self.t_start >= self.seconds:
            self.done = True
        return self.done

    def progress(self, t):
        return 0.0 if self.t_start is None else min(1.0, (t - self.t_start) / self.seconds)

    def result(self):
        """Returns dict with baseline values. Falls back to defaults if the face was rarely seen."""
        if len(self.ears) < 10:
            return {"ear_baseline": None, "ear_threshold": self.ear_fallback,
                    "yaw0": 0.0, "pitch0": 0.0, "ok": False}
        ear0 = median(self.ears)
        return {"ear_baseline": round(ear0, 4),
                "ear_threshold": round(ear0 * self.ear_ratio, 4),
                "yaw0": round(median(self.yaws), 2),
                "pitch0": round(median(self.pitches), 2),
                "ok": True}


def camera_checks(frame, face, pose):
    """Coarse webcam setup cues, measured on the original image before overlays."""
    import cv2

    h, w = frame.shape[:2]
    area = frame
    position = "Waiting"
    if face is not None:
        x1, y1, x2, y2 = face.bbox
        area = frame[max(0, int(y1)):int(y2), max(0, int(x1)):int(x2)]
        if x1 < 0 or y1 < 0 or x2 > w or y2 > h or abs((x1 + x2) / w - 1) > .55:
            position = "Center your face"
        elif y2 - y1 < .18 * h:
            position = "Move closer"
        elif pose is None or abs(pose[0]) > 30 or abs(pose[1]) > 30:
            position = "Look forward"
        else:
            position = "Ready"
    light = cv2.mean(cv2.cvtColor(area if area.size else frame, cv2.COLOR_BGR2GRAY))[0]
    return {
        "face": "Face the camera" if face is None else "Open your eyes" if face.ear < .12 else "Ready",
        "lighting": "Add light" if light < 40 else "Reduce glare" if light > 230 else "Ready",
        "position": position,
    }


class GuidedCalibrator(Calibrator):
    """Only accumulate usable camera time. A blink pauses progress."""
    previous = None
    elapsed = 0.0

    def observe(self, t, checks, ear, pose):
        if any(value != "Ready" for value in checks.values()):
            self.previous = None
            return False
        if self.previous is not None:
            self.elapsed += min(.5, max(0, t - self.previous))
        self.previous = t
        super().add(self.elapsed, ear, pose)
        self.done = self.done and len(self.ears) >= 10
        return self.done

    def progress(self, t):
        return min(super().progress(self.elapsed), len(self.ears) / 10)
