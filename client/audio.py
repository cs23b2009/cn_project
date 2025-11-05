import queue
import socket
import struct
import threading
import time

import numpy as np
import sounddevice as sd

from common.config import UDP_AUDIO_PORT, PKT_AUDIO_FRAME, AUDIO_SAMPLE_RATE, AUDIO_SAMPLES_PER_FRAME

AUD_HDR_FMT = "!BIIH"


class AudioClient:
    def __init__(self, server_ip: str, client_id: int):
        self.server_ip = server_ip
        self.client_id = client_id
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        
        # Increase socket buffer sizes for better performance
        try:
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 512 * 1024)  # 512KB receive buffer
            self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 512 * 1024)  # 512KB send buffer
        except Exception as e:
            print(f"⚠️ Warning: Could not set socket buffer sizes: {e}")
        
        self.server_addr = (self.server_ip, UDP_AUDIO_PORT)
        self.seq = 0
        self.running = False
        self.mic_active = False
        
        # Optimized queue size for better audio quality and lower latency
        self.play_q: "queue.Queue[bytes]" = queue.Queue(maxsize=8)
        self.recv_thread = None
        self.input_stream = None
        self.output_stream = None
        self._thread_lock = threading.Lock()  # NEW: Thread safety

        # Echo suppression disabled by default for better full-duplex performance
        self.echo_suppression = False
        self.duck_playback_on_mic = False
        self._last_play_rms = 0.0
        self._last_mic_rms = 0.0
        # Thresholds tuned conservatively for int16 audio
        self._playback_rms_threshold = 1000.0
        self._mic_rms_threshold = 800.0

    def start(self):
        """Start audio client (receiving audio from server)"""
        with self._thread_lock:
            if self.running:
                print("⚠️ Audio client already running")
                return  # Already started
            
            print(f"🎵 Starting audio client (ID: {self.client_id})...")
            self.running = True
            
            try:
                # Always start audio output to hear others immediately with optimized settings
                if not self.output_stream:
                    try:
                        # Try with platform-specific optimizations first
                        import platform
                        extra_settings = None
                        if platform.system() == 'Darwin':  # macOS
                            extra_settings = sd.CoreAudioSettings(channel_map=[1])
                        
                        self.output_stream = sd.OutputStream(
                            samplerate=AUDIO_SAMPLE_RATE, 
                            channels=1, 
                            dtype='int16', 
                            blocksize=AUDIO_SAMPLES_PER_FRAME,
                            callback=self._play_callback,
                            latency='low',  # Request low latency
                            extra_settings=extra_settings
                        )
                        self.output_stream.start()
                        print("🔊 Audio output stream started with optimized settings")
                    except Exception as e:
                        # Fallback to basic settings if optimized settings fail
                        print(f"⚠️ Optimized audio settings failed, using basic settings: {e}")
                        self.output_stream = sd.OutputStream(
                            samplerate=AUDIO_SAMPLE_RATE, 
                            channels=1, 
                            dtype='int16', 
                            blocksize=AUDIO_SAMPLES_PER_FRAME,
                            callback=self._play_callback,
                            latency='low'
                        )
                        self.output_stream.start()
                        print("🔊 Audio output stream started with basic settings")
                
                # Always start the receive thread to listen for audio from others
                if not self.recv_thread or not self.recv_thread.is_alive():
                    self.recv_thread = threading.Thread(target=self._recv_loop, daemon=True)
                    self.recv_thread.start()
                    print("📡 Audio receive thread started")
                    
                print("✅ Audio client started successfully (listening immediately)")
                
            except Exception as e:
                print(f"❌ Failed to start audio client: {e}")
                self.running = False
                raise

    def stop(self):
        """Stop audio client completely"""
        with self._thread_lock:
            print("🛑 Stopping audio client...")
            self.running = False
            self.mic_active = False
            
            try:
                if self.input_stream:
                    self.input_stream.stop()
                    self.input_stream.close()
                    self.input_stream = None
                    print("🎤 Microphone stream closed")
                    
                if self.output_stream:
                    self.output_stream.stop()
                    self.output_stream.close()
                    self.output_stream = None
                    print("🔊 Audio output stream closed")
                    
            except Exception as e:
                print(f"⚠️ Error stopping audio streams: {e}")
                
            # Wait for thread to finish
            if self.recv_thread and self.recv_thread.is_alive():
                self.recv_thread.join(timeout=1.0)
                self.recv_thread = None
                
            # Clear the playback queue
            while not self.play_q.empty():
                try:
                    self.play_q.get_nowait()
                except queue.Empty:
                    break
                    
            print("✅ Audio client stopped")
        
    def start_mic(self):
        """Start sending microphone audio"""
        if not self.running:
            print("⚠️ Cannot start microphone: audio client not running")
            return
            
        if self.mic_active and self.input_stream:
            print("⚠️ Microphone already active")
            return
            
        self.mic_active = True
        
        # Start audio input if not already started
        if not self.input_stream:
            try:
                # Try with platform-specific optimizations first
                import platform
                extra_settings = None
                if platform.system() == 'Darwin':  # macOS
                    extra_settings = sd.CoreAudioSettings(channel_map=[1])
                
                try:
                    self.input_stream = sd.InputStream(
                        samplerate=AUDIO_SAMPLE_RATE, 
                        channels=1, 
                        dtype='int16', 
                        blocksize=AUDIO_SAMPLES_PER_FRAME,
                        callback=self._rec_callback,
                        latency='low',  # Request low latency
                        extra_settings=extra_settings
                    )
                    self.input_stream.start()
                    print("🎤 Microphone activated with optimized settings")
                except Exception as e:
                    # Fallback to basic settings if optimized settings fail
                    print(f"⚠️ Optimized microphone settings failed, using basic settings: {e}")
                    self.input_stream = sd.InputStream(
                        samplerate=AUDIO_SAMPLE_RATE, 
                        channels=1, 
                        dtype='int16', 
                        blocksize=AUDIO_SAMPLES_PER_FRAME,
                        callback=self._rec_callback,
                        latency='low'
                    )
                    self.input_stream.start()
                    print("🎤 Microphone activated with basic settings")
            except Exception as e:
                print(f"❌ Failed to start microphone: {e}")
                self.mic_active = False
                raise
            
    def stop_mic(self):
        """Stop sending microphone audio but continue receiving"""
        self.mic_active = False
        if self.input_stream:
            self.input_stream.stop()
            self.input_stream.close()
            self.input_stream = None
            print("🎤 Microphone deactivated")

    def _rec_callback(self, indata, frames, time_info, status):
        """Callback for microphone input - sends audio to server"""
        if status:
            print(f"⚠️ Microphone status: {status}")
            
        try:
            if not self.mic_active:
                return
                
            # Convert to int16
            mic_arr = indata[:, 0].astype(np.int16)
            
            # Compute mic RMS for gate/ducking (if enabled)
            self._last_mic_rms = float(np.sqrt(np.mean((mic_arr.astype(np.float32)) ** 2)) + 1e-6)

            # Optional: If echo suppression is enabled and loud playback is ongoing, drop/attenuate mic
            if self.echo_suppression and self._last_play_rms > self._playback_rms_threshold:
                # If mic is relatively quiet compared to playback, treat as likely speaker leak
                if self._last_mic_rms < self._last_play_rms * 0.8:
                    # Drop this frame (half-duplex style) to avoid feedback
                    return

            # Send audio to server
            pcm = mic_arr.tobytes()
            header = struct.pack(AUD_HDR_FMT, PKT_AUDIO_FRAME, self.client_id, self.seq, AUDIO_SAMPLES_PER_FRAME)
            self.seq = (self.seq + 1) & 0xFFFFFFFF
            packet = header + pcm
            self.sock.sendto(packet, self.server_addr)
            
        except Exception as e:
            print(f"⚠️ Error in microphone callback: {e}")

    def _play_callback(self, outdata, frames, time_info, status):
        """Callback for audio output - plays received audio"""
        if status:
            print(f"⚠️ Playback status: {status}")
            
        try:
            if not self.play_q.empty():
                buf = self.play_q.get_nowait()
                arr = np.frombuffer(buf, dtype=np.int16)
                
                # Ensure correct length
                if len(arr) < AUDIO_SAMPLES_PER_FRAME:
                    pad = np.zeros(AUDIO_SAMPLES_PER_FRAME - len(arr), dtype=np.int16)
                    arr = np.concatenate([arr, pad])
                arr = arr[:AUDIO_SAMPLES_PER_FRAME]

                # Compute playback RMS and optionally duck when speaking
                self._last_play_rms = float(np.sqrt(np.mean((arr.astype(np.float32)) ** 2)) + 1e-6)
                
                if self.duck_playback_on_mic and self.mic_active and self._last_mic_rms > self._mic_rms_threshold:
                    arr = (arr.astype(np.float32) * 0.6).astype(np.int16)  # 40% duck

                outdata[:, 0] = arr
            else:
                # No audio available - output silence
                outdata[:, 0] = 0
                self._last_play_rms = 0.0
                
        except Exception as e:
            print(f"⚠️ Error in playback callback: {e}")
            outdata[:, 0] = 0

    def _recv_loop(self):
        """Receive mixed audio from server"""
        print("📡 Audio receive loop started")
        
        # Set socket timeout for graceful shutdown
        self.sock.settimeout(0.5)
        
        while self.running:
            try:
                data, _ = self.sock.recvfrom(65535)
                
                if len(data) < struct.calcsize(AUD_HDR_FMT):
                    continue
                    
                pkt_type, src_id, seq, samples = struct.unpack(AUD_HDR_FMT, data[:struct.calcsize(AUD_HDR_FMT)])
                
                if pkt_type != PKT_AUDIO_FRAME:
                    continue
                
                # Server sends mixed audio with src_id=0
                # We don't need to skip our own audio since server already excludes it
                
                payload = data[struct.calcsize(AUD_HDR_FMT):]
                if len(payload) >= samples * 2:
                    try:
                        self.play_q.put_nowait(payload[:samples * 2])
                    except queue.Full:
                        # Queue is full - drop oldest packet and add new one
                        try:
                            self.play_q.get_nowait()
                            self.play_q.put_nowait(payload[:samples * 2])
                        except:
                            pass
                            
            except socket.timeout:
                # Normal timeout, continue loop
                continue
            except Exception as e:
                if self.running:
                    print(f"⚠️ Error in audio receive loop: {e}")
                time.sleep(0.01)
                
        print("📡 Audio receive loop stopped")
