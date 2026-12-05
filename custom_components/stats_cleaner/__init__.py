"""Stats Cleaner – delete recorder history and statistics for a time range.

Adds the actions ``stats_cleaner.delete_range`` and ``stats_cleaner.restore_backup``
and a chart panel at /stats-cleaner (no sidebar item), linked from
Settings → Devices & services → Stats Cleaner → Configure.
"""

from __future__ import annotations

from datetime import timedelta

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import Unauthorized, UnknownUser
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from . import backup as bk
from .cleaner import async_delete_range, async_restore_backup, backup_dir
from .const import DOMAIN
from .panel import (
    async_register_panel,
    async_remove_panel,
    async_setup_static_and_ws,
)

SERVICE_DELETE_RANGE = "delete_range"
SERVICE_RESTORE_BACKUP = "restore_backup"
ATTR_BACKUP = "backup"

ATTR_ENTITY_ID = "entity_id"
ATTR_STATISTIC_ID = "statistic_id"
ATTR_START = "start_time"
ATTR_END = "end_time"
ATTR_ABOVE = "delete_above"
ATTR_BELOW = "delete_below"
ATTR_INCLUDE_STATES = "include_states"
ATTR_INCLUDE_STATISTICS = "include_statistics"
ATTR_ALLOW_SUM = "allow_sum"
ATTR_DRY_RUN = "dry_run"

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

DELETE_RANGE_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Optional(ATTR_ENTITY_ID): cv.entity_ids,
            vol.Optional(ATTR_STATISTIC_ID): vol.All(cv.ensure_list, [cv.string]),
            vol.Required(ATTR_START): cv.datetime,
            vol.Required(ATTR_END): cv.datetime,
            vol.Optional(ATTR_ABOVE): vol.Coerce(float),
            vol.Optional(ATTR_BELOW): vol.Coerce(float),
            vol.Optional(ATTR_INCLUDE_STATES, default=True): cv.boolean,
            vol.Optional(ATTR_INCLUDE_STATISTICS, default=True): cv.boolean,
            vol.Optional(ATTR_ALLOW_SUM, default=False): cv.boolean,
            vol.Optional(ATTR_DRY_RUN, default=False): cv.boolean,
        }
    ),
    cv.has_at_least_one_key(ATTR_ENTITY_ID, ATTR_STATISTIC_ID),
)

RESTORE_BACKUP_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_BACKUP): cv.string,
        vol.Optional(ATTR_DRY_RUN, default=False): cv.boolean,
    }
)


async def async_check_admin(hass: HomeAssistant, call: ServiceCall) -> None:
    """Only administrators may delete data (same rule as HA admin services).

    Calls without a user (automations, scripts started by HA itself) are allowed,
    as only administrators can create those.
    """
    if not call.context.user_id:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise UnknownUser(context=call.context, user_id=call.context.user_id)
    if not user.is_admin:
        raise Unauthorized(context=call.context, user_id=user.id)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions, the panel's JS file and its websocket commands."""
    await async_setup_static_and_ws(hass)

    async def cleanup_backups(*_: object) -> None:
        await hass.async_add_executor_job(bk.cleanup, backup_dir(hass))

    await cleanup_backups()
    async_track_time_interval(hass, cleanup_backups, timedelta(days=1))

    async def handle_delete_range(call: ServiceCall) -> ServiceResponse:
        await async_check_admin(hass, call)
        dry_run = call.data[ATTR_DRY_RUN]
        results = await async_delete_range(
            hass,
            [*call.data.get(ATTR_ENTITY_ID, []), *call.data.get(ATTR_STATISTIC_ID, [])],
            call.data[ATTR_START],
            call.data[ATTR_END],
            above=call.data.get(ATTR_ABOVE),
            below=call.data.get(ATTR_BELOW),
            include_states=call.data[ATTR_INCLUDE_STATES],
            include_statistics=call.data[ATTR_INCLUDE_STATISTICS],
            allow_sum=call.data[ATTR_ALLOW_SUM],
            dry_run=dry_run,
        )
        if not call.return_response:
            return None
        return {
            "dry_run": dry_run,
            "start_time": dt_util.as_local(dt_util.as_utc(call.data[ATTR_START])).isoformat(),
            "end_time": dt_util.as_local(dt_util.as_utc(call.data[ATTR_END])).isoformat(),
            "results": results,
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_RANGE,
        handle_delete_range,
        schema=DELETE_RANGE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def handle_restore_backup(call: ServiceCall) -> ServiceResponse:
        await async_check_admin(hass, call)
        results = await async_restore_backup(
            hass, call.data[ATTR_BACKUP], dry_run=call.data[ATTR_DRY_RUN]
        )
        if not call.return_response:
            return None
        return {
            "dry_run": call.data[ATTR_DRY_RUN],
            "backup": call.data[ATTR_BACKUP],
            "results": results,
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_RESTORE_BACKUP,
        handle_restore_backup,
        schema=RESTORE_BACKUP_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Show the panel while the integration is set up."""
    await async_register_panel(hass)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Remove the panel."""
    async_remove_panel(hass)
    return True
