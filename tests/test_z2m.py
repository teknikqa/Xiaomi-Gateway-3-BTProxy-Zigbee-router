"""The Zigbee2MQTT side of the integration, with Home Assistant and MQTT faked.

    uv run --no-project python tests/test_z2m.py
"""

import asyncio
import importlib
import json
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components"


class FakeMqtt(types.ModuleType):
    def __init__(self):
        super().__init__("homeassistant.components.mqtt")
        self.retained, self.published, self.subscribers, self.permit_status = {}, [], {}, "ok"

    async def async_wait_for_mqtt_client(self, hass):
        return True

    async def async_subscribe(self, hass, topic, received):
        self.subscribers[topic] = received
        if topic in self.retained:
            received(types.SimpleNamespace(payload=json.dumps(self.retained[topic])))
        return lambda: self.subscribers.pop(topic)

    async def async_publish(self, hass, topic, payload):
        data = json.loads(payload)
        self.published.append((topic, data))
        if topic.endswith("request/permit_join"):
            answer = self.subscribers[topic.replace("request", "response")]
            for transaction in ("someone else's", data["transaction"]):
                answer(types.SimpleNamespace(payload=json.dumps(
                    {"status": self.permit_status, "transaction": transaction, "error": "no"})))


class Hass:
    async def async_add_executor_job(self, job, *args):
        return job(*args)


mqtt = FakeMqtt()
fakes = {name: types.ModuleType(name) for name in ("homeassistant", "homeassistant.core", "homeassistant.components")}
fakes["homeassistant.core"].HomeAssistant = Hass
fakes["homeassistant.core"].callback = lambda f: f
fakes["homeassistant.components"].mqtt = mqtt
sys.modules.update(fakes | {mqtt.__name__: mqtt})
package = types.ModuleType("gw3_btproxy")  # without __init__.py, which needs all of Home Assistant
package.__path__ = [str(ROOT / "gw3_btproxy")]
sys.modules["gw3_btproxy"] = package
zigbee = importlib.import_module("gw3_btproxy.zigbee")
zigbee.MQTT_TIMEOUT = 0.05

INFO = "zigbee2mqtt/bridge/info"
DEVICES = "zigbee2mqtt/bridge/devices"
IEEE = "54:ef:44:10:00:aa:bb:cc"


def info(port="/dev/ttyUSB0", epid="0x00124b0012345678"):
    return {"network": {"channel": 15, "pan_id": 6754, "extended_pan_id": epid}, "config": {"serial": {"port": port}}}


async def fails(awaitable):
    try:
        await awaitable
    except zigbee.ZigbeeError:
        return True
    return False


async def main():
    hass = Hass()
    assert await fails(zigbee.z2m_network(hass)), "no bridge/info"
    assert not await zigbee.z2m_uses_chip(hass, "10.0.0.5")

    mqtt.retained[INFO] = info()
    net = await zigbee.z2m_network(hass)
    assert (net.channel, net.pan_id, net.extended_pan_id) == (15, 6754, "00:12:4b:00:12:34:56:78")
    assert zigbee.host_args(net) == "00:12:4b:00:12:34:56:78 6754 15"
    assert not mqtt.subscribers, "unsubscribed"
    for bad in ("0x1234", "nonsense", None, [1, 2]):
        mqtt.retained[INFO] = info(epid=bad)
        assert await fails(zigbee.z2m_network(hass)), bad

    for port, used in (("tcp://10.0.0.5:8888", True), ("tcp://10.0.0.6:8888", False),
                       ("tcp://10.0.0.5:6638", False), ("/dev/ttyUSB0", False), (None, False)):
        mqtt.retained[INFO] = info(port=port)
        assert await zigbee.z2m_uses_chip(hass, "10.0.0.5") is used, port

    await zigbee.z2m_permit_join(hass, 120)
    assert mqtt.published[-1][1]["time"] == 120
    mqtt.permit_status = "error"
    assert await fails(zigbee.z2m_permit_join(hass, 120))

    device = {"ieee_address": "0x54ef441000aabbcc", "model_id": None, "interview_state": "FAILED", "endpoints": {}}
    interview = ("zigbee2mqtt/bridge/request/device/interview", {"id": device["ieee_address"]})
    mqtt.published.clear()
    assert not await zigbee.z2m_reinterview(hass, IEEE), "no device list yet"
    mqtt.retained[DEVICES] = []
    assert not await zigbee.z2m_reinterview(hass, IEEE), "not joined yet"
    mqtt.retained[DEVICES] = [device | {"interview_state": "IN_PROGRESS"}]
    assert not await zigbee.z2m_reinterview(hass, IEEE) and not mqtt.published
    mqtt.retained[DEVICES] = [device]
    assert await zigbee.z2m_reinterview(hass, IEEE) and mqtt.published == [interview]
    mqtt.published.clear()
    mqtt.retained[DEVICES] = [device | {
        "model_id": zigbee.HOST_MODEL,
        "endpoints": {"1": {"clusters": {"input": ["genBasic", "lightingColorCtrl"]}}, "2": {"clusters": {"input": []}}},
    }]
    assert await zigbee.z2m_reinterview(hass, IEEE) and not mqtt.published, "already known"
    print("ok")


asyncio.run(main())
