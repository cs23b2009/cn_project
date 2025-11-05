import os
import socket
import threading
import traceback
from typing import Dict, Any, Tuple

from common.config import TCP_CONTROL_PORT
from common.net import send_message, recv_message


class TcpServer:
    def __init__(self, host: str = '0.0.0.0', port: int = TCP_CONTROL_PORT, storage_dir: str = 'server_storage'):
        self.host = host
        self.port = port
        self.storage_dir = storage_dir
        os.makedirs(self.storage_dir, exist_ok=True)

        self._srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv_sock.bind((self.host, self.port))
        self._srv_sock.listen(100)

        self.clients_lock = threading.Lock()
        self.clients: Dict[socket.socket, Dict[str, Any]] = {}
        self.next_client_id = 1

        self.presenter_id = None  # Only one presenter at a time

        self._accept_thread = threading.Thread(target=self._accept_loop, daemon=True)

    def start(self):
        self._accept_thread.start()

    def _accept_loop(self):
        while True:
            try:
                client_sock, addr = self._srv_sock.accept()
                t = threading.Thread(target=self._handle_client, args=(client_sock, addr), daemon=True)
                t.start()
            except Exception:
                traceback.print_exc()

    def _broadcast(self, header: Dict[str, Any], payload: bytes = b'', exclude: socket.socket = None):
        with self.clients_lock:
            for sock in list(self.clients.keys()):
                if exclude is not None and sock is exclude:
                    continue
                try:
                    send_message(sock, header, payload)
                except Exception:
                    # remove on failure
                    self._remove_client(sock)

    def _remove_client(self, sock: socket.socket):
        info = self.clients.get(sock)
        if info:
            client_id = info.get('client_id')
            username = info.get('username', 'unknown')
            print(f"🚪 Client disconnected: {username} (ID: {client_id})")
            
            # Broadcast user left to all remaining clients with immediate cleanup instruction
            self._broadcast({
                'type': 'user_left',
                'client_id': client_id,
                'username': username,
                'cleanup_streams': True  # Signal clients to immediately remove video/audio streams
            }, exclude=sock)
            
        try:
            sock.close()
        except Exception:
            pass
            
        with self.clients_lock:
            if sock in self.clients:
                del self.clients[sock]
                
        # Handle presenter leaving
        if info and self.presenter_id == info.get('client_id'):
            self.presenter_id = None
            self._broadcast({'type': 'presenter_stopped'})

    def _handle_client(self, sock: socket.socket, addr: Tuple[str, int]):
        try:
            # Expect hello
            header, _ = recv_message(sock)
            if header.get('type') != 'hello':
                sock.close()
                return
            username = header.get('username', f'user{self.next_client_id}')
            
            # Check for duplicate username (case-insensitive)
            with self.clients_lock:
                existing_usernames = [client['username'].lower() for client in self.clients.values()]
                if username.lower() in existing_usernames:
                    # Send error and close connection
                    send_message(sock, {
                        'type': 'error',
                        'error_code': 'username_taken',
                        'message': f'Username "{username}" is already taken. Please choose another username.'
                    })
                    sock.close()
                    print(f"❌ Connection rejected: Username '{username}' already in use from {addr[0]}:{addr[1]}")
                    return
                
                # Username is unique, proceed with connection
                client_id = self.next_client_id
                self.next_client_id += 1
                self.clients[sock] = {
                    'addr': addr,
                    'username': username,
                    'client_id': client_id,
                    'camera_on': False,  # Track camera state
                    'mic_on': False,     # Track mic state
                }

            # Welcome with assigned IDs and ports
            send_message(sock, {
                'type': 'welcome',
                'client_id': client_id,
                'username': username,
            })
            
            print(f"👤 Client connected: {username} (ID: {client_id}) from {addr[0]}:{addr[1]}")

            # Send comprehensive current state to new client
            with self.clients_lock:
                current_users = []
                for client_sock, client_info in self.clients.items():
                    if client_sock != sock:  # Don't include the new client
                        current_users.append({
                            'client_id': client_info['client_id'],
                            'username': client_info['username'],
                            'camera_on': client_info.get('camera_on', False),
                            'mic_on': client_info.get('mic_on', False)
                        })
            
            # Send current state including presenter info and sync instruction
            current_state = {
                'type': 'current_state',
                'users': current_users,
                'presenter_id': self.presenter_id,
                'presenter_username': None,
                'sync_streams': True  # Signal client to immediately sync with existing streams
            }
            
            # Get presenter username if someone is presenting
            if self.presenter_id:
                for client_info in self.clients.values():
                    if client_info['client_id'] == self.presenter_id:
                        current_state['presenter_username'] = client_info['username']
                        break
            
            send_message(sock, current_state)
            
            print(f"📤 Sent current state to {username}: {len(current_users)} users, presenter: {current_state['presenter_username'] or 'None'}")

            # Announce join to all other clients with immediate sync instruction
            self._broadcast({
                'type': 'user_joined', 
                'client_id': client_id, 
                'username': username,
                'camera_on': False,
                'mic_on': False,
                'trigger_sync': True  # Signal existing clients to refresh their streams for the new user
            }, exclude=sock)

            # Main loop
            while True:
                header, payload = recv_message(sock)
                mtype = header.get('type')

                if mtype == 'chat_message':
                    # Broadcast chat
                    msg = {
                        'type': 'chat_message',
                        'client_id': client_id,
                        'username': username,
                        'text': header.get('text', ''),
                    }
                    self._broadcast(msg)

                elif mtype == 'file_list_request':
                    files = []
                    for name in os.listdir(self.storage_dir):
                        path = os.path.join(self.storage_dir, name)
                        if os.path.isfile(path):
                            files.append({'filename': name, 'size': os.path.getsize(path)})
                    send_message(sock, {'type': 'file_list', 'files': files})

                elif mtype == 'file_upload_start':
                    filename = header.get('filename')
                    total_size = int(header.get('size', 0))
                    tmp_path = os.path.join(self.storage_dir, f".{filename}.part")
                    final_path = os.path.join(self.storage_dir, filename)
                    with open(tmp_path, 'wb') as f:
                        received = 0
                        while received < total_size:
                            h, p = recv_message(sock)
                            if h.get('type') != 'file_upload_chunk':
                                break
                            f.write(p)
                            received += len(p)
                    os.replace(tmp_path, final_path)
                    # Notify all
                    meta = {'filename': filename, 'size': os.path.getsize(final_path), 'uploader': username}
                    self._broadcast({'type': 'file_uploaded', **meta})

                elif mtype == 'file_download_request':
                    filename = header.get('filename')
                    path = os.path.join(self.storage_dir, filename)
                    if not os.path.isfile(path):
                        send_message(sock, {'type': 'error', 'message': 'file not found'})
                    else:
                        size = os.path.getsize(path)
                        send_message(sock, {'type': 'file_download_start', 'filename': filename, 'size': size})
                        with open(path, 'rb') as f:
                            while True:
                                chunk = f.read(64 * 1024)
                                if not chunk:
                                    break
                                send_message(sock, {'type': 'file_download_chunk'}, chunk)
                        send_message(sock, {'type': 'file_download_end', 'filename': filename})

                elif mtype == 'screen_start':
                    self.presenter_id = client_id
                    self._broadcast({'type': 'presenter_started', 'client_id': client_id})

                elif mtype == 'screen_stop':
                    if self.presenter_id == client_id:
                        self.presenter_id = None
                        self._broadcast({'type': 'presenter_stopped', 'client_id': client_id})

                elif mtype == 'screen_frame':
                    if self.presenter_id == client_id:
                        # relay to all others
                        self._broadcast({'type': 'screen_frame'}, payload, exclude=sock)

                elif mtype == 'camera_state':
                    # Update and broadcast camera state changes
                    camera_on = header.get('camera_on', False)
                    with self.clients_lock:
                        if sock in self.clients:
                            self.clients[sock]['camera_on'] = camera_on
                    
                    self._broadcast({
                        'type': 'client_camera_state', 
                        'client_id': client_id, 
                        'username': username,
                        'camera_on': camera_on
                    }, exclude=sock)

                elif mtype == 'mic_state':
                    # Update and broadcast microphone state changes
                    mic_on = header.get('mic_on', False)
                    with self.clients_lock:
                        if sock in self.clients:
                            self.clients[sock]['mic_on'] = mic_on
                    
                    self._broadcast({
                        'type': 'client_mic_state', 
                        'client_id': client_id, 
                        'username': username,
                        'mic_on': mic_on
                    }, exclude=sock)

                else:
                    send_message(sock, {'type': 'error', 'message': f'unknown type {mtype}'})

        except Exception:
            # print and drop
            traceback.print_exc()
        finally:
            self._remove_client(sock)
