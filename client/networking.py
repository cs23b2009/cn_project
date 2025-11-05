import socket
import threading
import time
from typing import Callable, Optional

from common.config import TCP_CONTROL_PORT
from common.net import send_message, recv_message


class TcpClient:
    def __init__(self, server_ip: str, username: str):
        self.server_ip = server_ip
        self.username = username
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.client_id: Optional[int] = None
        self.on_chat: Optional[Callable[[str, str], None]] = None
        self.on_file_uploaded: Optional[Callable[[dict], None]] = None
        self.on_file_list: Optional[Callable[[list], None]] = None
        self.on_file_download_chunk: Optional[Callable[[bytes], None]] = None
        self.on_file_download_start: Optional[Callable[[str, int], None]] = None
        self.on_file_download_end: Optional[Callable[[str], None]] = None
        self.on_screen_frame: Optional[Callable[[bytes], None]] = None
        self.on_presenter_started: Optional[Callable[[int], None]] = None
        self.on_presenter_stopped: Optional[Callable[[], None]] = None
        self.on_client_camera_state: Optional[Callable[[int, str, bool], None]] = None
        self.on_client_mic_state: Optional[Callable[[int, str, bool], None]] = None
        self.on_user_joined: Optional[Callable[[int, str, bool, bool], None]] = None
        self.on_user_left: Optional[Callable[[int, str], None]] = None
        self.on_current_users: Optional[Callable[[list], None]] = None
        self.on_current_state: Optional[Callable[[dict], None]] = None
        self.on_connection_lost: Optional[Callable[[], None]] = None

        self._recv_thread = threading.Thread(target=self._recv_loop, daemon=True)

    def connect(self):
        self.sock.connect((self.server_ip, TCP_CONTROL_PORT))
        send_message(self.sock, {'type': 'hello', 'username': self.username})
        header, _ = recv_message(self.sock)
        
        if header.get('type') == 'error':
            error_code = header.get('error_code')
            error_message = header.get('message', 'Connection failed')
            if error_code == 'username_taken':
                raise ConnectionError(f"Username already in use: {error_message}")
            else:
                raise ConnectionError(error_message)
        
        assert header.get('type') == 'welcome'
        self.client_id = header['client_id']
        self._recv_thread.start()

    def send_chat(self, text: str):
        send_message(self.sock, {'type': 'chat_message', 'text': text})

    def request_file_list(self):
        send_message(self.sock, {'type': 'file_list_request'})

    def upload_file(self, path: str):
        import os
        size = os.path.getsize(path)
        name = os.path.basename(path)
        send_message(self.sock, {'type': 'file_upload_start', 'filename': name, 'size': size})
        with open(path, 'rb') as f:
            while True:
                chunk = f.read(64 * 1024)
                if not chunk:
                    break
                send_message(self.sock, {'type': 'file_upload_chunk'}, chunk)

    def download_file(self, filename: str):
        send_message(self.sock, {'type': 'file_download_request', 'filename': filename})

    def start_screen(self):
        send_message(self.sock, {'type': 'screen_start'})

    def stop_screen(self):
        send_message(self.sock, {'type': 'screen_stop'})

    def send_screen_frame(self, jpeg_bytes: bytes):
        send_message(self.sock, {'type': 'screen_frame'}, jpeg_bytes)

    def send_camera_state(self, camera_on: bool):
        send_message(self.sock, {'type': 'camera_state', 'camera_on': camera_on})

    def send_mic_state(self, mic_on: bool):
        send_message(self.sock, {'type': 'mic_state', 'mic_on': mic_on})

    def _recv_loop(self):
        consecutive_errors = 0
        max_consecutive_errors = 5
        
        while True:
            try:
                header, payload = recv_message(self.sock)
                consecutive_errors = 0  # Reset error count on successful receive
                
                t = header.get('type')
                if t == 'chat_message':
                    if self.on_chat:
                        self.on_chat(header.get('username', 'user'), header.get('text', ''))
                elif t == 'file_uploaded':
                    if self.on_file_uploaded:
                        self.on_file_uploaded(header)
                elif t == 'file_list':
                    if self.on_file_list:
                        self.on_file_list(header.get('files', []))
                elif t == 'file_download_start':
                    if self.on_file_download_start:
                        self.on_file_download_start(header.get('filename'), int(header.get('size', 0)))
                elif t == 'file_download_chunk':
                    if self.on_file_download_chunk:
                        self.on_file_download_chunk(payload)
                elif t == 'file_download_end':
                    if self.on_file_download_end:
                        self.on_file_download_end(header.get('filename'))
                elif t == 'presenter_started':
                    if self.on_presenter_started:
                        self.on_presenter_started(int(header.get('client_id', 0)))
                elif t == 'presenter_stopped':
                    if self.on_presenter_stopped:
                        self.on_presenter_stopped()
                elif t == 'screen_frame':
                    if self.on_screen_frame:
                        self.on_screen_frame(payload)
                elif t == 'client_camera_state':
                    if self.on_client_camera_state:
                        self.on_client_camera_state(
                            int(header.get('client_id', 0)),
                            header.get('username', ''),
                            bool(header.get('camera_on', False))
                        )
                elif t == 'client_mic_state':
                    if self.on_client_mic_state:
                        self.on_client_mic_state(
                            int(header.get('client_id', 0)),
                            header.get('username', ''),
                            bool(header.get('mic_on', False))
                        )
                elif t == 'user_joined':
                    if self.on_user_joined:
                        self.on_user_joined(
                            int(header.get('client_id', 0)),
                            header.get('username', ''),
                            bool(header.get('camera_on', False)),
                            bool(header.get('mic_on', False))
                        )
                elif t == 'user_left':
                    if self.on_user_left:
                        self.on_user_left(
                            int(header.get('client_id', 0)),
                            header.get('username', '')
                        )
                elif t == 'current_users':
                    if self.on_current_users:
                        self.on_current_users(header.get('users', []))
                elif t == 'current_state':
                    if self.on_current_state:
                        self.on_current_state(header)
                else:
                    # ignore unknown message types
                    pass
                    
            except ConnectionResetError:
                print("🔌 Server connection was reset")
                break
            except ConnectionAbortedError:
                print("🔌 Server connection was aborted")
                break
            except OSError as e:
                if "Bad file descriptor" in str(e) or "Socket is not connected" in str(e):
                    print("🔌 Socket connection lost")
                    break
                else:
                    consecutive_errors += 1
                    print(f"⚠️ Network error ({consecutive_errors}/{max_consecutive_errors}): {e}")
                    if consecutive_errors >= max_consecutive_errors:
                        print("❌ Too many consecutive network errors, stopping receive loop")
                        break
                    time.sleep(0.1)  # Brief pause before retry
            except Exception as e:
                consecutive_errors += 1
                print(f"⚠️ Receive loop error ({consecutive_errors}/{max_consecutive_errors}): {e}")
                if consecutive_errors >= max_consecutive_errors:
                    print("❌ Too many consecutive errors, stopping receive loop")
                    break
                time.sleep(0.1)  # Brief pause before retry
        
        print("📡 TCP receive loop ended")
        
        # Notify UI that connection was lost (but don't crash if callback fails)
        try:
            if self.on_connection_lost:
                self.on_connection_lost()
        except Exception as e:
            print(f"⚠️ Error in connection lost callback: {e}")
