"""The Zigbee2MQTT backend (and the chip checks shared with ZHA), with Home Assistant and MQTT faked.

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
        self.converter_status = "ok"
        self.connected = True

    async def async_wait_for_mqtt_client(self, hass):
        return self.connected

    async def async_subscribe(self, hass, topic, received):
        self.subscribers[topic] = received
        if topic in self.retained:
            received(types.SimpleNamespace(payload=json.dumps(self.retained[topic])))
        return lambda: self.subscribers.pop(topic)

    async def async_publish(self, hass, topic, payload):
        data = json.loads(payload)
        self.published.append((topic, data))
        if topic.endswith(("request/permit_join", "request/converter/save")):
            status = self.permit_status if "permit_join" in topic else self.converter_status
            answer = self.subscribers[topic.replace("request", "response")]
            for transaction in ("someone else's", data["transaction"]):
                answer(types.SimpleNamespace(payload=json.dumps(
                    {"status": status, "transaction": transaction, "error": "no"})))


class ConfigEntries:
    def __init__(self):
        self.zha = []

    def async_entries(self, domain):
        return self.zha if domain == "zha" else []


class Hass:
    def __init__(self):
        self.config_entries = ConfigEntries()

    async def async_add_executor_job(self, job, *args):
        return job(*args)


class HomeAssistantError(Exception):
    pass


mqtt = FakeMqtt()
fakes = {n: types.ModuleType(n) for n in ("homeassistant", "homeassistant.core", "homeassistant.components", "homeassistant.exceptions")}
fakes["homeassistant.core"].HomeAssistant = Hass
fakes["homeassistant.core"].callback = lambda f: f
fakes["homeassistant.exceptions"].HomeAssistantError = HomeAssistantError
fakes["homeassistant.components"].mqtt = mqtt
sys.modules.update(fakes | {mqtt.__name__: mqtt})
package = types.ModuleType("gw3_btproxy")  # without __init__.py, which needs all of Home Assistant
package.__path__ = [str(ROOT / "gw3_btproxy")]
sys.modules["gw3_btproxy"] = package
zigbee = importlib.import_module("gw3_btproxy.zigbee")
z2m = importlib.import_module("gw3_btproxy.z2m")
zha = importlib.import_module("gw3_btproxy.zha")
z2m.MQTT_TIMEOUT = 0.05

IEEE = "54:ef:44:10:00:aa:bb:cc"


def info(port="/dev/ttyUSB0", epid="0x00124b0012345678"):
    return {"network": {"channel": 15, "pan_id": 6754, "extended_pan_id": epid}, "config": {"serial": {"port": port}}}


async def fails(awaitable, error=zigbee.ZigbeeError):
    try:
        await awaitable
    except error:
        return True
    return False


async def main():
    hass = Hass()
    for topic in ("zigbee2mqtt", "home/z2m"):
        await check(hass, z2m.Z2M(topic), topic)
    assert z2m.Z2M("/home/z2m/").topic == "home/z2m", "slashes dropped"
    print("ok")


async def check(hass, backend, base):
    INFO, DEVICES = f"{base}/bridge/info", f"{base}/bridge/devices"
    mqtt.retained.clear()
    mqtt.published.clear()
    mqtt.connected = False
    assert await fails(backend.check_ready(hass), HomeAssistantError), "MQTT down"
    mqtt.connected = True
    await backend.check_ready(hass)

    assert await fails(backend.network(hass)), "no bridge/info"
    assert not await backend.uses_chip(hass, "10.0.0.5")

    mqtt.retained[INFO] = info()
    net = await backend.network(hass)
    assert (net.channel, net.pan_id, net.extended_pan_id) == (15, 6754, "00:12:4b:00:12:34:56:78")
    assert zigbee.host_args(net) == "00:12:4b:00:12:34:56:78 6754 15"
    assert not mqtt.subscribers, "unsubscribed"
    for bad in ("0x1234", "nonsense", None, [1, 2]):
        mqtt.retained[INFO] = info(epid=bad)
        assert await fails(backend.network(hass)), bad

    for port, used in (("tcp://10.0.0.5:8888", True), ("tcp://10.0.0.6:8888", False),
                       ("tcp://10.0.0.5:6638", False), ("/dev/ttyUSB0", False), (None, False)):
        mqtt.retained[INFO] = info(port=port)
        assert await backend.uses_chip(hass, "10.0.0.5") is used, port

    # ZHA on this chip is a conflict for Zigbee2MQTT too
    mqtt.retained[INFO] = info()
    hass.config_entries.zha = [types.SimpleNamespace(data={"device": {"path": "socket://10.0.0.5:8888"}})]
    assert await backend.uses_chip(hass, "10.0.0.5")
    hass.config_entries.zha = [types.SimpleNamespace(data={"device": {"path": "socket://10.0.0.5:6638"}})]
    assert not await backend.uses_chip(hass, "10.0.0.5")
    hass.config_entries.zha = []

    # the converter: saved when Zigbee2MQTT lacks it or has other code, not when it has this exact code
    code = (ROOT / "gw3_btproxy" / z2m.CONVERTER).read_text()
    save = f"{base}/bridge/request/converter/save"
    for listed in (None, [], [{"name": z2m.CONVERTER, "code": "old"}], [{"name": "other.mjs", "code": code}]):
        mqtt.published.clear()
        mqtt.retained.pop(f"{base}/bridge/converters", None)
        if listed is not None:
            mqtt.retained[f"{base}/bridge/converters"] = listed
        await backend.install(hass)
        assert [(t, d["name"], d["code"]) for t, d in mqtt.published] == [(save, z2m.CONVERTER, code)], listed
    mqtt.retained[f"{base}/bridge/converters"] = [{"name": z2m.CONVERTER, "code": code}]
    mqtt.published.clear()
    await backend.install(hass)
    assert not mqtt.published, "already installed"
    mqtt.retained[f"{base}/bridge/converters"] = []
    mqtt.converter_status = "error"
    assert await fails(backend.install(hass)), "refused"
    mqtt.converter_status = "ok"
    mqtt.retained.pop(f"{base}/bridge/converters")
    mqtt.published.clear()

    await backend.permit_join(hass, 120)
    topic, sent = mqtt.published[-1]
    assert topic == f"{base}/bridge/request/permit_join" and sent["time"] == 120
    mqtt.permit_status = "error"
    assert await fails(backend.permit_join(hass, 120))
    mqtt.permit_status = "ok"

    device = {"ieee_address": "0x54ef441000aabbcc", "model_id": None, "interview_state": "FAILED", "endpoints": {}}
    interview = (f"{base}/bridge/request/device/interview", {"id": device["ieee_address"]})
    mqtt.published.clear()
    assert not await backend.reinterview(hass, IEEE), "no device list yet"
    mqtt.retained[DEVICES] = []
    assert not await backend.reinterview(hass, IEEE), "not joined yet"
    assert not mqtt.published
    mqtt.retained[DEVICES] = [device | {"interview_state": "IN_PROGRESS"}]
    assert not await backend.reinterview(hass, IEEE) and not mqtt.published
    mqtt.retained[DEVICES] = [device]
    assert await backend.reinterview(hass, IEEE)
    assert [topic for topic, _ in mqtt.published] == [f"{base}/bridge/request/converter/save", interview[0]], "converter, then interview"
    assert mqtt.published[-1] == interview
    mqtt.published.clear()
    mqtt.retained[DEVICES] = [device | {
        "model_id": zigbee.HOST_MODEL,
        "endpoints": {"1": {"clusters": {"input": ["genBasic", "lightingColorCtrl"]}}, "2": {"clusters": {"input": []}}},
    }]
    assert await backend.reinterview(hass, IEEE) and not mqtt.published, "already known"


asyncio.run(main())
