"""Config flow: the gateway's IP address (telnet must be open: Xiaomi Gateway 3 integration), and which Zigbee
network the router joins: ZHA or Zigbee2MQTT (then its base topic)."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig

from .const import (
    CONF_Z2M_TOPIC,
    CONF_ZIGBEE_STACK,
    DEFAULT_Z2M_TOPIC,
    DOMAIN,
    STACK_Z2M,
    STACK_ZHA,
    SUPPORTED_FIRMWARES,
)
from .gateway import Gateway, GatewayError, UnsupportedFirmware, UnsupportedModel


class Gw3BtProxyConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    _data: dict[str, Any]

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"model": "", "version": "", "tested": ", ".join(SUPPORTED_FIRMWARES)}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                gateway = Gateway(host)
                mac = await gateway.mac()
                if mac:
                    await gateway.check_model()
            except UnsupportedFirmware as err:
                errors["base"] = "unsupported_firmware"
                placeholders["version"] = str(err)
            except UnsupportedModel as err:
                errors["base"] = "unsupported_model"
                placeholders["model"] = str(err)
            except GatewayError:
                errors["base"] = "cannot_connect"
            else:
                if not mac:
                    errors["base"] = "not_gateway"
                else:
                    await self.async_set_unique_id(mac)
                    self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                    self._data = {CONF_HOST: host, CONF_ZIGBEE_STACK: user_input[CONF_ZIGBEE_STACK]}
                    if self._data[CONF_ZIGBEE_STACK] == STACK_Z2M:
                        return await self.async_step_z2m()
                    return self._create_entry()
        schema = {
            vol.Required(CONF_HOST, default=self._suggested_host()): str,
            vol.Required(CONF_ZIGBEE_STACK, default=STACK_ZHA): SelectSelector(
                SelectSelectorConfig(options=[STACK_ZHA, STACK_Z2M], translation_key=CONF_ZIGBEE_STACK)
            ),
        }
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema(schema), errors=errors, description_placeholders=placeholders
        )

    async def async_step_z2m(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._data[CONF_Z2M_TOPIC] = user_input[CONF_Z2M_TOPIC].strip().strip("/") or DEFAULT_Z2M_TOPIC
            return self._create_entry()
        return self.async_show_form(
            step_id="z2m", data_schema=vol.Schema({vol.Required(CONF_Z2M_TOPIC, default=DEFAULT_Z2M_TOPIC): str})
        )

    def _create_entry(self) -> ConfigFlowResult:
        return self.async_create_entry(title=f"Xiaomi Gateway 3 ({self._data[CONF_HOST]})", data=self._data)

    def _suggested_host(self) -> str:
        """Offer the host of an existing Xiaomi Gateway 3 integration entry."""
        for entry in self.hass.config_entries.async_entries("xiaomi_gateway3"):
            host = entry.options.get("host") or entry.data.get("host")
            if host:
                return host
        return ""
