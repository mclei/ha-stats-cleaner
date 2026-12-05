"""Sidebar panel with a chart and the websocket command it uses."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import backup as bk
from .cleaner import (
    SumStatisticError,
    async_delete_range,
    async_restore_backup,
    backup_dir,
)
from .const import DOMAIN, PANEL_URL_PATH

STATIC_URL = f"/{DOMAIN}_static"
WEBCOMPONENT = "stats-cleaner-panel"
VERSION = "0.5.3"


async def async_setup_static_and_ws(hass: HomeAssistant) -> None:
    """Register the JS file and the websocket command (once per HA run)."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "www"), False)]
    )
    websocket_api.async_register_command(hass, ws_run)
    websocket_api.async_register_command(hass, ws_backups)
    websocket_api.async_register_command(hass, ws_restore)
    websocket_api.async_register_command(hass, ws_backup_data)


async def async_register_panel(hass: HomeAssistant) -> None:
    """Register the chart panel at /stats-cleaner (admins only).

    It is meant for occasional use, so it gets no sidebar item: without a
    sidebar title the frontend does not list it. The Configure button links to it.
    """
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEL_URL_PATH,
        webcomponent_name=WEBCOMPONENT,
        module_url=f"{STATIC_URL}/stats-cleaner-panel.js?v={VERSION}",
        embed_iframe=False,
        require_admin=True,
        config={},
    )


@callback
def async_remove_panel(hass: HomeAssistant) -> None:
    """Unregister the panel."""
    frontend.async_remove_panel(hass, PANEL_URL_PATH)


def _parse_dt(value: str) -> Any:
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        raise vol.Invalid(f"Invalid datetime: {value}")
    return parsed


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/run",
        vol.Required("statistic_id"): str,
        vol.Required("start_time"): _parse_dt,
        vol.Required("end_time"): _parse_dt,
        vol.Optional("delete_above"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("delete_below"): vol.Any(None, vol.Coerce(float)),
        vol.Optional("include_states", default=True): bool,
        vol.Optional("include_statistics", default=True): bool,
        vol.Optional("dry_run", default=True): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_run(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Count (dry_run) or delete the data of one statistic in a range."""
    try:
        results = await async_delete_range(
            hass,
            [msg["statistic_id"]],
            msg["start_time"],
            msg["end_time"],
            above=msg.get("delete_above"),
            below=msg.get("delete_below"),
            include_states=msg["include_states"],
            include_statistics=msg["include_statistics"],
            dry_run=msg["dry_run"],
        )
    except SumStatisticError as err:
        connection.send_error(msg["id"], "sum_statistic", str(err))
        return
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], results)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/backups"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backups(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """List backup files of deleted data, newest first."""
    backups = await hass.async_add_executor_job(bk.list_backups, backup_dir(hass))
    connection.send_result(
        msg["id"], {"backups": backups, "retention_days": bk.RETENTION_DAYS}
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/restore",
        vol.Required("backup"): str,
        vol.Optional("dry_run", default=True): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_restore(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Count (dry_run) or restore the rows of a backup file."""
    try:
        results = await async_restore_backup(hass, msg["backup"], dry_run=msg["dry_run"])
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], results)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/backup_data", vol.Required("backup"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_backup_data(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Values stored in a backup, for drawing a restore preview in the chart."""
    try:
        data = await hass.async_add_executor_job(
            bk.chart_data, backup_dir(hass), msg["backup"]
        )
    except HomeAssistantError as err:
        connection.send_error(msg["id"], "failed", str(err))
        return
    connection.send_result(msg["id"], data)
