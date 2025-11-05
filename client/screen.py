import threading
import time

import mss
import numpy as np
import cv2

from common.config import SCREEN_FPS, SCREEN_JPEG_QUALITY


class ScreenShareClient:
    def __init__(self, tcp_client, on_frame):
        self.tcp = tcp_client
        self.on_frame = on_frame
        self.running = False
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def start_presenting(self):
        if self.running:
            return  # Already started
        self.running = True
        self.tcp.start_screen()
        if not self.thread.is_alive():
            self.thread.start()

    def stop_presenting(self):
        self.running = False
        self.tcp.stop_screen()
        # Wait for thread to finish and create a new one for next start
        if self.thread.is_alive():
            self.thread.join(timeout=1.0)
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self):
        with mss.mss() as sct:
            monitor = sct.monitors[1]
            interval = 1.0 / max(1, SCREEN_FPS)
            while self.running:
                img = np.array(sct.grab(monitor))
                img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
                ok, enc = cv2.imencode('.jpg', img, [int(cv2.IMWRITE_JPEG_QUALITY), SCREEN_JPEG_QUALITY])
                if ok:
                    self.tcp.send_screen_frame(enc.tobytes())
                time.sleep(interval)
