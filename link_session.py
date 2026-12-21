import datetime
import gc
import json
import os
import ssl
import threading
from dataclasses import dataclass
from io import BytesIO
from urllib.parse import urlparse

import requests
import truststore
from PIL import Image
from PyQt5 import QtCore
from PyQt5.QtCore import QObject, QPoint
from PyQt5.QtGui import QImage, QMovie, QPixmap

from image_popout import ImagePopOut
from media import VideoPlayer, media_kind
from services import CLIENT_NAME, CUSTOM_SERVICE, CUSTOM_WEBSOCKET_SERVICE, get_service

try:
    import websocket
except ImportError:
    websocket = None

UNSUPPORTED_MESSAGE = "GIF/video received. Enable GIFs & videos under Behaviour to view it. Keeping the previous image."
MAX_IMAGE_EDGE = 3840
FADE_DELAY_MS = 10000
RESPONSE_TYPES = {"😍": "horny", "💦": "came", "🤮": "disgust", "👍": "ok"}

_download_lock = threading.Lock()


@dataclass
class SharedOptions:
    """Behaviour settings that apply to every profile."""
    media_enabled: bool = False
    media_autoplay: bool = True
    media_mute: bool = False
    media_volume: int = 50
    auto_download: bool = False


def ImageQt(image):
    image = image.convert("RGBA")
    data = image.tobytes("raw", "RGBA")
    qimage = QImage(data, image.width, image.height, image.width * 4, QImage.Format_RGBA8888)
    return qimage.copy()


def decode_pixmap(content):
    with Image.open(BytesIO(content)) as image:
        if max(image.size) > MAX_IMAGE_EDGE:
            image.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.LANCZOS)
        return QPixmap.fromImage(ImageQt(image))


class LinkSession(QObject):
    """One link: its connection, current media, playback and its own pop-out window.

    Sessions keep running whether or not they are the one shown in the main window, so every pop-out stays live.
    """

    view_changed = QtCore.pyqtSignal(object)
    info_changed = QtCore.pyqtSignal(object)
    status_changed = QtCore.pyqtSignal(object)
    response_changed = QtCore.pyqtSignal(object)
    playback_changed = QtCore.pyqtSignal(object)
    run_state_changed = QtCore.pyqtSignal(object)
    content_arrived = QtCore.pyqtSignal(object)
    settings_changed = QtCore.pyqtSignal()
    toast = QtCore.pyqtSignal(object, str, bool)

    # Worker threads emit these; the connections are queued onto the UI thread
    _image_ready = QtCore.pyqtSignal(QPixmap)
    _media_ready = QtCore.pyqtSignal(str, str)
    _user_info = QtCore.pyqtSignal(dict)
    _status = QtCore.pyqtSignal(str)
    _response = QtCore.pyqtSignal(object, object)
    _toast = QtCore.pyqtSignal(str, bool)

    def __init__(self, profile, options, media_cache, slot=0):
        super().__init__()
        self.profile = profile
        self.options = options
        self.media_cache = media_cache
        self.slot = slot

        self.is_running = False
        self.ws = None
        self._stop = None
        self.status_text = "Idle"
        self.username = None
        self.user_account_link = None
        self.user_info = None
        self.numeric_link_id = None
        self.image_link = None
        self.image_backup_link = None
        self.response = (None, None)
        self.current_pixmap = None
        self.movie = None
        self.media_path = None
        self.playback_state = "stopped"
        self._popout_placed = False
        self._shut_down = False
        self.popout = ImagePopOut()
        self.popout.setToolTip(profile.name)
        self.popout.moved_by_user.connect(self._on_popout_moved)
        self.apply_popout_size()

        self.player = VideoPlayer(self)
        self.player.frame_ready.connect(self._on_video_frame)
        self.player.error.connect(self._on_player_error)
        self.player.state_changed.connect(self._on_playback_state)

        self.fade_timer = QtCore.QTimer(self)
        self.fade_timer.setSingleShot(True)
        self.fade_timer.timeout.connect(self._fade_out_popout)

        self._image_ready.connect(self._on_image)
        self._media_ready.connect(self._on_media)
        self._user_info.connect(self._on_user_info)
        self._status.connect(self._on_status)
        self._response.connect(self._on_response)
        self._toast.connect(self._on_toast)

    # ---- identity / settings -------------------------------------------------

    @property
    def name(self):
        return self.profile.name

    def set_name(self, name):
        self.profile.name = name
        self.popout.setToolTip(name)

    @property
    def service(self):
        return get_service(self.profile.service, self.profile.custom_host)

    def show_toast(self, message, success=True):
        self._toast.emit(message, success)

    def set_status(self, text):
        self._status.emit(text)

    def _on_toast(self, message, success):
        self.toast.emit(self, message, success)

    def _on_status(self, text):
        self.status_text = text
        self.status_changed.emit(self)

    # ---- pop-out -------------------------------------------------------------

    def set_popout_enabled(self, enabled):
        self.profile.popout_enabled = enabled
        self.sync_popout()
        self.settings_changed.emit()

    def sync_popout(self):
        want = self.profile.popout_enabled and self.current_pixmap is not None
        if want and not self.popout.isVisible():
            if not self._popout_placed:
                offset = 40 * (self.slot % 8)
                self.popout.place(self.profile.popout_pos, QPoint(60 + offset, 60 + offset))
                self._popout_placed = True
            self.popout.update_image(self.current_pixmap)
            self.popout.show()
            self.restart_fade()
        elif not want and self.popout.isVisible():
            self.popout.hide()

    def apply_popout_size(self):
        self.popout.max_width = self.popout.max_height = self.profile.popout_size
        if self.popout.isVisible() and self.current_pixmap is not None:
            self.popout.update_image(self.current_pixmap)

    def _on_popout_moved(self, pos):
        self.profile.popout_pos = [pos.x(), pos.y()]
        self.settings_changed.emit()

    def restart_fade(self):
        self.fade_timer.stop()
        self.popout.setWindowOpacity(1.0)
        if self.profile.fade_out:
            self.fade_timer.start(FADE_DELAY_MS)

    def set_fade_out(self, enabled):
        self.profile.fade_out = enabled
        self.restart_fade()

    def set_fade_opacity(self, percent):
        self.profile.fade_opacity = percent
        if self.profile.fade_out and self.popout.isVisible():
            self.popout.setWindowOpacity(percent / 100)

    def _fade_out_popout(self):
        if self.popout.isVisible():
            self.popout.setWindowOpacity(self.profile.fade_opacity / 100)

    # ---- media ---------------------------------------------------------------

    def apply_media_options(self):
        self.player.set_muted(self.options.media_mute)
        self.player.set_volume(self.options.media_volume)

    def _push_pixmap(self, pixmap):
        self.current_pixmap = pixmap
        if self.popout.isVisible():
            self.popout.update_image(pixmap)
        self.sync_popout()
        self.view_changed.emit(self)

    def _on_image(self, pixmap):
        self.stop_media()
        self._push_pixmap(pixmap)
        gc.collect()
        self._announce("image")

    def _announce(self, noun):
        self.set_status(f"Showing {noun} from {self.username}" if self.username else f"{noun.capitalize()} loaded")
        self.restart_fade()
        self.content_arrived.emit(self)

    def stop_media(self):
        if self.movie is not None:
            self.movie.stop()
            self.movie.deleteLater()
            self.movie = None
        self.player.stop()
        if self.media_path:
            self.media_cache.discard(self.media_path)
            self.media_path = None

    def _on_media(self, kind, path):
        self.stop_media()
        if not self.options.media_enabled:
            self.media_cache.discard(path)
            return
        self.media_path = path
        if kind == "gif":
            with open(path, "rb") as f:
                data = QtCore.QByteArray(f.read())
            buffer = QtCore.QBuffer(self)
            buffer.setData(data)
            buffer.open(QtCore.QIODevice.ReadOnly)
            self.movie = QMovie(buffer, QtCore.QByteArray(), self)
            buffer.setParent(self.movie)
            self.movie.setCacheMode(QMovie.CacheNone)
            self.movie.frameChanged.connect(self._on_gif_frame)
            self.movie.finished.connect(self.movie.start)
            self.movie.start()
        else:
            self.player.load(path, self.options.media_autoplay, self.options.media_mute)
        self._announce("media")

    def _on_gif_frame(self, *_):
        if self.movie is not None:
            self._show_frame(self.movie.currentPixmap())

    def _on_video_frame(self, image):
        if self.player.is_active:
            self._show_frame(QPixmap.fromImage(image))

    def _show_frame(self, pixmap):
        if not pixmap.isNull():
            self._push_pixmap(pixmap)

    def _on_player_error(self, message):
        self.show_toast(message, success=False)

    def _on_playback_state(self, state):
        self.playback_state = state
        self.playback_changed.emit(self)

    def toggle_playback(self):
        if not self.player.is_active:
            return
        if self.player.is_playing:
            self.player.pause()
        else:
            self.player.play()

    # ---- connection ----------------------------------------------------------

    def validate(self):
        profile = self.profile
        if not profile.link_id.strip():
            return "Please enter a Link ID!"
        service = self.service
        if profile.service in (CUSTOM_SERVICE, CUSTOM_WEBSOCKET_SERVICE) and service.key not in (CUSTOM_SERVICE, CUSTOM_WEBSOCKET_SERVICE):
            return "Enter a host for the custom service!"
        if service.realtime and websocket is None:
            return "The 'websocket-client' package is required for this service (pip install websocket-client)."
        return None

    def start(self):
        """Starts listening to the link. Returns an error message, or None when started."""
        error = self.validate()
        if error:
            return error
        service = self.service
        link_id = self.profile.link_id.strip()
        api_key = self.profile.api_key

        self.username = None
        self.numeric_link_id = None
        self.user_account_link = None
        self.user_info = None
        self.info_changed.emit(self)

        self._stop = stop = threading.Event()
        self.is_running = True
        if service.realtime:
            self.set_status(f"Connecting to link {link_id}")
            target, args = self._stream_data, (service, link_id, api_key, stop)
        else:
            self.set_status(f"Polling link {link_id}")
            target, args = self._poll_data, (service, link_id, api_key, stop)
        threading.Thread(target=target, args=args, daemon=True).start()
        self.run_state_changed.emit(self)
        return None

    def stop(self):
        if not self.is_running:
            return
        self.is_running = False
        self._stop.set()
        ws, self.ws = self.ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        self.set_status("Stopped")
        self.run_state_changed.emit(self)

    def shutdown(self):
        if self._shut_down:
            return
        self._shut_down = True
        self.stop()
        self.stop_media()
        self.fade_timer.stop()
        self.popout.close()
        self.popout.deleteLater()

    def fetch_media(self, url, backup_url=None):
        headers = {"User-Agent": CLIENT_NAME}
        response = requests.get(url, headers=headers, timeout=30)
        if response.status_code != 200 and backup_url:
            response = requests.get(backup_url, headers=headers, timeout=30)
        return response

    def deliver_media(self, url, backup_url, stop):
        """Fetches the post on a worker thread and hands it to the UI thread. Returns False if skipped."""
        kind = media_kind(url)
        if kind == "image":
            response = self.fetch_media(url, backup_url)
            response.raise_for_status()
            pixmap = decode_pixmap(response.content)
            del response
            if stop.is_set():
                return False
            self._image_ready.emit(pixmap)
            return True
        if not self.options.media_enabled:
            self.show_toast(UNSUPPORTED_MESSAGE, success=False)
            return False
        path = self.media_cache.download(url, backup_url, {"User-Agent": CLIENT_NAME})
        if stop.is_set():
            return False
        self._media_ready.emit(kind, path)
        return True

    def download_image(self, url=None, backup_url=None):
        if url is None:
            url, backup_url = self.image_link, self.image_backup_link
        if not url:
            self.show_toast("No image link!", success=False)
            return
        response = self.fetch_media(url, backup_url)
        if response.status_code != 200:
            self.show_toast("Download Failed!", success=False)
            return
        extension = ".png"
        if media_kind(url) != "image":
            extension = os.path.splitext(urlparse(url).path)[1].lower()
        with _download_lock:
            downloads_folder = "downloads"
            os.makedirs(downloads_folder, exist_ok=True)
            existing = [f for f in os.listdir(downloads_folder) if f.startswith("img_")]
            timestamp = datetime.datetime.now().strftime("%Y-%m-%d")
            image_path = os.path.join(downloads_folder, f"img_{len(existing) + 1} {timestamp}{extension}")
            with open(image_path, "wb") as f:
                f.write(response.content)
        self.show_toast("Image downloaded!", success=True)

    def _after_delivery(self, delivered, url, backup_url):
        if delivered and self.options.auto_download:
            self.download_image(url, backup_url)

    # ---- replies -------------------------------------------------------------

    def send_response(self, response_type, custom_response):
        profile = self.profile
        if not profile.link_id or not profile.api_key:
            self.show_toast("Link ID and API key are required!", success=False)
            return False

        actual_type = RESPONSE_TYPES.get(response_type, "ok")
        service = self.service
        link_id = profile.link_id
        if service.realtime:
            link_id = self.numeric_link_id or link_id

        url = f"{service.base_url}/api/links/{link_id}/response.json"
        payload = {
            "api_key": profile.api_key,
            "type": actual_type,
            "text": custom_response if custom_response else response_type,
        }
        headers = {"User-Agent": CLIENT_NAME if service.realtime else "WTPopOutViewer"}
        try:
            if service.realtime:
                response = requests.post(url, json=payload, headers=headers, timeout=30)
            else:
                response = requests.post(url, data=payload, headers=headers)
            response.raise_for_status()
            self.show_toast("Response sent!", success=True)
            self._response.emit(actual_type, payload["text"])
            return True
        except requests.exceptions.RequestException as req_err:
            self.show_toast(f"Request error: {req_err}", success=False)
        except Exception as e:
            self.show_toast(f"Unexpected error: {e}", success=False)
        return False

    def _on_response(self, response_type, text):
        self.response = (response_type, text)
        self.response_changed.emit(self)

    def _on_user_info(self, data):
        self.user_info = data
        self.info_changed.emit(self)

    def fetch_user_info(self, username, service, api_key):
        if not api_key:
            return
        url = f"{service.base_url}/api/users/{username}.json?api_key={api_key}"
        try:
            response = requests.get(url, headers={"User-Agent": "WTPopOutViewer"})
            response.raise_for_status()
            user_data = response.json()
            self.username = user_data["username"]
            self.user_account_link = f"{service.base_url}/users/{self.username}"
            self._user_info.emit(user_data)
        except Exception as e:
            self.show_toast("Error fetching user info: " + str(e), success=False)

    # ---- worker threads ------------------------------------------------------

    def _poll_data(self, service, link_id, api_key, stop):
        last_post_url = None
        while not stop.is_set():
            url = f"{service.base_url}/links/{link_id}.json"
            try:
                response = requests.get(url, headers={"User-Agent": "WTPopOutViewer"})
                response.raise_for_status()
                data = response.json()

                if data["post_url"] != last_post_url and not stop.is_set():
                    post_url = data["post_url"]
                    backup_url = data.get("post_url_backup")
                    self.image_link, self.image_backup_link = post_url, backup_url
                    last_post_url = post_url
                    self.fetch_user_info(data["set_by"], service, api_key)
                    self._after_delivery(self.deliver_media(post_url, backup_url, stop), post_url, backup_url)
            except Exception as e:
                self.show_toast(f"Polling failed: {e}", success=False)

            stop.wait(self.profile.polling_delay)

    def _stream_data(self, service, link_id, api_key, stop):
        tls_context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        identifier = json.dumps({
            "channel": "LinkChannel",
            "link_id": int(link_id) if link_id.isdigit() else link_id,
            "client": CLIENT_NAME,
        })
        state = {"last_post_url": None, "last_error": None}

        def send_command(ws, command, data=None):
            frame = {"command": command, "identifier": identifier}
            if data is not None:
                frame["data"] = json.dumps(data)
            ws.send(json.dumps(frame))

        def on_open(ws):
            if stop.is_set():
                ws.close()
                return
            self.set_status(f"Connected, waiting for link {link_id}")

        def on_message(ws, raw):
            if stop.is_set():
                ws.close()
                return
            try:
                envelope = json.loads(raw)
                kind = envelope.get("type")
                if kind == "welcome":
                    send_command(ws, "subscribe")
                    return
                if kind == "reject_subscription":
                    self.show_toast("Walltaker rejected the subscription.", success=False)
                    return
                if kind == "disconnect":
                    ws.close()
                    return
                message = envelope.get("message")
                if not isinstance(message, dict):
                    return
                if message.get("type") == "user":
                    self._handle_stream_user(service, message)
                else:
                    self._handle_stream_link(ws, message, state, send_command, api_key, stop)
            except Exception as e:
                self.show_toast(f"Stream error: {e}", success=False)

        def on_error(ws, error):
            if not stop.is_set():
                self.show_toast(f"Connection error: {error}", success=False)

        while not stop.is_set():
            app = websocket.WebSocketApp(
                service.cable_url,
                header=[f"User-Agent: {CLIENT_NAME}"],
                subprotocols=["actioncable-v1-json"],
                on_open=on_open,
                on_message=on_message,
                on_error=on_error,
            )
            if stop.is_set():
                return
            self.ws = app
            app.run_forever(
                ping_interval=30,
                ping_timeout=10,
                sslopt={"context": tls_context},
            )

            if stop.is_set():
                return
            self.set_status("Disconnected, reconnecting…")
            if stop.wait(5):
                return

    def _handle_stream_link(self, ws, link, state, send_command, api_key, stop):
        if not link.get("success", True):
            why = link.get("why", "Unknown error")
            if why != state["last_error"]:
                state["last_error"] = why
                self.show_toast(why, success=False)
            return
        state["last_error"] = None

        self.numeric_link_id = link.get("id", self.numeric_link_id)
        self._response.emit(link.get("response_type"), link.get("response_text"))
        post_url = link.get("post_url")
        if not post_url or post_url == state["last_post_url"]:
            return

        backup_url = link.get("post_url_backup")
        self.image_link, self.image_backup_link = post_url, backup_url

        set_by = link.get("set_by")
        if set_by:
            send_command(ws, "message", {"action": "watch_user", "username": set_by, "api_key": api_key})

        delivered = self.deliver_media(post_url, backup_url, stop)
        state["last_post_url"] = post_url
        self._after_delivery(delivered, post_url, backup_url)

    def _handle_stream_user(self, service, message):
        user = message.get("user")
        if not message.get("success") or not isinstance(user, dict):
            return
        self.username = user.get("username")
        self.user_account_link = f"{service.base_url}/users/{self.username}"
        self._user_info.emit({
            "username": self.username,
            "set_count": user.get("set_count", 0),
            "online": user.get("online", False),
            **({"friend": user["friend"]} if "friend" in user else {}),
        })
