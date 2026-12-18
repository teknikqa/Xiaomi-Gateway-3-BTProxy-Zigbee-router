"""Zigbee2MQTT as the Zigbee network the gateway's chip joins as a router: the network is read, pairing opened and
the interview requested over MQTT (<base topic>/bridge/...)."""

from __future__ import annotations

import asyncio
import json
import logging
import pathlib
import uuid
from urllib.parse import urlparse

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .const import ZIGBEE_PORT
from .zha import uses_chip as zha_uses_chip
from .zigbee import HOST_MODEL, Network, ZigbeeError, same_host

_LOGGER = logging.getLogger(__name__)

MQTT_TIMEOUT = 10
CONVERTER = "gw3_router.mjs"  # next to this file: the router's Zigbee2MQTT converter


def _knows_host(device: dict) -> bool:
    """Zigbee2MQTT has read the host's current endpoints: the LED with colour on 1, the button on 2
    (btproxy/zigbee.go)."""
    endpoints = device.get("endpoints") or {}
    led = (endpoints.get("1") or {}).get("clusters", {}).get("input", [])
    return device.get("model_id") == HOST_MODEL and "lightingColorCtrl" in led and "2" in endpoints


class Z2M:
    name = "Zigbee2MQTT"

    def __init__(self, base_topic: str) -> None:
        self.topic = base_topic.strip("/")

    async def _message(self, hass: HomeAssistant, topic: str, wanted=lambda data: True, publish=None):
        """The first JSON message on `topic` that `wanted` accepts (retained ones arrive at once).
        `publish` is a (topic, payload) to send once subscribed."""
        from homeassistant.components import mqtt

        if not await mqtt.async_wait_for_mqtt_client(hass):
            raise ZigbeeError("the MQTT integration is not set up or not connected")
        found = asyncio.get_running_loop().create_future()

        @callback
        def received(msg) -> None:
            try:
                data = json.loads(msg.payload)
            except ValueError:
                return
            if not found.done() and wanted(data):
                found.set_result(data)

        unsubscribe = await mqtt.async_subscribe(hass, topic, received)
        try:
            if publish:
                await mqtt.async_publish(hass, publish[0], json.dumps(publish[1]))
            return await asyncio.wait_for(found, MQTT_TIMEOUT)
        except TimeoutError:
            raise ZigbeeError(f"Zigbee2MQTT sent nothing on {topic} within {MQTT_TIMEOUT} s") from None
        finally:
            unsubscribe()

    async def check_ready(self, hass: HomeAssistant) -> None:
        from homeassistant.components import mqtt

        if not await mqtt.async_wait_for_mqtt_client(hass):
            raise HomeAssistantError("The MQTT integration is not set up or not connected")

    async def install(self, hass: HomeAssistant) -> None:
        """Have Zigbee2MQTT load the router's converter (it saves it in its external_converters folder), unless it
        already has this exact code."""
        code = await hass.async_add_executor_job(pathlib.Path(__file__).with_name(CONVERTER).read_text)
        try:
            saved = await self._message(hass, f"{self.topic}/bridge/converters")
        except ZigbeeError:  # never published: Zigbee2MQTT is not running, and the save below fails with that
            saved = []
        if any(c.get("name") == CONVERTER and c.get("code") == code for c in saved):
            return
        transaction = uuid.uuid4().hex
        answer = await self._message(
            hass,
            f"{self.topic}/bridge/response/converter/save",
            lambda data: data.get("transaction") == transaction,
            (f"{self.topic}/bridge/request/converter/save", {"name": CONVERTER, "code": code, "transaction": transaction}),
        )
        if answer.get("status") != "ok":
            raise ZigbeeError(f"Zigbee2MQTT refused the converter: {answer.get('error')}")
        _LOGGER.info("Installed the converter %s in Zigbee2MQTT", CONVERTER)

    async def network(self, hass: HomeAssistant) -> Network:
        """Channel, PAN ID and extended PAN ID of the Zigbee2MQTT network."""
        info = await self._message(hass, f"{self.topic}/bridge/info")
        try:
            net = info["network"]
            # "0x00124b0012345678" -> "00:12:4b:00:12:34:56:78": same byte order, the form bellows and the host use
            raw = bytes.fromhex(net["extended_pan_id"].removeprefix("0x"))
            if len(raw) != 8:
                raise ValueError("extended PAN id is not 8 bytes")
            return Network(int(net["channel"]), int(net["pan_id"]), raw.hex(":"))
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            raise ZigbeeError(f"unexpected network in {self.topic}/bridge/info: {err!r}") from err

    async def permit_join(self, hass: HomeAssistant, seconds: int) -> None:
        """Open (0: close) pairing, and wait until Zigbee2MQTT says it did."""
        transaction = uuid.uuid4().hex
        answer = await self._message(
            hass,
            f"{self.topic}/bridge/response/permit_join",
            lambda data: data.get("transaction") == transaction,
            (f"{self.topic}/bridge/request/permit_join", {"time": seconds, "transaction": transaction}),
        )
        if answer.get("status") != "ok":
            raise ZigbeeError(f"Zigbee2MQTT refused to change pairing: {answer.get('error')}")

    async def uses_chip(self, hass: HomeAssistant, host: str) -> bool:
        """Zigbee2MQTT's own adapter is this chip (its serial port is tcp://<gateway>:8888), or ZHA's radio is."""
        if await zha_uses_chip(hass, host):
            return True
        try:
            info = await self._message(hass, f"{self.topic}/bridge/info")
            url = urlparse(str(info["config"]["serial"]["port"]))
            if url.port != ZIGBEE_PORT or not url.hostname:
                return False
        except Exception as err:  # noqa: BLE001  unknown; joining needs network(), which then fails
            _LOGGER.debug("Could not read Zigbee2MQTT's serial port: %r", err)
            return False
        return url.hostname == host or await hass.async_add_executor_job(same_host, url.hostname, host)

    async def reinterview(self, hass: HomeAssistant, ieee: str) -> bool:
        """Let Zigbee2MQTT interview the router again when it does not know the host's endpoints yet (its first
        interview runs while the host is stopped). False when it could not be asked (try again later)."""
        from homeassistant.components import mqtt

        address = "0x" + ieee.replace(":", "").lower()
        try:
            devices = await self._message(hass, f"{self.topic}/bridge/devices")
            device = next((d for d in devices if d.get("ieee_address") == address), None)
            if device is None or device.get("interview_state") == "IN_PROGRESS":
                return False  # Zigbee2MQTT refuses a second interview while one runs
            if not _knows_host(device):
                await self.install(hass)  # the converter may be missing too (a new Zigbee2MQTT install)
                _LOGGER.info("Asking Zigbee2MQTT to interview the gateway's Zigbee router (%s) again", address)
                await mqtt.async_publish(hass, f"{self.topic}/bridge/request/device/interview", json.dumps({"id": address}))
            return True
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Could not ask for a new interview (%r); Zigbee2MQTT's interview button does it", err)
            return False
