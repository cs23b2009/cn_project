# LAN Collaboration Suite 🚀

A Python-based real-time collaboration suite designed for local networks, featuring video conferencing, multi-user audio conferencing, screen sharing, text chat, and file sharing capabilities.

## ✨ Features

- **🎥 Video Conferencing**: Real-time video communication with multi-grid display
- **🎵 Audio Conferencing**: Low-latency multi-user audio with server-side mixing (UDP)
- **🖥️ Screen Sharing**: Desktop sharing with fullscreen mode
- **💬 Text Chat**: Instant messaging between participants
- **📁 File Sharing**: Secure file transfer over LAN

## 🎵 Audio Conferencing System

This project implements a robust, low-latency LAN-based audio conferencing system with the following architecture:

### System Architecture
- **Server**: Central hub that receives audio from all clients, mixes streams, and broadcasts personalized mixes back (excluding each client's own audio to prevent echo)
- **Client**: Captures audio via microphone, sends to server via UDP, receives mixed audio, and plays back in real-time

### Technical Specifications
| Component | Details |
|-----------|---------|
| **Audio Library** | `sounddevice` for capture and playback |
| **Network Protocol** | UDP sockets for low-latency transmission |
| **Sample Rate** | 44.1 kHz (configurable via quality settings) |
| **Channels** | Mono (1 channel) |
| **Data Type** | 16-bit PCM (int16) |
| **Frame Size** | 1024 samples (~23ms at 44.1kHz) |
| **Mixing** | Server-side mixing with normalization |
| **Echo Prevention** | Server excludes sender's audio from their mix |

### Performance Features
- ⚡ Low latency through small buffer sizes
- 🔄 Non-blocking network I/O with threading
- 🧮 Efficient numpy-based audio mixing
- 📦 Large socket buffers to prevent packet loss
- 🧹 Automatic client cleanup for disconnected users

## 🚀 Quick Start

### Prerequisites
- Python 3.7+
- Microphone and speakers/headphones
- Local network connection

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

**Required packages:**
- `sounddevice>=0.4.6` - Audio capture and playback
- `numpy>=1.24.0` - Audio processing
- `PyQt5>=5.15.0` - GUI framework
- `opencv-python>=4.8.0` - Video processing
- `mss>=9.0.1` - Screen capture

### 2. Start the Server
```bash
python3 -m server.server
```

The server will start three services:
- **TCP Control Server**: Port 50000
- **Video Relay Server**: UDP Port 50010
- **Audio Mixer Server**: UDP Port 50020

### 3. Connect Clients
```bash
python3 -m client.main
```

Multiple clients can connect from different machines on the same LAN.

## 📋 Usage Guide

### Getting Connected
1. **Start the server** on one machine
2. **Note the server's IP address** (displayed on startup or use `ipconfig`/`ifconfig`)
3. **Launch client(s)** on other machines
4. **Enter server IP** and username, then click "Connect"

### Audio Conferencing
| Action | Description |
|--------|-------------|
| **Auto Reception** | Once connected, you immediately hear other participants |
| **Enable Mic** | Click "Mic On" to start transmitting your audio |
| **Disable Mic** | Click "Mic Off" to stop transmitting (you'll still hear others) |
| **Full-Duplex** | All users can talk and listen simultaneously with minimal delay |

### Additional Features
- **🎥 Video**: Click "Start Camera" to share your webcam
- **🖥️ Screen Sharing**: Click "Start Presenting" to share your screen
- **💬 Chat**: Type messages in the chat box
- **📁 File Sharing**: Upload/download files through the file panel

## 🎛️ Quality Settings

Configure quality via environment variable before starting:
```bash
export COLLAB_QUALITY=high    # Options: low, medium, high, ultra
```

| Profile | Audio Sample Rate | Video Resolution | Use Case |
|---------|------------------|------------------|----------|
| **Low** | 8 kHz | 320x240 | Minimal bandwidth |
| **Medium** | 16 kHz | 640x480 | Good quality |
| **High** | 44.1 kHz | 1280x720 | CD quality (Default) |
| **Ultra** | 48 kHz | 1920x1080 | Professional quality |

## 🧪 Testing & Troubleshooting

### Test Scenario
1. **Run server** on one machine
2. **Run multiple clients** from different machines on the same LAN
3. **Expected Result**: All users can communicate in real-time with ~50ms latency

### Common Issues & Solutions

| Issue | Solution |
|-------|----------|
| **No audio** | Check microphone/speakers are working and not muted |
| **Echo/feedback** | Use headphones or verify server's echo prevention |
| **High latency** | Check network quality, reduce quality setting |
| **Port conflicts** | Ensure ports 50000, 50010, 50020 are available |
| **Connection refused** | Verify server IP address and firewall settings |

## 📡 Network Requirements

| Requirement | Specification |
|-------------|---------------|
| **Connection** | LAN (WiFi or Ethernet) |
| **Bandwidth** | ~100 KB/s per client (high-quality audio) |
| **Latency** | <50ms recommended |
| **Firewall** | Allow TCP 50000, UDP 50010 (video), UDP 50020 (audio) |

## 🏗️ Architecture Overview

### Project Structure
```
├── client/           # Client-side application
│   ├── main.py      # Application entry point
│   ├── audio.py     # Audio capture/playback
│   ├── video.py     # Video streaming
│   ├── screen.py    # Screen sharing
│   ├── networking.py # Network communication
│   └── ui/          # User interface components
├── server/          # Server-side services
│   ├── server.py    # Main server entry point
│   ├── tcp_server.py # Control & messaging
│   ├── audio_server.py # Audio mixing
│   └── video_server.py # Video relay
├── common/          # Shared utilities
│   ├── config.py    # Configuration settings
│   └── net.py       # Network utilities
└── server_storage/  # File sharing storage
```

### Key Components

**Audio Server** (`server/audio_server.py`)
- Receives audio packets from all clients
- Mixes audio streams using numpy
- Broadcasts personalized mix (excludes sender's audio)
- Automatic cleanup of inactive clients

**Audio Client** (`client/audio.py`)
- Captures microphone input via sounddevice
- Sends audio packets to server via UDP
- Receives and plays mixed audio
- Queue-based buffering for smooth playback
