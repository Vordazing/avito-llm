from .base import Anchor, Field
from .ios_version_iphone import IOS_VERSION
from .imei_iphone import IMEI
from .mac_router import MAC
from .model_number_iphone import MODEL_NUMBER
from .serial_router import ROUTER_SERIAL
from .serial_iphone import SERIAL

FIELDS: dict[str, Field] = {f.key: f for f in (SERIAL, MODEL_NUMBER, IOS_VERSION, IMEI, MAC, ROUTER_SERIAL)}

ANCHORS: tuple[Anchor, ...] = (
    Anchor("device_name", ("имя устройства",), 0),
    Anchor("ios", IOS_VERSION.labels, 1),
    Anchor("model_name", ("название модели",), 2),
    Anchor("model", MODEL_NUMBER.labels, 3),
    Anchor("sn", SERIAL.labels, 4),
    Anchor("imei", IMEI.labels, 5),
    Anchor("mac", MAC.labels, None),
    Anchor(ROUTER_SERIAL.key, ROUTER_SERIAL.labels, None),
)
