// Zigbee2MQTT external converter for the Xiaomi Gateway 3 running as a router (btproxy/zigbee.go).
// Copy it to the `external_converters` folder next to Zigbee2MQTT's configuration.yaml, then restart Zigbee2MQTT.
import * as m from 'zigbee-herdsman-converters/lib/modernExtend';

export default {
    zigbeeModel: ['Gateway 3 Zigbee router'],
    model: 'ZNDMWG03LM-router',
    vendor: 'Xiaomi',
    description: 'Xiaomi Gateway 3 as a Zigbee router',
    extend: [
        // endpoint 1: the LED, on/off per colour channel, so no brightness. Converters before brightness: false
        // existed (26.125.0, Zigbee2MQTT 2.14.3) show a slider anyway: the host treats 0 as off, the rest as on.
        m.light({brightness: false, color: true, effect: false, powerOnBehavior: false}),
        m.identify(),
        // endpoint 2: the button. The host sends Toggle to the coordinator itself, and the chip may refuse bind requests.
        m.commandsOnOff({commands: ['toggle'], bind: false}),
    ],
};
