# Configuration and constants for LAN Collaboration Suite
import os

TCP_CONTROL_PORT = 50000
UDP_VIDEO_PORT = 50010
UDP_AUDIO_PORT = 50020

# Quality profiles
QUALITY_PROFILES = {
    'low': {
        'video_width': 320,
        'video_height': 240,
        'video_fps': 10,
        'video_quality': 40,
        'screen_fps': 5,
        'screen_quality': 40,
        'audio_sample_rate': 8000
    },
    'medium': {
        'video_width': 640,
        'video_height': 480,
        'video_fps': 15,
        'video_quality': 60,
        'screen_fps': 8,
        'screen_quality': 60,
        'audio_sample_rate': 16000
    },
    'high': {
        'video_width': 1280,
        'video_height': 720,
        'video_fps': 25,
        'video_quality': 80,
        'screen_fps': 15,
        'screen_quality': 80,
        'audio_sample_rate': 44100
    },
    'ultra': {
        'video_width': 1920,
        'video_height': 1080,
        'video_fps': 30,
        'video_quality': 95,
        'screen_fps': 20,
        'screen_quality': 95,
        'audio_sample_rate': 48000
    }
}

# Get quality profile from environment variable or default to high
CURRENT_QUALITY = os.getenv('COLLAB_QUALITY', 'high').lower()
if CURRENT_QUALITY not in QUALITY_PROFILES:
    CURRENT_QUALITY = 'medium'

profile = QUALITY_PROFILES[CURRENT_QUALITY]

# Video settings (dynamically set based on profile)
VIDEO_WIDTH = profile['video_width']
VIDEO_HEIGHT = profile['video_height']
VIDEO_FPS = profile['video_fps']
VIDEO_JPEG_QUALITY = profile['video_quality']

# Screen share settings (dynamically set based on profile)
SCREEN_FPS = profile['screen_fps']
SCREEN_JPEG_QUALITY = profile['screen_quality']

# Audio settings (dynamically set based on profile)
AUDIO_SAMPLE_RATE = profile['audio_sample_rate']
AUDIO_CHANNELS = 1
AUDIO_FRAME_MS = 20
AUDIO_SAMPLES_PER_FRAME = int(AUDIO_SAMPLE_RATE * AUDIO_FRAME_MS / 1000)
AUDIO_DTYPE = 'int16'  # 16-bit PCM

# UDP packet types
PKT_VIDEO_FRAME = 1
PKT_AUDIO_FRAME = 2
# New packet type for fragmented video frames
PKT_VIDEO_FRAG = 3

# Max UDP datagram payload size - optimized for LAN
MAX_UDP_PAYLOAD = 65507  # Maximum UDP payload without fragmentation

# Adaptive quality settings
ENABLE_ADAPTIVE_QUALITY = os.getenv('COLLAB_ADAPTIVE', 'false').lower() == 'true'
NETWORK_MONITOR_INTERVAL = 5  # seconds
PACKET_LOSS_THRESHOLD = 0.05  # 5%
LATENCY_THRESHOLD = 100  # milliseconds
