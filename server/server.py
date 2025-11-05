import threading

from server.tcp_server import TcpServer
from server.video_server import VideoRelayServer
from server.audio_server import AudioMixerServer


def main():
    print("🚀 Starting LAN Collaboration Server...")
    
    tcp = TcpServer()
    vid = VideoRelayServer()
    aud = AudioMixerServer()

    print(f"📡 TCP Control Server: 0.0.0.0:50000")
    print(f"🎥 Video Relay Server: 0.0.0.0:50010 (UDP)")
    print(f"🎵 Audio Mixer Server: 0.0.0.0:50020 (UDP)")
    
    tcp.start()
    vid.start()
    aud.start()
    
    print("✅ All servers started successfully!")
    print("📋 Clients can connect to this IP: (check with ipconfig)")
    print("⏳ Server running... (Ctrl+C to stop)")
    print("\n" + "="*50)

    # Block forever
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\n👋 Server shutting down...")


if __name__ == '__main__':
    main()
