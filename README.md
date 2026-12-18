# Xiaomi Gateway 3: Bluetooth proxy & Zigbee router

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dbuezas&repository=Xiaomi-Gateway-3-BTProxy-Zigbee-router&category=integration)

A Home Assistant integration that puts both radios of a Xiaomi Gateway 3 (ZNDMWG03LM) to work:

- **Bluetooth proxy:** the gateway becomes an ESPHome Bluetooth proxy, for every Bluetooth device, not only Xiaomi
  ones (I use it for my eQ-3 thermostats).
- **Zigbee router:** the gateway's Zigbee chip joins your ZHA or Zigbee2MQTT network (you choose when you add the
  integration) as a router and extends the mesh. You also get the gateway's LED as a light and its button as a
  remote.

Both run on the gateway itself. Both are optional.

## Install

You need a Xiaomi Gateway 3 (ZNDMWG03LM) with firmware 1.5.4_0090 or 1.5.7_0001. For the Zigbee router: ZHA with its
own coordinator, or Zigbee2MQTT 2.x with its own coordinator and Home Assistant's MQTT integration connected to the
same broker.

1. Set up AlexxIT's [Xiaomi Gateway 3 integration](https://github.com/AlexxIT/XiaomiGateway3). It opens telnet on the
   gateway. After step 3 you can disable or remove it.
2. Click the HACS button above and download this integration. Restart Home Assistant.
3. [![Add the integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=gw3_btproxy)
   Enter the gateway's IP address and pick the network the Zigbee router joins: ZHA, or Zigbee2MQTT (then also its
   base topic, `zigbee2mqtt` by default).
4. For Zigbee2MQTT only: copy [`zigbee2mqtt/gw3_router.mjs`](zigbee2mqtt/gw3_router.mjs) into the
   `external_converters` folder next to Zigbee2MQTT's `configuration.yaml` and restart Zigbee2MQTT.
5. On the device "Xiaomi Gateway 3 radios", switch on **Bluetooth proxy**, **Zigbee router**, or both.

## Use

| Entity | What it does |
|---|---|
| **Bluetooth proxy** (switch) | On: the gateway is an ESPHome Bluetooth proxy. Off: Xiaomi's own Bluetooth app runs, as before. |
| **Zigbee router** (switch) | On: the chip joins ZHA or Zigbee2MQTT as a router (pairing opens for up to 2 minutes). Off: the chip gets the gateway's own Zigbee network back. |
| **Zigbee router state** (sensor) | `off`, `up` or `error`. |

Both come back by themselves after a gateway reboot.

- Devices paired to the gateway in Mi Home do not move to ZHA or Zigbee2MQTT: pair them again there.
- To change the network later, switch the Zigbee router off, remove this integration and add it again.
- With the proxy on, Xiaomi's Bluetooth sensors stop updating in AlexxIT's integration. Add them to Home Assistant's
  **Xiaomi BLE** integration instead (it needs each sensor's bindkey). To pair a new device in Mi Home, switch the
  proxy off.
- **Before you update the gateway firmware or remove this integration, switch the Zigbee router off.** Otherwise the
  chip stays a router in your Zigbee network, and nothing gives it back its own network.

[How it works](HOW_IT_WORKS.md): the router in ZHA and Zigbee2MQTT, the network backup, firmwares, the boot hook, recovery by hand,
development.
