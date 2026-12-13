"""On-screen warning banner and an optional beep."""
import sys
import threading
import time

import cv2

MESSAGES = {
    "Drowsy": "WAKE UP! Signs of drowsiness",
    "Distracted": "EYES ON THE ROAD!",
    "Using Phone": "PUT THE PHONE DOWN!",
    "Eating": "Eating while driving",
    "Drinking": "Drinking while driving",
}


class AlertManager:
    def __init__(self, audio=True, cooldown=4.0, voice=False):
        self.audio = audio
        self.voice = voice  # True: the web page speaks the warning, so no beep here
        self.cooldown = cooldown
        self._last_beep = -1e9

    def trigger(self, behavior):
        """Plays a beep for a risky behavior, at most once per cooldown."""
        if not self.audio or self.voice or behavior not in MESSAGES:
            return
        now = time.monotonic()
        if now - self._last_beep < self.cooldown:
            return
        self._last_beep = now
        threading.Thread(target=_beep, args=(behavior,), daemon=True).start()

    @staticmethod
    def draw_banner(frame, behavior, confidence):
        if behavior not in MESSAGES:
            return
        h, w = frame.shape[:2]
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (w, 60), (0, 0, 220), -1)
        cv2.addWeighted(overlay, 0.75, frame, 0.25, 0, frame)
        cv2.rectangle(frame, (0, 0), (w - 1, h - 1), (0, 0, 255), 6)
        text = f"{MESSAGES[behavior]}  ({confidence:.0%})"
        cv2.putText(frame, text, (15, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2,
                    cv2.LINE_AA)


TONES = {
    "Drowsy": (1500, 1500, 1500),
    "Using Phone": (850, 1200, 1600),
    "Distracted": (1350, 900, 1350),
    "Eating": (750, 1000),
    "Drinking": (1000, 750),
}


def _beep(behavior):
    if sys.platform.startswith("win"):
        import winsound
        for frequency in TONES[behavior]:
            winsound.Beep(frequency, 150)
            time.sleep(.055)
    else:
        print("\a", end="", flush=True)  # terminal bell on macOS/Linux
