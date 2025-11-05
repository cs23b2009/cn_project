import socket
import struct
import threading
import traceback
from typing import Dict, Tuple

from common.config import UDP_VIDEO_PORT, PKT_VIDEO_FRAME, PKT_VIDEO_FRAG

# Video packet headers
# Full frame: type(1), client_id(4), seq(4), width(2), height(2)
VID_HDR_FMT = "!BIIHH"
VID_HDR_SIZE = struct.calcsize(VID_HDR_FMT)
# Minimal header to read type and client_id quickly
MIN_HDR_FMT = "!BI"
MIN_HDR_SIZE = struct.calcsize(MIN_HDR_FMT)


class VideoRelayServer:
    def __init__(self, host: str = '0.0.0.0', port: int = UDP_VIDEO_PORT):
        self.host = host
        self.port = port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Allow quick restart without lingering bind errors on Windows/Linux
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except Exception:
            pass
        try:
            self.sock.bind((self.host, self.port))
        except OSError as e:
            print(f"❌ Failed to bind Video UDP socket on {self.host}:{self.port}: {e}")
            print("Tip: ensure no other process is using this port, or change UDP_VIDEO_PORT in common/config.py")
            raise
        self.clients: Dict[int, Tuple[str, int]] = {}  # client_id -> addr
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self.thread.start()

    def _loop(self):
        print(f"🎥 Video server listening on {self.host}:{self.port}")
        print("🎥 Waiting for video frames...")
        while True:
            try:
                data, addr = self.sock.recvfrom(65535)
                # Only print debug info occasionally to avoid slowing down video relay
                if len(data) < MIN_HDR_SIZE:
                    continue
                pkt_type, client_id = struct.unpack(MIN_HDR_FMT, data[:MIN_HDR_SIZE])
                if pkt_type not in (PKT_VIDEO_FRAME, PKT_VIDEO_FRAG):
                    continue
                with self.lock:
                    self.clients[client_id] = addr
                    targets = [a for cid, a in self.clients.items() if cid != client_id]
                
                # Only log every 100th frame to reduce console spam and improve performance
                should_log = (pkt_type == PKT_VIDEO_FRAME and client_id % 100 == 0)
                if should_log:
                    print(f"📡 Video server: relaying from client {client_id} to {len(targets)} clients")
                
                # Send to all targets without logging each send
                for t in targets:
                    try:
                        self.sock.sendto(data, t)
                    except Exception as e:
                        if should_log:
                            print(f"❌ Failed to send to {t}: {e}")
            except Exception as e:
                print(f"❌ Video server error: {e}")
                traceback.print_exc()
                break
