import cv2
import numpy as np
import socket
import struct
import threading
import time
import os
from typing import Dict, Tuple, Callable
from collections import deque

from common.config import UDP_VIDEO_PORT, VIDEO_WIDTH, VIDEO_HEIGHT, VIDEO_FPS, VIDEO_JPEG_QUALITY, PKT_VIDEO_FRAME, PKT_VIDEO_FRAG, MAX_UDP_PAYLOAD

# Fix for macOS camera permissions
os.environ['OPENCV_AVFOUNDATION_SKIP_AUTH'] = '1'

VID_HDR_FMT = "!BIIHH"
VID_HDR_SIZE = struct.calcsize(VID_HDR_FMT)
VID_FRAG_HDR_FMT = "!BIIHHHH"
VID_FRAG_HDR_SIZE = struct.calcsize(VID_FRAG_HDR_FMT)


class VideoClient:
    def __init__(self, server_ip: str, client_id: int):
        self.server_ip = server_ip
        self.client_id = client_id
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # Ultra-fast UDP optimizations
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1048576)  # 1MB send buffer
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1048576)  # 1MB recv buffer
        self.server_addr = (self.server_ip, UDP_VIDEO_PORT)
        self.seq = 0
        self.running = False
        self.camera_active = False  # NEW: Track camera state separately
        self.frames: Dict[int, any] = {}  # peer_id -> BGR image
        self.on_frame: Callable[[Dict[int, any]], None] = lambda d: None
        # Pre-allocate buffers for zero-copy
        self.frame_buffer = deque(maxlen=5)  # Frame dropping for speed
        # Buffers for fragmented packet reassembly: key=(src_id, seq)
        self.frag_buffers: Dict[Tuple[int, int], dict] = {}
        # Track last-seen timestamps for each peer's video to purge stale entries
        self.frame_times: Dict[int, float] = {}
        self._last_own_frame = None  # Initialize own frame storage
        self.send_thread = None
        self.recv_thread = None
        self._thread_lock = threading.Lock()  # NEW: Thread safety

    def start_receiving(self):
        """Start receiving video from others (but don't start camera)"""
        with self._thread_lock:
            if self.running:
                print("⚠️ Video client already running")
                return
            
            print("🚀 Starting video client (receive only)...")
            self.running = True
            
            # Only start receive thread - no camera yet
            if not self.recv_thread or not self.recv_thread.is_alive():
                self.recv_thread = threading.Thread(target=self._recv_loop, daemon=True)
                print("📥 Starting receive thread...")
                self.recv_thread.start()
            
            print("✅ Video client started (ready to receive)")

    def start_camera(self):
        """Start sending camera video"""
        with self._thread_lock:
            if self.camera_active:
                print("⚠️ Camera already active")
                return
                
            print("📹 Starting camera...")
            self.camera_active = True
            
            # Ensure receiving is started
            if not self.running:
                self.start_receiving()
            
            # Start send thread for camera
            if not self.send_thread or not self.send_thread.is_alive():
                self.send_thread = threading.Thread(target=self._send_loop, daemon=True)
                print("📤 Starting camera send thread...")
                self.send_thread.start()
            
            print("✅ Camera started successfully")

    def stop_camera(self):
        """Stop sending camera video (but keep receiving)"""
        with self._thread_lock:
            if not self.camera_active:
                print("⚠️ Camera already inactive")
                return
                
            print("📹 Stopping camera...")
            self.camera_active = False
            self._last_own_frame = None  # Clear own frame
            
            # Wait for send thread to finish
            if self.send_thread and self.send_thread.is_alive():
                self.send_thread.join(timeout=2.0)
                self.send_thread = None
            
            print("✅ Camera stopped (still receiving)")

    def start(self):
        """Legacy method - now just starts receiving"""
        self.start_receiving()

    def stop(self):
        """Stop everything"""
        with self._thread_lock:
            print("🛑 Stopping video client...")
            self.running = False
            self.camera_active = False
            self._last_own_frame = None
            
            # Wait for threads to finish
            if self.send_thread and self.send_thread.is_alive():
                self.send_thread.join(timeout=2.0)
            if self.recv_thread and self.recv_thread.is_alive():
                self.recv_thread.join(timeout=2.0)
                
            self.send_thread = None
            self.recv_thread = None
            
            print("✅ Video client stopped")

    def remove_client_stream(self, client_id: int):
        """Manually remove a client's video stream"""
        with self._thread_lock:
            removed = False
            if client_id in self.frames:
                del self.frames[client_id]
                removed = True
                print(f"🧹 Manually removed video stream for client {client_id}")
            
            if hasattr(self, 'frame_times') and client_id in self.frame_times:
                del self.frame_times[client_id]
            
            # Also clean up any fragmented packet buffers for this client
            if hasattr(self, 'frag_buffers'):
                stale_keys = [k for k in self.frag_buffers.keys() if k[0] == client_id]
                for key in stale_keys:
                    del self.frag_buffers[key]
                    print(f"🧹 Cleaned up fragmented packet buffer for client {client_id}")
            
            if removed:
                self.on_frame(self.frames)

    def _cleanup_stale_streams(self):
        """Force cleanup of stale video streams"""
        if not hasattr(self, '_thread_lock'):
            return  # Safety check
            
        try:
            with self._thread_lock:
                if not hasattr(self, 'frame_times') or not hasattr(self, 'frames'):
                    return  # Safety check
                    
                now_t = time.time()
                # More aggressive cleanup - remove streams older than 5 seconds
                stale_ids = []
                
                # Safely iterate over frame_times
                for cid, ts in list(self.frame_times.items()):
                    if now_t - ts > 5.0:
                        stale_ids.append(cid)
                
                removed = False
                
                for cid in stale_ids:
                    try:
                        if cid in self.frames:
                            del self.frames[cid]
                            removed = True
                        if cid in self.frame_times:
                            del self.frame_times[cid]
                    except KeyError:
                        # Already removed, ignore
                        pass
                
                # Clean up stale fragment buffers
                if hasattr(self, 'frag_buffers') and self.frag_buffers:
                    try:
                        stale_frag_keys = []
                        for k, v in list(self.frag_buffers.items()):
                            if now_t - v.get('ts', 0) > 3.0:
                                stale_frag_keys.append(k)
                        
                        for key in stale_frag_keys:
                            try:
                                del self.frag_buffers[key]
                            except KeyError:
                                pass
                    except Exception as e:
                        print(f"⚠️ Error cleaning fragment buffers: {e}")
                
                if removed and len(stale_ids) > 0:
                    print(f"🧹 Force cleaned up {len(stale_ids)} stale video streams: {stale_ids}")
                    try:
                        if self.on_frame:
                            self.on_frame(self.frames)
                    except Exception as e:
                        print(f"⚠️ Error calling on_frame callback: {e}")
                        
        except Exception as e:
            print(f"⚠️ Error during force cleanup: {e}")
            # Don't let cleanup errors crash the application

    def stop(self):
        self.running = False
        # Clear local preview frame so UI doesn't keep showing a stale image
        self._last_own_frame = None
        # Wait for threads to finish and create new ones for next start
        if self.send_thread.is_alive():
            self.send_thread.join(timeout=1.0)
        if self.recv_thread.is_alive():
            self.recv_thread.join(timeout=1.0)
        self.send_thread = threading.Thread(target=self._send_loop, daemon=True)
        self.recv_thread = threading.Thread(target=self._recv_loop, daemon=True)

    def _send_loop(self):
        print("🎥 Attempting to initialize camera...")
        cap = None
        
        # Try different camera indices
        camera_indices = [0, 1, 2]  # Try common camera indices
        for camera_idx in camera_indices:
            print(f"🔄 Trying camera index {camera_idx}...")
            cap = cv2.VideoCapture(camera_idx)
            if cap.isOpened():
                print(f"✅ Found camera at index {camera_idx}")
                break
            cap.release()
            time.sleep(0.5)
        
        if not cap or not cap.isOpened():
            print("❌ Failed to find any working camera")
            print("💡 Make sure:")
            print("   - Camera is not being used by another application")
            print("   - Camera permissions are granted in System Preferences > Security & Privacy > Camera")
            print("   - Try restarting the application")
            self.camera_active = False  # Reset camera state on failure
            return
            
        # Ultra-fast camera settings
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, VIDEO_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, VIDEO_HEIGHT)
        cap.set(cv2.CAP_PROP_FPS, VIDEO_FPS)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)  # Minimal buffer for speed
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc('M','J','P','G'))  # Hardware MJPEG
        print(f"✅ Camera initialized successfully! Sending to {self.server_addr}")
        try:
            # Pre-calculate header for speed
            header_base = struct.pack("!BI", PKT_VIDEO_FRAME, self.client_id)
            interval = 1.0 / max(1, VIDEO_FPS)
            last_time = time.perf_counter()
            
            while self.running and self.camera_active:
                ok, frame = cap.read()
                if not ok:
                    continue  # Skip sleep for max speed
                
                # Skip frame if we're behind (frame dropping)
                now = time.perf_counter()
                if now - last_time < interval * 0.8:  # Allow slight speedup
                    continue
                    
                # Ultra-fast encoding - skip resize if already correct size
                if frame.shape[:2] != (VIDEO_HEIGHT, VIDEO_WIDTH):
                    frame = cv2.resize(frame, (VIDEO_WIDTH, VIDEO_HEIGHT), interpolation=cv2.INTER_NEAREST)
                
                # Fastest JPEG encoding
                encode_param = [int(cv2.IMWRITE_JPEG_QUALITY), VIDEO_JPEG_QUALITY,
                               int(cv2.IMWRITE_JPEG_OPTIMIZE), 0]  # No optimization for speed
                ok, enc = cv2.imencode('.jpg', frame, encode_param)
                if not ok:
                    continue
                
                # Store own frame for local display
                self._last_own_frame = frame.copy()
                
                # Zero-copy packet creation
                data = enc.tobytes()

                # Choose full-frame or fragmented send based on payload size
                # Use MTU-safe payload sizes to avoid jumbo UDP drops
                max_full_payload = min(1400, MAX_UDP_PAYLOAD - VID_HDR_SIZE)
                if len(data) <= max_full_payload:
                    seq_wh = struct.pack("!IHH", self.seq, VIDEO_WIDTH, VIDEO_HEIGHT)
                    packet = header_base + seq_wh + data
                    # Add retry logic for important frames
                    max_retries = 2
                    for retry in range(max_retries):
                        try:
                            self.sock.sendto(packet, self.server_addr)
                            if self.seq % 30 == 0:
                                print(f"📤 Sent frame {self.seq} (single packet)")
                            break  # Success, exit retry loop
                        except Exception as e:
                            if retry < max_retries - 1:
                                print(f"⚠️ Retry {retry+1} sending frame: {e}")
                                time.sleep(0.01)  # Small delay before retry
                            else:
                                print(f"❌ Failed to send frame after {max_retries} attempts: {e}")
                else:
                    # MTU-safe fragment payload size
                    max_frag_payload = min(1400, MAX_UDP_PAYLOAD) - VID_FRAG_HDR_SIZE
                    frag_count = (len(data) + max_frag_payload - 1) // max_frag_payload
                    
                    # Prioritize key frames (every 10th frame) with higher reliability
                    is_key_frame = (self.seq % 10 == 0)
                    max_retries = 3 if is_key_frame else 1
                    
                    # Send fragments with retry logic
                    for frag_index in range(frag_count):
                        start = frag_index * max_frag_payload
                        end = min(start + max_frag_payload, len(data))
                        payload = data[start:end]
                        header = struct.pack(VID_FRAG_HDR_FMT, PKT_VIDEO_FRAG, self.client_id, self.seq, VIDEO_WIDTH, VIDEO_HEIGHT, frag_count, frag_index)
                        packet = header + payload
                        
                        for retry in range(max_retries):
                            try:
                                self.sock.sendto(packet, self.server_addr)
                                break  # Success, exit retry loop
                            except Exception as e:
                                if retry < max_retries - 1:
                                    time.sleep(0.01)  # Small delay before retry
                                else:
                                    print(f"❌ Failed to send fragment {frag_index+1}/{frag_count}: {e}")
                    
                    if self.seq % 10 == 0:
                        print(f"📤 Sent key frame {self.seq} in {frag_count} fragments with enhanced reliability")
                    elif self.seq % 30 == 0:
                        print(f"📤 Sent frame {self.seq} in {frag_count} fragments")

                self.seq = (self.seq + 1) & 0xFFFFFFFF
                last_time = now
        finally:
            cap.release()

    def _recv_loop(self):
        print(f"🎥 Video client started receiving from {self.server_addr}")
        while self.running:
            try:
                data, _ = self.sock.recvfrom(65535)

                if not data:
                    continue
                pkt_type = data[0]
                if pkt_type == PKT_VIDEO_FRAME:
                    if len(data) < VID_HDR_SIZE:
                        continue
                    _, src_id, seq, w, h = struct.unpack(VID_HDR_FMT, data[:VID_HDR_SIZE])
                    # Skip our own frames
                    if src_id == self.client_id:
                        continue
                    jpg = data[VID_HDR_SIZE:]
                    arr = cv2.imdecode(np.frombuffer(jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if arr is None:
                        print(f"⚠️ Failed to decode video frame from client {src_id}")
                        continue
                    self.frames[src_id] = arr
                    self.frame_times[src_id] = time.time()
                    
                    # Always notify on first frame from a new source for immediate sync
                    is_new_source = src_id not in self.frames or self.seq % 30 == 0
                    if is_new_source:
                        print(f"📹 Received video frame from client {src_id}, shape: {arr.shape}, total frames: {len(self.frames)}")
                        print(f"📹 All frame sources: {list(self.frames.keys())}")
                    
                    # Always trigger UI update for immediate synchronization
                    self.on_frame(self.frames)
                elif pkt_type == PKT_VIDEO_FRAG:
                    if len(data) < VID_FRAG_HDR_SIZE:
                        continue
                    _, src_id, seq, w, h, frag_count, frag_index = struct.unpack(VID_FRAG_HDR_FMT, data[:VID_FRAG_HDR_SIZE])
                    # Skip our own frames
                    if src_id == self.client_id:
                        continue
                    payload = data[VID_FRAG_HDR_SIZE:]
                    key = (src_id, seq)
                    buf = self.frag_buffers.get(key)
                    if not buf:
                        buf = {'count': frag_count, 'parts': [None] * frag_count, 'ts': time.time(), 'w': w, 'h': h}
                        self.frag_buffers[key] = buf
                    if 0 <= frag_index < buf['count']:
                        buf['parts'][frag_index] = payload
                    # If complete, assemble and decode
                    if all(p is not None for p in buf['parts']):
                        jpg = b''.join(buf['parts'])
                        arr = cv2.imdecode(np.frombuffer(jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
                        if arr is not None:
                            self.frames[src_id] = arr
                            self.frame_times[src_id] = time.time()
                            print(f"📹 Reassembled frame from client {src_id} ({frag_count} frags), shape: {arr.shape}")
                            print(f"📹 All frame sources: {list(self.frames.keys())}")
                            
                            # Immediate UI update for new streams
                            self.on_frame(self.frames)
                        # Cleanup buffer
                        del self.frag_buffers[key]
                    # Cleanup stale buffers with more generous timeout
                    now_t = time.time()
                    stale = [k for k, v in self.frag_buffers.items() if now_t - v['ts'] > 5.0]  # Increased from 2.0 to 5.0 seconds
                    for k in stale:
                        print(f"⚠️ Dropping incomplete frame from client {k[0]}, seq {k[1]} due to timeout")
                        del self.frag_buffers[k]
                else:
                    continue
                
                # Purge stale video sources (e.g., peers who left or turned off camera)
                try:
                    now_t = time.time()
                    stale_ids = [cid for cid, ts in list(self.frame_times.items()) if now_t - ts > 10.0]  # Increased timeout
                    removed = False
                    for cid in stale_ids:
                        if cid in self.frames:
                            del self.frames[cid]
                            removed = True
                        del self.frame_times[cid]
                    if removed:
                        print(f"🧹 Removed {len(stale_ids)} stale video sources: {stale_ids}")
                        self.on_frame(self.frames)
                except Exception:
                    pass
            except Exception as e:
                print(f"❌ Video receive error: {e}")
                time.sleep(0.01)

