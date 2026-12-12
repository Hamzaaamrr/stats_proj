"""Phone, drinking and eating detection with a pretrained YOLO model.

YOLO (trained on the COCO dataset) already recognises 80 everyday objects,
including "cell phone", "cup", "bottle" and many foods. We group them:

    phone -> Using Phone   (anywhere in view: at the ear or texting in the lap)
    drink -> Drinking      (cup/bottle must be near the face)
    food  -> Eating        (food must be near the face)

"Near the face" stops a cup sitting in the cup holder from counting. To avoid
reacting to a single wrong frame, an object must show up in most of the recent
YOLO runs (e.g. 60% of the last 15) before it counts.
"""
import threading
from collections import deque
from dataclasses import dataclass, field

GROUP_TO_BEHAVIOR = {"phone": "Using Phone", "drink": "Drinking", "food": "Eating"}
NEEDS_FACE = {"drink", "food"}


@dataclass
class Detection:
    name: str
    group: str
    conf: float
    box: tuple  # (x1, y1, x2, y2)


@dataclass
class ObjectStatus:
    active: dict = field(default_factory=dict)  # group -> confidence, for groups that pass
    conf: dict = field(default_factory=dict)    # group -> latest best confidence (for logging)
    detections: list = field(default_factory=list)


def expand_box(box, margin):
    x1, y1, x2, y2 = box
    w, h = x2 - x1, y2 - y1
    return (x1 - w * margin, y1 - h * margin, x2 + w * margin, y2 + h * margin)


def boxes_overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


class ObjectDetector:
    """Wraps YOLO and keeps only the classes we care about."""

    def __init__(self, cfg):
        import numpy as np
        import torch
        from ultralytics import YOLO  # imported here so tests can run without loading torch
        self.cfg = cfg
        self.model = YOLO(cfg["model"])
        self.name_to_group = {n: g for g, names in cfg["classes"].items() for n in names}
        self.class_ids = [i for i, n in self.model.names.items() if n in self.name_to_group]
        # Keep weaker detections too; ObjectTracker decides which ones count.
        self.min_conf = min(list(cfg["conf"].values()) + [cfg.get("assist_conf", 1.0)])
        # Use the NVIDIA GPU when PyTorch can see one, otherwise the CPU.
        self.device = 0 if torch.cuda.is_available() else "cpu"
        self.device_name = torch.cuda.get_device_name(0) if self.device == 0 else "CPU"
        print(f"Object detection runs on: {self.device_name}")
        # Warm up now, so the first frames of the drive don't stall while the GPU starts.
        self.detect(np.zeros((480, 640, 3), dtype=np.uint8))

    def detect(self, frame, crop=None):
        """crop = (x1, y1, x2, y2): also look closely at this area (the face and hands).
        Small or half-hidden objects are much easier to find when zoomed in."""
        out = self._predict(frame, 0, 0)
        if crop is not None:
            h, w = frame.shape[:2]
            x1, y1 = max(0, int(crop[0])), max(0, int(crop[1]))
            x2, y2 = min(w, int(crop[2])), min(h, int(crop[3]))
            if x2 - x1 > 32 and y2 - y1 > 32:
                out += self._predict(frame[y1:y2, x1:x2], x1, y1)
        return out

    def _predict(self, image, dx, dy):
        res = self.model.predict(image, imgsz=self.cfg["imgsz"], conf=self.min_conf,
                                 classes=self.class_ids, device=self.device, verbose=False)[0]
        out = []
        for box, cls, conf in zip(res.boxes.xyxy.tolist(), res.boxes.cls.tolist(),
                                  res.boxes.conf.tolist()):
            name = self.model.names[int(cls)]
            box = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
            out.append(Detection(name, self.name_to_group[name], float(conf), box))
        return out


class BackgroundDetector:
    """Runs YOLO on its own thread so the camera/face loop never waits for it.

    submit() hands over a frame only when YOLO is free; poll() returns the
    newest finished result once (or None if nothing new is ready yet).
    """

    def __init__(self, detector):
        self.detector = detector
        self._lock = threading.Condition()
        self._frame = None
        self._extra = None
        self._result = None
        self._busy = False
        self._stopped = False
        self._thread = threading.Thread(target=self._work, name="yolo", daemon=True)
        self._thread.start()

    def submit(self, frame, extra=None):
        """extra is passed on to detector.detect (e.g. the face area to zoom into)."""
        with self._lock:
            if self._busy or self._stopped:
                return False
            self._extra = extra
            self._frame = frame.copy()
            self._busy = True
            self._lock.notify()
            return True

    def poll(self):
        with self._lock:
            result, self._result = self._result, None
            return result

    def close(self):
        with self._lock:
            self._stopped = True
            self._lock.notify()
        self._thread.join(timeout=2)

    def _work(self):
        while True:
            with self._lock:
                while self._frame is None and not self._stopped:
                    self._lock.wait()
                if self._stopped:
                    return
                frame, self._frame = self._frame, None
                extra = self._extra
            try:
                result = self.detector.detect(frame) if extra is None else self.detector.detect(frame, extra)
            except Exception as exc:  # keep the drive going even if one run fails
                print(f"{type(self.detector).__name__} failed on one frame: {exc}")
                result = []
            with self._lock:
                self._result = result
                self._busy = False


class ObjectTracker:
    """Smooths YOLO results over the last few runs and applies the near-face rule."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.history = {g: deque(maxlen=cfg["window"]) for g in GROUP_TO_BEHAVIOR}
        self.last = ObjectStatus()

    def update(self, detections, face_bbox, assist=False):
        """Call after each YOLO run. face_bbox may be None if no face is visible.
        assist=True (a hand is near the face) lets weaker detections count."""
        near = expand_box(face_bbox, self.cfg["face_margin"]) if face_bbox else None
        best = {g: 0.0 for g in GROUP_TO_BEHAVIOR}
        kept = []
        for d in detections:
            needed = self.cfg["conf"][d.group]
            # Only drinks get the lower bar: fingers are easily mistaken for a phone or a hot dog.
            if assist and d.group == "drink":
                needed = min(needed, self.cfg.get("assist_conf", needed))
            if d.conf < needed:
                continue
            if d.group in NEEDS_FACE and (near is None or not boxes_overlap(d.box, near)):
                continue
            kept.append(d)
            best[d.group] = max(best[d.group], d.conf)
        status = ObjectStatus(detections=kept, conf=dict(best))
        for g, hist in self.history.items():
            hist.append(best[g])
            hits = [c for c in hist if c > 0]
            if len(hist) >= self.cfg["window"] // 2 and len(hits) / len(hist) >= self.cfg["min_fraction"]:
                status.active[g] = round(sum(hits) / len(hits), 3)
        self.last = status
        return status
