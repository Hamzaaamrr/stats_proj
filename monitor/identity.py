"""Works out who is driving from their face, during calibration.

Two small OpenCV models do the work:
    YuNet  finds the face and five points on it (eyes, nose, mouth corners)
    SFace  turns the lined-up face into 128 numbers (a "face print")

Face prints of the same person point in nearly the same direction, so we compare
them with cosine similarity (1 = identical, 0 = unrelated). Registered drivers
are stored in data/driver_faces.json as face prints only - no photos are saved.
"""
import json
import os
import threading
from datetime import datetime

import numpy as np

DETECTOR_FILE = "face_detection_yunet_2023mar.onnx"
RECOGNIZER_FILE = "face_recognition_sface_2021dec.onnx"
MODEL_URLS = {
    DETECTOR_FILE: "https://github.com/opencv/opencv_zoo/raw/main/models/"
                   "face_detection_yunet/face_detection_yunet_2023mar.onnx",
    RECOGNIZER_FILE: "https://github.com/opencv/opencv_zoo/raw/main/models/"
                     "face_recognition_sface/face_recognition_sface_2021dec.onnx",
}
FACES_FILE = "driver_faces.json"
MATCH_THRESHOLD = 0.40   # OpenCV suggests 0.363 for SFace; a bit stricter here
MAX_SAMPLES = 30         # face prints kept per driver
MIN_SAMPLES = 3          # face prints needed during calibration to decide

_file_lock = threading.Lock()


def unit(vector):
    v = np.asarray(vector, dtype=np.float32).ravel()
    norm = np.linalg.norm(v)
    return v / norm if norm else v


def cosine(a, b):
    return float(np.dot(unit(a), unit(b)))


class FaceBook:
    """The registered drivers and their face prints (a small JSON file)."""

    def __init__(self, data_dir):
        self.path = os.path.join(data_dir, FACES_FILE)

    def _load(self):
        if not os.path.exists(self.path):
            return {}
        with open(self.path, encoding="utf-8") as handle:
            return json.load(handle)

    def _save(self, book):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(book, handle)
        os.replace(temporary, self.path)

    def drivers(self):
        with _file_lock:
            book = self._load()
        return [{"driver": name, "samples": len(entry["samples"]), "updated": entry.get("updated", "")}
                for name, entry in sorted(book.items())]

    def add(self, driver, samples):
        with _file_lock:
            book = self._load()
            entry = book.get(driver, {"samples": []})
            entry["samples"] = (entry["samples"] + [unit(s).round(5).tolist() for s in samples])[-MAX_SAMPLES:]
            entry["updated"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            book[driver] = entry
            self._save(book)

    def verify_or_enroll(self, driver, samples):
        """Only compare with this account. Never update a saved print on mismatch."""
        result = dict(driver=driver, status="no_face", score=0.0)
        if len(samples) < MIN_SAMPLES:
            return result
        probe = unit(np.mean(samples, axis=0))
        if not all(cosine(sample, probe) >= MATCH_THRESHOLD for sample in samples):
            return result
        with _file_lock:
            book = self._load()
            if driver not in book:
                book[driver] = dict(samples=[unit(s).round(5).tolist() for s in samples],
                                    updated=datetime.now().strftime("%Y-%m-%d %H:%M"))
                self._save(book)
                return dict(result, status="enrolled")
            saved = book[driver]["samples"]
            if not saved:
                return dict(result, status="unavailable")
            score = cosine(probe, np.mean(saved, axis=0))
            return dict(result, status="verified" if score >= MATCH_THRESHOLD else "mismatch",
                        score=round(score, 3))

    def delete(self, driver):
        with _file_lock:
            book = self._load()
            if driver not in book:
                raise KeyError(driver)
            del book[driver]
            self._save(book)

    def best_match(self, face_print):
        """Returns (driver, score) for the closest registered driver, or (None, 0.0)."""
        with _file_lock:
            book = self._load()
        best, best_score = None, 0.0
        for name, entry in book.items():
            if not entry["samples"]:
                continue
            score = cosine(face_print, np.mean([unit(s) for s in entry["samples"]], axis=0))
            if score > best_score:
                best, best_score = name, score
        return best, best_score


class FaceIdentifier:
    """Wraps the two OpenCV models. Turns a camera frame into a face print."""

    def __init__(self, models_dir):
        import cv2
        self.cv2 = cv2
        self.detector = cv2.FaceDetectorYN.create(
            os.path.join(models_dir, DETECTOR_FILE), "", (640, 480), 0.8)
        self.recognizer = cv2.FaceRecognizerSF.create(os.path.join(models_dir, RECOGNIZER_FILE), "")

    def face_print(self, frame):
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, faces = self.detector.detect(frame)
        if faces is None or len(faces) != 1:
            return None
        return unit(self.recognizer.feature(self.recognizer.alignCrop(frame, faces[0])))


def ensure_models(models_dir):
    """Downloads the two models the first time they are needed."""
    import urllib.request
    os.makedirs(models_dir, exist_ok=True)
    for name, url in MODEL_URLS.items():
        path = os.path.join(models_dir, name)
        if not os.path.exists(path):
            print(f"Downloading {name} (first run only)...")
            urllib.request.urlretrieve(url, path + ".part")
            os.replace(path + ".part", path)


class DriverCheck:
    """Collects face prints while the driver calibrates, then decides who it is."""

    def __init__(self, identifier, every_n_frames=3, max_samples=15):
        self.identifier = identifier
        self.every = every_n_frames
        self.max_samples = max_samples
        self.samples = []
        self.frames = 0

    def add(self, frame):
        if len(self.samples) >= self.max_samples or self.frames % self.every:
            self.frames += 1
            return
        self.frames += 1
        found = self.identifier.face_print(frame)
        if found is not None:
            self.samples.append(found)

    def decide(self, book, typed_driver, recognize=True, register=False):
        """Returns {"driver", "status", "score"}.

        status: "registered" (face saved for the typed ID), "recognized",
        "unknown" (no registered driver matched), "no_face" (face not seen clearly).
        """
        if len(self.samples) < MIN_SAMPLES:
            return {"driver": typed_driver, "status": "no_face", "score": 0.0}
        if register:
            book.add(typed_driver, self.samples)
            return {"driver": typed_driver, "status": "registered", "score": 1.0}
        if recognize:
            name, score = book.best_match(np.mean(self.samples, axis=0))
            if name is not None and score >= MATCH_THRESHOLD:
                return {"driver": name, "status": "recognized", "score": round(score, 3)}
            return {"driver": typed_driver, "status": "unknown", "score": round(score, 3)}
        return {"driver": typed_driver, "status": "off", "score": 0.0}


class AccountCheck:
    """Sample only during setup. At most one clean frame in flight, no backlog."""

    def __init__(self, identifier):
        from concurrent.futures import ThreadPoolExecutor
        self.identifier = identifier
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.samples = []
        self.next_sample = 0
        self.failed = False

    def _collect(self):
        if self.pending is not None:
            try:
                sample = self.pending.result()
                if sample is not None:
                    self.samples.append(sample)
            except Exception as exc:
                print(f"Face check unavailable: {exc}")
                self.failed = True
            self.pending = None

    def add(self, frame, t):
        if t < self.next_sample or (self.pending and not self.pending.done()):
            return
        self._collect()
        if not self.failed and len(self.samples) < 8:
            self.pending = self.pool.submit(self.identifier.face_print, frame.copy())
            self.next_sample = t + 0.35

    def close(self):
        self.pool.shutdown(wait=True)

    def decide(self, book, driver):
        self.close()
        self._collect()
        if not self.failed:
            try:
                return book.verify_or_enroll(driver, self.samples)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                print(f"Cannot check saved face: {exc}")
        return dict(driver=driver, status="unavailable", score=0.0)
