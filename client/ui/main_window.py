from PyQt5 import QtCore, QtGui, QtWidgets
import numpy as np
import cv2

from client.networking import TcpClient
from client.video import VideoClient
from client.audio import AudioClient
from client.screen import ScreenShareClient


class MainWindow(QtWidgets.QMainWindow):
    # Qt signals to marshal cross-thread events back to the UI thread
    chat_received = QtCore.pyqtSignal(str, str)
    file_list_received = QtCore.pyqtSignal(list)
    file_uploaded_signal = QtCore.pyqtSignal(dict)
    file_download_start_signal = QtCore.pyqtSignal(str, int)
    file_download_chunk_signal = QtCore.pyqtSignal(bytes)
    file_download_end_signal = QtCore.pyqtSignal(str)
    screen_frame_signal = QtCore.pyqtSignal(bytes)
    video_frames_updated = QtCore.pyqtSignal()
    presenter_started_signal = QtCore.pyqtSignal(int)
    presenter_stopped_signal = QtCore.pyqtSignal()
    client_camera_state_signal = QtCore.pyqtSignal(int, str, bool)
    client_mic_state_signal = QtCore.pyqtSignal(int, str, bool)
    user_joined_signal = QtCore.pyqtSignal(int, str, bool, bool)
    user_left_signal = QtCore.pyqtSignal(int, str)
    current_users_signal = QtCore.pyqtSignal(list)
    current_state_signal = QtCore.pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("LAN Collaboration Suite")
        self.resize(1400, 900)
        
        # Set modern dark theme
        self.setStyleSheet("""
            QMainWindow {
                background-color: #1a1a1a;
                color: #ffffff;
            }
            QWidget {
                background-color: #1a1a1a;
                color: #ffffff;
            }
        """)

        self.tcp: TcpClient = None
        self.video: VideoClient = None
        self.audio: AudioClient = None
        self.screen: ScreenShareClient = None

        # State variables for controls
        self.camera_active = False
        self.mic_active = False
        self.presenting = False
        
        # Video grid configuration
        self.grid_size = 2  # Default 2x2 grid for sidebar
        self.max_visible_videos = self.grid_size * self.grid_size  # 4 videos
        self.current_page = 0
        self.selected_participants = []  # For manual participant selection

        # UI
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        
        # Main vertical layout
        main_vertical_layout = QtWidgets.QVBoxLayout(central)
        main_vertical_layout.setContentsMargins(10, 10, 10, 10)
        main_vertical_layout.setSpacing(10)
        
        # Horizontal layout for sidebar and main stage
        content_layout = QtWidgets.QHBoxLayout()
        content_layout.setSpacing(15)
        
        # Left sidebar for videos and chat/files
        self._create_sidebar(content_layout)
        
        # Right main stage area
        self._create_main_stage(content_layout)
        
        # Add content to main layout
        main_vertical_layout.addLayout(content_layout, 1)
        
        # Bottom control bar (spans full width)
        self._create_control_bar(central, main_vertical_layout)


        # Initialize state variables
        self.presenter_active = False
        self.presenter_id = None
        
        # Client states tracking
        self.client_states = {}  # client_id -> {'username': str, 'camera_on': bool, 'mic_on': bool}
        
        # Fullscreen windows
        self.fullscreen_window = None
        self.fullscreen_video_window = None
        self.fullscreen_video_labels = []

        # Timers
        self._frame_timer = QtCore.QTimer(self)
        self._frame_timer.setInterval(100)
        self._frame_timer.timeout.connect(self._refresh_video_grid)
        self._frame_timer.timeout.connect(self._update_fullscreen_video_grid)

        # Connect signals to slots (ensure UI updates happen on main thread)
        self.chat_received.connect(self._on_chat)
        self.file_list_received.connect(self._on_file_list)
        self.file_uploaded_signal.connect(self._on_file_uploaded)
        self.file_download_start_signal.connect(self._on_file_download_start)
        self.file_download_chunk_signal.connect(self._on_file_download_chunk)
        self.file_download_end_signal.connect(self._on_file_download_end)
        self.screen_frame_signal.connect(self._on_screen_frame)
        self.video_frames_updated.connect(self._refresh_video_grid)
        self.presenter_started_signal.connect(self._on_presenter_started)
        self.presenter_stopped_signal.connect(self._on_presenter_stopped)
        self.client_camera_state_signal.connect(self._on_client_camera_state)
        self.client_mic_state_signal.connect(self._on_client_mic_state)
        self.user_joined_signal.connect(self._on_user_joined)
        self.user_left_signal.connect(self._on_user_left)
        self.current_users_signal.connect(self._on_current_users)
        self.current_state_signal.connect(self._on_current_state)

    def _create_sidebar(self, main_layout):
        """Create the left sidebar with video gallery and chat/files"""
        sidebar = QtWidgets.QWidget()
        sidebar.setFixedWidth(400)
        sidebar.setStyleSheet("""
            QWidget {
                background-color: #2d2d2d;
                border-radius: 12px;
            }
        """)
        
        sidebar_layout = QtWidgets.QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(15, 15, 15, 15)
        sidebar_layout.setSpacing(15)
        
        # Connection section at top
        self._create_connection_section(sidebar_layout)
        
        # Video gallery
        self._create_video_gallery(sidebar_layout)
        
        # Tabbed chat/files section
        self._create_chat_files_tabs(sidebar_layout)
        
        main_layout.addWidget(sidebar)
    
    def _create_connection_section(self, parent_layout):
        """Create the connection controls section"""
        conn_widget = QtWidgets.QWidget()
        conn_widget.setStyleSheet("""
            QWidget {
                background-color: #3d3d3d;
                border-radius: 8px;
                padding: 10px;
            }
        """)
        
        conn_layout = QtWidgets.QVBoxLayout(conn_widget)
        conn_layout.setSpacing(8)
        
        # Title
        title = QtWidgets.QLabel("Connection")
        title.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff; padding: 0px;")
        conn_layout.addWidget(title)
        
        # Input fields
        input_layout = QtWidgets.QVBoxLayout()
        
        self.server_ip_edit = QtWidgets.QLineEdit()
        self.server_ip_edit.setPlaceholderText("Server IP (e.g., 192.168.1.10)")
        self.server_ip_edit.setStyleSheet(self._get_input_style())
        
        self.username_edit = QtWidgets.QLineEdit()
        self.username_edit.setPlaceholderText("Username")
        self.username_edit.setStyleSheet(self._get_input_style())
        
        input_layout.addWidget(self.server_ip_edit)
        input_layout.addWidget(self.username_edit)
        
        # Connect button and status
        button_status_layout = QtWidgets.QHBoxLayout()
        
        self.connect_btn = QtWidgets.QPushButton("Connect")
        self.connect_btn.setStyleSheet(self._get_primary_button_style())
        self.connect_btn.clicked.connect(self.connect_to_server)
        
        self.status_badge = QtWidgets.QLabel("●")
        self.status_badge.setStyleSheet("color: #ef4444; font-size: 16px; font-weight: bold;")
        self.status_label = QtWidgets.QLabel("Not connected")
        self.status_label.setStyleSheet("color: #ef4444; font-size: 12px; font-weight: bold;")
        
        button_status_layout.addWidget(self.connect_btn)
        button_status_layout.addWidget(self.status_badge)
        button_status_layout.addWidget(self.status_label)
        button_status_layout.addStretch()
        
        conn_layout.addLayout(input_layout)
        conn_layout.addLayout(button_status_layout)
        
        parent_layout.addWidget(conn_widget)
    
    def _create_video_gallery(self, parent_layout):
        """Create the video gallery section"""
        video_widget = QtWidgets.QWidget()
        video_widget.setStyleSheet("""
            QWidget {
                background-color: #3d3d3d;
                border-radius: 8px;
            }
        """)
        
        video_layout = QtWidgets.QVBoxLayout(video_widget)
        video_layout.setContentsMargins(15, 15, 15, 15)
        video_layout.setSpacing(10)
        
        # Title with participant count
        header_layout = QtWidgets.QHBoxLayout()
        video_title = QtWidgets.QLabel("Participants")
        video_title.setStyleSheet("font-size: 14px; font-weight: bold; color: #ffffff;")
        
        self.participant_count = QtWidgets.QLabel("0")
        self.participant_count.setStyleSheet("""
            background-color: #6366f1;
            color: white;
            border-radius: 10px;
            padding: 2px 8px;
            font-size: 11px;
            font-weight: bold;
        """)
        
        header_layout.addWidget(video_title)
        header_layout.addWidget(self.participant_count)
        header_layout.addStretch()
        
        video_layout.addLayout(header_layout)
        
        # Video grid container
        self.video_grid_widget = QtWidgets.QWidget()
        self.video_grid_layout = QtWidgets.QGridLayout(self.video_grid_widget)
        self.video_grid_layout.setSpacing(8)
        self.video_labels = []
        
        # Build initial grid (2x2 for sidebar)
        self._rebuild_video_grid()
        
        video_layout.addWidget(self.video_grid_widget)
        
        # Video controls
        controls_layout = QtWidgets.QHBoxLayout()
        
        self.btn_prev_page = QtWidgets.QPushButton("◀")
        self.btn_next_page = QtWidgets.QPushButton("▶")
        self.video_page_label = QtWidgets.QLabel("1/1")
        
        for btn in [self.btn_prev_page, self.btn_next_page]:
            btn.setStyleSheet(self._get_icon_button_style())
            btn.setFixedSize(30, 30)
        
        self.video_page_label.setStyleSheet("color: #9ca3af; font-size: 12px;")
        self.video_page_label.setAlignment(QtCore.Qt.AlignCenter)
        
        # Fullscreen button for video gallery
        self.btn_video_fullscreen = QtWidgets.QPushButton("🔍")
        self.btn_video_fullscreen.setStyleSheet(self._get_icon_button_style())
        self.btn_video_fullscreen.setFixedSize(30, 30)
        self.btn_video_fullscreen.setToolTip("Fullscreen Video Gallery")
        
        self.btn_prev_page.clicked.connect(self.prev_video_page)
        self.btn_next_page.clicked.connect(self.next_video_page)
        self.btn_video_fullscreen.clicked.connect(self.enter_video_grid_fullscreen)
        
        controls_layout.addWidget(self.btn_prev_page)
        controls_layout.addWidget(self.video_page_label)
        controls_layout.addWidget(self.btn_next_page)
        controls_layout.addStretch()
        controls_layout.addWidget(self.btn_video_fullscreen)
        
        video_layout.addLayout(controls_layout)
        
        parent_layout.addWidget(video_widget)
    
    def _create_chat_files_tabs(self, parent_layout):
        """Create tabbed chat and files section"""
        tab_widget = QtWidgets.QTabWidget()
        tab_widget.setStyleSheet("""
            QTabWidget::pane {
                background-color: #3d3d3d;
                border-radius: 8px;
                border: none;
            }
            QTabBar::tab {
                background-color: #4d4d4d;
                color: #9ca3af;
                padding: 8px 16px;
                margin-right: 2px;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
            }
            QTabBar::tab:selected {
                background-color: #6366f1;
                color: white;
            }
            QTabBar::tab:hover {
                background-color: #5d5d5d;
            }
        """)
        
        # Chat tab
        chat_widget = self._create_chat_widget()
        tab_widget.addTab(chat_widget, "💬 Chat")
        
        # Files tab
        files_widget = self._create_files_widget()
        tab_widget.addTab(files_widget, "📁 Files")
        
        parent_layout.addWidget(tab_widget)
    
    def _create_chat_widget(self):
        """Create the chat widget"""
        chat_widget = QtWidgets.QWidget()
        chat_layout = QtWidgets.QVBoxLayout(chat_widget)
        chat_layout.setContentsMargins(15, 15, 15, 15)
        chat_layout.setSpacing(10)
        
        self.chat_view = QtWidgets.QTextEdit()
        self.chat_view.setReadOnly(True)
        self.chat_view.setStyleSheet("""
            QTextEdit {
                background-color: #2d2d2d;
                border: 1px solid #4d4d4d;
                border-radius: 6px;
                padding: 10px;
                color: #ffffff;
            }
        """)
        
        self.chat_input = QtWidgets.QLineEdit()
        self.chat_input.setPlaceholderText("Type a message...")
        self.chat_input.setStyleSheet(self._get_input_style())
        self.chat_input.returnPressed.connect(self.send_chat)
        
        chat_layout.addWidget(self.chat_view)
        chat_layout.addWidget(self.chat_input)
        
        return chat_widget
    
    def _create_files_widget(self):
        """Create the files widget"""
        files_widget = QtWidgets.QWidget()
        files_layout = QtWidgets.QVBoxLayout(files_widget)
        files_layout.setContentsMargins(15, 15, 15, 15)
        files_layout.setSpacing(10)
        
        self.file_list = QtWidgets.QListWidget()
        self.file_list.setStyleSheet("""
            QListWidget {
                background-color: #2d2d2d;
                border: 1px solid #4d4d4d;
                border-radius: 6px;
                padding: 5px;
                color: #ffffff;
            }
            QListWidget::item {
                padding: 8px;
                border-radius: 4px;
                margin: 2px;
            }
            QListWidget::item:selected {
                background-color: #6366f1;
            }
            QListWidget::item:hover {
                background-color: #4d4d4d;
            }
        """)
        
        # File transfer progress section
        self.transfer_progress_widget = QtWidgets.QWidget()
        self.transfer_progress_widget.setVisible(False)  # Hidden by default
        transfer_progress_layout = QtWidgets.QVBoxLayout(self.transfer_progress_widget)
        transfer_progress_layout.setContentsMargins(0, 0, 0, 0)
        transfer_progress_layout.setSpacing(5)
        
        # Progress label
        self.transfer_status_label = QtWidgets.QLabel()
        self.transfer_status_label.setStyleSheet("color: #6366f1; font-size: 12px; font-weight: bold;")
        
        # Progress bar
        self.transfer_progress_bar = QtWidgets.QProgressBar()
        self.transfer_progress_bar.setStyleSheet("""
            QProgressBar {
                background-color: #2d2d2d;
                border: 2px solid #4d4d4d;
                border-radius: 6px;
                text-align: center;
                color: white;
                font-weight: bold;
                height: 20px;
            }
            QProgressBar::chunk {
                background-color: #6366f1;
                border-radius: 4px;
            }
        """)
        self.transfer_progress_bar.setMinimum(0)
        self.transfer_progress_bar.setMaximum(100)
        
        # Cancel button for uploads
        self.cancel_transfer_btn = QtWidgets.QPushButton("❌ Cancel")
        self.cancel_transfer_btn.setStyleSheet("""
            QPushButton {
                background-color: #ef4444;
                color: white;
                border: none;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 11px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #dc2626;
            }
        """)
        self.cancel_transfer_btn.setMaximumWidth(80)
        self.cancel_transfer_btn.clicked.connect(self.cancel_file_transfer)
        
        # Progress layout
        progress_controls_layout = QtWidgets.QHBoxLayout()
        progress_controls_layout.addWidget(self.transfer_status_label)
        progress_controls_layout.addStretch()
        progress_controls_layout.addWidget(self.cancel_transfer_btn)
        
        transfer_progress_layout.addLayout(progress_controls_layout)
        transfer_progress_layout.addWidget(self.transfer_progress_bar)
        
        # File action buttons
        file_buttons_layout = QtWidgets.QHBoxLayout()
        
        self.btn_refresh_files = QtWidgets.QPushButton("🔄")
        self.btn_upload = QtWidgets.QPushButton("📤 Upload")
        self.btn_download = QtWidgets.QPushButton("📥")
        
        self.btn_refresh_files.setStyleSheet(self._get_icon_button_style())
        self.btn_refresh_files.setFixedSize(35, 35)
        self.btn_refresh_files.setToolTip("Refresh file list")
        
        self.btn_upload.setStyleSheet(self._get_primary_button_style())
        
        self.btn_download.setStyleSheet(self._get_icon_button_style())
        self.btn_download.setFixedSize(35, 35)
        self.btn_download.setToolTip("Download selected file")
        
        self.btn_refresh_files.clicked.connect(self.refresh_files)
        self.btn_upload.clicked.connect(self.upload_file)
        self.btn_download.clicked.connect(self.download_file)
        
        file_buttons_layout.addWidget(self.btn_refresh_files)
        file_buttons_layout.addWidget(self.btn_upload, 1)
        file_buttons_layout.addWidget(self.btn_download)
        
        files_layout.addWidget(self.file_list)
        files_layout.addWidget(self.transfer_progress_widget)
        files_layout.addLayout(file_buttons_layout)
        
        # Initialize transfer state
        self.current_transfer = None
        self.transfer_cancelled = False
        
        return files_widget
    
    def _create_main_stage(self, main_layout):
        """Create the main stage area for screen share or main speaker"""
        stage_widget = QtWidgets.QWidget()
        stage_widget.setStyleSheet("""
            QWidget {
                background-color: #2d2d2d;
                border-radius: 12px;
            }
        """)
        
        stage_layout = QtWidgets.QVBoxLayout(stage_widget)
        stage_layout.setContentsMargins(20, 20, 20, 20)
        stage_layout.setSpacing(15)
        
        # Header with presenter info
        header_layout = QtWidgets.QHBoxLayout()
        
        stage_title = QtWidgets.QLabel("Main Stage")
        stage_title.setStyleSheet("font-size: 18px; font-weight: bold; color: #ffffff;")
        
        self.presenter_status_label = QtWidgets.QLabel("No one is presenting")
        self.presenter_status_label.setStyleSheet("color: #9ca3af; font-size: 14px;")
        
        header_layout.addWidget(stage_title)
        header_layout.addStretch()
        header_layout.addWidget(self.presenter_status_label)
        
        stage_layout.addLayout(header_layout)
        
        # Main display area
        self.screen_label = QtWidgets.QLabel("Ready for screen sharing or video")
        self.screen_label.setAlignment(QtCore.Qt.AlignCenter)
        self.screen_label.setStyleSheet("""
            QLabel {
                background-color: #1a1a1a;
                border: 2px dashed #4d4d4d;
                border-radius: 8px;
                color: #9ca3af;
                font-size: 16px;
                padding: 40px;
            }
        """)
        self.screen_label.setMinimumHeight(400)
        
        stage_layout.addWidget(self.screen_label, 1)
        
        # Stage controls
        stage_controls_layout = QtWidgets.QHBoxLayout()
        
        self.btn_fullscreen = QtWidgets.QPushButton("🔍 Fullscreen")
        self.btn_fullscreen.setStyleSheet(self._get_secondary_button_style())
        self.btn_fullscreen.clicked.connect(self.enter_fullscreen)
        
        stage_controls_layout.addWidget(self.btn_fullscreen)
        stage_controls_layout.addStretch()
        
        stage_layout.addLayout(stage_controls_layout)
        
        main_layout.addWidget(stage_widget, 1)
    
    def _create_control_bar(self, parent, main_layout):
        """Create the bottom control bar with toggle buttons"""
        # Create a container that spans the full width
        control_container = QtWidgets.QWidget()
        control_container.setFixedHeight(80)
        control_container.setStyleSheet("""
            QWidget {
                background-color: #2d2d2d;
                border-radius: 12px;
            }
        """)
        
        # Add the control container to the main layout
        main_layout.addWidget(control_container)
        
        # Control bar layout
        control_layout = QtWidgets.QHBoxLayout(control_container)
        control_layout.setContentsMargins(30, 15, 30, 15)
        
        # Left side - main controls
        main_controls = QtWidgets.QHBoxLayout()
        main_controls.setSpacing(20)
        
        # Camera toggle
        self.camera_btn = QtWidgets.QPushButton("📹")
        self.camera_btn.setCheckable(True)
        self.camera_btn.setStyleSheet(self._get_toggle_button_style())
        self.camera_btn.setFixedSize(50, 50)
        self.camera_btn.setToolTip("Toggle Camera")
        self.camera_btn.clicked.connect(self.toggle_camera)
        
        # Microphone toggle
        self.mic_btn = QtWidgets.QPushButton("🎤")
        self.mic_btn.setCheckable(True)
        self.mic_btn.setStyleSheet(self._get_toggle_button_style())
        self.mic_btn.setFixedSize(50, 50)
        self.mic_btn.setToolTip("Toggle Microphone")
        self.mic_btn.clicked.connect(self.toggle_microphone)
        
        # Screen share toggle
        self.screen_btn = QtWidgets.QPushButton("🖥️")
        self.screen_btn.setCheckable(True)
        self.screen_btn.setStyleSheet(self._get_toggle_button_style())
        self.screen_btn.setFixedSize(50, 50)
        self.screen_btn.setToolTip("Toggle Screen Share")
        self.screen_btn.clicked.connect(self.toggle_screen_share)
        
        main_controls.addWidget(self.camera_btn)
        main_controls.addWidget(self.mic_btn)
        main_controls.addWidget(self.screen_btn)
        
        control_layout.addLayout(main_controls)
        control_layout.addStretch()
        
        # Right side - additional controls
        additional_controls = QtWidgets.QHBoxLayout()
        additional_controls.setSpacing(15)
        
        # Settings button
        settings_btn = QtWidgets.QPushButton("⚙️")
        settings_btn.setStyleSheet(self._get_icon_button_style())
        settings_btn.setFixedSize(40, 40)
        settings_btn.setToolTip("Audio Settings")
        settings_btn.clicked.connect(self._show_settings_menu)
        
        additional_controls.addWidget(settings_btn)
        
        control_layout.addLayout(additional_controls)

    def _get_input_style(self):
        return """
            QLineEdit {
                background-color: #4d4d4d;
                border: 1px solid #6d6d6d;
                border-radius: 6px;
                padding: 8px 12px;
                color: #ffffff;
                font-size: 13px;
            }
            QLineEdit:focus {
                border-color: #6366f1;
                background-color: #5d5d5d;
            }
        """
    
    def _get_primary_button_style(self):
        return """
            QPushButton {
                background-color: #6366f1;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #5b5bf6;
            }
            QPushButton:pressed {
                background-color: #4f46e5;
            }
            QPushButton:disabled {
                background-color: #4d4d4d;
                color: #9ca3af;
            }
        """
    
    def _get_secondary_button_style(self):
        return """
            QPushButton {
                background-color: #4d4d4d;
                color: #ffffff;
                border: 1px solid #6d6d6d;
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: bold;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: #5d5d5d;
                border-color: #7d7d7d;
            }
            QPushButton:pressed {
                background-color: #3d3d3d;
            }
        """
    
    def _get_toggle_button_style(self):
        return """
            QPushButton {
                background-color: #4d4d4d;
                color: #ffffff;
                border: 2px solid #6d6d6d;
                border-radius: 25px;
                font-size: 20px;
            }
            QPushButton:hover {
                background-color: #5d5d5d;
                border-color: #7d7d7d;
            }
            QPushButton:checked {
                background-color: #10b981;
                border-color: #059669;
            }
            QPushButton:checked:hover {
                background-color: #059669;
            }
        """
    
    def _get_icon_button_style(self):
        return """
            QPushButton {
                background-color: #4d4d4d;
                color: #ffffff;
                border: 1px solid #6d6d6d;
                border-radius: 6px;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: #5d5d5d;
                border-color: #7d7d7d;
            }
            QPushButton:pressed {
                background-color: #3d3d3d;
            }
        """

    # New toggle methods for modern controls
    def toggle_camera(self):
        if self.camera_active:
            self.stop_camera()
        else:
            self.start_camera()
    
    def toggle_microphone(self):
        if self.mic_active:
            self.stop_audio()
        else:
            self.start_audio()
    
    def toggle_screen_share(self):
        if self.presenting:
            self.stop_screen()
        else:
            self.start_screen()

    def connect_to_server(self):
        ip = self.server_ip_edit.text().strip()
        user = self.username_edit.text().strip() or 'user'
        if not ip:
            self.status_label.setText("Please enter server IP")
            self.status_label.setStyleSheet("color: orange; font-weight: bold;")
            return
        
        # Update status to connecting
        self.status_label.setText("Connecting...")
        self.status_badge.setStyleSheet("color: #f59e0b; font-size: 16px; font-weight: bold;")
        self.status_label.setStyleSheet("color: #f59e0b; font-size: 12px; font-weight: bold;")
        self.connect_btn.setText("Connecting...")
        self.connect_btn.setEnabled(False)
        
        try:
            self.tcp = TcpClient(ip, user)
            # Route network callbacks through Qt signals (thread-safe UI updates)
            self.tcp.on_chat = lambda username, text: self.chat_received.emit(username, text)
            self.tcp.on_file_uploaded = lambda meta: self.file_uploaded_signal.emit(meta)
            self.tcp.on_file_list = lambda files: self.file_list_received.emit(files)
            self.tcp.on_file_download_start = lambda filename, size: self.file_download_start_signal.emit(filename, size)
            self.tcp.on_file_download_chunk = lambda data: self.file_download_chunk_signal.emit(data)
            self.tcp.on_file_download_end = lambda filename: self.file_download_end_signal.emit(filename)
            self.tcp.on_screen_frame = lambda jpeg_bytes: self.screen_frame_signal.emit(jpeg_bytes)
            self.tcp.on_presenter_started = lambda cid: self.presenter_started_signal.emit(cid)
            self.tcp.on_presenter_stopped = lambda: self.presenter_stopped_signal.emit()
            self.tcp.on_client_camera_state = lambda cid, username, camera_on: self.client_camera_state_signal.emit(cid, username, camera_on)
            self.tcp.on_client_mic_state = lambda cid, username, mic_on: self.client_mic_state_signal.emit(cid, username, mic_on)
            self.tcp.on_user_joined = lambda cid, username, camera_on, mic_on: self.user_joined_signal.emit(cid, username, camera_on, mic_on)
            self.tcp.on_user_left = lambda cid, username: self.user_left_signal.emit(cid, username)
            self.tcp.on_current_users = lambda users: self.current_users_signal.emit(users)
            self.tcp.on_current_state = lambda state: self.current_state_signal.emit(state)
            self.tcp.on_connection_lost = self._on_connection_lost
            self.tcp.connect()

            print(f"🎥 Initializing video client for IP: {ip}, Client ID: {self.tcp.client_id}")
            self.video = VideoClient(ip, self.tcp.client_id)
            # Emit a signal from the video thread; UI updates happen on main thread
            self.video.on_frame = self._on_video_frame
            # Start receiving video immediately (but camera stays OFF)
            try:
                self.video.start_receiving()
                print("🎥 Video client started (receiving only, camera OFF)")
                print("🔄 Ready to receive existing video streams immediately")
            except Exception as e:
                print(f"❌ Failed to start video client: {e}")
                
            print("🎵 Initializing audio client...")
            self.audio = AudioClient(ip, self.tcp.client_id)
            
            # Check audio devices before starting
            self._check_audio_devices()
            
            # Auto-start audio client to immediately receive audio (mic off by default)
            try:
                self.audio.start()
                print("🎵 Audio client started automatically (mic remains off until toggled)")
                print("🔄 Ready to receive existing audio streams immediately")
            except Exception as e:
                print(f"❌ Failed to start audio client automatically: {e}")
                # Show audio error dialog if it's a PortAudio issue
                if "PortAudio" in str(e) or "-9986" in str(e):
                    QtCore.QTimer.singleShot(1000, self._show_audio_error_dialog)  # Show after connection completes
            print("🖥️ Initializing screen share client...")
            self.screen = ScreenShareClient(self.tcp, self._on_screen_frame)
            print("⏰ Starting frame timer...")
            self._frame_timer.start()
            print("✅ All clients initialized successfully")
            
            # Update status to connected
            self.status_label.setText("Connected")
            self.status_badge.setStyleSheet("color: #10b981; font-size: 16px; font-weight: bold;")
            self.status_label.setStyleSheet("color: #10b981; font-size: 12px; font-weight: bold;")
            self.connect_btn.setText("Disconnect")
            self.connect_btn.setEnabled(True)
            self.connect_btn.clicked.disconnect()
            self.connect_btn.clicked.connect(self.disconnect_from_server)
            
        except Exception as e:
            # Update status to connection failed
            error_msg = str(e)
            if "Username already in use" in error_msg or "Username already taken" in error_msg:
                self.status_label.setText("Username taken")
                QtWidgets.QMessageBox.warning(
                    self, 
                    "Username Already Taken", 
                    f"The username '{user}' is already taken by another user.\n\nPlease choose a different username and try again."
                )
            elif "Connection refused" in error_msg:
                self.status_label.setText("Server unavailable")
                QtWidgets.QMessageBox.critical(
                    self,
                    "Connection Failed",
                    f"Could not connect to server at {ip}.\n\nPlease check:\n• Server is running\n• IP address is correct\n• Network connection is working"
                )
            else:
                self.status_label.setText(f"Failed: {error_msg[:20]}...")
                QtWidgets.QMessageBox.critical(
                    self,
                    "Connection Error", 
                    f"Failed to connect to server:\n\n{error_msg}"
                )
                
            self.status_badge.setStyleSheet("color: #ef4444; font-size: 16px; font-weight: bold;")
            self.status_label.setStyleSheet("color: #ef4444; font-size: 12px; font-weight: bold;")
            self.connect_btn.setText("Connect")
            self.connect_btn.setEnabled(True)

    def disconnect_from_server(self):
        """Disconnect from the server and reset UI state."""
        try:
            # Stop all services
            if self.video:
                self.video.stop()
                self.video = None
            if self.audio:
                self.audio.stop()
                self.audio = None
            if self.screen:
                self.screen.stop_presenting()
                self.screen = None
            if self.tcp:
                self.tcp.sock.close()
                self.tcp = None
            
            # Stop timer
            self._frame_timer.stop()
            
            # Reset video displays
            for lbl in self.video_labels:
                lbl.clear()
                lbl.setText("No video")
            self.screen_label.clear()
            self.screen_label.setText("No screen share")
            
            # Exit fullscreen if active
            if self.fullscreen_window is not None:
                self.exit_fullscreen()
            if self.fullscreen_video_window is not None:
                self.exit_video_fullscreen()
            
        except Exception:
            pass  # Ignore cleanup errors
        
        # Update UI
        self.status_label.setText("Not connected")
        self.status_badge.setStyleSheet("color: #ef4444; font-size: 16px; font-weight: bold;")
        self.status_label.setStyleSheet("color: #ef4444; font-size: 12px; font-weight: bold;")
        self.connect_btn.setText("Connect")
        self.connect_btn.clicked.disconnect()
        self.connect_btn.clicked.connect(self.connect_to_server)
        
        # Reset control states
        self.camera_active = False
        self.mic_active = False
        self.presenting = False
        self.camera_btn.setChecked(False)
        self.mic_btn.setChecked(False)
        self.screen_btn.setChecked(False)
        
        # Clear client states
        self.client_states.clear()
        
        # Reset presenter UI state
        self._on_presenter_stopped()

    def start_camera(self):
        if self.video: 
            print("🎥 Starting camera...")
            try:
                self.video.start_camera()
                self.camera_active = True
                self.camera_btn.setChecked(True)
                
                # Broadcast camera state to other clients
                if self.tcp:
                    self.tcp.send_camera_state(True)
                
                # Immediately refresh video displays
                self._refresh_video_displays()
                
                print("🎥 Camera started successfully")
            except Exception as e:
                print(f"❌ Failed to start camera: {e}")
                self.camera_active = False
                self.camera_btn.setChecked(False)
                QtWidgets.QMessageBox.warning(self, "Camera Error", f"Failed to start camera:\n{str(e)}")
        else:
            print("❌ Video client not initialized")

    def stop_camera(self):
        if self.video: 
            print("🛑 Stopping camera...")
            try:
                self.video.stop_camera()
                self.camera_active = False
                self.camera_btn.setChecked(False)
                
                # Broadcast camera state to other clients
                if self.tcp:
                    self.tcp.send_camera_state(False)
                
                # Immediately refresh video displays
                self._refresh_video_displays()
                
                print("🛑 Camera stopped successfully")
            except Exception as e:
                print(f"❌ Error stopping camera: {e}")
                # Still update UI state
                self.camera_active = False
                self.camera_btn.setChecked(False)
        else:
            print("❌ Video client not initialized")

    def start_audio(self):
        if self.audio:
            try:
                if not self.audio.running:
                    self.audio.start()
                self.audio.start_mic()
                self.mic_active = True
                self.mic_btn.setChecked(True)
                
                # Broadcast microphone state to other clients
                if self.tcp:
                    self.tcp.send_mic_state(True)
                
                # Immediately refresh video displays to update status indicators
                self._refresh_video_displays()
                
                print("🎤 Microphone activated successfully")
            except Exception as e:
                self.mic_active = False
                self.mic_btn.setChecked(False)
                error_msg = str(e)
                print(f"❌ Failed to start microphone: {error_msg}")
                
                # Show user-friendly error message
                if "PortAudio" in error_msg or "-9986" in error_msg:
                    self._show_audio_error_dialog()
                else:
                    QtWidgets.QMessageBox.warning(
                        self, 
                        "Microphone Error", 
                        f"Failed to start microphone:\n{error_msg}\n\nPlease check your audio settings."
                    )

    def stop_audio(self):
        if self.audio: 
            self.audio.stop_mic()  # Only stop the microphone, keep receiving audio
            self.mic_active = False
            self.mic_btn.setChecked(False)
            
            # Broadcast microphone state to other clients
            if self.tcp:
                self.tcp.send_mic_state(False)
            
            # Immediately refresh video displays to update status indicators
            self._refresh_video_displays()

    def start_screen(self):
        # Prevent starting if someone else is presenting
        if self.presenter_active and self.tcp and self.presenter_id != self.tcp.client_id:
            QtWidgets.QMessageBox.information(self, "Screen sharing unavailable", "Someone else is presenting right now, so you can't start presenting.")
            self.screen_btn.setChecked(False)  # Reset button state
            return
        if self.screen: 
            self.screen.start_presenting()
            self.presenting = True
            self.screen_btn.setChecked(True)

    def stop_screen(self):
        if self.screen: 
            self.screen.stop_presenting()
            self.presenting = False
            self.screen_btn.setChecked(False)

    def send_chat(self):
        text = self.chat_input.text().strip()
        if not text or not self.tcp:
            return
        self.tcp.send_chat(text)
        self.chat_input.clear()

    def _on_chat(self, username: str, text: str):
        self.chat_view.append(f"<b>{username}:</b> {text}")

    def refresh_files(self):
        if self.tcp:
            self.tcp.request_file_list()

    def _on_file_list(self, files):
        self.file_list.clear()
        for f in files:
            self.file_list.addItem(f"{f['filename']} ({f['size']} bytes)")

    def _on_file_uploaded(self, meta):
        filename = meta['filename']
        uploader = meta['uploader']
        size = meta['size']
        
        # Show in chat
        self.chat_view.append(f"<i>📁 New file available:</i> {filename} by {uploader} ({self._format_file_size(size)})")
        
        # Show desktop notification for files from other users
        if uploader != self.username_edit.text().strip():
            self._show_file_notification(f"📁 New File Available", f"{uploader} shared: {filename}")
        
        # Refresh file list to show the new file
        self.refresh_files()

    def upload_file(self):
        if not self.tcp:
            return
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Select file to upload")
        if path:
            import os
            file_size = os.path.getsize(path)
            filename = os.path.basename(path)
            
            # Check file size and warn if large
            if file_size > 100 * 1024 * 1024:  # 100 MB
                reply = QtWidgets.QMessageBox.question(
                    self, 
                    "Large File Warning", 
                    f"File '{filename}' is {self._format_file_size(file_size)}.\n"
                    "Large files may take a while to upload. Continue?",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
                )
                if reply != QtWidgets.QMessageBox.Yes:
                    return
            
            # Start upload with progress tracking
            self._start_file_upload(path, filename, file_size)

    def download_file(self):
        if not self.tcp:
            return
        item = self.file_list.currentItem()
        if not item:
            QtWidgets.QMessageBox.information(self, "No Selection", "Please select a file to download.")
            return
        
        text = item.text()
        filename = text.split(' (')[0]
        
        self._download_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save file as", filename)
        if self._download_path:
            # Start download with progress tracking
            self._start_file_download(filename)

    def _on_file_download_start(self, filename, size):
        self.chat_view.append(f"<i>📥 Starting download:</i> {filename} ({self._format_file_size(size)})")
        
        # Update progress tracking
        if self.current_transfer and self.current_transfer['type'] == 'download':
            self.current_transfer['total_size'] = size
            self.current_transfer['transferred'] = 0
            
            # Update progress UI with known size
            self._show_transfer_progress(f"📥 Downloading: {filename}", size)

    def _on_file_download_chunk(self, data: bytes):
        try:
            if hasattr(self, '_download_file') and self._download_file and not self.transfer_cancelled:
                self._download_file.write(data)
                
                # Update progress
                if self.current_transfer and self.current_transfer['type'] == 'download':
                    self.current_transfer['transferred'] += len(data)
                    total_size = self.current_transfer['total_size']
                    transferred = self.current_transfer['transferred']
                    
                    if total_size > 0:
                        progress = int((transferred / total_size) * 100)
                        self._update_transfer_progress(transferred, progress)
                        
        except Exception as e:
            print(f"Error writing download chunk: {e}")
            self.cancel_file_transfer()

    def _on_file_download_end(self, filename):
        try:
            if hasattr(self, '_download_file') and self._download_file:
                self._download_file.close()
                self._download_file = None
            
            # Hide progress and show completion
            self._hide_transfer_progress()
            self.chat_view.append(f"<i>✅ Downloaded:</i> {filename}")
            
            # Show success notification
            QtWidgets.QMessageBox.information(self, "Download Complete", f"Successfully downloaded: {filename}")
            
        except Exception as e:
            self._hide_transfer_progress()
            self.chat_view.append(f"<i>❌ Download failed:</i> {filename}")
            QtWidgets.QMessageBox.warning(self, "Download Error", f"Failed to download {filename}: {str(e)}")

    def _format_file_size(self, size_bytes):
        """Format file size in human readable format"""
        if size_bytes == 0:
            return "0 B"
        
        size_names = ["B", "KB", "MB", "GB", "TB"]
        import math
        i = int(math.floor(math.log(size_bytes, 1024)))
        p = math.pow(1024, i)
        s = round(size_bytes / p, 2)
        return f"{s} {size_names[i]}"

    def _start_file_upload(self, file_path, filename, file_size):
        """Start file upload with progress tracking"""
        self.current_transfer = {
            'type': 'upload',
            'filename': filename,
            'file_path': file_path,
            'total_size': file_size,
            'transferred': 0
        }
        self.transfer_cancelled = False
        
        # Show progress UI
        self._show_transfer_progress(f"📤 Uploading: {filename}", file_size)
        
        # Start upload in separate thread
        import threading
        upload_thread = threading.Thread(target=self._upload_file_with_progress, args=(file_path, filename, file_size))
        upload_thread.daemon = True
        upload_thread.start()

    def _start_file_download(self, filename):
        """Start file download with progress tracking"""
        self.current_transfer = {
            'type': 'download',
            'filename': filename,
            'total_size': 0,  # Will be set when download starts
            'transferred': 0
        }
        self.transfer_cancelled = False
        
        # Show progress UI (size unknown initially)
        self._show_transfer_progress(f"📥 Downloading: {filename}", 0)
        
        # Open file for writing
        self._download_file = open(self._download_path, 'wb')
        
        # Request download
        self.tcp.download_file(filename)

    def _upload_file_with_progress(self, file_path, filename, file_size):
        """Upload file with progress updates"""
        try:
            import os
            from common.net import send_message
            
            # Send upload start message
            send_message(self.tcp.sock, {'type': 'file_upload_start', 'filename': filename, 'size': file_size})
            
            # Upload file in chunks
            with open(file_path, 'rb') as f:
                transferred = 0
                chunk_size = 64 * 1024  # 64KB chunks
                
                while transferred < file_size and not self.transfer_cancelled:
                    chunk = f.read(chunk_size)
                    if not chunk:
                        break
                    
                    # Send chunk
                    send_message(self.tcp.sock, {'type': 'file_upload_chunk'}, chunk)
                    transferred += len(chunk)
                    
                    # Update progress on UI thread
                    progress = int((transferred / file_size) * 100)
                    QtCore.QMetaObject.invokeMethod(
                        self, "_update_transfer_progress", 
                        QtCore.Qt.QueuedConnection,
                        QtCore.Q_ARG(int, transferred),
                        QtCore.Q_ARG(int, progress)
                    )
                    
                    # Small delay to prevent overwhelming the UI
                    import time
                    time.sleep(0.01)
                
                if not self.transfer_cancelled:
                    # Upload completed
                    QtCore.QMetaObject.invokeMethod(self, "_upload_completed", QtCore.Qt.QueuedConnection)
                else:
                    # Upload cancelled
                    QtCore.QMetaObject.invokeMethod(self, "_upload_cancelled", QtCore.Qt.QueuedConnection)
                    
        except Exception as e:
            # Upload failed
            QtCore.QMetaObject.invokeMethod(
                self, "_upload_failed", 
                QtCore.Qt.QueuedConnection,
                QtCore.Q_ARG(str, str(e))
            )

    def _show_transfer_progress(self, status_text, total_size):
        """Show the transfer progress UI"""
        self.transfer_status_label.setText(status_text)
        if total_size > 0:
            self.transfer_progress_bar.setMaximum(100)
            self.transfer_progress_bar.setValue(0)
            self.transfer_progress_bar.setFormat(f"0 / {self._format_file_size(total_size)} (0%)")
        else:
            self.transfer_progress_bar.setMaximum(0)  # Indeterminate progress
            self.transfer_progress_bar.setFormat("Preparing...")
        
        self.transfer_progress_widget.setVisible(True)
        
        # Disable upload/download buttons during transfer
        self.btn_upload.setEnabled(False)
        self.btn_download.setEnabled(False)

    def _hide_transfer_progress(self):
        """Hide the transfer progress UI"""
        self.transfer_progress_widget.setVisible(False)
        self.current_transfer = None
        
        # Re-enable upload/download buttons
        self.btn_upload.setEnabled(True)
        self.btn_download.setEnabled(True)

    @QtCore.pyqtSlot(int, int)
    def _update_transfer_progress(self, transferred, progress):
        """Update transfer progress (called from UI thread)"""
        if self.current_transfer:
            self.current_transfer['transferred'] = transferred
            total_size = self.current_transfer['total_size']
            
            self.transfer_progress_bar.setValue(progress)
            if total_size > 0:
                self.transfer_progress_bar.setFormat(
                    f"{self._format_file_size(transferred)} / {self._format_file_size(total_size)} ({progress}%)"
                )

    @QtCore.pyqtSlot()
    def _upload_completed(self):
        """Handle upload completion"""
        if self.current_transfer:
            filename = self.current_transfer['filename']
            self._hide_transfer_progress()
            self.chat_view.append(f"<i>✅ Upload completed:</i> {filename}")
            QtWidgets.QMessageBox.information(self, "Upload Complete", f"Successfully uploaded: {filename}")

    @QtCore.pyqtSlot()
    def _upload_cancelled(self):
        """Handle upload cancellation"""
        if self.current_transfer:
            filename = self.current_transfer['filename']
            self._hide_transfer_progress()
            self.chat_view.append(f"<i>⚠️ Upload cancelled:</i> {filename}")

    @QtCore.pyqtSlot(str)
    def _upload_failed(self, error_msg):
        """Handle upload failure"""
        if self.current_transfer:
            filename = self.current_transfer['filename']
            self._hide_transfer_progress()
            self.chat_view.append(f"<i>❌ Upload failed:</i> {filename}")
            QtWidgets.QMessageBox.warning(self, "Upload Error", f"Failed to upload {filename}: {error_msg}")

    def cancel_file_transfer(self):
        """Cancel the current file transfer"""
        if self.current_transfer:
            self.transfer_cancelled = True
            transfer_type = self.current_transfer['type']
            filename = self.current_transfer['filename']
            
            if transfer_type == 'download' and hasattr(self, '_download_file') and self._download_file:
                self._download_file.close()
                self._download_file = None
                # Try to remove partial file
                try:
                    import os
                    if hasattr(self, '_download_path') and os.path.exists(self._download_path):
                        os.remove(self._download_path)
                except:
                    pass
            
            self._hide_transfer_progress()
            self.chat_view.append(f"<i>⚠️ {transfer_type.title()} cancelled:</i> {filename}")

    def _show_file_notification(self, title, message):
        """Show a system notification for file events"""
        try:
            # Try to show system notification
            if hasattr(QtWidgets.QSystemTrayIcon, 'showMessage'):
                # Create a temporary system tray icon for notifications
                if not hasattr(self, '_tray_icon'):
                    self._tray_icon = QtWidgets.QSystemTrayIcon(self)
                    self._tray_icon.setIcon(self.style().standardIcon(QtWidgets.QStyle.SP_ComputerIcon))
                
                if QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
                    self._tray_icon.showMessage(title, message, QtWidgets.QSystemTrayIcon.Information, 3000)
                    return
        except:
            pass
        
        # Fallback to status bar message or simple popup
        try:
            # Flash the window to get attention
            self.activateWindow()
            self.raise_()
            
            # Show a brief popup message
            msg = QtWidgets.QMessageBox()
            msg.setWindowTitle(title)
            msg.setText(message)
            msg.setIcon(QtWidgets.QMessageBox.Information)
            msg.setStandardButtons(QtWidgets.QMessageBox.Ok)
            msg.setWindowFlags(msg.windowFlags() | QtCore.Qt.WindowStaysOnTopHint)
            
            # Auto-close after 3 seconds
            QtCore.QTimer.singleShot(3000, msg.close)
            msg.show()
            
        except:
            # Last resort - just print to console
            print(f"{title}: {message}")

    def _show_audio_error_dialog(self):
        """Show detailed audio error dialog with solutions"""
        msg = QtWidgets.QMessageBox(self)
        msg.setWindowTitle("Audio Device Error")
        msg.setIcon(QtWidgets.QMessageBox.Warning)
        
        msg.setText("🎤 Microphone Access Error")
        msg.setInformativeText(
            "The application cannot access your microphone. This is usually due to:\n\n"
            "• Microphone permissions not granted\n"
            "• Audio device in use by another application\n"
            "• Audio driver issues\n\n"
            "You can still participate in video calls and receive audio from others."
        )
        
        detailed_text = (
            "Technical Details:\n"
            "PortAudio Error -9986: Internal PortAudio error\n\n"
            "Solutions to try:\n"
            "1. macOS: Go to System Preferences → Security & Privacy → Privacy → Microphone\n"
            "   and ensure Python/Terminal has microphone access\n\n"
            "2. Close other applications that might be using the microphone\n"
            "   (Zoom, Teams, Discord, etc.)\n\n"
            "3. Try restarting the application\n\n"
            "4. Check Audio MIDI Setup (macOS) or Sound settings (Windows/Linux)\n"
            "   to ensure your microphone is properly configured\n\n"
            "5. If using external microphone, check connections\n\n"
            "Note: You can still receive audio and participate in video calls."
        )
        msg.setDetailedText(detailed_text)
        
        # Add buttons
        msg.setStandardButtons(QtWidgets.QMessageBox.Ok | QtWidgets.QMessageBox.Help)
        msg.setDefaultButton(QtWidgets.QMessageBox.Ok)
        
        # Handle help button
        def handle_button_click(button):
            if msg.buttonRole(button) == QtWidgets.QMessageBox.HelpRole:
                self._show_audio_help_dialog()
        
        msg.buttonClicked.connect(handle_button_click)
        msg.exec_()

    def _show_audio_help_dialog(self):
        """Show audio troubleshooting help"""
        help_dialog = QtWidgets.QDialog(self)
        help_dialog.setWindowTitle("Audio Troubleshooting")
        help_dialog.resize(500, 400)
        
        layout = QtWidgets.QVBoxLayout(help_dialog)
        
        # Title
        title = QtWidgets.QLabel("🔧 Audio Troubleshooting Guide")
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #6366f1; margin-bottom: 10px;")
        layout.addWidget(title)
        
        # Help text
        help_text = QtWidgets.QTextEdit()
        help_text.setReadOnly(True)
        help_text.setHtml("""
        <h3>🍎 macOS Users:</h3>
        <ol>
            <li><b>Check Microphone Permissions:</b>
                <ul>
                    <li>Go to System Preferences → Security & Privacy → Privacy</li>
                    <li>Click "Microphone" in the left sidebar</li>
                    <li>Ensure "Python" or "Terminal" is checked</li>
                    <li>If not listed, try running the app again</li>
                </ul>
            </li>
            <li><b>Check Audio Settings:</b>
                <ul>
                    <li>Go to System Preferences → Sound → Input</li>
                    <li>Select your microphone and test the input level</li>
                    <li>Ensure the input volume is not muted</li>
                </ul>
            </li>
        </ol>
        
        <h3>🪟 Windows Users:</h3>
        <ol>
            <li><b>Check Microphone Permissions:</b>
                <ul>
                    <li>Go to Settings → Privacy → Microphone</li>
                    <li>Ensure "Allow apps to access your microphone" is ON</li>
                    <li>Ensure "Allow desktop apps to access your microphone" is ON</li>
                </ul>
            </li>
            <li><b>Check Audio Drivers:</b>
                <ul>
                    <li>Right-click Start → Device Manager → Audio inputs and outputs</li>
                    <li>Ensure your microphone is enabled and working</li>
                </ul>
            </li>
        </ol>
        
        <h3>🐧 Linux Users:</h3>
        <ol>
            <li><b>Check ALSA/PulseAudio:</b>
                <ul>
                    <li>Run: <code>arecord -l</code> to list recording devices</li>
                    <li>Run: <code>pulseaudio --check</code> to check PulseAudio</li>
                </ul>
            </li>
        </ol>
        
        <h3>🔄 General Solutions:</h3>
        <ul>
            <li>Close other apps using the microphone (Zoom, Teams, Discord)</li>
            <li>Restart the LAN Collaboration Suite</li>
            <li>Try a different microphone or headset</li>
            <li>Restart your computer if all else fails</li>
        </ul>
        
        <p><b>Note:</b> Even without microphone access, you can still:</p>
        <ul>
            <li>✅ Hear audio from other participants</li>
            <li>✅ Share your video camera</li>
            <li>✅ Share your screen</li>
            <li>✅ Use text chat and file sharing</li>
        </ul>
        """)
        
        help_text.setStyleSheet("""
            QTextEdit {
                background-color: #f8f9fa;
                border: 1px solid #dee2e6;
                border-radius: 6px;
                padding: 10px;
                font-family: system-ui, -apple-system, sans-serif;
            }
            code {
                background-color: #e9ecef;
                padding: 2px 4px;
                border-radius: 3px;
                font-family: monospace;
            }
        """)
        
        layout.addWidget(help_text)
        
        # Close button
        close_btn = QtWidgets.QPushButton("Close")
        close_btn.setStyleSheet(self._get_primary_button_style())
        close_btn.clicked.connect(help_dialog.close)
        
        btn_layout = QtWidgets.QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.addWidget(close_btn)
        layout.addLayout(btn_layout)
        
        help_dialog.exec_()

    def _check_audio_devices(self):
        """Check and display available audio devices"""
        try:
            import sounddevice as sd
            
            print("🔍 Checking available audio devices...")
            devices = sd.query_devices()
            
            print("📱 Available Audio Devices:")
            for i, device in enumerate(devices):
                device_type = []
                if device['max_input_channels'] > 0:
                    device_type.append("Input")
                if device['max_output_channels'] > 0:
                    device_type.append("Output")
                
                print(f"  {i}: {device['name']} ({', '.join(device_type)})")
            
            # Check default devices
            try:
                default_input = sd.query_devices(kind='input')
                default_output = sd.query_devices(kind='output')
                print(f"🎤 Default Input: {default_input['name']}")
                print(f"🔊 Default Output: {default_output['name']}")
            except Exception as e:
                print(f"⚠️ Could not query default devices: {e}")
                
        except Exception as e:
            print(f"❌ Error checking audio devices: {e}")

    def _show_audio_device_selector(self):
        """Show dialog to select audio devices"""
        try:
            import sounddevice as sd
            
            dialog = QtWidgets.QDialog(self)
            dialog.setWindowTitle("Audio Device Settings")
            dialog.resize(400, 300)
            
            layout = QtWidgets.QVBoxLayout(dialog)
            
            # Title
            title = QtWidgets.QLabel("🎵 Audio Device Configuration")
            title.setStyleSheet("font-size: 14px; font-weight: bold; margin-bottom: 10px;")
            layout.addWidget(title)
            
            # Device list
            device_list = QtWidgets.QTextEdit()
            device_list.setReadOnly(True)
            
            devices_text = "Available Audio Devices:\n\n"
            devices = sd.query_devices()
            
            for i, device in enumerate(devices):
                device_type = []
                if device['max_input_channels'] > 0:
                    device_type.append("🎤 Input")
                if device['max_output_channels'] > 0:
                    device_type.append("🔊 Output")
                
                devices_text += f"{i}: {device['name']}\n"
                devices_text += f"   Type: {', '.join(device_type)}\n"
                devices_text += f"   Sample Rate: {device['default_samplerate']} Hz\n\n"
            
            # Add default devices info
            try:
                default_input = sd.query_devices(kind='input')
                default_output = sd.query_devices(kind='output')
                devices_text += f"🎤 Current Default Input: {default_input['name']}\n"
                devices_text += f"🔊 Current Default Output: {default_output['name']}\n"
            except:
                devices_text += "⚠️ Could not determine default devices\n"
            
            device_list.setPlainText(devices_text)
            device_list.setStyleSheet("""
                QTextEdit {
                    background-color: #f8f9fa;
                    border: 1px solid #dee2e6;
                    border-radius: 6px;
                    font-family: monospace;
                    font-size: 12px;
                }
            """)
            
            layout.addWidget(device_list)
            
            # Buttons
            btn_layout = QtWidgets.QHBoxLayout()
            
            refresh_btn = QtWidgets.QPushButton("🔄 Refresh")
            refresh_btn.clicked.connect(lambda: self._refresh_device_list(device_list))
            
            close_btn = QtWidgets.QPushButton("Close")
            close_btn.clicked.connect(dialog.close)
            
            btn_layout.addWidget(refresh_btn)
            btn_layout.addStretch()
            btn_layout.addWidget(close_btn)
            
            layout.addLayout(btn_layout)
            
            dialog.exec_()
            
        except Exception as e:
            QtWidgets.QMessageBox.warning(self, "Error", f"Could not load audio device settings: {e}")

    def _refresh_device_list(self, text_widget):
        """Refresh the audio device list"""
        try:
            import sounddevice as sd
            
            devices_text = "Available Audio Devices:\n\n"
            devices = sd.query_devices()
            
            for i, device in enumerate(devices):
                device_type = []
                if device['max_input_channels'] > 0:
                    device_type.append("🎤 Input")
                if device['max_output_channels'] > 0:
                    device_type.append("🔊 Output")
                
                devices_text += f"{i}: {device['name']}\n"
                devices_text += f"   Type: {', '.join(device_type)}\n"
                devices_text += f"   Sample Rate: {device['default_samplerate']} Hz\n\n"
            
            # Add default devices info
            try:
                default_input = sd.query_devices(kind='input')
                default_output = sd.query_devices(kind='output')
                devices_text += f"🎤 Current Default Input: {default_input['name']}\n"
                devices_text += f"🔊 Current Default Output: {default_output['name']}\n"
            except:
                devices_text += "⚠️ Could not determine default devices\n"
            
            text_widget.setPlainText(devices_text)
            
        except Exception as e:
            text_widget.setPlainText(f"Error refreshing device list: {e}")

    def _show_settings_menu(self):
        """Show settings menu"""
        menu = QtWidgets.QMenu(self)
        menu.setStyleSheet("""
            QMenu {
                background-color: #2d2d2d;
                color: white;
                border: 1px solid #4d4d4d;
                border-radius: 6px;
                padding: 5px;
            }
            QMenu::item {
                padding: 8px 20px;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #6366f1;
            }
        """)
        
        # Audio devices action
        audio_action = menu.addAction("🎵 Audio Devices")
        audio_action.triggered.connect(self._show_audio_device_selector)
        
        # Audio troubleshooting action
        help_action = menu.addAction("🔧 Audio Help")
        help_action.triggered.connect(self._show_audio_help_dialog)
        
        menu.addSeparator()
        
        # Check audio devices action
        check_action = menu.addAction("🔍 Check Audio")
        check_action.triggered.connect(self._check_audio_devices)
        
        # Show menu at button position
        settings_btn = self.sender()
        menu.exec_(settings_btn.mapToGlobal(settings_btn.rect().bottomLeft()))

    def _on_client_camera_state(self, client_id: int, username: str, camera_on: bool):
        """Handle camera state changes from other clients"""
        if client_id not in self.client_states:
            self.client_states[client_id] = {'username': username, 'camera_on': False, 'mic_on': False}
        
        # Update state
        old_state = self.client_states[client_id].get('camera_on', False)
        self.client_states[client_id]['camera_on'] = camera_on
        self.client_states[client_id]['username'] = username
        
        # Show notification in chat only if state actually changed
        if old_state != camera_on:
            status = "📹 ON" if camera_on else "📹 OFF"
            self.chat_view.append(f"<i>{username} turned camera {status}</i>")
            print(f"📹 {username} (ID: {client_id}) camera: {'ON' if camera_on else 'OFF'}")
        
        # Immediately refresh video displays
        self._refresh_video_displays()
        
        # Update fullscreen if active
        if self.fullscreen_video_window:
            self._update_fullscreen_video_grid()

    def _on_client_mic_state(self, client_id: int, username: str, mic_on: bool):
        """Handle microphone state changes from other clients"""
        if client_id not in self.client_states:
            self.client_states[client_id] = {'username': username, 'camera_on': False, 'mic_on': False}
        
        # Update state
        old_state = self.client_states[client_id].get('mic_on', False)
        self.client_states[client_id]['mic_on'] = mic_on
        self.client_states[client_id]['username'] = username
        
        # Show notification in chat only if state actually changed
        if old_state != mic_on:
            status = "🎤 ON" if mic_on else "🎤 OFF"
            self.chat_view.append(f"<i>{username} turned microphone {status}</i>")
            print(f"🎤 {username} (ID: {client_id}) microphone: {'ON' if mic_on else 'OFF'}")
        
        # Immediately refresh video displays to update status indicators
        self._refresh_video_displays()
        
        # Update fullscreen if active
        if self.fullscreen_video_window:
            self._update_fullscreen_video_grid()

    def _add_status_overlay(self, video_label, client_id):
        """Add camera/mic status overlay to video label"""
        try:
            # Extract numeric client_id if it's a string like "You (Client 1)"
            if isinstance(client_id, str) and "Client" in client_id:
                import re
                match = re.search(r'Client (\d+)', client_id)
                if match:
                    numeric_id = int(match.group(1))
                else:
                    return  # Can't extract ID
            else:
                numeric_id = int(client_id)
            
            # Get client state
            state = self.client_states.get(numeric_id, {})
            username = state.get('username', f'Client {numeric_id}')
            camera_on = state.get('camera_on', True)  # Assume on if showing video
            mic_on = state.get('mic_on', False)
            
            # Create status text
            status_parts = []
            if camera_on:
                status_parts.append("📹")
            if mic_on:
                status_parts.append("🎤")
            
            status_text = " ".join(status_parts) if status_parts else "🔇"
            
            # Set tooltip with full info
            tooltip = f"{username}\nCamera: {'ON' if camera_on else 'OFF'}\nMic: {'ON' if mic_on else 'OFF'}"
            video_label.setToolTip(tooltip)
            
        except Exception as e:
            print(f"⚠️ Error adding status overlay: {e}")

    def _extract_client_info(self, client_id):
        """Extract username and numeric ID from client_id"""
        try:
            if isinstance(client_id, str) and "Client" in client_id:
                # Handle "You (Client 1)" format
                import re
                match = re.search(r'Client (\d+)', client_id)
                if match:
                    numeric_id = int(match.group(1))
                    if "You" in client_id:
                        username = "You"
                    else:
                        username = self.client_states.get(numeric_id, {}).get('username', f'Client {numeric_id}')
                else:
                    numeric_id = 0
                    username = str(client_id)
            else:
                numeric_id = int(client_id) if str(client_id).isdigit() else 0
                username = self.client_states.get(numeric_id, {}).get('username', f'Client {numeric_id}')
            
            return username, numeric_id
        except Exception as e:
            print(f"⚠️ Error extracting client info: {e}")
            return str(client_id), 0

    def _is_camera_on(self, numeric_id):
        """Check if camera is on for a client"""
        if numeric_id == 0:  # Unknown client
            return True  # Assume on if we're receiving video
        
        # Check our own camera state
        if hasattr(self, 'tcp') and self.tcp and numeric_id == self.tcp.client_id:
            return self.camera_active
        
        # Check other clients' camera state
        return self.client_states.get(numeric_id, {}).get('camera_on', True)

    def _display_video_frame(self, label, img, username, numeric_id):
        """Display video frame with name overlay"""
        try:
            # Convert BGR to RGB
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            
            # Create QImage and QPixmap
            qimg = QtGui.QImage(rgb.data, w, h, ch * w, QtGui.QImage.Format_RGB888)
            pix = QtGui.QPixmap.fromImage(qimg)
            
            # Scale to fit label
            scaled_pix = pix.scaled(label.size(), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
            
            # Add name overlay
            final_pix = self._add_name_overlay(scaled_pix, username, numeric_id)
            
            label.setPixmap(final_pix)
            label.setText("")  # Clear any text
            
            # Set tooltip
            mic_status = "🎤 ON" if self.client_states.get(numeric_id, {}).get('mic_on', False) else "🎤 OFF"
            label.setToolTip(f"{username}\nCamera: ON\n{mic_status}")
            
        except Exception as e:
            print(f"❌ Error displaying video frame: {e}")
            self._display_camera_off_placeholder(label, username, numeric_id)

    def _display_camera_off_placeholder(self, label, username, numeric_id):
        """Display camera-off placeholder with crossed camera icon"""
        try:
            # Create placeholder pixmap
            size = label.size()
            placeholder = QtGui.QPixmap(size)
            placeholder.fill(QtGui.QColor(45, 45, 45))  # Dark gray background
            
            # Draw on the pixmap
            painter = QtGui.QPainter(placeholder)
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            
            # Draw crossed camera icon
            self._draw_camera_off_icon(painter, size)
            
            # Add name overlay
            final_pix = self._add_name_overlay(placeholder, username, numeric_id, camera_off=True)
            
            painter.end()
            
            label.setPixmap(final_pix)
            label.setText("")  # Clear any text
            
            # Set tooltip
            mic_status = "🎤 ON" if self.client_states.get(numeric_id, {}).get('mic_on', False) else "🎤 OFF"
            label.setToolTip(f"{username}\nCamera: OFF\n{mic_status}")
            
        except Exception as e:
            print(f"❌ Error creating camera-off placeholder: {e}")
            label.setText(f"{username}\nCamera OFF")

    def _display_empty_slot(self, label):
        """Display empty video slot"""
        label.clear()
        label.setText("No participant")
        label.setStyleSheet("""
            QLabel {
                background-color: #1a1a1a;
                border: 2px dashed #4d4d4d;
                border-radius: 8px;
                color: #9ca3af;
                font-size: 12px;
            }
        """)
        label.setProperty("client_id", None)
        label.setProperty("username", None)
        label.setProperty("numeric_id", None)
        label.setToolTip("")

    def _draw_camera_off_icon(self, painter, size):
        """Draw a crossed camera icon in the center"""
        try:
            # Calculate center and icon size
            center_x = size.width() // 2
            center_y = size.height() // 2
            icon_size = min(size.width(), size.height()) // 4
            
            # Set up painter
            painter.setPen(QtGui.QPen(QtGui.QColor(156, 163, 175), 3))  # Gray color
            painter.setBrush(QtGui.QBrush(QtGui.QColor(75, 85, 99)))  # Darker gray fill
            
            # Draw camera body (rectangle)
            camera_rect = QtCore.QRect(
                center_x - icon_size//2, 
                center_y - icon_size//3, 
                icon_size, 
                icon_size//1.5
            )
            painter.drawRoundedRect(camera_rect, 4, 4)
            
            # Draw camera lens (circle)
            lens_size = icon_size // 3
            lens_rect = QtCore.QRect(
                center_x - lens_size//2,
                center_y - lens_size//2,
                lens_size,
                lens_size
            )
            painter.drawEllipse(lens_rect)
            
            # Draw diagonal slash (camera off indicator)
            painter.setPen(QtGui.QPen(QtGui.QColor(239, 68, 68), 4))  # Red color
            painter.drawLine(
                center_x - icon_size//2 - 5,
                center_y - icon_size//2 - 5,
                center_x + icon_size//2 + 5,
                center_y + icon_size//2 + 5
            )
            
        except Exception as e:
            print(f"⚠️ Error drawing camera-off icon: {e}")

    def _add_name_overlay(self, pixmap, username, numeric_id, camera_off=False):
        """Add name overlay to video frame or placeholder"""
        try:
            # Create a copy to draw on
            result_pix = QtGui.QPixmap(pixmap)
            painter = QtGui.QPainter(result_pix)
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            
            # Set up text properties
            font = QtGui.QFont("Arial", 11, QtGui.QFont.Bold)
            painter.setFont(font)
            
            # Calculate text metrics
            metrics = QtGui.QFontMetrics(font)
            text_width = metrics.width(username)
            text_height = metrics.height()
            
            # Create semi-transparent background
            padding = 6
            bg_width = text_width + (padding * 2)
            bg_height = text_height + (padding * 2)
            
            # Position at top-left corner
            bg_rect = QtCore.QRect(8, 8, bg_width, bg_height)
            
            # Draw background
            bg_color = QtGui.QColor(0, 0, 0, 180) if not camera_off else QtGui.QColor(45, 45, 45, 200)
            painter.fillRect(bg_rect, bg_color)
            
            # Draw border
            border_color = QtGui.QColor(99, 102, 241, 150) if not camera_off else QtGui.QColor(156, 163, 175, 150)
            painter.setPen(QtGui.QPen(border_color, 1))
            painter.drawRoundedRect(bg_rect, 4, 4)
            
            # Draw text
            text_color = QtGui.QColor(255, 255, 255) if not camera_off else QtGui.QColor(200, 200, 200)
            painter.setPen(text_color)
            text_rect = QtCore.QRect(
                bg_rect.x() + padding,
                bg_rect.y() + padding,
                text_width,
                text_height
            )
            painter.drawText(text_rect, QtCore.Qt.AlignCenter, username)
            
            # Add status indicators
            self._add_status_indicators(painter, result_pix.size(), numeric_id)
            
            painter.end()
            return result_pix
            
        except Exception as e:
            print(f"⚠️ Error adding name overlay: {e}")
            return pixmap

    def _add_status_indicators(self, painter, size, numeric_id):
        """Add camera/mic status indicators to bottom-right corner"""
        try:
            # Get client state
            state = self.client_states.get(numeric_id, {})
            camera_on = state.get('camera_on', True)
            mic_on = state.get('mic_on', False)
            
            # Check own state if it's our client
            if hasattr(self, 'tcp') and self.tcp and numeric_id == self.tcp.client_id:
                camera_on = self.camera_active
                mic_on = self.mic_active
            
            # Create status icons
            icons = []
            if camera_on:
                icons.append("📹")
            if mic_on:
                icons.append("🎤")
            
            if not icons:
                icons.append("🔇")  # Muted/no activity
            
            # Draw status indicators
            status_text = " ".join(icons)
            font = QtGui.QFont("Arial", 10)
            painter.setFont(font)
            
            metrics = QtGui.QFontMetrics(font)
            text_width = metrics.width(status_text)
            text_height = metrics.height()
            
            # Position at bottom-right
            padding = 4
            bg_rect = QtCore.QRect(
                size.width() - text_width - padding * 3,
                size.height() - text_height - padding * 3,
                text_width + padding * 2,
                text_height + padding * 2
            )
            
            # Draw background
            painter.fillRect(bg_rect, QtGui.QColor(0, 0, 0, 150))
            
            # Draw text
            painter.setPen(QtGui.QColor(255, 255, 255))
            painter.drawText(bg_rect, QtCore.Qt.AlignCenter, status_text)
            
        except Exception as e:
            print(f"⚠️ Error adding status indicators: {e}")

    def _display_fullscreen_video_frame(self, label, img, username, numeric_id):
        """Display video frame in fullscreen mode with larger overlays"""
        try:
            # Convert BGR to RGB
            rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            
            # Create QImage and QPixmap
            qimg = QtGui.QImage(rgb.data, w, h, ch * w, QtGui.QImage.Format_RGB888)
            pix = QtGui.QPixmap.fromImage(qimg)
            
            # Scale to fit label
            scaled_pix = pix.scaled(label.size(), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
            
            # Add name overlay (larger for fullscreen)
            final_pix = self._add_fullscreen_name_overlay(scaled_pix, username, numeric_id)
            
            label.setPixmap(final_pix)
            label.setText("")
            
            # Set tooltip
            mic_status = "🎤 ON" if self.client_states.get(numeric_id, {}).get('mic_on', False) else "🎤 OFF"
            label.setToolTip(f"{username}\nCamera: ON\n{mic_status}")
            
        except Exception as e:
            print(f"❌ Error displaying fullscreen video frame: {e}")
            self._display_fullscreen_camera_off_placeholder(label, username, numeric_id)

    def _display_fullscreen_camera_off_placeholder(self, label, username, numeric_id):
        """Display camera-off placeholder in fullscreen mode"""
        try:
            # Create placeholder pixmap
            size = label.size()
            placeholder = QtGui.QPixmap(size)
            placeholder.fill(QtGui.QColor(45, 45, 45))  # Dark gray background
            
            # Draw on the pixmap
            painter = QtGui.QPainter(placeholder)
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            
            # Draw larger crossed camera icon for fullscreen
            self._draw_fullscreen_camera_off_icon(painter, size)
            
            # Add name overlay (larger for fullscreen)
            final_pix = self._add_fullscreen_name_overlay(placeholder, username, numeric_id, camera_off=True)
            
            painter.end()
            
            label.setPixmap(final_pix)
            label.setText("")
            
            # Set tooltip
            mic_status = "🎤 ON" if self.client_states.get(numeric_id, {}).get('mic_on', False) else "🎤 OFF"
            label.setToolTip(f"{username}\nCamera: OFF\n{mic_status}")
            
        except Exception as e:
            print(f"❌ Error creating fullscreen camera-off placeholder: {e}")
            label.setText(f"{username}\nCamera OFF")

    def _display_fullscreen_empty_slot(self, label):
        """Display empty video slot in fullscreen mode"""
        label.clear()
        label.setText("No participant")
        label.setStyleSheet("""
            QLabel {
                background-color: #2d2d2d;
                border: 3px dashed #4d4d4d;
                border-radius: 12px;
                color: #9ca3af;
                font-size: 16px;
                font-weight: bold;
            }
        """)
        label.setToolTip("")

    def _draw_fullscreen_camera_off_icon(self, painter, size):
        """Draw a larger crossed camera icon for fullscreen mode"""
        try:
            # Calculate center and larger icon size
            center_x = size.width() // 2
            center_y = size.height() // 2
            icon_size = min(size.width(), size.height()) // 6  # Larger for fullscreen
            
            # Set up painter with thicker lines
            painter.setPen(QtGui.QPen(QtGui.QColor(156, 163, 175), 4))
            painter.setBrush(QtGui.QBrush(QtGui.QColor(75, 85, 99)))
            
            # Draw camera body (rectangle)
            camera_rect = QtCore.QRect(
                center_x - icon_size//2, 
                center_y - icon_size//3, 
                icon_size, 
                icon_size//1.5
            )
            painter.drawRoundedRect(camera_rect, 6, 6)
            
            # Draw camera lens (circle)
            lens_size = icon_size // 3
            lens_rect = QtCore.QRect(
                center_x - lens_size//2,
                center_y - lens_size//2,
                lens_size,
                lens_size
            )
            painter.drawEllipse(lens_rect)
            
            # Draw diagonal slash (camera off indicator)
            painter.setPen(QtGui.QPen(QtGui.QColor(239, 68, 68), 6))  # Thicker red line
            painter.drawLine(
                center_x - icon_size//2 - 8,
                center_y - icon_size//2 - 8,
                center_x + icon_size//2 + 8,
                center_y + icon_size//2 + 8
            )
            
        except Exception as e:
            print(f"⚠️ Error drawing fullscreen camera-off icon: {e}")

    def _add_fullscreen_name_overlay(self, pixmap, username, numeric_id, camera_off=False):
        """Add larger name overlay for fullscreen mode"""
        try:
            # Create a copy to draw on
            result_pix = QtGui.QPixmap(pixmap)
            painter = QtGui.QPainter(result_pix)
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            
            # Set up larger text properties for fullscreen
            font = QtGui.QFont("Arial", 16, QtGui.QFont.Bold)  # Larger font
            painter.setFont(font)
            
            # Calculate text metrics
            metrics = QtGui.QFontMetrics(font)
            text_width = metrics.width(username)
            text_height = metrics.height()
            
            # Create semi-transparent background with more padding
            padding = 12
            bg_width = text_width + (padding * 2)
            bg_height = text_height + (padding * 2)
            
            # Position at top-left corner
            bg_rect = QtCore.QRect(15, 15, bg_width, bg_height)
            
            # Draw background
            bg_color = QtGui.QColor(0, 0, 0, 200) if not camera_off else QtGui.QColor(45, 45, 45, 220)
            painter.fillRect(bg_rect, bg_color)
            
            # Draw border
            border_color = QtGui.QColor(99, 102, 241, 180) if not camera_off else QtGui.QColor(156, 163, 175, 180)
            painter.setPen(QtGui.QPen(border_color, 2))
            painter.drawRoundedRect(bg_rect, 6, 6)
            
            # Draw text
            text_color = QtGui.QColor(255, 255, 255) if not camera_off else QtGui.QColor(200, 200, 200)
            painter.setPen(text_color)
            text_rect = QtCore.QRect(
                bg_rect.x() + padding,
                bg_rect.y() + padding,
                text_width,
                text_height
            )
            painter.drawText(text_rect, QtCore.Qt.AlignCenter, username)
            
            # Add larger status indicators for fullscreen
            self._add_fullscreen_status_indicators(painter, result_pix.size(), numeric_id)
            
            painter.end()
            return result_pix
            
        except Exception as e:
            print(f"⚠️ Error adding fullscreen name overlay: {e}")
            return pixmap

    def _add_fullscreen_status_indicators(self, painter, size, numeric_id):
        """Add larger camera/mic status indicators for fullscreen mode"""
        try:
            # Get client state
            state = self.client_states.get(numeric_id, {})
            camera_on = state.get('camera_on', True)
            mic_on = state.get('mic_on', False)
            
            # Check own state if it's our client
            if hasattr(self, 'tcp') and self.tcp and numeric_id == self.tcp.client_id:
                camera_on = self.camera_active
                mic_on = self.mic_active
            
            # Create status icons
            icons = []
            if camera_on:
                icons.append("📹")
            if mic_on:
                icons.append("🎤")
            
            if not icons:
                icons.append("🔇")  # Muted/no activity
            
            # Draw larger status indicators
            status_text = " ".join(icons)
            font = QtGui.QFont("Arial", 14)  # Larger font for fullscreen
            painter.setFont(font)
            
            metrics = QtGui.QFontMetrics(font)
            text_width = metrics.width(status_text)
            text_height = metrics.height()
            
            # Position at bottom-right with more padding
            padding = 8
            bg_rect = QtCore.QRect(
                size.width() - text_width - padding * 3,
                size.height() - text_height - padding * 3,
                text_width + padding * 2,
                text_height + padding * 2
            )
            
            # Draw background
            painter.fillRect(bg_rect, QtGui.QColor(0, 0, 0, 180))
            painter.setPen(QtGui.QPen(QtGui.QColor(99, 102, 241, 150), 1))
            painter.drawRoundedRect(bg_rect, 4, 4)
            
            # Draw text
            painter.setPen(QtGui.QColor(255, 255, 255))
            painter.drawText(bg_rect, QtCore.Qt.AlignCenter, status_text)
            
        except Exception as e:
            print(f"⚠️ Error adding fullscreen status indicators: {e}")

    def _refresh_video_displays(self):
        """Force refresh of all video displays"""
        try:
            # Refresh main video grid
            self._refresh_video_grid()
            
            # Refresh fullscreen grid if active
            if self.fullscreen_video_window and hasattr(self, 'fullscreen_video_labels'):
                self._update_fullscreen_video_grid()
                
        except Exception as e:
            print(f"⚠️ Error refreshing video displays: {e}")

    def _on_user_joined(self, client_id: int, username: str, camera_on: bool, mic_on: bool):
        """Handle new user joining the session"""
        print(f"👤 User joined: {username} (ID: {client_id})")
        
        # Add to client states
        self.client_states[client_id] = {
            'username': username,
            'camera_on': camera_on,
            'mic_on': mic_on
        }
        
        # Show notification in chat
        self.chat_view.append(f"<i>👤 {username} joined the meeting</i>")
        
        # Update participant count
        total_participants = len(self.client_states)
        self.participant_count.setText(str(total_participants))
        
        # Refresh video displays to show new participant slot
        self._refresh_video_displays()
        
        # If we have active streams, trigger a refresh to help the new user see them
        if self.camera_active and self.video:
            print(f"📹 Triggering stream refresh for new user {username}")
            QtCore.QTimer.singleShot(100, self._refresh_video_displays)

    def _on_user_left(self, client_id: int, username: str):
        """Handle user leaving the session"""
        try:
            print(f"🚪 User left: {username} (ID: {client_id})")
            
            # Remove from client states safely
            if client_id in self.client_states:
                del self.client_states[client_id]
            
            # Immediately remove from video streams with forced cleanup
            if self.video:
                try:
                    self.video.remove_client_stream(client_id)
                    # Force immediate cleanup of any stale video data
                    self.video._cleanup_stale_streams()
                except Exception as e:
                    print(f"⚠️ Error cleaning up video stream for {username}: {e}")
            
            # Show notification in chat safely
            try:
                self.chat_view.append(f"<i>🚪 {username} left the meeting</i>")
            except Exception as e:
                print(f"⚠️ Error updating chat for user left: {e}")
            
            # Immediately refresh video displays to remove their tile
            try:
                self._refresh_video_displays()
            except Exception as e:
                print(f"⚠️ Error refreshing video displays: {e}")
            
            # Update participant count safely
            try:
                total_participants = len(self.client_states)
                self.participant_count.setText(str(total_participants))
            except Exception as e:
                print(f"⚠️ Error updating participant count: {e}")
                
        except Exception as e:
            print(f"❌ Critical error in _on_user_left: {e}")
            # Don't let user left handling crash the application

    def _on_connection_lost(self):
        """Handle connection lost to server"""
        try:
            print("🔌 Connection to server lost")
            
            # Update UI to show disconnected state
            self.status_label.setText("Connection lost")
            self.status_badge.setStyleSheet("color: #ef4444; font-size: 16px; font-weight: bold;")
            self.status_label.setStyleSheet("color: #ef4444; font-size: 12px; font-weight: bold;")
            
            # Show notification in chat
            self.chat_view.append("<i>⚠️ Connection to server lost. You may need to reconnect.</i>")
            
            # Don't automatically disconnect - let user decide what to do
            # They can manually click disconnect if needed
            
        except Exception as e:
            print(f"⚠️ Error handling connection lost: {e}")

    def _on_current_users(self, users: list):
        """Handle current users list when joining"""
        print(f"📋 Received current users list: {len(users)} users")
        
        # Add all current users to client states
        for user in users:
            client_id = user['client_id']
            username = user['username']
            camera_on = user.get('camera_on', False)
            mic_on = user.get('mic_on', False)
            
            self.client_states[client_id] = {
                'username': username,
                'camera_on': camera_on,
                'mic_on': mic_on
            }
            
            print(f"📝 Added user: {username} (ID: {client_id}) - Camera: {'ON' if camera_on else 'OFF'}, Mic: {'ON' if mic_on else 'OFF'}")
        
        # Refresh video displays to show all participants
        self._refresh_video_displays()

    def _on_current_state(self, state: dict):
        """Handle comprehensive current state when joining"""
        users = state.get('users', [])
        presenter_id = state.get('presenter_id')
        presenter_username = state.get('presenter_username')
        sync_streams = state.get('sync_streams', False)
        
        print(f"📋 Received current state: {len(users)} users, presenter: {presenter_username or 'None'}")
        
        # Add all current users to client states
        for user in users:
            client_id = user['client_id']
            username = user['username']
            camera_on = user.get('camera_on', False)
            mic_on = user.get('mic_on', False)
            
            self.client_states[client_id] = {
                'username': username,
                'camera_on': camera_on,
                'mic_on': mic_on
            }
            
            print(f"📝 Added user: {username} (ID: {client_id}) - Camera: {'ON' if camera_on else 'OFF'}, Mic: {'ON' if mic_on else 'OFF'}")
        
        # Set presenter state if someone is presenting
        if presenter_id and presenter_username:
            self.presenter_active = True
            self.presenter_id = presenter_id
            if presenter_id == self.tcp.client_id:
                self.presenter_status_label.setText("🎯 You are presenting")
                self.presenter_status_label.setStyleSheet("color: #10b981; font-weight: bold; font-size: 14px;")
                self.presenting = True
                self.screen_btn.setChecked(True)
            else:
                self.presenter_status_label.setText(f"👤 {presenter_username} is presenting")
                self.presenter_status_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 14px;")
                self.screen_btn.setEnabled(False)
            
            print(f"🎯 Presenter state set: {presenter_username} (ID: {presenter_id})")
        else:
            self.presenter_active = False
            self.presenter_id = None
            self.presenter_status_label.setText("Ready for screen sharing")
            self.presenter_status_label.setStyleSheet("color: #9ca3af; font-size: 14px;")
        
        # Show welcome message with current participants
        if users:
            usernames = [user['username'] for user in users]
            self.chat_view.append(f"<i>🎉 Joined meeting with {len(users)} participants: {', '.join(usernames)}</i>")
        else:
            self.chat_view.append(f"<i>🎉 Joined meeting - you're the first participant!</i>")
        
        # Update participant count immediately
        total_participants = len(self.client_states)
        self.participant_count.setText(str(total_participants))
        
        # Immediately refresh video displays to show all participants
        self._refresh_video_displays()
        
        # Trigger immediate and enhanced video/audio stream synchronization
        if sync_streams:
            self._sync_existing_streams_enhanced()
        else:
            self._sync_existing_streams()

    def _sync_existing_streams(self):
        """Synchronize with existing video and audio streams immediately"""
        try:
            print("🔄 Synchronizing with existing streams...")
            
            # Ensure video client is ready to receive streams
            if self.video and self.video.running:
                print("📹 Video client ready - will receive existing video streams")
                
                # Force a refresh to show any existing video frames
                QtCore.QTimer.singleShot(100, self._refresh_video_displays)
                QtCore.QTimer.singleShot(500, self._refresh_video_displays)  # Second refresh for reliability
            
            # Ensure audio client is ready to receive streams
            if self.audio and self.audio.running:
                print("🎵 Audio client ready - will receive existing audio streams")
            
            # Update participant count immediately
            total_participants = len(self.client_states)
            self.participant_count.setText(str(total_participants))
            
            print(f"✅ Stream synchronization initiated for {total_participants} participants")
            
        except Exception as e:
            print(f"⚠️ Error during stream synchronization: {e}")

    def _sync_existing_streams_enhanced(self):
        """Enhanced synchronization with existing video and audio streams"""
        try:
            print("🔄 Enhanced synchronization with existing streams...")
            
            # Ensure video client is ready to receive streams
            if self.video and self.video.running:
                print("📹 Video client ready - requesting immediate stream sync")
                
                # Clear any stale video data first
                self.video._cleanup_stale_streams()
                
                # Force multiple refreshes with increasing intervals for better sync
                QtCore.QTimer.singleShot(50, self._refresh_video_displays)
                QtCore.QTimer.singleShot(200, self._refresh_video_displays)
                QtCore.QTimer.singleShot(500, self._refresh_video_displays)
                QtCore.QTimer.singleShot(1000, self._refresh_video_displays)
            
            # Ensure audio client is ready to receive streams
            if self.audio and self.audio.running:
                print("🎵 Audio client ready - will receive existing audio streams immediately")
            
            # Update participant count immediately
            total_participants = len(self.client_states)
            self.participant_count.setText(str(total_participants))
            
            print(f"✅ Enhanced stream synchronization initiated for {total_participants} participants")
            
        except Exception as e:
            print(f"⚠️ Error during enhanced stream synchronization: {e}")

    def _on_video_frame(self, frames: dict):
        """Handle incoming video frames from other clients (thread-safe)"""
        # Called from VideoClient recv thread; notify UI thread to refresh
        self.video_frames_updated.emit()
        
        # For immediate synchronization, also trigger direct refresh
        QtCore.QMetaObject.invokeMethod(self, "_refresh_video_grid", QtCore.Qt.QueuedConnection)
        
        # Update fullscreen video grid if active
        if self.fullscreen_video_window is not None and self.fullscreen_video_labels:
            QtCore.QMetaObject.invokeMethod(self, "_update_fullscreen_video_grid", QtCore.Qt.QueuedConnection)

    def _on_screen_frame(self, jpeg_bytes: bytes):
        # Runs on UI thread via signal
        arr = np.frombuffer(jpeg_bytes, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return
        img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        h, w, ch = img.shape
        qimg = QtGui.QImage(img.data, w, h, ch * w, QtGui.QImage.Format_RGB888)
        pix = QtGui.QPixmap.fromImage(qimg)
        
        # Update main screen share display
        scaled_pix = pix.scaled(self.screen_label.size(), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        self.screen_label.setPixmap(scaled_pix)
        self.screen_label.setText("")  # Clear placeholder text
        
        # Update fullscreen display if active
        if self.fullscreen_window is not None and hasattr(self, 'fullscreen_label') and self.fullscreen_label is not None:
            # Scale to fullscreen size while maintaining aspect ratio
            screen_size = self.fullscreen_label.size()
            fullscreen_pix = pix.scaled(screen_size, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
            self.fullscreen_label.setPixmap(fullscreen_pix)

    def _refresh_video_grid(self):
        if not self.video:
            return
            
        # Get all available frames
        all_frames = list(self.video.frames.items())
        
        # Add own camera feed if available
        if hasattr(self.video, '_last_own_frame') and self.video._last_own_frame is not None:
            own_client_id = f"You (Client {self.tcp.client_id if self.tcp else 'Unknown'})"
            all_frames.append((own_client_id, self.video._last_own_frame))
        
        # Filter by selected participants if any
        if self.selected_participants:
            all_frames = [(cid, frame) for cid, frame in all_frames if str(cid) in self.selected_participants]
        
        # Calculate pagination
        total_participants = len(all_frames)
        total_pages = max(1, (total_participants + self.max_visible_videos - 1) // self.max_visible_videos)
        
        # Ensure current page is valid
        if self.current_page >= total_pages:
            self.current_page = max(0, total_pages - 1)
        
        # Update participant count badge
        self.participant_count.setText(str(total_participants))
        
        # Update pagination controls
        self.video_page_label.setText(f"{self.current_page + 1}/{total_pages}")
        self.btn_prev_page.setEnabled(self.current_page > 0)
        self.btn_next_page.setEnabled(self.current_page < total_pages - 1)
        
        # Get frames for current page
        start_idx = self.current_page * self.max_visible_videos
        end_idx = start_idx + self.max_visible_videos
        display_frames = all_frames[start_idx:end_idx]
        
        # Display frames in video grid
        for i, lbl in enumerate(self.video_labels):
            if i < len(display_frames):
                client_id, img = display_frames[i]
                
                # Extract username and numeric ID
                username, numeric_id = self._extract_client_info(client_id)
                
                # Check if camera is on for this client
                camera_on = self._is_camera_on(numeric_id)
                
                if img is not None and camera_on:
                    # Display video frame with name overlay
                    self._display_video_frame(lbl, img, username, numeric_id)
                else:
                    # Display camera-off placeholder
                    self._display_camera_off_placeholder(lbl, username, numeric_id)
                    
                # Store client info
                lbl.setProperty("client_id", str(client_id))
                lbl.setProperty("username", username)
                lbl.setProperty("numeric_id", numeric_id)
                
            else:
                # Empty slot
                self._display_empty_slot(lbl)

    def enter_fullscreen(self):
        """Enter fullscreen mode for screen sharing"""
        if self.fullscreen_window is not None:
            return  # Already in fullscreen
            
        # Create fullscreen window
        self.fullscreen_window = QtWidgets.QWidget()
        self.fullscreen_window.setWindowTitle("Screen Share - Fullscreen")
        self.fullscreen_window.setStyleSheet("background: black;")
        
        # Create layout for fullscreen window
        layout = QtWidgets.QVBoxLayout(self.fullscreen_window)
        layout.setContentsMargins(0, 0, 0, 0)
        
        # Create fullscreen label
        self.fullscreen_label = QtWidgets.QLabel("No screen share")
        self.fullscreen_label.setAlignment(QtCore.Qt.AlignCenter)
        self.fullscreen_label.setStyleSheet("background: black; color: white; font-size: 24px;")
        
        # Add exit button overlay
        exit_btn = QtWidgets.QPushButton("❌ Exit Fullscreen (ESC)")
        exit_btn.setStyleSheet("""
            QPushButton {
                background: rgba(0, 0, 0, 180);
                color: white;
                border: 2px solid white;
                border-radius: 10px;
                padding: 10px 20px;
                font-size: 16px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: rgba(255, 255, 255, 50);
            }
        """)
        exit_btn.clicked.connect(self.exit_fullscreen)
        exit_btn.setMaximumWidth(300)
        
        # Layout for fullscreen
        layout.addWidget(self.fullscreen_label)
        
        # Add exit button at bottom
        btn_layout = QtWidgets.QHBoxLayout()
        btn_layout.addStretch()
        btn_layout.addWidget(exit_btn)
        btn_layout.addStretch()
        layout.addLayout(btn_layout)
        
        # Show fullscreen
        self.fullscreen_window.showFullScreen()
        
        # Update button visibility
        self.btn_fullscreen.setVisible(False)
        
        # Copy current screen share content to fullscreen
        if self.screen_label.pixmap():
            self.fullscreen_label.setPixmap(self.screen_label.pixmap())
        
        # Set up ESC key to exit fullscreen
        self.fullscreen_window.keyPressEvent = self._fullscreen_key_press
        
        # Handle window close event
        self.fullscreen_window.closeEvent = self._fullscreen_close_event
        
        print("🔍 Entered fullscreen mode for screen sharing")

    def exit_fullscreen(self):
        """Exit fullscreen mode"""
        if self.fullscreen_window is None:
            return
            
        # Close and cleanup fullscreen window
        self.fullscreen_window.close()
        self.fullscreen_window = None
        self.fullscreen_label = None
        
        # Update button visibility
        self.btn_fullscreen.setVisible(True)
        
        print("🔙 Exited fullscreen mode")

    def _fullscreen_key_press(self, event):
        """Handle key press in fullscreen mode"""
        if event.key() == QtCore.Qt.Key_Escape:
            self.exit_fullscreen()
        else:
            # Call the original key press handler
            QtWidgets.QWidget.keyPressEvent(self.fullscreen_window, event)
    
    def _fullscreen_close_event(self, event):
        """Handle fullscreen window close event"""
        self.exit_fullscreen()
        event.accept()

    # Presenter state handlers (UI thread)
    def _on_presenter_started(self, client_id: int):
        self.presenter_active = True
        self.presenter_id = client_id
        if self.tcp and client_id == self.tcp.client_id:
            self.presenter_status_label.setText("🎯 You are presenting")
            self.presenter_status_label.setStyleSheet("color: #10b981; font-weight: bold; font-size: 14px;")
            self.presenting = True
            self.screen_btn.setChecked(True)
        else:
            # Get username from client states
            username = self.client_states.get(client_id, {}).get('username', f'Client {client_id}')
            self.presenter_status_label.setText(f"👤 {username} is presenting")
            self.presenter_status_label.setStyleSheet("color: #f59e0b; font-weight: bold; font-size: 14px;")
            self.screen_btn.setEnabled(False)

    def _on_presenter_stopped(self):
        self.presenter_active = False
        self.presenter_id = None
        self.presenter_status_label.setText("Ready for screen sharing")
        self.presenter_status_label.setStyleSheet("color: #9ca3af; font-size: 14px;")
        self.presenting = False
        self.screen_btn.setChecked(False)
        self.screen_btn.setEnabled(True)

    def _rebuild_video_grid(self):
        """Rebuild the video grid with current grid size"""
        # Clear existing labels
        for lbl in self.video_labels:
            self.video_grid_layout.removeWidget(lbl)
            lbl.deleteLater()
        
        self.video_labels = []
        
        # Fixed size for sidebar video thumbnails
        label_width = 160
        label_height = 120  # 4:3 aspect ratio
        
        # Create new labels
        for i in range(self.max_visible_videos):
            lbl = QtWidgets.QLabel()
            lbl.setFixedSize(label_width, label_height)
            lbl.setStyleSheet("""
                QLabel {
                    background-color: #1a1a1a;
                    border: 2px solid #4d4d4d;
                    border-radius: 8px;
                    color: #9ca3af;
                    font-size: 12px;
                }
            """)
            lbl.setAlignment(QtCore.Qt.AlignCenter)
            lbl.setText("No video")
            lbl.setScaledContents(False)
            
            row = i // self.grid_size
            col = i % self.grid_size
            self.video_grid_layout.addWidget(lbl, row, col)
            self.video_labels.append(lbl)
        
        # Refresh display
        self._refresh_video_grid()

    def change_grid_size(self, new_size):
        """Change the video grid size"""
        self.grid_size = new_size
        self.max_visible_videos = self.grid_size * self.grid_size
        self.current_page = 0  # Reset to first page
        self._rebuild_video_grid()
        print(f"📐 Changed grid size to {self.grid_size}x{self.grid_size} ({self.max_visible_videos} videos)")

    def prev_video_page(self):
        """Navigate to previous page of video feeds"""
        if self.current_page > 0:
            self.current_page -= 1
            self._refresh_video_grid()

    def next_video_page(self):
        """Navigate to next page of video feeds"""
        self.current_page += 1
        self._refresh_video_grid()

    def select_participants_dialog(self):
        """Show dialog to select which participants to display"""
        if not self.video:
            return
        
        # Get all available participants
        all_participants = list(self.video.frames.keys())
        if hasattr(self.video, '_last_own_frame') and self.video._last_own_frame is not None:
            own_client_id = f"You (Client {self.tcp.client_id if self.tcp else 'Unknown'})"
            all_participants.append(own_client_id)
        
        if not all_participants:
            QtWidgets.QMessageBox.information(self, "No Participants", "No video participants available to select.")
            return
        
        # Create dialog
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("Select Participants to Display")
        dialog.resize(400, 300)
        
        layout = QtWidgets.QVBoxLayout(dialog)
        
        label = QtWidgets.QLabel("Select participants to display (leave empty to show all):")
        layout.addWidget(label)
        
        # Create checkboxes for each participant
        checkboxes = {}
        scroll_area = QtWidgets.QScrollArea()
        scroll_widget = QtWidgets.QWidget()
        scroll_layout = QtWidgets.QVBoxLayout(scroll_widget)
        
        for participant in all_participants:
            checkbox = QtWidgets.QCheckBox(str(participant))
            if str(participant) in self.selected_participants:
                checkbox.setChecked(True)
            checkboxes[str(participant)] = checkbox
            scroll_layout.addWidget(checkbox)
        
        scroll_area.setWidget(scroll_widget)
        scroll_area.setWidgetResizable(True)
        layout.addWidget(scroll_area)
        
        # Buttons
        button_layout = QtWidgets.QHBoxLayout()
        btn_select_all = QtWidgets.QPushButton("Select All")
        btn_clear = QtWidgets.QPushButton("Clear Selection")
        btn_ok = QtWidgets.QPushButton("OK")
        btn_cancel = QtWidgets.QPushButton("Cancel")
        
        def select_all():
            for cb in checkboxes.values():
                cb.setChecked(True)
        
        def clear_selection():
            for cb in checkboxes.values():
                cb.setChecked(False)
        
        btn_select_all.clicked.connect(select_all)
        btn_clear.clicked.connect(clear_selection)
        btn_ok.clicked.connect(dialog.accept)
        btn_cancel.clicked.connect(dialog.reject)
        
        button_layout.addWidget(btn_select_all)
        button_layout.addWidget(btn_clear)
        button_layout.addStretch()
        button_layout.addWidget(btn_ok)
        button_layout.addWidget(btn_cancel)
        
        layout.addLayout(button_layout)
        
        # Show dialog
        if dialog.exec_() == QtWidgets.QDialog.Accepted:
            # Update selected participants
            self.selected_participants = [p for p, cb in checkboxes.items() if cb.isChecked()]
            self.current_page = 0  # Reset to first page
            self._refresh_video_grid()
            print(f"👥 Selected participants: {self.selected_participants if self.selected_participants else 'All'}")

    def enter_video_grid_fullscreen(self):
        """Enter fullscreen mode showing the entire video grid"""
        if self.fullscreen_video_window is not None:
            return  # Already in fullscreen
        
        # Store original grid size to restore later
        self.original_grid_size = self.grid_size
        self.original_max_visible = self.max_visible_videos
        
        # Create fullscreen window
        self.fullscreen_video_window = QtWidgets.QWidget()
        self.fullscreen_video_window.setWindowTitle("Video Grid - Fullscreen")
        self.fullscreen_video_window.setStyleSheet("""
            QWidget {
                background: #1a1a1a;
                color: white;
            }
        """)
        
        # Create main layout
        main_layout = QtWidgets.QVBoxLayout(self.fullscreen_video_window)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(15)
        
        # Top controls bar
        top_controls = QtWidgets.QHBoxLayout()
        
        # Grid size selector
        grid_label = QtWidgets.QLabel("Grid Size:")
        grid_label.setStyleSheet("color: white; font-size: 14px; font-weight: bold;")
        
        self.fullscreen_grid_combo = QtWidgets.QComboBox()
        self.fullscreen_grid_combo.addItems(["2x2 (4)", "3x3 (9)", "4x4 (16)", "5x5 (25)", "6x6 (36)"])
        self.fullscreen_grid_combo.setCurrentIndex(self.grid_size - 2)  # Adjust for 0-based index
        self.fullscreen_grid_combo.setStyleSheet("""
            QComboBox {
                background: #2d2d2d;
                color: white;
                border: 2px solid #4d4d4d;
                border-radius: 8px;
                padding: 8px 12px;
                font-size: 14px;
                min-width: 100px;
            }
            QComboBox:hover {
                border-color: #6366f1;
                background: #3d3d3d;
            }
            QComboBox::drop-down {
                border: none;
                width: 30px;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 5px solid white;
                margin-right: 5px;
            }
            QComboBox QAbstractItemView {
                background: #2d2d2d;
                color: white;
                selection-background-color: #6366f1;
                border: 1px solid #4d4d4d;
            }
        """)
        self.fullscreen_grid_combo.currentIndexChanged.connect(self._change_fullscreen_grid_size)
        
        # Pagination controls
        self.fullscreen_prev_btn = QtWidgets.QPushButton("◀ Previous")
        self.fullscreen_next_btn = QtWidgets.QPushButton("Next ▶")
        
        for btn in [self.fullscreen_prev_btn, self.fullscreen_next_btn]:
            btn.setStyleSheet("""
                QPushButton {
                    background: #2d2d2d;
                    color: white;
                    border: 2px solid #4d4d4d;
                    border-radius: 8px;
                    padding: 8px 16px;
                    font-size: 14px;
                    font-weight: bold;
                }
                QPushButton:hover {
                    background: #3d3d3d;
                    border-color: #6366f1;
                }
                QPushButton:pressed {
                    background: #1d1d1d;
                }
                QPushButton:disabled {
                    background: #1d1d1d;
                    color: #666;
                    border-color: #333;
                }
            """)
        
        self.fullscreen_prev_btn.clicked.connect(self.prev_video_page)
        self.fullscreen_next_btn.clicked.connect(self.next_video_page)
        
        # Page info
        self.fullscreen_page_label = QtWidgets.QLabel()
        self.fullscreen_page_label.setStyleSheet("color: white; font-size: 14px; font-weight: bold;")
        
        # Participant selection button
        select_participants_btn = QtWidgets.QPushButton("👥 Select Participants")
        select_participants_btn.setStyleSheet("""
            QPushButton {
                background: #6366f1;
                color: white;
                border: none;
                border-radius: 8px;
                padding: 8px 16px;
                font-size: 14px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: #5b5bf6;
            }
            QPushButton:pressed {
                background: #4f46e5;
            }
        """)
        select_participants_btn.clicked.connect(self.select_participants_dialog)
        
        top_controls.addWidget(grid_label)
        top_controls.addWidget(self.fullscreen_grid_combo)
        top_controls.addSpacing(20)
        top_controls.addWidget(self.fullscreen_prev_btn)
        top_controls.addWidget(self.fullscreen_page_label)
        top_controls.addWidget(self.fullscreen_next_btn)
        top_controls.addStretch()
        top_controls.addWidget(select_participants_btn)
        
        main_layout.addLayout(top_controls)
        
        # Create container for video grid that can be rebuilt
        self.fullscreen_grid_container = QtWidgets.QWidget()
        main_layout.addWidget(self.fullscreen_grid_container, 1)
        
        # Build initial fullscreen grid
        self._rebuild_fullscreen_video_grid()
        
        # Bottom controls
        bottom_controls = QtWidgets.QHBoxLayout()
        
        # Exit button
        exit_btn = QtWidgets.QPushButton("❌ Exit Fullscreen (ESC)")
        exit_btn.setStyleSheet("""
            QPushButton {
                background: rgba(239, 68, 68, 0.9);
                color: white;
                border: 2px solid #ef4444;
                border-radius: 10px;
                padding: 12px 24px;
                font-size: 16px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: rgba(239, 68, 68, 1);
                border-color: #dc2626;
            }
        """)
        exit_btn.clicked.connect(self.exit_video_fullscreen)
        exit_btn.setMaximumWidth(300)
        
        bottom_controls.addStretch()
        bottom_controls.addWidget(exit_btn)
        bottom_controls.addStretch()
        
        main_layout.addLayout(bottom_controls)
        
        # Show fullscreen
        self.fullscreen_video_window.showFullScreen()
        
        # Set up ESC key to exit fullscreen
        self.fullscreen_video_window.keyPressEvent = self._fullscreen_video_key_press
        
        # Handle window close event
        self.fullscreen_video_window.closeEvent = self._fullscreen_video_close_event
        
        # Trigger initial update after a short delay to ensure window is fully rendered
        QtCore.QTimer.singleShot(100, self._update_fullscreen_video_grid)
        
        print(f"🔍 Entered fullscreen mode for video grid ({self.grid_size}x{self.grid_size})")

    def _change_fullscreen_grid_size(self, index):
        """Change the grid size in fullscreen mode"""
        grid_sizes = [2, 3, 4, 5, 6]
        new_size = grid_sizes[index]
        
        if new_size != self.grid_size:
            self.grid_size = new_size
            self.max_visible_videos = self.grid_size * self.grid_size
            self.current_page = 0  # Reset to first page
            self._rebuild_fullscreen_video_grid()
            print(f"📐 Changed fullscreen grid size to {self.grid_size}x{self.grid_size} ({self.max_visible_videos} videos)")
    
    def _rebuild_fullscreen_video_grid(self):
        """Rebuild the fullscreen video grid with current grid size"""
        if not hasattr(self, 'fullscreen_grid_container'):
            return
            
        # Clear existing layout
        if self.fullscreen_grid_container.layout():
            QtWidgets.QWidget().setLayout(self.fullscreen_grid_container.layout())
        
        # Create new grid layout
        grid_layout = QtWidgets.QGridLayout(self.fullscreen_grid_container)
        grid_layout.setSpacing(10)
        
        # Calculate label size for fullscreen
        screen = QtWidgets.QApplication.primaryScreen().geometry()
        available_width = screen.width() - 60
        available_height = screen.height() - 200  # Leave room for controls
        
        label_width = (available_width // self.grid_size) - 15
        label_height = (available_height // self.grid_size) - 15
        
        # Ensure minimum size
        label_width = max(200, label_width)
        label_height = max(150, label_height)
        
        # Create fullscreen video labels
        self.fullscreen_video_labels = []
        for i in range(self.max_visible_videos):
            lbl = QtWidgets.QLabel()
            lbl.setFixedSize(label_width, label_height)
            lbl.setStyleSheet("""
                QLabel {
                    background-color: #2d2d2d;
                    border: 3px solid #4d4d4d;
                    border-radius: 12px;
                    color: #9ca3af;
                    font-size: 14px;
                    font-weight: bold;
                }
            """)
            lbl.setAlignment(QtCore.Qt.AlignCenter)
            lbl.setText("No video")
            lbl.setScaledContents(False)
            
            row = i // self.grid_size
            col = i % self.grid_size
            grid_layout.addWidget(lbl, row, col)
            self.fullscreen_video_labels.append(lbl)
        
        # Update display
        self._update_fullscreen_video_grid()

    def exit_video_fullscreen(self):
        """Exit video fullscreen mode"""
        if self.fullscreen_video_window is None:
            return
        
        # Restore original grid size for sidebar
        if hasattr(self, 'original_grid_size'):
            self.grid_size = self.original_grid_size
            self.max_visible_videos = self.original_max_visible
            self._rebuild_video_grid()  # Rebuild sidebar grid
        
        # Close and cleanup fullscreen window
        self.fullscreen_video_window.close()
        self.fullscreen_video_window = None
        self.fullscreen_video_labels = []
        self.fullscreen_page_label = None
        self.fullscreen_grid_container = None
        
        print("🔙 Exited video fullscreen mode")

    def _fullscreen_video_key_press(self, event):
        """Handle key press in video fullscreen mode"""
        if event.key() == QtCore.Qt.Key_Escape:
            self.exit_video_fullscreen()
        else:
            QtWidgets.QWidget.keyPressEvent(self.fullscreen_video_window, event)
    
    def _fullscreen_video_close_event(self, event):
        """Handle video fullscreen window close event"""
        self.exit_video_fullscreen()
        event.accept()

    @QtCore.pyqtSlot()
    def _update_fullscreen_video_grid(self):
        """Update fullscreen video grid display (runs on UI thread)"""
        if self.fullscreen_video_window is None or not self.fullscreen_video_labels:
            return
        
        if not self.video:
            return
        
        # Get all available frames
        all_frames = list(self.video.frames.items())
        
        # Add own camera feed if available
        if hasattr(self.video, '_last_own_frame') and self.video._last_own_frame is not None:
            own_client_id = f"You (Client {self.tcp.client_id if self.tcp else 'Unknown'})"
            all_frames.append((own_client_id, self.video._last_own_frame))
        
        # Filter by selected participants if any
        if self.selected_participants:
            all_frames = [(cid, frame) for cid, frame in all_frames if str(cid) in self.selected_participants]
        
        # Calculate pagination
        total_participants = len(all_frames)
        total_pages = max(1, (total_participants + self.max_visible_videos - 1) // self.max_visible_videos)
        
        # Ensure current page is valid
        if self.current_page >= total_pages:
            self.current_page = max(0, total_pages - 1)
        
        # Update page label and pagination buttons
        if hasattr(self, 'fullscreen_page_label') and self.fullscreen_page_label:
            self.fullscreen_page_label.setText(f"Page {self.current_page + 1}/{total_pages} ({total_participants} participants)")
        
        if hasattr(self, 'fullscreen_prev_btn') and hasattr(self, 'fullscreen_next_btn'):
            self.fullscreen_prev_btn.setEnabled(self.current_page > 0)
            self.fullscreen_next_btn.setEnabled(self.current_page < total_pages - 1)
        
        # Get frames for current page
        start_idx = self.current_page * self.max_visible_videos
        end_idx = start_idx + self.max_visible_videos
        display_frames = all_frames[start_idx:end_idx]
        
        # Display frames in fullscreen grid
        for i, lbl in enumerate(self.fullscreen_video_labels):
            if i < len(display_frames):
                client_id, img = display_frames[i]
                
                # Extract username and numeric ID
                username, numeric_id = self._extract_client_info(client_id)
                
                # Check if camera is on for this client
                camera_on = self._is_camera_on(numeric_id)
                
                if img is not None and camera_on:
                    # Display video frame with name overlay (fullscreen version)
                    self._display_fullscreen_video_frame(lbl, img, username, numeric_id)
                else:
                    # Display camera-off placeholder (fullscreen version)
                    self._display_fullscreen_camera_off_placeholder(lbl, username, numeric_id)
                    
            else:
                # Empty slot in fullscreen
                self._display_fullscreen_empty_slot(lbl)
