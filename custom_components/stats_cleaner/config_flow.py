"""Config flow for Stats Cleaner and the deletion wizard (options flow).

Settings → Devices & services → Stats Cleaner → Configure opens a two-step wizard:
1. pick sensors, time range and optional thresholds → a dry run counts the rows,
2. preview with counts and the lowest/highest value in the range → confirm → delete.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import (
    BooleanSelector,
    DateTimeSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)
from homeassistant.util import dt as dt_util

from .cleaner import SumStatisticError, async_delete_range
from .const import DOMAIN, PANEL_URL

CONF_ENTITY_ID = "entity_id"
CONF_START = "start_time"
CONF_END = "end_time"
CONF_ABOVE = "delete_above"
CONF_BELOW = "delete_below"
CONF_INCLUDE_STATES = "include_states"
CONF_INCLUDE_STATISTICS = "include_statistics"
CONF_CONFIRM = "confirm"

DT_FORMAT = "%Y-%m-%d %H:%M:%S"
COUNT_KEYS = ("statistics", "statistics_short_term", "states")

RANGE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ENTITY_ID): EntitySelector(
            EntitySelectorConfig(domain="sensor", multiple=True)
        ),
        vol.Required(CONF_START): DateTimeSelector(),
        vol.Required(CONF_END): DateTimeSelector(),
        vol.Optional(CONF_ABOVE): NumberSelector(
            NumberSelectorConfig(mode=NumberSelectorMode.BOX, step="any")
        ),
        vol.Optional(CONF_BELOW): NumberSelector(
            NumberSelectorConfig(mode=NumberSelectorMode.BOX, step="any")
        ),
        vol.Required(CONF_INCLUDE_STATISTICS, default=True): BooleanSelector(),
        vol.Required(CONF_INCLUDE_STATES, default=True): BooleanSelector(),
    }
)

CONFIRM_SCHEMA = vol.Schema(
    {vol.Required(CONF_CONFIRM, default=False): BooleanSelector()}
)


class StatsCleanerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm and create the entry."""
        if user_input is not None:
            return self.async_create_entry(title="Stats Cleaner", data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the deletion wizard."""
        return StatsCleanerOptionsFlow()


class StatsCleanerOptionsFlow(OptionsFlow):
    """Wizard: choose sensors and a time range, preview, confirm, delete."""

    _params: dict[str, Any]
    _input: dict[str, Any]
    _preview: dict[str, Any]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: sensors, time range and thresholds."""
        errors: dict[str, str] = {}
        placeholders = {"summary": "", "entity": "", "panel_url": PANEL_URL}

        if user_input is not None:
            self._input = user_input
            start = dt_util.parse_datetime(str(user_input[CONF_START]))
            end = dt_util.parse_datetime(str(user_input[CONF_END]))
            if start is None:
                errors[CONF_START] = "invalid_datetime"
            if end is None:
                errors[CONF_END] = "invalid_datetime"
            if not errors and end <= start:  # type: ignore[operator]
                errors["base"] = "end_before_start"
            if not errors and not (
                user_input[CONF_INCLUDE_STATES] or user_input[CONF_INCLUDE_STATISTICS]
            ):
                errors["base"] = "nothing_selected"
            above, below = user_input.get(CONF_ABOVE), user_input.get(CONF_BELOW)
            if not errors and above is not None and below is not None and below >= above:
                errors["base"] = "thresholds_inverted"

            if not errors:
                self._params = {
                    "ids": list(user_input[CONF_ENTITY_ID]),
                    "start": start,
                    "end": end,
                    "above": above,
                    "below": below,
                    "include_states": user_input[CONF_INCLUDE_STATES],
                    "include_statistics": user_input[CONF_INCLUDE_STATISTICS],
                }
                try:
                    self._preview = await async_delete_range(
                        self.hass, **self._params, dry_run=True
                    )
                except SumStatisticError as err:
                    errors["base"] = "sum_statistic"
                    placeholders["entity"] = self._name(err.statistic_id)
                except HomeAssistantError:
                    errors["base"] = "recorder_error"
                else:
                    if _total(self._preview) > 0:
                        return await self.async_step_confirm()
                    # Nothing matched: stay here and show the value range so the
                    # user can adjust the thresholds.
                    errors["base"] = "nothing_found"
                    placeholders["summary"] = self._summary(self._preview, True)

        suggested = getattr(self, "_input", None) or _default_range()
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(RANGE_SCHEMA, suggested),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2: preview and confirmation."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input.get(CONF_CONFIRM):
                errors["base"] = "not_confirmed"
            else:
                try:
                    result = await async_delete_range(self.hass, **self._params)
                except HomeAssistantError:
                    errors["base"] = "recorder_error"
                else:
                    backup = next(
                        (r.get("backup") for r in result.values() if r.get("backup")), None
                    )
                    return self.async_abort(
                        reason="done",
                        description_placeholders={
                            "summary": self._summary(result, False),
                            "backup": backup or "–",
                            "panel_url": PANEL_URL,
                        },
                    )

        return self.async_show_form(
            step_id="confirm",
            data_schema=CONFIRM_SCHEMA,
            errors=errors,
            description_placeholders={
                "panel_url": PANEL_URL,
                "period": self._period(),
                "filter": self._filter(),
                "summary": self._summary(self._preview, True),
            },
        )

    # ---- formatting helpers -------------------------------------------------

    def _name(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        return state.name if state is not None else entity_id

    def _unit(self, entity_id: str) -> str:
        state = self.hass.states.get(entity_id)
        unit = state.attributes.get("unit_of_measurement") if state else None
        return f" {unit}" if unit else ""

    def _period(self) -> str:
        start = dt_util.as_local(dt_util.as_utc(self._params["start"]))
        end = dt_util.as_local(dt_util.as_utc(self._params["end"]))
        return f"{start:%d.%m.%Y %H:%M} – {end:%d.%m.%Y %H:%M}"

    def _filter(self) -> str:
        above, below = self._params["above"], self._params["below"]
        if above is None and below is None:
            return "–"
        parts = []
        if below is not None:
            parts.append(f"< {below:g}")
        if above is not None:
            parts.append(f"> {above:g}")
        return " | ".join(parts)

    def _summary(self, results: dict[str, Any], with_range: bool) -> str:
        lines = []
        for entity_id, res in results.items():
            counts = " / ".join(
                str(res[k]) if isinstance(res.get(k), int) else "–" for k in COUNT_KEYS
            )
            line = f"- **{self._name(entity_id)}** (`{entity_id}`): {counts}"
            if with_range and (
                res.get("range_min") is not None or res.get("range_max") is not None
            ):
                unit = self._unit(entity_id)
                line += (
                    f" · min {_fmt(res.get('range_min'))}{unit}"
                    f" · max {_fmt(res.get('range_max'))}{unit}"
                )
            lines.append(line)
        return "\n".join(lines)


def _total(results: dict[str, Any]) -> int:
    return sum(
        res[k]
        for res in results.values()
        for k in COUNT_KEYS
        if isinstance(res.get(k), int)
    )


def _fmt(value: float | None) -> str:
    return "–" if value is None else f"{value:g}"


def _default_range() -> dict[str, Any]:
    """Suggest the last 24 hours, whole hours."""
    now = dt_util.now().replace(minute=0, second=0, microsecond=0)
    end = now + timedelta(hours=1)
    start: datetime = end - timedelta(days=1)
    return {CONF_START: start.strftime(DT_FORMAT), CONF_END: end.strftime(DT_FORMAT)}
