import socket
import struct
import threading
import time
import traceback
from typing import Dict, Tuple

import numpy as np

from common.config import UDP_AUDIO_PORT, PKT_AUDIO_FRAME, AUDIO_SAMPLE_RATE, AUDIO_SAMPLES_PER_FRAME

# Audio packet header: type(1), client_id(4), seq(4), samples(2)
AUD_HDR_FMT = "!BIIH"
AUD_HDR_SIZE = struct.calcsize(AUD_HDR_FMT)


class AudioMixerServer:
    def __init__(self, host: str = '0.0.0.0', port: int = UDP_AUDIO_PORT):
        self.host = host
        self.port = port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        
        # Increase socket buffer sizes for better performance
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)  # 1MB receive buffer
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024 * 1024)  # 1MB send buffer
        except Exception as e:
            print(f"⚠️ Warning: Could not set socket buffer sizes: {e}")
        
        # Allow quick restart without lingering bind errors
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        except Exception:
            pass
            
        try:
            self.sock.bind((self.host, self.port))
        except OSError as e:
            print(f"❌ Failed to bind Audio UDP socket on {self.host}:{self.port}: {e}")
            print("Tip: ensure no other process is using this port, or change UDP_AUDIO_PORT in common/config.py")
            raise

        self.clients: Dict[int, Tuple[str, int]] = {}  # client_id -> addr
        self.latest_frames: Dict[int, np.ndarray] = {}
        self.client_last_seen: Dict[int, float] = {}  # Track last packet time
        self.seq = 0
        self.lock = threading.Lock()
        self.running = True

        self.recv_thread = threading.Thread(target=self._recv_loop, daemon=True)
        self.mix_thread = threading.Thread(target=self._mix_loop, daemon=True)
        self.cleanup_thread = threading.Thread(target=self._cleanup_loop, daemon=True)

    def start(self):
        print("🎵 Starting Audio Mixer Server...")
        self.recv_thread.start()
        self.mix_thread.start()
        self.cleanup_thread.start()
        print("✅ Audio Mixer Server started successfully")

    def _recv_loop(self):
        """Receive audio packets from clients"""
        print("🎧 Audio receive loop started")
        while self.running:
            try:
                data, addr = self.sock.recvfrom(65535)
                if len(data) < AUD_HDR_SIZE:
                    continue
                    
                pkt_type, client_id, seq, samples = struct.unpack(AUD_HDR_FMT, data[:AUD_HDR_SIZE])
                if pkt_type != PKT_AUDIO_FRAME:
                    continue
                    
                payload = data[AUD_HDR_SIZE:]
                if len(payload) < samples * 2:
                    continue
                    
                frame = np.frombuffer(payload[:samples * 2], dtype=np.int16)
                
                with self.lock:
                    # Register or update client
                    if client_id not in self.clients:
                        print(f"🎤 New audio client connected: {client_id} from {addr}")
                    self.clients[client_id] = addr
                    self.latest_frames[client_id] = frame.copy()
                    self.client_last_seen[client_id] = time.time()
                    
            except Exception as e:
                if self.running:
                    print(f"⚠️ Error in audio receive loop: {e}")
                    traceback.print_exc()

    def _mix_loop(self):
        """Mix audio from all clients and broadcast personalized mixes"""
        interval = AUDIO_SAMPLES_PER_FRAME / AUDIO_SAMPLE_RATE  # ~20ms for 44.1kHz
        silent = (np.zeros(AUDIO_SAMPLES_PER_FRAME, dtype=np.int16)).tobytes()
        print(f"🎛️ Audio mixing loop started (interval: {interval*1000:.1f}ms)")
        
        while self.running:
            time.sleep(interval)
            
            with self.lock:
                # Create a copy of clients and frames to work with
                client_items = list(self.clients.items())
                frames_items = list(self.latest_frames.items())
            
            if not client_items:
                continue
                
            # For each client, create a personalized mix excluding their own audio
            for client_id, client_addr in client_items:
                # Create a mix excluding this client's own audio
                mixed = None
                num_sources = 0
                
                for frame_client_id, frame in frames_items:
                    # Skip this client's own audio to prevent echo
                    if frame_client_id == client_id:
                        continue
                        
                    # Process the frame
                    if len(frame) < AUDIO_SAMPLES_PER_FRAME:
                        pad = np.zeros(AUDIO_SAMPLES_PER_FRAME - len(frame), dtype=np.int16)
                        f2 = np.concatenate([frame, pad])
                    else:
                        f2 = frame[:AUDIO_SAMPLES_PER_FRAME]
                        
                    if mixed is None:
                        mixed = f2.astype(np.int32)
                    else:
                        mixed = mixed + f2.astype(np.int32)
                    num_sources += 1
                
                # If no other clients' audio, send silence
                if mixed is None or num_sources == 0:
                    payload = silent
                else:
                    # Improved mixing algorithm for better audio quality
                    if num_sources > 1:
                        # Use RMS-based normalization instead of simple division
                        rms = np.sqrt(np.mean(mixed.astype(np.float64) ** 2))
                        if rms > 0:
                            # Target RMS level to prevent clipping while maintaining quality
                            target_rms = 16000.0  # About 50% of max int16 range
                            scale_factor = min(1.0, target_rms / rms)
                            mixed = (mixed.astype(np.float64) * scale_factor).astype(np.int32)
                        else:
                            mixed = mixed // num_sources
                    
                    # Apply soft limiting to prevent harsh clipping
                    mixed_float = mixed.astype(np.float64)
                    # Soft limiter with tanh compression
                    limit_threshold = 28000.0  # About 85% of max int16 range
                    over_threshold = np.abs(mixed_float) > limit_threshold
                    mixed_float[over_threshold] = np.sign(mixed_float[over_threshold]) * (
                        limit_threshold + (32767.0 - limit_threshold) * 
                        np.tanh((np.abs(mixed_float[over_threshold]) - limit_threshold) / (32767.0 - limit_threshold))
                    )
                    
                    # Final clipping and conversion
                    mixed = np.clip(mixed_float, -32768, 32767).astype(np.int16)
                    payload = mixed.tobytes()
                
                # Send personalized mix to this client
                self.seq = (self.seq + 1) & 0xFFFFFFFF
                header = struct.pack(AUD_HDR_FMT, PKT_AUDIO_FRAME, 0, self.seq, AUDIO_SAMPLES_PER_FRAME)
                packet = header + payload
                try:
                    self.sock.sendto(packet, client_addr)
                except Exception as e:
                    # Silently ignore send errors (client may have disconnected)
                    pass
    
    def _cleanup_loop(self):
        """Remove inactive clients periodically"""
        print("🧹 Audio cleanup loop started")
        while self.running:
            time.sleep(10)  # Check every 10 seconds
            
            current_time = time.time()
            timeout = 30  # 30 seconds timeout
            
            with self.lock:
                inactive_clients = []
                for client_id, last_seen in list(self.client_last_seen.items()):
                    if current_time - last_seen > timeout:
                        inactive_clients.append(client_id)
                
                for client_id in inactive_clients:
                    print(f"🔌 Removing inactive audio client: {client_id}")
                    self.clients.pop(client_id, None)
                    self.latest_frames.pop(client_id, None)
                    self.client_last_seen.pop(client_id, None)
    
    def stop(self):
        """Stop the audio server"""
        print("🛑 Stopping Audio Mixer Server...")
        self.running = False
        try:
            self.sock.close()
        except Exception:
            pass
