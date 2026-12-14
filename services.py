from dataclasses import dataclass

CLIENT_NAME = "WTPopOutViewer/1.0.7"


@dataclass(frozen=True)
class Service:
    key: str
    label: str
    host: str
    realtime: bool

    @property
    def base_url(self):
        return f"https://{self.host}"

    @property
    def cable_url(self):
        return f"wss://{self.host}/cable"


SERVICES = {
    "walltaker": Service("walltaker", "Walltaker (www.walltaker.com)", "www.walltaker.com", realtime=True),
}
DEFAULT_SERVICE = "walltaker"
CUSTOM_SERVICE = "custom"
CUSTOM_WEBSOCKET_SERVICE = "custom_websocket"


def normalize_host(text):
    text = (text or "").strip()
    if "://" in text:
        text = text.split("://", 1)[1]
    return text.split("/", 1)[0].strip()


def get_service(key, custom_host=""):
    if key in (CUSTOM_SERVICE, CUSTOM_WEBSOCKET_SERVICE):
        host = normalize_host(custom_host)
        if host:
            realtime = key == CUSTOM_WEBSOCKET_SERVICE
            return Service(key, f"Custom ({host})", host, realtime=realtime)
    return SERVICES.get(key, SERVICES[DEFAULT_SERVICE])
