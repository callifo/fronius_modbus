"""Reading a DeviceInfo, on every Home Assistant the tests run against.

Up to 2026.10 a DeviceInfo is a TypedDict. From 2026.11 it is a dataclass,
and from 2026.12 Home Assistant reports reading it like a dict, which stops
working in 2027.12.
"""

from homeassistant.helpers.device_registry import DeviceInfo


def device_info_field(info: DeviceInfo, field: str) -> object:
    """The value of one field the integration set."""
    if isinstance(info, dict):
        return info[field]
    return getattr(info, field)
