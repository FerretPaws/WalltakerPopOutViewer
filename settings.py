import shelve
import uuid
from dataclasses import dataclass, fields, asdict

from services import DEFAULT_SERVICE, CUSTOM_SERVICE, CUSTOM_WEBSOCKET_SERVICE

GLOBAL_DEFAULTS = {
    "notif_vol": 30,
    "auto_download": False,
    "media_enabled": False,
    "media_autoplay": True,
    "media_mute": False,
    "media_volume": 50,
    "theme": "Dark",
    "active_profile": "",
}


@dataclass
class Profile:
    """Everything that belongs to one link: its connection details and its own pop-out window."""
    id: str = ""
    name: str = "Profile 1"
    service: str = DEFAULT_SERVICE
    custom_host: str = ""
    link_id: str = ""
    api_key: str = ""
    polling_delay: int = 10
    popout_enabled: bool = False
    popout_size: int = 500
    fade_out: bool = False
    fade_opacity: int = 10
    popout_pos: list = None

    def __post_init__(self):
        if not self.id:
            self.id = uuid.uuid4().hex
        self.polling_delay = max(10, min(60, int(self.polling_delay or 10)))
        self.popout_size = max(100, min(1000, int(self.popout_size or 500)))
        self.fade_opacity = max(0, min(100, int(self.fade_opacity)))

    @classmethod
    def from_dict(cls, data):
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})

    def to_dict(self):
        return asdict(self)


class SettingsManager:
    def __init__(self):
        self.settings_file = "walltaker_settings"

    def save_settings(self, global_values, profiles):
        with shelve.open(self.settings_file) as settings:
            for key in GLOBAL_DEFAULTS:
                if key in global_values:
                    settings[key] = global_values[key]
            settings["profiles"] = [p.to_dict() for p in profiles]

    def load_settings(self):
        with shelve.open(self.settings_file) as settings:
            values = {key: settings.get(key, default) for key, default in GLOBAL_DEFAULTS.items()}
            stored = settings.get("profiles")
            if stored:
                profiles = [Profile.from_dict(p) for p in stored]
            else:
                profiles = [self._legacy_profile(settings)]
        values["profiles"] = profiles
        return values

    @staticmethod
    def _legacy_profile(settings):
        """Builds the first profile from the single-link settings written by earlier versions."""
        service = settings.get("service", DEFAULT_SERVICE)
        if service == CUSTOM_SERVICE and settings.get("custom_realtime", True):
            service = CUSTOM_WEBSOCKET_SERVICE
        return Profile(
            name="Default",
            service=service,
            custom_host=settings.get("custom_host", ""),
            link_id=settings.get("link_id", ""),
            api_key=settings.get("api_key", ""),
            polling_delay=settings.get("polling_delay", 10),
            popout_size=settings.get("popout_size", 500),
            fade_out=settings.get("fade_out", False),
            fade_opacity=settings.get("fade_out_number", 10),
        )
