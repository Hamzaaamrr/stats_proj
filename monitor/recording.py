"""Local, silent WebM recordings for personal webcam sessions."""
from collections import deque
import hashlib
import threading
from pathlib import Path
import uuid

import cv2


def video_path(data_dir, session_id, driver, start):
    # Session numbers may be reused after deletion. Never use user input as a path.
    key = hashlib.sha256(f"{session_id}\0{driver}\0{start}".encode()).hexdigest()
    return Path(data_dir).resolve() / "recordings" / f"{key}.webm"


class DriveRecorder:
    fps = 15

    def __init__(self, data_dir):
        self.path = Path(data_dir).resolve() / "recordings" / f"{uuid.uuid4().hex}.part.webm"
        self.writer = None
        self.frames = 0
        self.previous = None
        self.error = ""

    def write(self, frame, timestamp):
        if self.error:
            return
        try:
            if self.writer is None:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.start = timestamp
                height, width = frame.shape[:2]
                self.writer = cv2.VideoWriter(str(self.path), cv2.VideoWriter_fourcc(*"VP80"),
                                              self.fps, (width, height))
                if not self.writer.isOpened():
                    raise OSError("WebM encoding unavailable")
            # Camera processing speed varies. Sample against capture time, not loop rate.
            target = round((timestamp - self.start) * self.fps)
            if target >= self.frames:
                while self.frames < target:
                    self.writer.write(self.previous)
                    self.frames += 1
                self.writer.write(frame)
                self.frames += 1
            self.previous = frame.copy()
        except (OSError, cv2.error):
            self.error = "Video recording failed. Check available disk space and WebM support."

    def finish(self, logger, log_start=None):
        try:
            if self.writer is not None:
                self.writer.release()
            if self.error or not self.frames or logger is None:
                return
            check = cv2.VideoCapture(str(self.path))
            try:
                if not check.read()[0] or check.get(cv2.CAP_PROP_FRAME_COUNT) < self.frames - 2:
                    raise OSError("Incomplete video")
            finally:
                check.release()
            clip = video_path(logger.data_dir, logger.session_id, logger.driver_id, logger.stamp(0))
            self.path.replace(clip)
            if log_start is not None:
                # Event times are relative to the end of initial calibration.
                try:
                    clip.with_suffix(".offset").write_text(str(max(0, log_start - self.start)), encoding="ascii")
                except OSError:
                    self.error = "Video saved. Event times will be estimated."
        except (OSError, cv2.error):
            self.error = "Could not save the video. Check available disk space."
        finally:
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                self.error = "Could not remove an incomplete recording."


class BackgroundRecorder:
    """Sample each video slot once and encode off the live detection thread.

    The capture loop hands over finished images and never modifies them again.
    Keep at most half a second of work. During overload replace the newest
    pending image, retaining the start and end timestamps for video sync.
    """

    def __init__(self, data_dir):
        self.encoder = DriveRecorder(data_dir)
        self.pending = deque()
        self.condition = threading.Condition()
        self.closing = False
        self.start = None
        self.last_slot = -1
        self.thread = threading.Thread(target=self._encode, name="webm-encoder", daemon=True)
        self.thread.start()

    @property
    def error(self):
        return self.encoder.error

    def submit(self, frame, timestamp):
        if self.error:
            return
        if self.start is None:
            self.start = timestamp
        slot = round((timestamp - self.start) * self.encoder.fps)
        if slot <= self.last_slot:
            return
        self.last_slot = slot
        with self.condition:
            if len(self.pending) >= max(2, self.encoder.fps // 2):
                self.pending.pop()
            self.pending.append((frame, timestamp))
            self.condition.notify()

    def _encode(self):
        try:
            while True:
                with self.condition:
                    self.condition.wait_for(lambda: self.pending or self.closing)
                    if not self.pending:
                        return
                    frame, timestamp = self.pending.popleft()
                self.encoder.write(frame, timestamp)
                if self.error:
                    return
        except Exception:
            self.encoder.error = "Video encoding failed. Your drive statistics will still be saved."

    def finish(self, logger, log_start=None):
        with self.condition:
            self.closing = True
            self.condition.notify()
        self.thread.join()
        self.encoder.finish(logger, log_start)
