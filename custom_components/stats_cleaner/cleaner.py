"""Deletion and restore logic shared by the actions, the panel and the UI wizard.

The work runs as a task on the recorder thread (like the core purge and
clear_statistics), so it does not race with the recorder's own writes and works
on SQLite, PostgreSQL and MariaDB.

Every real deletion first writes the rows it removes to a backup file
(backup.py) and commits only after the file is on disk; restore_backup puts
them back.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import math
from pathlib import Path
import threading
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, insert, or_, select, update

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.db_schema import (
    StateAttributes,
    States,
    StatesMeta,
    Statistics,
    StatisticsMeta,
    StatisticsShortTerm,
)
from homeassistant.components.recorder.tasks import RecorderTask
from homeassistant.components.recorder.util import session_scope
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from . import backup as bk
from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.components.recorder import Recorder

_LOGGER = logging.getLogger(__name__)

# Bind-parameter-safe chunk size (old SQLite builds allow 999 variables).
CHUNK_SIZE = 500
# Length of one row in the statistics tables, in seconds.
LONG_TERM_PERIOD = 3600
SHORT_TERM_PERIOD = 300
TASK_TIMEOUT = 600

STAT_TABLES = (
    (Statistics, LONG_TERM_PERIOD, "statistics"),
    (StatisticsShortTerm, SHORT_TERM_PERIOD, "statistics_short_term"),
)
LINK = "old_state_link"


class SumStatisticError(ServiceValidationError):
    """A sum-type statistic was selected without allow_sum."""

    def __init__(self, statistic_id: str) -> None:
        super().__init__(
            f"{statistic_id} has sum-type statistics (total / total_increasing). "
            "Deleting hours breaks the running sum; use Developer tools → "
            "Statistics → adjust, or set allow_sum: true."
        )
        self.statistic_id = statistic_id


class TaskCancelledError(HomeAssistantError):
    """The caller gave up waiting; the task must not commit anything."""


def backup_dir(hass: HomeAssistant) -> str:
    return hass.config.path(bk.BACKUP_DIR)


# --------------------------------------------------------------------------- API


async def async_delete_range(
    hass: HomeAssistant,
    ids: list[str],
    start: datetime,
    end: datetime,
    *,
    above: float | None = None,
    below: float | None = None,
    include_states: bool = True,
    include_statistics: bool = True,
    allow_sum: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Delete (or with dry_run only count) data of ``ids`` in <start, end).

    Naive datetimes are taken in the Home Assistant time zone.
    Returns a dict keyed by statistic / entity id. After a real deletion every
    entry also has ``backup``: the name of the backup file (None if nothing was deleted).
    """
    start = dt_util.as_utc(start)
    end = dt_util.as_utc(end)
    if not ids:
        raise ServiceValidationError("No entity or statistic selected")
    if end <= start:
        raise ServiceValidationError("end_time must be later than start_time")
    if not include_states and not include_statistics:
        raise ServiceValidationError(
            "Nothing to do: both include_states and include_statistics are off"
        )
    for name, value in (("delete_above", above), ("delete_below", below)):
        # NaN / ±inf compare differently on each database (NaN is above every
        # number on PostgreSQL) and could match every row.
        if value is not None and not math.isfinite(value):
            raise ServiceValidationError(f"{name} must be a finite number")
    if above is not None and below is not None and below >= above:
        raise ServiceValidationError(
            "delete_below must be lower than delete_above, otherwise every value "
            "in the range would be deleted"
        )

    task = DeleteRangeTask(
        hass=hass,
        future=hass.loop.create_future(),
        backup_dir=backup_dir(hass),
        ids=list(dict.fromkeys(ids)),
        start_ts=start.timestamp(),
        end_ts=end.timestamp(),
        above=above,
        below=below,
        include_states=include_states,
        include_statistics=include_statistics,
        allow_sum=allow_sum,
        dry_run=dry_run,
    )
    results = await _async_run(hass, task)

    if not dry_run:
        _LOGGER.warning(
            "%s deleted data %s – %s (above=%s, below=%s): %s",
            DOMAIN,
            dt_util.as_local(start).isoformat(),
            dt_util.as_local(end).isoformat(),
            above,
            below,
            results,
        )
    return results


async def async_restore_backup(
    hass: HomeAssistant, name: str, *, dry_run: bool = False
) -> dict[str, Any]:
    """Put the rows of a backup file back (or with dry_run only count them).

    Returns a dict keyed by statistic / entity id with the number of rows
    restored per table and ``conflicts`` (rows skipped because the slot is taken).
    """
    task = RestoreBackupTask(
        hass=hass,
        future=hass.loop.create_future(),
        backup_dir=backup_dir(hass),
        name=name,
        dry_run=dry_run,
    )
    results = await _async_run(hass, task)
    if not dry_run:
        _LOGGER.warning("%s restored backup %s: %s", DOMAIN, name, results)
    return results


async def _async_run(hass: HomeAssistant, task: _ResultTask) -> Any:
    get_instance(hass).queue_task(task)
    future = task.future
    try:
        async with asyncio.timeout(TASK_TIMEOUT):
            return await asyncio.shield(future)
    except TimeoutError as err:
        if task.cancel():
            # The task will roll back (or skip) instead of committing.
            future.cancel()
            raise HomeAssistantError(
                "Recorder did not finish the task in time; nothing was changed"
            ) from err
        # Already committing: report the real outcome.
        return await future


# --------------------------------------------------------------------------- tasks


@dataclass(kw_only=True)
class _ResultTask(RecorderTask):
    """Recorder task that hands its result to a future and can be cancelled."""

    hass: HomeAssistant
    future: asyncio.Future
    backup_dir: str
    dry_run: bool
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _phase: str = "pending"  # pending → committing, or pending → cancelled

    def cancel(self) -> bool:
        """Event loop gave up waiting. False if the task is already committing."""
        with self._lock:
            if self._phase == "committing":
                return False
            self._phase = "cancelled"
            return True

    def begin_commit(self) -> bool:
        """Recorder thread is about to commit. False if the caller gave up."""
        with self._lock:
            if self._phase == "cancelled":
                return False
            self._phase = "committing"
            return True

    def run(self, instance: Recorder) -> None:
        """Run on the recorder thread and hand the result back to the event loop."""
        if self._phase == "cancelled":
            return
        try:
            result = self._work(instance)
        except Exception as err:  # noqa: BLE001 - passed back to the caller
            self.hass.loop.call_soon_threadsafe(_set_exception, self.future, err)
        else:
            self.hass.loop.call_soon_threadsafe(_set_result, self.future, result)

    def _work(self, instance: Recorder) -> Any:
        raise NotImplementedError

    def _finish(self, session: Any) -> None:
        """Last step inside the session: roll back a dry run or claim the commit."""
        if self.dry_run:
            session.rollback()
        elif not self.begin_commit():
            # Leaving the session with an error rolls everything back.
            raise TaskCancelledError("Cancelled after timeout, rolled back")


@dataclass(kw_only=True)
class DeleteRangeTask(_ResultTask):
    """Recorder task that deletes rows for a time range."""

    ids: list[str]
    start_ts: float
    end_ts: float
    above: float | None
    below: float | None
    include_states: bool
    include_statistics: bool
    allow_sum: bool

    def _work(self, instance: Recorder) -> dict[str, Any]:
        return _delete_range(instance, self)


@dataclass(kw_only=True)
class RestoreBackupTask(_ResultTask):
    """Recorder task that restores the rows of a backup file."""

    name: str

    def _work(self, instance: Recorder) -> dict[str, Any]:
        return _restore_backup(instance, self)


def _set_result(future: asyncio.Future, result: Any) -> None:
    if not future.done():
        future.set_result(result)


def _set_exception(future: asyncio.Future, err: Exception) -> None:
    if not future.done():
        future.set_exception(err)


# --------------------------------------------------------------------------- helpers


def _chunks(items: list, size: int = CHUNK_SIZE) -> Iterator[list]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _state_matches(state: str | None, above: float | None, below: float | None) -> bool:
    """Return True if a state row should be deleted."""
    if above is None and below is None:
        return True
    value = _to_float(state)
    if value is None:
        # unknown / unavailable / text: never deleted when a threshold is set
        return False
    return (above is not None and value > above) or (
        below is not None and value < below
    )


def _columns(table: Any) -> list:
    return list(table.__table__.columns)


def _full_rows(session: Any, table: Any, *where: Any) -> list[dict[str, Any]]:
    """All columns of the matching rows, as dicts keyed by column name."""
    cols = _columns(table)
    names = [c.name for c in cols]
    return [dict(zip(names, r)) for r in session.execute(select(*cols).where(*where)).all()]


def _existing(session: Any, column: Any, values: list, *where: Any) -> set:
    """Which of ``values`` exist in ``column`` (optionally within ``where``)."""
    found: set = set()
    for chunk in _chunks(list(values)):
        found |= {
            r[0] for r in session.execute(select(column).where(*where, column.in_(chunk))).all()
        }
    return found


def _insert(session: Any, table: Any, values: dict[str, Any]) -> Any:
    """Insert one row; returns its primary key."""
    result = session.execute(insert(table.__table__).values(**values))
    return result.inserted_primary_key[0]


# --------------------------------------------------------------------------- delete


def _delete_range(instance: Recorder, task: DeleteRangeTask) -> dict[str, Any]:
    results: dict[str, Any] = {}
    entries: list[dict[str, Any]] = []  # rows for the backup file
    written: str | None = None
    try:
        # A rolled-back session leaves the database untouched, so a refusal or an
        # error part way through deletes nothing at all.
        with session_scope(session=instance.get_session()) as session:
            stat_meta: dict[str, int] = {}
            if task.include_statistics:
                for sid in task.ids:
                    row = session.execute(
                        select(StatisticsMeta.id, StatisticsMeta.has_sum).where(
                            StatisticsMeta.statistic_id == sid
                        )
                    ).first()
                    if row is None:
                        continue
                    if row.has_sum and not task.allow_sum:
                        raise SumStatisticError(sid)
                    stat_meta[sid] = row.id

            evicted: set[int] = set()
            for sid in task.ids:
                res: dict[str, Any] = {}
                if task.include_statistics:
                    if sid in stat_meta:
                        if task.dry_run:
                            res["range_min"], res["range_max"] = _range_min_max(
                                session, stat_meta[sid], task
                            )
                        for table, period, key in STAT_TABLES:
                            res[key] = _delete_statistics(
                                session, table, period, stat_meta[sid], task, sid, key, entries
                            )
                    else:
                        res["statistics"] = "no statistics found"
                if task.include_states:
                    if "." in sid and ":" not in sid:
                        res["states"] = _delete_states(session, sid, task, entries, evicted)
                    else:
                        res["states"] = "external statistic, no history"
                results[sid] = res

            if not task.dry_run:
                if entries:
                    bk.cleanup(task.backup_dir)
                    written = bk.write_backup(task.backup_dir, _backup_header(task), entries)
                for res in results.values():
                    res["backup"] = written
            task._finish(session)
    except BaseException:
        if written is not None:
            # Nothing was deleted, so the backup would only confuse.
            (Path(task.backup_dir) / written).unlink(missing_ok=True)
        raise

    if evicted:
        # Make sure the recorder does not link the next state to a deleted row.
        states_manager = getattr(instance, "states_manager", None)
        if states_manager is not None and hasattr(states_manager, "evict_purged_state_ids"):
            states_manager.evict_purged_state_ids(evicted)
    return results


def _backup_header(task: DeleteRangeTask) -> dict[str, Any]:
    def iso(ts: float) -> str:
        return datetime.fromtimestamp(ts, timezone.utc).isoformat()

    return {
        "ids": task.ids,
        "start_time": iso(task.start_ts),
        "end_time": iso(task.end_ts),
        "above": task.above,
        "below": task.below,
        "include_states": task.include_states,
        "include_statistics": task.include_statistics,
    }


def _overlap(table: Any, period: int, metadata_id: int, task: DeleteRangeTask) -> list:
    # Every row whose period overlaps <start, end) – a bad value anywhere in an
    # hour spoils that hour's mean/min/max.
    return [
        table.metadata_id == metadata_id,
        table.start_ts > task.start_ts - period,
        table.start_ts < task.end_ts,
    ]


def _range_min_max(
    session: Any, metadata_id: int, task: DeleteRangeTask
) -> tuple[float | None, float | None]:
    """Lowest and highest value in the range, to help pick thresholds."""
    lows: list[float] = []
    highs: list[float] = []
    for table, period, _key in STAT_TABLES:
        row = session.execute(
            select(
                func.min(func.coalesce(table.min, table.mean, table.state)),
                func.max(func.coalesce(table.max, table.mean, table.state)),
            ).where(*_overlap(table, period, metadata_id, task))
        ).first()
        if row is not None:
            if (lo := _to_float(row[0])) is not None:
                lows.append(lo)
            if (hi := _to_float(row[1])) is not None:
                highs.append(hi)
    return (min(lows) if lows else None, max(highs) if highs else None)


def _delete_statistics(
    session: Any,
    table: Any,
    period: int,
    metadata_id: int,
    task: DeleteRangeTask,
    sid: str,
    key: str,
    entries: list[dict[str, Any]],
) -> int:
    conditions = _overlap(table, period, metadata_id, task)
    thresholds = []
    if task.above is not None:
        thresholds.append(func.coalesce(table.max, table.mean, table.state) > task.above)
    if task.below is not None:
        thresholds.append(func.coalesce(table.min, table.mean, table.state) < task.below)
    if thresholds:
        conditions.append(or_(*thresholds))

    if task.dry_run:
        return session.execute(
            select(func.count()).select_from(table).where(*conditions)
        ).scalar_one()

    # Read the full rows first and delete exactly those, so the backup holds
    # precisely what was removed.
    rows = _full_rows(session, table, *conditions)
    entries.extend({"table": key, "id": sid, "row": r} for r in rows)
    for chunk in _chunks([r["id"] for r in rows]):
        session.execute(
            delete(table).where(table.id.in_(chunk)).execution_options(synchronize_session=False)
        )
    return len(rows)


def _delete_states(
    session: Any,
    entity_id: str,
    task: DeleteRangeTask,
    entries: list[dict[str, Any]],
    evicted: set[int],
) -> int | str:
    metadata_id = session.execute(
        select(StatesMeta.metadata_id).where(StatesMeta.entity_id == entity_id)
    ).scalar()
    if metadata_id is None:
        return "no history found"

    if task.dry_run:
        rows = session.execute(
            select(States.state_id, States.state).where(
                States.metadata_id == metadata_id,
                States.last_updated_ts >= task.start_ts,
                States.last_updated_ts < task.end_ts,
            )
        ).all()
        return sum(1 for r in rows if _state_matches(r.state, task.above, task.below))

    rows = [
        r
        for r in _full_rows(
            session,
            States,
            States.metadata_id == metadata_id,
            States.last_updated_ts >= task.start_ts,
            States.last_updated_ts < task.end_ts,
        )
        if _state_matches(r["state"], task.above, task.below)
    ]
    if not rows:
        return 0
    state_ids = [r["state_id"] for r in rows]
    deleted = set(state_ids)
    entries.extend({"table": "states", "id": entity_id, "row": r} for r in rows)

    # Attributes stay in the database; back them up too in case HA cleans them up.
    attr_ids = sorted({r["attributes_id"] for r in rows if r["attributes_id"] is not None})
    for chunk in _chunks(attr_ids):
        for a in _full_rows(session, StateAttributes, StateAttributes.attributes_id.in_(chunk)):
            entries.append({"table": "state_attributes", "id": entity_id, "row": a})

    for chunk in _chunks(state_ids):
        # states.old_state_id references states.state_id: remember and clear the
        # links of rows that stay, so a restore can put them back.
        for r in session.execute(
            select(States.state_id, States.old_state_id).where(States.old_state_id.in_(chunk))
        ).all():
            if r.state_id not in deleted:
                entries.append(
                    {
                        "table": LINK,
                        "id": entity_id,
                        "row": {"state_id": r.state_id, "old_state_id": r.old_state_id},
                    }
                )
        session.execute(
            update(States)
            .where(States.old_state_id.in_(chunk))
            .values(old_state_id=None)
            .execution_options(synchronize_session=False)
        )
        session.execute(
            delete(States)
            .where(States.state_id.in_(chunk))
            .execution_options(synchronize_session=False)
        )
    evicted |= deleted
    return len(state_ids)


# --------------------------------------------------------------------------- restore


def _restore_backup(instance: Recorder, task: RestoreBackupTask) -> dict[str, Any]:
    path = bk.resolve(task.backup_dir, task.name)
    header, entries = bk.read_backup(path)
    by_id: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for e in entries:
        by_id.setdefault(e["id"], {}).setdefault(e["table"], []).append(e["row"])

    results: dict[str, Any] = {}
    with session_scope(session=instance.get_session()) as session:
        for sid in header.get("ids", []):
            tables = by_id.get(sid, {})
            res: dict[str, Any] = {"conflicts": 0}
            if any(tables.get(key) for _t, _p, key in STAT_TABLES):
                meta_id = session.execute(
                    select(StatisticsMeta.id).where(StatisticsMeta.statistic_id == sid)
                ).scalar()
                for table, _period, key in STAT_TABLES:
                    if meta_id is None:
                        res[key] = "statistic no longer exists"
                        continue
                    done, conflicts = _restore_statistics(
                        session, table, meta_id, tables.get(key, [])
                    )
                    res[key] = done
                    res["conflicts"] += conflicts
            if tables.get("states"):
                meta_id = session.execute(
                    select(StatesMeta.metadata_id).where(StatesMeta.entity_id == sid)
                ).scalar()
                if meta_id is None:
                    res["states"] = "entity no longer has history"
                else:
                    done, conflicts = _restore_states(
                        session,
                        meta_id,
                        tables["states"],
                        tables.get("state_attributes", []),
                        tables.get(LINK, []),
                    )
                    res["states"] = done
                    res["conflicts"] += conflicts
            results[sid] = res
        task._finish(session)
    return results


def _restore_statistics(
    session: Any, table: Any, meta_id: int, rows: list[dict[str, Any]]
) -> tuple[int, int]:
    """Insert rows whose (metadata_id, start_ts) slot is free. Returns (inserted, conflicts)."""
    if not rows:
        return 0, 0
    names = {c.name for c in _columns(table)}
    taken = _existing(session, table.start_ts, [r["start_ts"] for r in rows], table.metadata_id == meta_id)
    used_ids = _existing(session, table.id, [r["id"] for r in rows])
    inserted = conflicts = 0
    for row in rows:
        if row["start_ts"] in taken:
            conflicts += 1
            continue
        values = {k: v for k, v in row.items() if k in names}
        values["metadata_id"] = meta_id
        if row["id"] in used_ids:
            del values["id"]
        _insert(session, table, values)
        taken.add(row["start_ts"])
        inserted += 1
    return inserted, conflicts


def _restore_states(
    session: Any,
    meta_id: int,
    rows: list[dict[str, Any]],
    attrs: list[dict[str, Any]],
    links: list[dict[str, Any]],
) -> tuple[int, int]:
    """Insert states that are not there yet (same entity and last_updated_ts).

    Keeps the original state_id when it is free, otherwise takes a new one and
    re-links old_state_id. Returns (inserted, conflicts).
    """
    attr_map = _restore_attributes(
        session, {r["attributes_id"] for r in rows if r["attributes_id"] is not None}, attrs
    )
    names = {c.name for c in _columns(States)}
    rows = sorted(rows, key=lambda r: (r["last_updated_ts"], r["state_id"]))
    taken = _existing(
        session, States.last_updated_ts, [r["last_updated_ts"] for r in rows], States.metadata_id == meta_id
    )
    used_ids = _existing(session, States.state_id, [r["state_id"] for r in rows])

    id_map: dict[int, int] = {}  # backup state_id → state_id now
    inserted = conflicts = 0
    for row in rows:
        if row["last_updated_ts"] in taken:
            conflicts += 1
            continue
        values = {k: v for k, v in row.items() if k in names}
        values["metadata_id"] = meta_id
        values["old_state_id"] = None  # set below, once every target exists
        if row["attributes_id"] is not None:
            values["attributes_id"] = attr_map.get(row["attributes_id"])
        if row["state_id"] in used_ids:
            del values["state_id"]
        id_map[row["state_id"]] = _insert(session, States, values)
        taken.add(row["last_updated_ts"])
        inserted += 1

    # old_state_id of restored rows: a restored row, or a row that still exists.
    outside = [
        r["old_state_id"]
        for r in rows
        if r["state_id"] in id_map and r["old_state_id"] is not None and r["old_state_id"] not in id_map
    ]
    still_there = _existing(session, States.state_id, outside)
    for row in rows:
        old = row["old_state_id"]
        if row["state_id"] not in id_map or old is None:
            continue
        target = id_map.get(old, old if old in still_there else None)
        if target is not None:
            _set_old_state(session, id_map[row["state_id"]], target)

    # Links from rows that stayed to rows that were deleted (cleared on delete).
    for link in links:
        target = id_map.get(link["old_state_id"])
        if target is None:
            continue
        current = session.execute(
            select(States.old_state_id).where(States.state_id == link["state_id"])
        ).first()
        if current is not None and current[0] is None:
            _set_old_state(session, link["state_id"], target)
    return inserted, conflicts


def _set_old_state(session: Any, state_id: int, old_state_id: int) -> None:
    session.execute(
        update(States)
        .where(States.state_id == state_id)
        .values(old_state_id=old_state_id)
        .execution_options(synchronize_session=False)
    )


def _restore_attributes(
    session: Any, needed: set[int], attrs: list[dict[str, Any]]
) -> dict[int, int | None]:
    """Map each backed-up attributes_id to a row that exists now."""
    backup = {a["attributes_id"]: a for a in attrs}
    existing = {
        r[0]: r[1]
        for chunk in _chunks(sorted(needed))
        for r in session.execute(
            select(StateAttributes.attributes_id, StateAttributes.hash).where(
                StateAttributes.attributes_id.in_(chunk)
            )
        ).all()
    }
    names = {c.name for c in _columns(StateAttributes)}
    out: dict[int, int | None] = {}
    for aid in sorted(needed):
        saved = backup.get(aid)
        if aid in existing and (saved is None or existing[aid] == saved.get("hash")):
            out[aid] = aid
            continue
        if saved is None:
            out[aid] = None  # gone and not in the backup: restore without attributes
            continue
        same = None
        if saved.get("hash") is not None and saved.get("shared_attrs") is not None:
            same = session.execute(
                select(StateAttributes.attributes_id).where(
                    StateAttributes.hash == saved["hash"],
                    StateAttributes.shared_attrs == saved["shared_attrs"],
                )
            ).first()
        if same is not None:
            out[aid] = same[0]
            continue
        values = {k: v for k, v in saved.items() if k in names}
        if aid in existing:
            del values["attributes_id"]
        out[aid] = _insert(session, StateAttributes, values)
    return out
