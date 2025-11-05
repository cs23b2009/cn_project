import json
import struct
import socket
from typing import Tuple, Dict, Any, Optional

HEADER_FMT = "!II"  # header_len, payload_len
HEADER_SIZE = struct.calcsize(HEADER_FMT)


def pack_message(header: Dict[str, Any], payload: Optional[bytes] = None) -> bytes:
    hb = json.dumps(header).encode('utf-8')
    pb = payload or b''
    return struct.pack(HEADER_FMT, len(hb), len(pb)) + hb + pb


def send_message(sock: socket.socket, header: Dict[str, Any], payload: Optional[bytes] = None) -> None:
    data = pack_message(header, payload)
    total_sent = 0
    while total_sent < len(data):
        sent = sock.send(data[total_sent:])
        if sent == 0:
            raise ConnectionError("Socket connection broken while sending")
        total_sent += sent


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = b''
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Socket connection closed while receiving")
        buf += chunk
    return buf


def recv_message(sock: socket.socket) -> Tuple[Dict[str, Any], bytes]:
    hdr = recv_exact(sock, HEADER_SIZE)
    header_len, payload_len = struct.unpack(HEADER_FMT, hdr)
    header_bytes = recv_exact(sock, header_len)
    payload = recv_exact(sock, payload_len) if payload_len > 0 else b''
    header = json.loads(header_bytes.decode('utf-8'))
    return header, payload
