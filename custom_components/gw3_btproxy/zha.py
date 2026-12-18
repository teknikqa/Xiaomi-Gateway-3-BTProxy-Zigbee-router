"""ZHA as the Zigbee network the gateway's chip joins as a router."""

from __future__ import annotations

import json
import logging
import sqlite3
from urllib.parse import urlparse

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import ZIGBEE_PORT
from .zigbee import HOST_MODEL, Network, ZigbeeError, same_host

_LOGGER = logging.getLogger(__name__)


async def uses_chip(hass: HomeAssistant, host: str) -> bool:
    """ZHA's own radio is this chip (the Xiaomi Gateway 3 integration's ZHA mode used as ZHA's coordinator)."""
    for entry in hass.config_entries.async_entries("zha"):
        url = urlparse(str((entry.data.get("device") or {}).get("path", "")))
        try:
            if url.port != ZIGBEE_PORT or not url.hostname:
                continue
        except ValueError:
            continue
        if url.hostname == host or await hass.async_add_executor_job(same_host, url.hostname, host):
            return True
    return False


def _knows_host(device) -> bool:
    """ZHA has read the host's current endpoints: the LED with colour on 1, the button on 2 (btproxy/zigbee.go)."""
    led, button = device.endpoints.get(1), device.endpoints.get(2)
    return device.model == HOST_MODEL and led is not None and 0x0300 in led.in_clusters and button is not None


def _network_from_backup(path: str) -> Network:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = [r[0] for r in db.execute("select name from sqlite_master where name like 'network_backups_v%'")]
        if not tables:
            raise ZigbeeError("ZHA is not set up")
        table = max(tables, key=lambda n: int(n.rsplit("_v", 1)[1]))
        (raw,) = db.execute(f"select backup_json from {table} order by id desc limit 1").fetchone()  # noqa: S608
    finally:
        db.close()
    info = json.loads(raw)["network_info"]
    return Network(int(info["channel"]), int(info["pan_id"], 16), info["extended_pan_id"])


class Zha:
    name = "ZHA"

    async def check_ready(self, hass: HomeAssistant) -> None:
        if not hass.services.has_service("zha", "permit"):
            raise HomeAssistantError("ZHA is not set up")

    async def install(self, hass: HomeAssistant) -> None:
        """ZHA needs nothing installed."""

    async def network(self, hass: HomeAssistant) -> Network:
        """Channel, PAN ID and extended PAN ID of the running ZHA network."""
        try:
            from homeassistant.components.zha.helpers import get_zha_gateway

            info = get_zha_gateway(hass).application_controller.state.network_info
            return Network(int(info.channel), int(info.pan_id), str(info.extended_pan_id))
        except Exception as err:  # noqa: BLE001  ZHA internals change between releases
            _LOGGER.debug("ZHA gateway API unavailable (%r), reading the ZHA network backup", err)
        return await hass.async_add_executor_job(_network_from_backup, hass.config.path("zigbee.db"))

    async def permit_join(self, hass: HomeAssistant, seconds: int) -> None:
        await hass.services.async_call("zha", "permit", {"duration": seconds}, blocking=True)

    async def uses_chip(self, hass: HomeAssistant, host: str) -> bool:
        return await uses_chip(hass, host)

    async def reinterview(self, hass: HomeAssistant, ieee: str) -> bool:
        """Let ZHA read the router again when it does not know the host's endpoints yet (it met the router before the
        host had them, or an older host's; the same as the Reconfigure button). False when ZHA could not be asked (try
        again later)."""
        try:
            import zigpy.types
            from homeassistant.components.zha.helpers import get_zha_gateway

            gateway = get_zha_gateway(hass)
            key = zigpy.types.EUI64.convert(ieee)
            device = gateway.application_controller.devices.get(key)
            if device is not None and not _knows_host(device):
                _LOGGER.info("Asking ZHA to read the gateway's Zigbee router (%s) again", ieee)
                hass.async_create_task(gateway.async_reinterview_device(key))
            return True
        except Exception as err:  # noqa: BLE001  ZHA internals change between releases
            _LOGGER.debug("Could not ask ZHA to read the router again (%r); its Reconfigure button does it", err)
            return False
