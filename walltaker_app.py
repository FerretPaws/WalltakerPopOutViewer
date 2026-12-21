import pathlib

import pygame
from PyQt5 import QtWidgets, QtCore
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QAction, QCheckBox, QDockWidget, QFrame, QHBoxLayout, QLabel, QMenu,
    QPushButton, QScrollArea, QSystemTrayIcon, QTabBar, QToolBar, QToolButton,
    QVBoxLayout, QWidget,
)
from PyQt5.QtCore import QTimer

from link_session import LinkSession, SharedOptions
from media import MediaCache, ensure_mixer
from services import SERVICES, DEFAULT_SERVICE, CUSTOM_SERVICE, CUSTOM_WEBSOCKET_SERVICE, get_service
from settings import SettingsManager, Profile
from theme import THEMES, build_stylesheet
from widgets import (
    CameDialog, CollapsibleSection, EdgeGrip, NoScrollComboBox, NoScrollSlider,
    PlaybackIndicator, TitleBar, ViewportLabel, toolbar_icon,
)

PLACEHOLDER_TEXT = "No image yet\nEnter your Link ID and API key, then press Start"
EMOJI_FOR_RESPONSE = {"horny": "😍", "came": "💦", "disgust": "🤮", "ok": "👍"}


class WalltakerApp(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Walltaker Pop-Out Viewer")
        self.settings_manager = SettingsManager()
        self.resize(1100, 720)
        self.setMinimumSize(760, 520)

        current_dir = pathlib.Path(__file__).parent
        images_folder = current_dir / 'images'
        self.setWindowIcon(QIcon(str(images_folder / 'WTPopOutIcon.png')))
        self.setWindowFlags(QtCore.Qt.Window | QtCore.Qt.FramelessWindowHint)
        self.title_bar = TitleBar(self, "Walltaker Pop-Out Viewer", self.windowIcon())
        self.setMenuWidget(self.title_bar)

        self.theme_name = "Dark"
        self.link_color = THEMES[self.theme_name]["link"]
        self.popout_delay = 100
        self.options = SharedOptions()
        self.media_cache = MediaCache()
        self.sessions = []
        self.active = None
        self.loading = False
        self.audio_ready = False
        self._size_target = None

        self.service_combo = NoScrollComboBox()
        for service in SERVICES.values():
            self.service_combo.addItem(service.label, service.key)
        self.service_combo.addItem("Custom API…", CUSTOM_SERVICE)
        self.service_combo.addItem("Custom WebSocket…", CUSTOM_WEBSOCKET_SERVICE)
        self.service_combo.currentIndexChanged.connect(self.on_service_changed)

        self.custom_host = QtWidgets.QLineEdit()
        self.custom_host.setPlaceholderText("e.g. walltaker.example.com")
        self.custom_host.editingFinished.connect(self.save_settings)
        self.custom_widgets = QWidget()
        custom_layout = QVBoxLayout(self.custom_widgets)
        custom_layout.setContentsMargins(0, 0, 0, 0)
        custom_layout.setSpacing(8)
        custom_layout.addWidget(self.field_label("Custom host (HTTPS/WSS)"))
        custom_layout.addWidget(self.custom_host)

        self.link_id = QtWidgets.QLineEdit()
        self.link_id.setPlaceholderText("e.g. 1234")
        self.link_id.editingFinished.connect(self.save_settings)
        self.api_key = QtWidgets.QLineEdit()
        self.api_key.setPlaceholderText("Your Walltaker API key")
        self.api_key.setEchoMode(QtWidgets.QLineEdit.Password)
        self.api_key.editingFinished.connect(self.save_settings)

        self.build_viewport()
        self.build_toolbar()
        self.build_side_panel()
        self.build_status_bar()
        self.build_tray(images_folder)

        self.popout_size_timer = QTimer()
        self.popout_size_timer.timeout.connect(self.update_popout_size_timer)
        self.popout_size_timer.setSingleShot(True)

        self.save_timer = QTimer()
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self.write_settings)

        self.smooth_render_timer = QTimer()
        self.smooth_render_timer.setSingleShot(True)
        self.smooth_render_timer.timeout.connect(self.render_viewport_pixmap)

        self.edge_grips = {
            name: EdgeGrip(self, edges, cursor)
            for name, edges, cursor in (
                ("left", QtCore.Qt.LeftEdge, QtCore.Qt.SizeHorCursor),
                ("right", QtCore.Qt.RightEdge, QtCore.Qt.SizeHorCursor),
                ("top", QtCore.Qt.TopEdge, QtCore.Qt.SizeVerCursor),
                ("bottom", QtCore.Qt.BottomEdge, QtCore.Qt.SizeVerCursor),
                ("topleft", QtCore.Qt.LeftEdge | QtCore.Qt.TopEdge, QtCore.Qt.SizeFDiagCursor),
                ("topright", QtCore.Qt.RightEdge | QtCore.Qt.TopEdge, QtCore.Qt.SizeBDiagCursor),
                ("bottomleft", QtCore.Qt.LeftEdge | QtCore.Qt.BottomEdge, QtCore.Qt.SizeBDiagCursor),
                ("bottomright", QtCore.Qt.RightEdge | QtCore.Qt.BottomEdge, QtCore.Qt.SizeFDiagCursor),
            )
        }
        self.layout_edge_grips()
        self.apply_theme("Dark")
        self.load_settings()

    # ---- layout --------------------------------------------------------------

    def build_viewport(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)

        self.tab_bar = QTabBar()
        self.tab_bar.setExpanding(False)
        self.tab_bar.setMovable(True)
        self.tab_bar.setDrawBase(False)
        self.tab_bar.setUsesScrollButtons(True)
        self.tab_bar.setElideMode(QtCore.Qt.ElideRight)
        self.tab_bar.setFocusPolicy(QtCore.Qt.NoFocus)
        self.tab_bar.currentChanged.connect(self.on_tab_changed)
        self.tab_bar.tabMoved.connect(self.on_tab_moved)
        self.add_tab_button = QToolButton()
        self.add_tab_button.setText("+")
        self.add_tab_button.setToolTip("New profile")
        self.add_tab_button.setFocusPolicy(QtCore.Qt.NoFocus)
        self.add_tab_button.clicked.connect(self.new_profile)
        tab_row = QHBoxLayout()
        tab_row.setSpacing(4)
        tab_row.addWidget(self.tab_bar, 1)
        tab_row.addWidget(self.add_tab_button)
        layout.addLayout(tab_row)

        self.image_label = ViewportLabel(PLACEHOLDER_TEXT)
        self.image_label.clicked.connect(self.toggle_video_playback)
        self.image_label.setObjectName("viewport")
        self.image_label.setAlignment(QtCore.Qt.AlignCenter)
        self.image_label.setMinimumSize(1, 1)
        self.image_label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)
        layout.addWidget(self.image_label)

        self.toast_label = QLabel("", self.image_label)
        self.toast_label.setObjectName("toast")
        self.toast_label.setWordWrap(True)
        self.toast_label.hide()

        self.playback_indicator = PlaybackIndicator(self.image_label)

        self.setCentralWidget(container)

    def build_toolbar(self):
        toolbar = QToolBar("Main")
        toolbar.setMovable(False)
        toolbar.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        toolbar.setIconSize(QtCore.QSize(16, 16))
        self.addToolBar(toolbar)

        self.start_action = QAction("Start", self)
        self.start_action.setToolTip("Connect to this profile's link")
        self.start_action.triggered.connect(self.toggle_connection)
        toolbar.addAction(self.start_action)

        toolbar.addSeparator()

        self.play_action = QAction("Play", self)
        self.play_action.setToolTip("Play or pause the current video (or click the viewport)")
        self.play_action.setEnabled(False)
        self.play_action.triggered.connect(self.toggle_video_playback)
        toolbar.addAction(self.play_action)
        self.toolbar = toolbar

        toolbar.addSeparator()

        self.download_action = QAction("Download", self)
        self.download_action.setToolTip("Save the current image, GIF or video")
        self.download_action.triggered.connect(self.download_image)
        toolbar.addAction(self.download_action)

        self.popout_action = QAction("Pop-Out", self)
        self.popout_action.setCheckable(True)
        self.popout_action.setToolTip("Show this profile's image in a floating window")
        self.popout_action.triggered.connect(self.toggle_popout_mode)
        toolbar.addAction(self.popout_action)

    def build_side_panel(self):
        body = QWidget()
        body.setObjectName("panelBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)

        profile = CollapsibleSection("Profile")
        profile.add_widget(self.field_label("Profile name"))
        self.profile_name = QtWidgets.QLineEdit()
        self.profile_name.editingFinished.connect(self.rename_profile)
        profile.add_widget(self.profile_name)
        profile_row = QHBoxLayout()
        new_button = QPushButton("New Profile")
        new_button.setToolTip("Adds a profile that reuses this one's service and API key")
        new_button.clicked.connect(self.new_profile)
        self.delete_profile_button = QPushButton("Delete")
        self.delete_profile_button.clicked.connect(self.delete_profile)
        profile_row.addWidget(new_button)
        profile_row.addWidget(self.delete_profile_button)
        profile.add_layout(profile_row)
        layout.addWidget(profile)

        connection = CollapsibleSection("Connection")
        connection.add_widget(self.field_label("Service"))
        connection.add_widget(self.service_combo)
        connection.add_widget(self.custom_widgets)
        connection.add_widget(self.field_label("Link ID"))
        connection.add_widget(self.link_id)
        connection.add_widget(self.field_label("API Key"))
        connection.add_widget(self.api_key)
        layout.addWidget(connection)

        reply = CollapsibleSection("Reply")
        self.custom_response_entry = QtWidgets.QLineEdit()
        self.custom_response_entry.setPlaceholderText("Write a reply…")
        self.custom_response_entry.returnPressed.connect(self.on_send_clicked)
        self.response_type_combo = NoScrollComboBox()
        self.response_type_combo.addItems(["😍", "🤮", "👍"])
        self.response_type_combo.setFixedWidth(64)
        row = QHBoxLayout()
        row.addWidget(self.custom_response_entry)
        row.addWidget(self.response_type_combo)
        reply.add_layout(row)
        self.send_custom_button = QPushButton("Send Reply")
        self.send_custom_button.setObjectName("primary")
        self.send_custom_button.clicked.connect(self.on_send_clicked)
        reply.add_widget(self.send_custom_button)
        layout.addWidget(reply)

        self.came_button = QPushButton("💦  I came!~")
        self.came_button.setToolTip("Sends a \"Came\" response to whoever set your wallpaper")
        self.came_button.clicked.connect(self.on_came_clicked)
        reply.add_widget(self.came_button)

        self.sent_response_label = QLabel("")
        self.sent_response_label.setObjectName("muted")
        self.sent_response_label.setWordWrap(True)
        self.sent_response_label.hide()
        reply.add_widget(self.sent_response_label)

        info = CollapsibleSection("Setter Info")
        self.user_info_layout = info.body_layout
        placeholder = QLabel("Nothing yet.")
        placeholder.setObjectName("muted")
        info.add_widget(placeholder)
        layout.addWidget(info)

        popout = CollapsibleSection("Pop-Out Window", expanded=False)
        self.popout_toggle_button = QPushButton("Enable Pop-Out Mode")
        self.popout_toggle_button.setCheckable(True)
        self.popout_toggle_button.clicked.connect(self.toggle_popout_mode)
        popout.add_widget(self.popout_toggle_button)

        self.popout_size_slider = self.make_slider(100, 1000, 500, self.update_popout_size)
        self.popout_size_label = QLabel("500px")
        popout.add_layout(self.slider_row("Size", self.popout_size_slider, self.popout_size_label))

        self.fade_out_button = QCheckBox("Fade out after 10 seconds")
        self.fade_out_button.clicked.connect(self.toggle_fade_out)
        popout.add_widget(self.fade_out_button)

        self.fade_out_slider = self.make_slider(0, 100, 10, self.update_fade_out_opacity)
        self.fade_out_label = QLabel("10%")
        popout.add_layout(self.slider_row("Faded opacity", self.fade_out_slider, self.fade_out_label))
        layout.addWidget(popout)

        behaviour = CollapsibleSection("Behaviour", expanded=False)
        self.auto_download_button = QCheckBox("Auto-download new images")
        self.auto_download_button.clicked.connect(self.toggle_auto_download)
        behaviour.add_widget(self.auto_download_button)

        self.media_enabled_button = QCheckBox("Enable GIFs && videos")
        self.media_enabled_button.setToolTip("Show animated GIFs and videos instead of skipping them")
        self.media_enabled_button.clicked.connect(self.toggle_media_options)
        behaviour.add_widget(self.media_enabled_button)

        self.media_autoplay_button = QCheckBox("Autoplay videos as soon as received")
        self.media_autoplay_button.clicked.connect(self.toggle_media_options)
        behaviour.add_widget(self.media_autoplay_button)

        self.media_mute_button = QCheckBox("Mute videos")
        self.media_mute_button.clicked.connect(self.toggle_media_options)
        behaviour.add_widget(self.media_mute_button)

        self.media_volume_slider = self.make_slider(0, 100, 50, self.update_media_volume)
        self.media_volume_label = QLabel("50")
        behaviour.add_layout(self.slider_row("Video volume", self.media_volume_slider, self.media_volume_label))

        self.polling_delay_slider = self.make_slider(10, 60, 10, self.update_polling_delay)
        self.polling_delay_label = QLabel("10s")
        self.polling_delay_widget = QWidget()
        polling_layout = self.slider_row("Poll delay", self.polling_delay_slider, self.polling_delay_label)
        polling_layout.setContentsMargins(0, 0, 0, 0)
        self.polling_delay_widget.setLayout(polling_layout)
        behaviour.add_widget(self.polling_delay_widget)

        self.notif_vol_slider = self.make_slider(0, 100, 30, self.update_notif_vol_timer)
        self.notif_vol_label = QLabel("30")
        behaviour.add_layout(self.slider_row("Notif. volume", self.notif_vol_slider, self.notif_vol_label))
        layout.addWidget(behaviour)

        appearance = CollapsibleSection("Appearance", expanded=False)
        self.theme_combo = NoScrollComboBox()
        self.theme_combo.addItems(list(THEMES.keys()))
        self.theme_combo.currentTextChanged.connect(self.apply_theme)
        appearance.add_widget(self.field_label("Theme"))
        appearance.add_widget(self.theme_combo)
        layout.addWidget(appearance)

        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setWidget(body)

        dock = QDockWidget("Properties", self)
        dock.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        dock.setWidget(scroll)
        dock.setMinimumWidth(300)
        self.addDockWidget(QtCore.Qt.RightDockWidgetArea, dock)
        self.resizeDocks([dock], [340], QtCore.Qt.Horizontal)

    def build_status_bar(self):
        self.status_label = QLabel("Idle")
        self.statusBar().addWidget(self.status_label)
        self.statusBar().setSizeGripEnabled(False)

    def build_tray(self, images_folder):
        self.tray_icon = QSystemTrayIcon(self)
        self.tray_icon.setIcon(QIcon(f'{images_folder}/WTPopOutIcon.png'))
        self.tray_icon.show()

        self.tray_menu = QMenu(self)
        self.tray_menu.addAction(QAction('Show', self, triggered=self.show))
        self.tray_menu.addAction(QAction('Exit', self, triggered=self.exit))
        self.tray_icon.setContextMenu(self.tray_menu)

    @staticmethod
    def field_label(text):
        label = QLabel(text)
        label.setObjectName("muted")
        return label

    @staticmethod
    def make_slider(minimum, maximum, value, slot):
        slider = NoScrollSlider(QtCore.Qt.Horizontal)
        slider.setMinimum(minimum)
        slider.setMaximum(maximum)
        slider.setValue(value)
        slider.valueChanged.connect(slot)
        return slider

    @staticmethod
    def slider_row(title, slider, value_label):
        value_label.setObjectName("value")
        wrapper = QVBoxLayout()
        wrapper.setSpacing(2)
        header = QHBoxLayout()
        header.addWidget(WalltakerApp.field_label(title))
        header.addStretch(1)
        header.addWidget(value_label)
        wrapper.addLayout(header)
        wrapper.addWidget(slider)
        return wrapper

    def apply_theme(self, name):
        if name not in THEMES:
            return
        self.theme_name = name
        self.link_color = THEMES[name]["link"]
        QtWidgets.QApplication.instance().setStyleSheet(build_stylesheet(THEMES[name]))
        if self.theme_combo.currentText() != name:
            self.theme_combo.blockSignals(True)
            self.theme_combo.setCurrentText(name)
            self.theme_combo.blockSignals(False)
        self.fit_play_button()
        self.save_settings()

    def set_play_button(self, playing):
        self.play_action.setText("Pause" if playing else "Play")
        self.play_action.setIcon(self.pause_icon if playing else self.play_icon)

    def fit_play_button(self):
        t = THEMES[self.theme_name]
        self.play_icon = toolbar_icon("play", t["text"], t["muted"])
        self.pause_icon = toolbar_icon("pause", t["text"], t["muted"])
        self.stop_icon = toolbar_icon("stop", t["text"], t["muted"])
        self.download_action.setIcon(toolbar_icon("download", t["text"], t["muted"]))
        self.popout_action.setIcon(toolbar_icon("popout", t["text"], t["muted"]))
        self.start_action.setIcon(self.stop_icon if self.active is not None and self.active.is_running else self.play_icon)
        button = self.toolbar.widgetForAction(self.play_action)
        if button is None:
            return
        button.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        button.setIconSize(QtCore.QSize(16, 16))
        # The toolbar doesn't regrow a button when its text changes, so reserve room for the longer label
        playing = self.play_action.text() == "Pause"
        widest = 0
        for state in (False, True):
            self.set_play_button(state)
            widest = max(widest, button.sizeHint().width())
        self.set_play_button(playing)
        button.setFixedWidth(widest)

    # ---- toasts / status -----------------------------------------------------

    def show_toast(self, message, success=True):
        t = THEMES[self.theme_name]
        self.toast_label.setStyleSheet(f"background: {t['ok'] if success else t['error']};")
        self.toast_label.setText(message)
        self.toast_label.setFixedWidth(min(420, max(160, self.image_label.width() - 24)))
        self.toast_label.adjustSize()
        self.position_toast()
        self.toast_label.show()
        self.toast_label.raise_()
        QTimer.singleShot(3000, self.toast_label.hide)

    def position_toast(self):
        self.toast_label.move(
            (self.image_label.width() - self.toast_label.width()) // 2,
            self.image_label.height() - self.toast_label.height() - 16,
        )

    def set_status(self, text):
        self.status_label.setText(text)

    # ---- profiles ------------------------------------------------------------

    def add_session(self, profile):
        session = LinkSession(profile, self.options, self.media_cache, slot=len(self.sessions))
        session.apply_media_options()
        session.view_changed.connect(self.on_session_view)
        session.info_changed.connect(self.on_session_info)
        session.status_changed.connect(self.on_session_status)
        session.response_changed.connect(self.on_session_response)
        session.playback_changed.connect(self.on_session_playback)
        session.run_state_changed.connect(self.on_session_run_state)
        session.content_arrived.connect(self.play_notification_sound)
        session.settings_changed.connect(self.save_settings)
        session.toast.connect(self.on_session_toast)
        self.sessions.append(session)
        return session

    def tab_text(self, session):
        return f"● {session.name}" if session.is_running else session.name

    def tab_index(self, session):
        for i in range(self.tab_bar.count()):
            if self.tab_bar.tabData(i) == session.profile.id:
                return i
        return -1

    def rebuild_tabs(self):
        self.tab_bar.blockSignals(True)
        while self.tab_bar.count():
            self.tab_bar.removeTab(0)
        for session in self.sessions:
            index = self.tab_bar.addTab(self.tab_text(session))
            self.tab_bar.setTabData(index, session.profile.id)
        if self.active in self.sessions:
            self.tab_bar.setCurrentIndex(self.tab_index(self.active))
        self.tab_bar.blockSignals(False)

    def refresh_tab(self, session):
        index = self.tab_index(session)
        if index >= 0:
            self.tab_bar.setTabText(index, self.tab_text(session))
            self.tab_bar.setTabToolTip(index, f"{session.name}: {session.status_text}")

    def on_tab_changed(self, index):
        profile_id = self.tab_bar.tabData(index)
        session = next((s for s in self.sessions if s.profile.id == profile_id), None)
        if session is not None:
            self.select_session(session)

    def on_tab_moved(self, *_):
        order = [self.tab_bar.tabData(i) for i in range(self.tab_bar.count())]
        self.sessions.sort(key=lambda s: order.index(s.profile.id))
        self.save_settings()

    def select_session(self, session):
        if session is self.active:
            return
        if self.active is not None:
            self.sync_active_from_widgets()
        self.active = session
        self.show_active()
        self.save_settings()

    def new_profile(self, *_):
        names = {s.name for s in self.sessions}
        n = len(self.sessions) + 1
        while f"Profile {n}" in names:
            n += 1
        self.sync_active_from_widgets()
        base = self.active.profile
        profile = Profile(name=f"Profile {n}", service=base.service, custom_host=base.custom_host, api_key=base.api_key)
        self.active = self.add_session(profile)
        self.rebuild_tabs()
        self.show_active()
        self.save_settings()
        self.link_id.setFocus()

    def delete_profile(self):
        if self.active is None:
            return
        if len(self.sessions) <= 1:
            self.show_toast("You need at least one profile.", success=False)
            return
        session = self.active
        answer = QtWidgets.QMessageBox.question(
            self, "Delete profile", f"Delete \"{session.name}\"? Its connection and pop-out will be closed.")
        if answer != QtWidgets.QMessageBox.Yes:
            return
        index = self.sessions.index(session)
        self.sessions.remove(session)
        session.shutdown()
        session.deleteLater()
        self.active = self.sessions[min(index, len(self.sessions) - 1)]
        self.rebuild_tabs()
        self.show_active()
        self.save_settings()

    def rename_profile(self):
        if self.active is None or self.loading:
            return
        name = self.profile_name.text().strip()
        if not name:
            self.profile_name.setText(self.active.name)
            return
        if name != self.active.name:
            self.active.set_name(name)
            self.refresh_tab(self.active)
            self.save_settings()

    def sync_active_from_widgets(self):
        if self.active is None or self.loading:
            return
        profile = self.active.profile
        profile.service = self.service_combo.currentData()
        profile.custom_host = self.custom_host.text().strip()
        profile.link_id = self.link_id.text().strip()
        profile.api_key = self.api_key.text()

    def show_active(self):
        """Loads the active profile into the panel and viewport; the other profiles keep running untouched."""
        session = self.active
        profile = session.profile
        self.loading = True
        self.profile_name.setText(profile.name)
        index = self.service_combo.findData(profile.service)
        self.service_combo.blockSignals(True)
        self.service_combo.setCurrentIndex(index if index >= 0 else self.service_combo.findData(DEFAULT_SERVICE))
        self.service_combo.blockSignals(False)
        self.custom_host.setText(profile.custom_host)
        self.link_id.setText(profile.link_id)
        self.api_key.setText(profile.api_key)
        self.polling_delay_slider.setValue(profile.polling_delay)
        self.popout_size_slider.setValue(profile.popout_size)
        self.fade_out_button.setChecked(profile.fade_out)
        self.fade_out_slider.setValue(profile.fade_opacity)
        self.polling_delay_label.setText(f"{profile.polling_delay}s")
        self.popout_size_label.setText(f"{profile.popout_size}px")
        self.fade_out_label.setText(f"{profile.fade_opacity}%")
        self.loading = False

        self.update_popout_controls(profile.popout_enabled)
        self.custom_widgets.setVisible(profile.service in (CUSTOM_SERVICE, CUSTOM_WEBSOCKET_SERVICE))
        self.update_polling_visibility()
        self.delete_profile_button.setEnabled(len(self.sessions) > 1)
        self.refresh_run_state()
        self.set_status(session.status_text)
        self.display_user_info(session)
        self.show_sent_response(session)
        self.apply_playback(session, from_switch=True)
        self.tab_bar.blockSignals(True)
        self.tab_bar.setCurrentIndex(self.tab_index(session))
        self.tab_bar.blockSignals(False)
        if session.current_pixmap is None:
            self.image_label.clear()
            self.image_label.setText(PLACEHOLDER_TEXT)
        else:
            self.render_viewport_pixmap()

    def refresh_run_state(self):
        running = self.active.is_running
        self.start_action.setText("Stop" if running else "Start")
        self.start_action.setIcon(self.stop_icon if running else self.play_icon)
        self.start_action.setToolTip("Disconnect this profile" if running else "Connect to this profile's link")
        for widget in (self.link_id, self.api_key, self.service_combo, self.custom_widgets):
            widget.setEnabled(not running)

    def toggle_connection(self, *_):
        session = self.active
        if session.is_running:
            session.stop()
            return
        self.sync_active_from_widgets()
        error = session.start()
        if error:
            self.show_toast(error, success=False)
            return
        self.save_settings()

    # ---- session signals -----------------------------------------------------

    def on_session_view(self, session):
        if session is self.active:
            self.render_viewport_pixmap()

    def on_session_info(self, session):
        if session is self.active:
            self.display_user_info(session)

    def on_session_status(self, session):
        self.refresh_tab(session)
        if session is self.active:
            self.set_status(session.status_text)

    def on_session_response(self, session):
        if session is self.active:
            self.show_sent_response(session)

    def on_session_playback(self, session):
        if session is self.active:
            self.apply_playback(session)

    def on_session_run_state(self, session):
        self.refresh_tab(session)
        if session is self.active:
            self.refresh_run_state()

    def on_session_toast(self, session, message, success):
        if session is not self.active:
            message = f"[{session.name}] {message}"
        self.show_toast(message, success)

    def apply_playback(self, session, from_switch=False):
        state = session.playback_state
        self.play_action.setEnabled(session.player.is_active)
        self.set_play_button(state == "playing")
        if state == "playing" and not from_switch:
            self.playback_indicator.show_mode("playing", flash_ms=800)
        elif state in ("paused", "ended"):
            self.playback_indicator.show_mode(state)
        else:
            self.playback_indicator.hide()
        self.position_indicator()

    def position_indicator(self):
        size = self.playback_indicator.size()
        self.playback_indicator.move((self.image_label.width() - size.width()) // 2,
                                     (self.image_label.height() - size.height()) // 2)

    def toggle_video_playback(self, *_):
        if self.active is not None:
            self.active.toggle_playback()

    # ---- pop-out / behaviour controls ----------------------------------------

    def update_popout_controls(self, enabled):
        self.popout_toggle_button.setChecked(enabled)
        self.popout_action.setChecked(enabled)
        self.popout_toggle_button.setText("Disable Pop-Out Mode" if enabled else "Enable Pop-Out Mode")

    def toggle_popout_mode(self, enabled):
        self.update_popout_controls(enabled)
        self.active.set_popout_enabled(enabled)

    def update_popout_size(self, value):
        self.popout_size_label.setText(f"{value}px")
        if self.loading:
            return
        self.active.profile.popout_size = value
        self._size_target = self.active
        self.popout_size_timer.start(self.popout_delay)
        self.save_settings()

    def update_popout_size_timer(self):
        if self._size_target in self.sessions:
            self._size_target.apply_popout_size()

    def update_fade_out_opacity(self, value):
        self.fade_out_label.setText(f"{value}%")
        if self.loading:
            return
        self.active.set_fade_opacity(value)
        self.save_settings()

    def toggle_fade_out(self, *_):
        self.active.set_fade_out(self.fade_out_button.isChecked())
        self.save_settings()

    def update_polling_delay(self, value):
        self.polling_delay_label.setText(f"{value}s")
        if self.loading:
            return
        self.active.profile.polling_delay = value
        self.save_settings()

    def toggle_auto_download(self):
        self.options.auto_download = self.auto_download_button.isChecked()
        self.save_settings()

    def toggle_media_options(self, *_):
        self.apply_media_options()
        self.save_settings()

    def apply_media_options(self):
        options = self.options
        options.media_enabled = self.media_enabled_button.isChecked()
        options.media_autoplay = self.media_autoplay_button.isChecked()
        options.media_mute = self.media_mute_button.isChecked()
        options.media_volume = self.media_volume_slider.value()
        self.media_autoplay_button.setEnabled(options.media_enabled)
        self.media_mute_button.setEnabled(options.media_enabled)
        self.media_volume_slider.setEnabled(options.media_enabled)
        for session in self.sessions:
            session.apply_media_options()

    def update_media_volume(self, value):
        self.media_volume_label.setText(str(value))
        self.apply_media_options()
        self.save_settings()

    def update_notif_vol_timer(self, *_):
        self.notif_vol_label.setText(f"{self.notif_vol_slider.value()}")
        self.save_settings()

    def play_notification_sound(self, *_):
        current_dir = pathlib.Path(__file__).parent
        try:
            if not self.audio_ready:
                ensure_mixer()
                pygame.mixer.music.load(str(current_dir / 'sounds' / 'notif.mp3'))
                self.audio_ready = True
            pygame.mixer.music.set_volume(self.notif_vol_slider.value() / 100)
            pygame.mixer.music.play()
        except pygame.error as e:
            self.show_toast(f"Notification sound unavailable: {e}", success=False)

    def on_service_changed(self, *_):
        self.custom_widgets.setVisible(
            self.service_combo.currentData() in (CUSTOM_SERVICE, CUSTOM_WEBSOCKET_SERVICE)
        )
        self.update_polling_visibility()
        self.save_settings()

    def update_polling_visibility(self, *_):
        key = self.service_combo.currentData()
        realtime = (
            key == CUSTOM_WEBSOCKET_SERVICE
            or (key != CUSTOM_SERVICE and get_service(key).realtime)
        )
        self.polling_delay_widget.setVisible(not realtime)

    # ---- actions -------------------------------------------------------------

    def download_image(self):
        self.active.download_image()

    def display_user_info(self, session):
        for i in reversed(range(self.user_info_layout.count())):
            widget = self.user_info_layout.itemAt(i).widget()
            if widget is not None:
                widget.deleteLater()

        def add(text, link=False, muted=False):
            label = QLabel(text)
            label.setWordWrap(True)
            if muted:
                label.setObjectName("muted")
            if link:
                label.setOpenExternalLinks(True)
            self.user_info_layout.addWidget(label)

        user_data = session.user_info
        if user_data is None:
            add("Nothing yet.", muted=True)
            return

        style = f"color: {self.link_color};"
        add(f"Set by <a href='{session.user_account_link}' style='{style}'>{session.username}</a>, "
            f"they've set {user_data['set_count']} link(s)", link=True)
        add(f"{user_data['username']} {'is' if user_data['online'] else 'is not'} online")

        if 'friend' in user_data:
            add(f"{user_data['username']} {'is your' if user_data['friend'] else 'is not your'} friend!")
        else:
            add("Your API key was incorrect! Please restart and input a correct API key for this to work.")

        if session.image_link:
            add(f"<a href='{session.image_link}' style='{style}'>Image link</a>", link=True)

    def show_sent_response(self, session):
        response_type, text = session.response
        if not response_type and not text:
            self.sent_response_label.hide()
            return
        emoji = EMOJI_FOR_RESPONSE.get(response_type)
        self.sent_response_label.setText(f"Sent: {emoji or ''} {text or ''}".replace("  ", " ").strip())
        self.sent_response_label.show()

    def on_came_clicked(self):
        if not self.active.username:
            self.show_toast("No setter to send this to yet!", success=False)
            return
        dialog = CameDialog(self, self.active.username, self.windowIcon())
        if dialog.exec_() == QtWidgets.QDialog.Accepted:
            self.send_reply("💦", dialog.message())

    def on_send_clicked(self):
        self.send_reply(self.response_type_combo.currentText(), self.custom_response_entry.text())

    def send_reply(self, response_type, text):
        self.sync_active_from_widgets()
        if self.active.send_response(response_type, text):
            self.custom_response_entry.clear()

    # ---- rendering -----------------------------------------------------------

    def render_viewport_pixmap(self, smooth=True):
        pixmap = self.active.current_pixmap if self.active is not None else None
        if pixmap is None:
            return
        size = self.image_label.size() - QtCore.QSize(8, 8)
        mode = QtCore.Qt.SmoothTransformation if smooth else QtCore.Qt.FastTransformation
        self.image_label.setPixmap(pixmap.scaled(size, QtCore.Qt.KeepAspectRatio, mode))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.layout_edge_grips()
        self.render_viewport_pixmap(smooth=False)
        self.smooth_render_timer.start(150)
        if self.toast_label.isVisible():
            self.position_toast()
        self.position_indicator()

    def changeEvent(self, event):
        if event.type() == QtCore.QEvent.WindowStateChange:
            self.title_bar.sync_state()
            self.layout_edge_grips()
        super().changeEvent(event)

    def layout_edge_grips(self):
        m = EdgeGrip.SIZE
        w, h = self.width(), self.height()
        rects = {
            "left": (0, m, m, h - 2 * m), "right": (w - m, m, m, h - 2 * m),
            "top": (m, 0, w - 2 * m, m), "bottom": (m, h - m, w - 2 * m, m),
            "topleft": (0, 0, m, m), "topright": (w - m, 0, m, m),
            "bottomleft": (0, h - m, m, m), "bottomright": (w - m, h - m, m, m),
        }
        maximized = self.isMaximized()
        for name, grip in self.edge_grips.items():
            grip.setGeometry(*rects[name])
            grip.setVisible(not maximized)
            grip.raise_()

    # ---- persistence ---------------------------------------------------------

    def save_settings(self, *_):
        if not self.loading:
            self.save_timer.start(400)

    def flush_settings(self):
        if self.save_timer.isActive():
            self.save_timer.stop()
            self.write_settings()

    def write_settings(self):
        self.sync_active_from_widgets()
        self.settings_manager.save_settings({
            "notif_vol": self.notif_vol_slider.value(),
            "auto_download": self.auto_download_button.isChecked(),
            "media_enabled": self.media_enabled_button.isChecked(),
            "media_autoplay": self.media_autoplay_button.isChecked(),
            "media_mute": self.media_mute_button.isChecked(),
            "media_volume": self.media_volume_slider.value(),
            "theme": self.theme_name,
            "active_profile": self.active.profile.id if self.active is not None else "",
        }, [s.profile for s in self.sessions])

    def load_settings(self):
        settings = self.settings_manager.load_settings()
        self.loading = True
        self.notif_vol_slider.setValue(settings["notif_vol"])
        self.auto_download_button.setChecked(settings["auto_download"])
        self.media_enabled_button.setChecked(settings["media_enabled"])
        self.media_autoplay_button.setChecked(settings["media_autoplay"])
        self.media_mute_button.setChecked(settings["media_mute"])
        self.media_volume_slider.setValue(settings["media_volume"])
        self.media_volume_label.setText(str(self.media_volume_slider.value()))
        self.notif_vol_label.setText(f"{self.notif_vol_slider.value()}")
        self.options.auto_download = self.auto_download_button.isChecked()
        self.apply_theme(settings["theme"])
        self.loading = False

        for profile in settings["profiles"]:
            self.add_session(profile)
        self.apply_media_options()
        self.active = next((s for s in self.sessions if s.profile.id == settings["active_profile"]), self.sessions[0])
        self.rebuild_tabs()
        self.show_active()

    # ---- lifecycle -----------------------------------------------------------

    def closeEvent(self, event):
        if any(s.is_running for s in self.sessions):
            event.ignore()
            self.hide()
            self.tray_icon.showMessage('Walltaker', 'Running in background')
        else:
            self.flush_settings()
            self.shutdown_sessions()
            event.accept()

    def shutdown_sessions(self):
        for session in self.sessions:
            session.shutdown()

    def exit(self):
        self.flush_settings()
        self.shutdown_sessions()
        self.media_cache.cleanup()
        self.tray_icon.showMessage('Walltaker', 'Closing...')
        self.close()
