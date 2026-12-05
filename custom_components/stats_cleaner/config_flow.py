"""Config flow for Stats Cleaner.

The integration has nothing to configure. Settings → Devices & services →
Stats Cleaner → Configure only shows a link to the chart panel, which has no
sidebar item of its own.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback

from .const import DOMAIN, PANEL_URL


class StatsCleanerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm and create the entry."""
        if user_input is not None:
            return self.async_create_entry(title="Stats Cleaner", data={})
        return self.async_show_form(
            step_id="user", description_placeholders={"panel_url": PANEL_URL}
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """The Configure button: a link to the chart panel."""
        return StatsCleanerOptionsFlow()


class StatsCleanerOptionsFlow(OptionsFlow):
    """Show a link to the chart panel."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Nothing to configure: a form without fields that links to the panel.

        A form rather than an abort, because hassfest requires options.step in
        strings.json once the integration has an options flow.
        """
        if user_input is not None:
            return self.async_create_entry(data={})
        return self.async_show_form(
            step_id="init", description_placeholders={"panel_url": PANEL_URL}
        )
