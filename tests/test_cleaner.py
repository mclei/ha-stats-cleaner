"""Tests of stats_cleaner/cleaner.py against a real SQLite DB with the HA recorder schema.

Every test compares the whole database before and after: rows that must go are gone,
and *every other row of every table is byte-for-byte unchanged*.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import gzip
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from types import SimpleNamespace

import pytest

import ha_stubs

HOLDER: dict = {}
cleaner = ha_stubs.install(HOLDER)
bk = sys.modules["stats_cleaner.backup"]

TZ = ha_stubs.HA_TZ
BASE = datetime(2026, 11, 20, 0, 0, tzinfo=TZ)  # local midnight
B = BASE.timestamp()
H = 3600
M5 = 300

WIND, TEMP, ENERGY, EXT = 1, 2, 3, 4
WIND_SM, TEMP_SM, OTHER_SM = 1, 2, 3


def ts(hours: float) -> float:
    return B + hours * H


def at(hours: float) -> datetime:
    return BASE + timedelta(hours=hours)


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "home-assistant_v2.db")
    con = sqlite3.connect(path)
    con.executescript(ha_stubs.DDL)
    ha_stubs.FakeHass.CONFIG_DIR = str(tmp_path)
    con.executemany(
        "INSERT INTO statistics_meta VALUES (?,?,?,?,?,?,?)",
        [
            (WIND, "sensor.wind", "recorder", "m/s", 1, 0, None),
            (TEMP, "sensor.temp", "recorder", "°C", 1, 0, None),
            (ENERGY, "sensor.energy", "recorder", "kWh", 0, 1, None),
            (EXT, "sensor:ext", "sensor", "°C", 1, 0, None),
        ],
    )
    for table, step, span in (("statistics", H, 48 * H), ("statistics_short_term", M5, 24 * H)):
        rows = []
        for meta in (WIND, TEMP, ENERGY, EXT):
            for i, start in enumerate(range(int(B), int(B + span), step)):
                h = (start - B) / H
                mean, mn, mx, state, sm = 5.0, 3.0, 7.0, None, None
                if meta == WIND and 10 <= h < 13:
                    mx = 150.0  # broken anemometer spike
                if meta == WIND and 20 <= h < 21:
                    mn = -40.0
                if meta == WIND and 30 <= h < 31:
                    mean, mn, mx = 200.0, None, None  # mean-only row
                if meta == ENERGY:
                    mean = mn = mx = None
                    state, sm = 1000 + i, float(i)
                rows.append((None, start, meta, float(start), mean, mn, mx, None, state, sm))
        con.executemany(f"INSERT INTO {table} VALUES (?,?,?,?,?,?,?,?,?,?)", rows)

    con.executemany(
        "INSERT INTO states_meta VALUES (?,?)",
        [(WIND_SM, "sensor.wind"), (TEMP_SM, "sensor.temp"), (OTHER_SM, "sensor.other")],
    )
    sid = 0
    for meta in (WIND_SM, TEMP_SM, OTHER_SM):
        prev = None
        for k in range(48 * 6):  # every 10 min for 48 h
            t = B + k * 600
            h = k / 6
            value = "5.0"
            if meta == WIND_SM and 10 <= h < 13:
                value = "150"
            if meta == WIND_SM and 20 <= h < 21:
                value = "-40"
            if meta == WIND_SM and k % 37 == 0:
                value = "unavailable"
            if meta == WIND_SM and k % 41 == 0:
                value = "unknown"
            sid += 1
            con.execute(
                "INSERT INTO states (state_id, state, last_updated_ts, last_changed_ts, old_state_id, attributes_id,"
                " metadata_id, last_reported_ts, context_id_bin) VALUES (?,?,?,?,?,?,?,?,?)",
                (sid, value, t, t, prev, None, meta, t, bytes([meta, k % 256, 0xFF, 0x00])),
            )
            prev = sid
    con.commit()
    con.close()
    HOLDER["recorder"] = ha_stubs.FakeRecorder(path)
    return path


def snapshot(path: str) -> dict[str, set[tuple]]:
    con = sqlite3.connect(path)
    snap = {t: set(con.execute(f"SELECT * FROM {t}")) for t in
            ("statistics", "statistics_short_term", "statistics_meta", "states", "states_meta", "state_attributes")}
    con.close()
    return snap


def fk_violations(path: str) -> list:
    con = sqlite3.connect(path)
    v = con.execute("PRAGMA foreign_key_check").fetchall()
    con.close()
    return v


def run(ids, start, end, **kw):
    async def go():
        return await cleaner.async_delete_range(ha_stubs.FakeHass(), ids, start, end, **kw)

    return asyncio.run(go())


def counts(res):
    """Results without the backup file name."""
    return {sid: {k: v for k, v in r.items() if k != "backup"} for sid, r in res.items()}


def removed(before, after, table):
    return before[table] - after[table]


def removed_ids(before, after, table="states"):
    return {r[0] for r in before[table]} - {r[0] for r in after[table]}


def assert_nothing_else_changed(before, after, allowed: dict[str, set]):
    """Only rows listed in `allowed` may have disappeared; nothing may be added or modified,
    except states whose only change is old_state_id → NULL."""
    for table in before:
        gone = before[table] - after[table]
        new = after[table] - before[table]
        if table == "states":
            # rows that only had old_state_id cleared
            gone_ids = {r[0]: r for r in gone}
            for r in new:
                orig = gone_ids.pop(r[0], None)
                assert orig is not None, f"new row in states: {r}"
                assert r[:4] + r[5:] == orig[:4] + orig[5:] and r[4] is None, (orig, r)
            gone = set(gone_ids.values())
        else:
            assert not new, f"{table}: unexpected new/modified rows {sorted(new)[:3]}"
        assert gone == allowed.get(table, set()), (
            f"{table}: deleted {len(gone)} rows, expected {len(allowed.get(table, set()))}; "
            f"unexpected: {sorted(gone - allowed.get(table, set()))[:3]}; "
            f"missing: {sorted(allowed.get(table, set()) - gone)[:3]}"
        )


def rows(snap, table, pred):
    return {r for r in snap[table] if pred(r)}


# statistics row: (id, created_ts, metadata_id, start_ts, mean, min, max, last_reset_ts, state, sum)
# states row:     (state_id, state, last_updated_ts, last_changed_ts, old_state_id, attributes_id, metadata_id)


def test_whole_hours_delete_only_target(db):
    before = snapshot(db)
    res = run(["sensor.wind"], at(10), at(13))
    after = snapshot(db)
    exp_lts = rows(before, "statistics", lambda r: r[2] == WIND and ts(10) <= r[3] < ts(13))
    exp_sts = rows(before, "statistics_short_term", lambda r: r[2] == WIND and ts(10) <= r[3] < ts(13))
    exp_st = rows(before, "states", lambda r: r[6] == WIND_SM and ts(10) <= r[2] < ts(13))
    assert len(exp_lts) == 3 and len(exp_sts) == 36 and len(exp_st) == 18
    assert_nothing_else_changed(before, after, {"statistics": exp_lts, "statistics_short_term": exp_sts, "states": exp_st})
    assert counts(res) == {"sensor.wind": {"statistics": 3, "statistics_short_term": 36, "states": 18}}
    assert not fk_violations(db)


def test_partial_hours_delete_overlapping_rows(db):
    before = snapshot(db)
    start, end = at(10.5), at(11.25)  # 10:30 – 11:15
    res = run(["sensor.wind"], start, end)
    after = snapshot(db)
    s, e = start.timestamp(), end.timestamp()
    exp_lts = rows(before, "statistics", lambda r: r[2] == WIND and r[3] < e and r[3] + H > s)
    exp_sts = rows(before, "statistics_short_term", lambda r: r[2] == WIND and r[3] < e and r[3] + M5 > s)
    exp_st = rows(before, "states", lambda r: r[6] == WIND_SM and s <= r[2] < e)
    assert {r[3] for r in exp_lts} == {ts(10), ts(11)}
    assert min(r[3] for r in exp_sts) == s and max(r[3] for r in exp_sts) == e - M5
    assert_nothing_else_changed(before, after, {"statistics": exp_lts, "statistics_short_term": exp_sts, "states": exp_st})
    assert res["sensor.wind"]["statistics"] == 2


def test_rows_touching_range_edges_are_kept(db):
    """The hour ending exactly at start and the hour starting exactly at end stay."""
    before = snapshot(db)
    run(["sensor.wind"], at(5), at(6))
    after = snapshot(db)
    kept_starts = {r[3] for r in after["statistics"] if r[2] == WIND}
    assert ts(4) in kept_starts and ts(6) in kept_starts and ts(5) not in kept_starts
    assert len(removed(before, after, "statistics")) == 1


def test_thresholds(db):
    before = snapshot(db)
    res = run(["sensor.wind"], at(0), at(48), above=100, below=-10)
    after = snapshot(db)

    def bad_stat(r):
        hi = r[6] if r[6] is not None else (r[4] if r[4] is not None else r[8])
        lo = r[5] if r[5] is not None else (r[4] if r[4] is not None else r[8])
        return r[2] == WIND and ((hi is not None and hi > 100) or (lo is not None and lo < -10))

    def bad_state(r):
        try:
            v = float(r[1])
        except ValueError:
            return False
        return r[6] == WIND_SM and (v > 100 or v < -10)

    exp_lts = rows(before, "statistics", bad_stat)
    exp_sts = rows(before, "statistics_short_term", bad_stat)
    exp_st = rows(before, "states", bad_state)
    assert {round((r[3] - B) / H) for r in exp_lts} == {10, 11, 12, 20, 30}  # incl. mean-only row
    assert_nothing_else_changed(before, after, {"statistics": exp_lts, "statistics_short_term": exp_sts, "states": exp_st})
    # unavailable / unknown survive
    assert any(r[1] in ("unavailable", "unknown") for r in after["states"] if r[6] == WIND_SM)
    assert res["sensor.wind"]["states"] == len(exp_st)
    assert not fk_violations(db)


def test_dry_run_changes_nothing_and_matches_real_run(db):
    before = snapshot(db)
    dry = run(["sensor.wind", "sensor.temp"], at(9.5), at(21), above=100, dry_run=True)
    assert snapshot(db) == before
    assert dry["sensor.wind"]["range_min"] == -40.0 and dry["sensor.wind"]["range_max"] == 150.0
    real = run(["sensor.wind", "sensor.temp"], at(9.5), at(21), above=100)
    for sid in real:
        for k in ("statistics", "statistics_short_term", "states"):
            assert real[sid][k] == dry[sid][k], (sid, k)
    assert counts(real)["sensor.temp"] == {"statistics": 0, "statistics_short_term": 0, "states": 0}


def test_sum_statistic_refused_and_nothing_deleted(db):
    before = snapshot(db)
    with pytest.raises(cleaner.SumStatisticError):
        run(["sensor.wind", "sensor.energy"], at(0), at(48))
    assert snapshot(db) == before


def test_sum_statistic_allowed(db):
    before = snapshot(db)
    res = run(["sensor.energy"], at(1), at(3), allow_sum=True)
    after = snapshot(db)
    exp_lts = rows(before, "statistics", lambda r: r[2] == ENERGY and ts(1) <= r[3] < ts(3))
    exp_sts = rows(before, "statistics_short_term", lambda r: r[2] == ENERGY and ts(1) <= r[3] < ts(3))
    assert_nothing_else_changed(before, after, {"statistics": exp_lts, "statistics_short_term": exp_sts})
    assert res["sensor.energy"]["states"] == "no history found"


def test_old_state_links_cleared_and_recorder_evicted(db):
    before = snapshot(db)
    run(["sensor.wind"], at(10), at(13))
    after = snapshot(db)
    deleted = removed_ids(before, after)
    assert len(deleted) == 18
    first_after = min((r for r in after["states"] if r[6] == WIND_SM and r[2] >= ts(13)), key=lambda r: r[2])
    assert first_after[4] is None  # pointed to a deleted row before
    assert not any(r[4] in deleted for r in after["states"])
    assert HOLDER["recorder"].states_manager.evicted == deleted
    # sensor.temp chain untouched
    assert rows(before, "states", lambda r: r[6] == TEMP_SM) == rows(after, "states", lambda r: r[6] == TEMP_SM)
    assert not fk_violations(db)


def test_large_delete_is_chunked(db):
    con = sqlite3.connect(db)
    con.execute("INSERT INTO states_meta VALUES (10, 'sensor.busy')")
    prev = None
    for i in range(1300):
        cur = con.execute("INSERT INTO states (state, last_updated_ts, last_changed_ts, old_state_id, metadata_id) "
                          "VALUES ('1', ?, ?, ?, 10)", (ts(1) + i, ts(1) + i, prev))
        prev = cur.lastrowid
    con.commit()
    con.close()
    before = snapshot(db)
    ha_stubs.SQL_LOG.clear()
    res = run(["sensor.busy"], at(0), at(2))
    after = snapshot(db)
    assert res["sensor.busy"]["states"] == 1300
    exp = rows(before, "states", lambda r: r[6] == 10)
    assert_nothing_else_changed(before, after, {"states": exp})
    assert max(s.count("?") for s in ha_stubs.SQL_LOG) <= 501
    assert not fk_violations(db)


def test_naive_datetime_is_ha_local_time(db):
    before = snapshot(db)
    run(["sensor.temp"], datetime(2026, 11, 20, 10, 0), datetime(2026, 11, 20, 11, 0), include_states=False)
    after = snapshot(db)
    gone = removed(before, after, "statistics")
    assert {r[3] for r in gone} == {ts(10)}  # 10:00 Prague, not 10:00 UTC


def test_aware_utc_datetime(db):
    before = snapshot(db)
    start = at(10).astimezone(timezone.utc)
    run(["sensor.temp"], start, start + timedelta(hours=1), include_states=False)
    assert {r[3] for r in removed(before, snapshot(db), "statistics")} == {ts(10)}


def test_external_statistic_has_no_history(db):
    before = snapshot(db)
    res = run(["sensor:ext"], at(0), at(1))
    after = snapshot(db)
    exp_lts = rows(before, "statistics", lambda r: r[2] == EXT and r[3] < ts(1))
    exp_sts = rows(before, "statistics_short_term", lambda r: r[2] == EXT and r[3] < ts(1))
    assert_nothing_else_changed(before, after, {"statistics": exp_lts, "statistics_short_term": exp_sts})
    assert res["sensor:ext"]["states"] == "external statistic, no history"


def test_include_flags(db):
    before = snapshot(db)
    run(["sensor.wind"], at(0), at(2), include_states=False)
    after = snapshot(db)
    assert after["states"] == before["states"]
    before = after
    run(["sensor.wind"], at(2), at(4), include_statistics=False)
    after = snapshot(db)
    assert after["statistics"] == before["statistics"]
    assert after["statistics_short_term"] == before["statistics_short_term"]
    assert len(removed_ids(before, after)) == 12


def test_unknown_ids_delete_nothing(db):
    before = snapshot(db)
    res = run(["sensor.nope"], at(0), at(48))
    assert snapshot(db) == before
    assert counts(res) == {"sensor.nope": {"statistics": "no statistics found", "states": "no history found"}}


def test_similar_entity_ids_not_matched(db):
    """No LIKE / prefix matching: sensor.win must not touch sensor.wind."""
    before = snapshot(db)
    run(["sensor.win", "sensor.wind_gust"], at(0), at(48))
    assert snapshot(db) == before


@pytest.mark.parametrize(
    "kw, msg",
    [
        ({"ids": [], "start": at(0), "end": at(1)}, "No entity"),
        ({"ids": ["sensor.wind"], "start": at(1), "end": at(1)}, "later"),
        ({"ids": ["sensor.wind"], "start": at(2), "end": at(1)}, "later"),
        ({"ids": ["sensor.wind"], "start": at(0), "end": at(1), "include_states": False, "include_statistics": False}, "Nothing"),
    ],
)
def test_validation(db, kw, msg):
    before = snapshot(db)
    ids, start, end = kw.pop("ids"), kw.pop("start"), kw.pop("end")
    with pytest.raises(ha_stubs.ServiceValidationError, match=msg):
        run(ids, start, end, **kw)
    assert snapshot(db) == before


def test_error_midway_rolls_back_everything(db, monkeypatch):
    """A DB error after statistics were deleted must not leave a partial delete."""
    before = snapshot(db)
    orig = cleaner._delete_states

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cleaner, "_delete_states", boom)
    with pytest.raises(sqlite3.OperationalError):
        run(["sensor.wind"], at(0), at(48))
    monkeypatch.setattr(cleaner, "_delete_states", orig)
    assert snapshot(db) == before


def run_joined(ids, start, end, **kw):
    """Like run(), but keeps the loop alive until the recorder thread has finished."""

    async def go():
        try:
            return await cleaner.async_delete_range(ha_stubs.FakeHass(), ids, start, end, **kw)
        finally:
            for t in HOLDER["recorder"].threads:
                await asyncio.to_thread(t.join)

    return asyncio.run(go())


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize("key", ["above", "below"])
def test_non_finite_thresholds_refused(db, key, value):
    """NaN is above every number on PostgreSQL: `< NaN` would match every row."""
    before = snapshot(db)
    with pytest.raises(ha_stubs.ServiceValidationError, match="finite"):
        run(["sensor.wind"], at(0), at(48), **{key: value})
    assert snapshot(db) == before
    assert not HOLDER["recorder"].threads  # refused before reaching the recorder


@pytest.mark.parametrize("above, below", [(0, 50), (10, 10)])
def test_inverted_thresholds_refused(db, above, below):
    """`x > 0 OR x < 50` is true for every value: a swapped pair would wipe the range."""
    before = snapshot(db)
    with pytest.raises(ha_stubs.ServiceValidationError, match="lower than"):
        run(["sensor.wind"], at(0), at(48), above=above, below=below)
    assert snapshot(db) == before
    assert not HOLDER["recorder"].threads


def test_only_below_threshold(db):
    """Expected rows are spelled out by hand, not computed with the code's own rules."""
    before = snapshot(db)
    res = run(["sensor.wind"], at(0), at(48), below=-10)
    after = snapshot(db)
    # only hour 20 has min -40; the mean-only row (mean 200) and the 150 spike stay
    exp_lts = rows(before, "statistics", lambda r: r[2] == WIND and r[3] == ts(20))
    exp_sts = rows(before, "statistics_short_term", lambda r: r[2] == WIND and ts(20) <= r[3] < ts(21))
    exp_st = rows(before, "states", lambda r: r[6] == WIND_SM and r[1] == "-40")
    # 6 states in hour 20, one of them is "unknown" (k=123) and stays
    assert len(exp_lts) == 1 and len(exp_sts) == 12 and len(exp_st) == 5
    assert_nothing_else_changed(before, after, {"statistics": exp_lts, "statistics_short_term": exp_sts, "states": exp_st})
    assert counts(res)["sensor.wind"] == {"statistics": 1, "statistics_short_term": 12, "states": 5}
    assert not fk_violations(db)


def test_state_values_with_thresholds(db):
    """Which state strings count as numbers (ZADANI §3: float(state)), listed explicitly."""
    values = {
        "5": False, "10": False, "-10": False,  # inside the limits (inclusive)
        "10.5": True, "-11": True, "1e3": True, " 50 ": True, "inf": True, "-inf": True,
        "nan": False, "": False, "unknown": False, "unavailable": False, "abc": False, "12abc": False,
        None: False,
    }
    con = sqlite3.connect(db)
    con.execute("INSERT INTO states_meta VALUES (20, 'sensor.odd')")
    ids = {}
    for i, v in enumerate(values):
        cur = con.execute("INSERT INTO states (state, last_updated_ts, last_changed_ts, metadata_id) "
                          "VALUES (?, ?, ?, 20)", (v, ts(1) + i, ts(1) + i))
        ids[cur.lastrowid] = v
    con.commit()
    con.close()
    before = snapshot(db)
    run(["sensor.odd"], at(0), at(2), above=10, below=-10)
    after = snapshot(db)
    exp = rows(before, "states", lambda r: r[0] in ids and values[ids[r[0]]])
    assert {ids[r[0]] for r in exp} == {k for k, d in values.items() if d}
    assert_nothing_else_changed(before, after, {"states": exp})


def test_timeout_before_commit_deletes_nothing(db, monkeypatch):
    """The caller gave up: the task must roll back, not commit later behind its back."""
    before = snapshot(db)
    monkeypatch.setattr(cleaner, "TASK_TIMEOUT", 0.3)
    orig = cleaner._delete_states

    def slow(*a, **k):
        time.sleep(1.0)
        return orig(*a, **k)

    monkeypatch.setattr(cleaner, "_delete_states", slow)
    with pytest.raises(ha_stubs.HomeAssistantError, match="nothing was changed"):
        run_joined(["sensor.wind"], at(0), at(48))
    assert snapshot(db) == before
    assert backup_files(db) == []  # no backup of a deletion that did not happen


def test_timeout_while_committing_reports_real_result(db, monkeypatch):
    """Once the commit has started the caller waits for it instead of reporting failure."""
    before = snapshot(db)
    monkeypatch.setattr(cleaner, "TASK_TIMEOUT", 0.3)
    orig = ha_stubs.Session.commit

    def slow_commit(self):
        time.sleep(1.0)
        orig(self)

    monkeypatch.setattr(ha_stubs.Session, "commit", slow_commit)
    res = run_joined(["sensor.wind"], at(10), at(13))
    after = snapshot(db)
    exp_lts = rows(before, "statistics", lambda r: r[2] == WIND and ts(10) <= r[3] < ts(13))
    exp_sts = rows(before, "statistics_short_term", lambda r: r[2] == WIND and ts(10) <= r[3] < ts(13))
    exp_st = rows(before, "states", lambda r: r[6] == WIND_SM and ts(10) <= r[2] < ts(13))
    assert_nothing_else_changed(before, after, {"statistics": exp_lts, "statistics_short_term": exp_sts, "states": exp_st})
    assert counts(res) == {"sensor.wind": {"statistics": 3, "statistics_short_term": 36, "states": 18}}


# --------------------------------------------------------------------------- action delete_range

class _Services:
    def __init__(self):
        self.handlers = {}

    def async_register(self, domain, service, handler, **kw):
        self.handlers[(domain, service)] = handler


class _Auth:
    USERS = {
        "admin": SimpleNamespace(id="admin", is_admin=True),
        "user": SimpleNamespace(id="user", is_admin=False),
    }

    async def async_get_user(self, user_id):
        return self.USERS.get(user_id)


def call_action(user_id, **data):
    integration = ha_stubs.load_integration_init()

    async def go():
        hass = ha_stubs.FakeHass()
        hass.services, hass.auth = _Services(), _Auth()
        await integration.async_setup(hass, {})
        handler = hass.services.handlers[("stats_cleaner", "delete_range")]
        call = SimpleNamespace(
            data={"include_states": True, "include_statistics": True, "allow_sum": False,
                  "dry_run": False, **data},
            context=SimpleNamespace(user_id=user_id),
            return_response=True,
        )
        return await handler(call)

    return asyncio.run(go())


@pytest.mark.parametrize("user_id, error", [("user", ha_stubs.Unauthorized), ("ghost", ha_stubs.UnknownUser)])
def test_action_refused_for_non_admin(db, user_id, error):
    before = snapshot(db)
    with pytest.raises(error):
        call_action(user_id, entity_id=["sensor.energy"], start_time=at(0), end_time=at(48), allow_sum=True)
    assert snapshot(db) == before
    assert not HOLDER["recorder"].threads


@pytest.mark.parametrize("user_id", ["admin", None])  # None: automation / script run by HA
def test_action_allowed_for_admin_and_automations(db, user_id):
    before = snapshot(db)
    res = call_action(user_id, entity_id=["sensor.wind"], start_time=at(10), end_time=at(13))
    after = snapshot(db)
    exp_lts = rows(before, "statistics", lambda r: r[2] == WIND and ts(10) <= r[3] < ts(13))
    exp_sts = rows(before, "statistics_short_term", lambda r: r[2] == WIND and ts(10) <= r[3] < ts(13))
    exp_st = rows(before, "states", lambda r: r[6] == WIND_SM and ts(10) <= r[2] < ts(13))
    assert_nothing_else_changed(before, after, {"statistics": exp_lts, "statistics_short_term": exp_sts, "states": exp_st})
    assert counts(res["results"]) == {"sensor.wind": {"statistics": 3, "statistics_short_term": 36, "states": 18}}


# --------------------------------------------------------------------------- backup and restore

COLS = {name: [c.name for c in t.columns] for name, t in
        ((t._tname, t) for t in ha_stubs.TABLES.values())}


def backup_dir(db) -> Path:
    return Path(db).parent / "stats_cleaner_backups"


def backup_files(db) -> list[str]:
    d = backup_dir(db)
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def as_tuple(table, row: dict) -> tuple:
    return tuple(row[c] for c in COLS[table])


def restore(name, **kw):
    async def go():
        return await cleaner.async_restore_backup(ha_stubs.FakeHass(), name, **kw)

    return asyncio.run(go())


def add_attributes(db):
    """Give some sensor.wind states attributes (shared rows, like the recorder does)."""
    con = sqlite3.connect(db)
    con.executemany("INSERT INTO state_attributes VALUES (?,?,?)",
                    [(1, 111, '{"unit_of_measurement":"m/s"}'), (2, 222, '{"unit_of_measurement":"km/h"}')])
    con.execute("UPDATE states SET attributes_id = 1 WHERE metadata_id = ? AND state_id % 2 = 0", (WIND_SM,))
    con.execute("UPDATE states SET attributes_id = 2 WHERE metadata_id = ? AND state_id % 2 = 1", (WIND_SM,))
    con.execute("UPDATE states SET attributes_id = 1 WHERE metadata_id = ?", (TEMP_SM,))
    con.commit()
    con.close()


def test_backup_holds_exactly_the_deleted_rows(db):
    add_attributes(db)
    before = snapshot(db)
    res = run(["sensor.wind"], at(9.5), at(21), above=100, below=-10)
    after = snapshot(db)
    name = res["sensor.wind"]["backup"]
    assert backup_files(db) == [name]
    header, entries = bk.read_backup(backup_dir(db) / name)
    assert header["ids"] == ["sensor.wind"] and header["above"] == 100 and header["below"] == -10
    for table in ("statistics", "statistics_short_term", "states"):
        saved = {as_tuple(table, e["row"]) for e in entries if e["table"] == table}
        gone = removed_ids(before, after, table)
        assert saved == {r for r in before[table] if r[0] in gone}, table
        assert header["counts"]["sensor.wind"][table] == len(saved)
    # links of surviving rows that were cleared
    links = {(e["row"]["state_id"], e["row"]["old_state_id"]) for e in entries if e["table"] == "old_state_link"}
    cleared = {(r[0], r[4]) for r in before["states"] if r[4] in removed_ids(before, after) and r[0] not in removed_ids(before, after)}
    assert links == cleared and links
    # attributes referenced by deleted states (still in the DB, backed up anyway)
    assert {e["row"]["attributes_id"] for e in entries if e["table"] == "state_attributes"} == {1, 2}
    # bytes survive the JSON encoding
    assert all(isinstance(e["row"]["context_id_bin"], bytes) for e in entries if e["table"] == "states")


def test_dry_run_and_nothing_deleted_write_no_backup(db):
    res = run(["sensor.wind"], at(0), at(48), dry_run=True)
    assert "backup" not in res["sensor.wind"]
    res = run(["sensor.nope"], at(0), at(48))
    assert res["sensor.nope"]["backup"] is None
    assert backup_files(db) == []


def test_delete_and_restore_gives_back_the_identical_database(db):
    add_attributes(db)
    before = snapshot(db)
    res = run(["sensor.wind", "sensor:ext"], at(9.5), at(21))
    assert snapshot(db) != before
    name = res["sensor.wind"]["backup"]
    # HA may clean up attributes no state uses any more: the backup brings them back
    con = sqlite3.connect(db)
    con.execute("DELETE FROM state_attributes WHERE attributes_id = 2")
    con.commit()
    con.close()

    deleted = snapshot(db)
    dry = restore(name, dry_run=True)
    assert snapshot(db) == deleted  # dry run changes nothing
    real = restore(name)
    assert real == dry
    assert real["sensor.wind"] == {"statistics": 12, "statistics_short_term": 138, "states": 69, "conflicts": 0}
    assert real["sensor:ext"]["statistics"] == 12 and real["sensor:ext"]["conflicts"] == 0
    assert snapshot(db) == before
    assert not fk_violations(db)


def test_restore_twice_only_conflicts(db):
    before = snapshot(db)
    name = run(["sensor.wind"], at(10), at(13))["sensor.wind"]["backup"]
    restore(name)
    again = restore(name)
    assert again["sensor.wind"] == {"statistics": 0, "statistics_short_term": 0, "states": 0, "conflicts": 3 + 36 + 18}
    assert snapshot(db) == before


def test_restore_when_ids_and_slots_were_taken_meanwhile(db):
    """A recompiled hour is kept (conflict); a reused state_id gets a new id and the chain is re-linked."""
    before = snapshot(db)
    name = run(["sensor.wind"], at(10), at(13))["sensor.wind"]["backup"]
    gone = removed_ids(before, snapshot(db))
    reused = min(gone)
    con = sqlite3.connect(db)
    # recorder recompiled hour 11 meanwhile, and another sensor's new state got a reused state_id
    con.execute("INSERT INTO statistics (created_ts, metadata_id, start_ts, mean, min, max) VALUES (?,?,?,?,?,?)",
                (ts(11), WIND, ts(11), 9.0, 8.0, 10.0))
    con.execute("INSERT INTO states (state_id, state, last_updated_ts, last_changed_ts, metadata_id) VALUES (?,?,?,?,?)",
                (reused, "1", ts(47.9), ts(47.9), TEMP_SM))
    con.commit()
    con.close()
    mid = snapshot(db)
    res = restore(name)
    after = snapshot(db)
    assert res["sensor.wind"] == {"statistics": 2, "statistics_short_term": 36, "states": 18, "conflicts": 1}
    # the recompiled hour is untouched, nothing else of other sensors changed
    assert {r for r in after["statistics"] if r[2] == WIND and r[3] == ts(11)} == \
           {r for r in mid["statistics"] if r[2] == WIND and r[3] == ts(11)}
    # rows present before the restore stay as they were; the only one that changes is
    # the state right after the range, whose cleared old_state_id is linked again
    nxt_id = min((r for r in mid["states"] if r[6] == WIND_SM and r[2] >= ts(13)), key=lambda r: r[2])[0]
    for table in mid:
        changed = mid[table] - after[table]
        assert changed == ({r for r in mid["states"] if r[0] == nxt_id} if table == "states" else set()), table
    # every restored state is back with all its data; only the reused id changed
    by_time = {(r[6], r[2]): r for r in after["states"]}
    orig = {r[0]: r for r in before["states"]}
    for sid in gone:
        o = orig[sid]
        now = by_time[(o[6], o[2])]
        assert now[1:4] == o[1:4] and now[5:] == o[5:]
        assert (now[0] == sid) == (sid != reused)
        # old_state_id points to the restored/kept row with the original predecessor's time
        if o[4] is not None:
            assert orig[o[4]][2] == {r[0]: r for r in after["states"]}[now[4]][2]
    # the surviving state after the range is linked again to the last restored one
    nxt = min((r for r in after["states"] if r[6] == WIND_SM and r[2] >= ts(13)), key=lambda r: r[2])
    assert {r[0]: r for r in after["states"]}[nxt[4]][2] == max(orig[i][2] for i in gone)
    assert not fk_violations(db)


def test_backup_write_failure_deletes_nothing(db, monkeypatch):
    before = snapshot(db)

    def fail(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(bk, "write_backup", fail)
    with pytest.raises(OSError):
        run(["sensor.wind"], at(0), at(48))
    assert snapshot(db) == before


def test_commit_failure_deletes_nothing_and_drops_the_backup(db, monkeypatch):
    before = snapshot(db)

    def fail(self):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(ha_stubs.Session, "commit", fail)
    with pytest.raises(sqlite3.OperationalError):
        run(["sensor.wind"], at(0), at(48))
    monkeypatch.undo()
    assert snapshot(db) == before
    assert backup_files(db) == []


def test_backup_retention_30_days(db):
    d = backup_dir(db)
    d.mkdir()
    old, recent = d / "20261001-000000_sensor.old.jsonl.gz", d / "20261120-000000_sensor.recent.jsonl.gz"
    for f in (old, recent, d / "notes.txt"):
        f.write_bytes(b"x")
    os.utime(old, (time.time() - 31 * 86400,) * 2)
    os.utime(recent, (time.time() - 29 * 86400,) * 2)
    name = run(["sensor.wind"], at(10), at(11))["sensor.wind"]["backup"]
    assert backup_files(db) == sorted([recent.name, name, "notes.txt"])
    listed = bk.list_backups(d)
    assert [b["name"] for b in listed] == [name]  # unreadable files are not listed
    assert listed[0]["ids"] == ["sensor.wind"] and listed[0]["counts"]["sensor.wind"]["statistics"] == 1


@pytest.mark.parametrize("name", ["../x.jsonl.gz", "a/b.jsonl.gz", "missing.jsonl.gz", "x.txt", "", ".hidden.jsonl.gz"])
def test_restore_rejects_bad_names(db, name):
    before = snapshot(db)
    with pytest.raises(bk.BackupError):
        restore(name)
    assert snapshot(db) == before


def test_restore_rejects_foreign_file(db):
    d = backup_dir(db)
    d.mkdir()
    with gzip.open(d / "foreign.jsonl.gz", "wt") as f:
        f.write(json.dumps({"format": "something_else"}) + "\n")
    before = snapshot(db)
    with pytest.raises(bk.BackupError, match="not a Stats Cleaner backup"):
        restore("foreign.jsonl.gz")
    assert snapshot(db) == before


def test_restore_skips_statistic_that_no_longer_exists(db):
    name = run(["sensor.temp"], at(10), at(11))["sensor.temp"]["backup"]
    con = sqlite3.connect(db)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("DELETE FROM statistics_meta WHERE id = ?", (TEMP,))
    con.commit()
    con.close()
    before = snapshot(db)
    res = restore(name)
    assert res["sensor.temp"]["statistics"] == "statistic no longer exists"
    assert res["sensor.temp"]["states"] == 6
    after = snapshot(db)
    assert len(removed_ids(after, before)) == 6 and not removed_ids(before, after)


def test_restore_error_midway_rolls_back_everything(db, monkeypatch):
    before = snapshot(db)
    name = run(["sensor.wind"], at(10), at(13))["sensor.wind"]["backup"]
    deleted = snapshot(db)

    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(cleaner, "_restore_states", boom)
    with pytest.raises(sqlite3.OperationalError):
        restore(name)
    monkeypatch.undo()
    assert snapshot(db) == deleted
    restore(name)
    assert snapshot(db) == before


def test_restore_action_admin_only(db):
    name = run(["sensor.wind"], at(10), at(13))["sensor.wind"]["backup"]
    deleted = snapshot(db)
    integration = ha_stubs.load_integration_init()

    async def go(user_id):
        hass = ha_stubs.FakeHass()
        hass.services, hass.auth = _Services(), _Auth()
        await integration.async_setup(hass, {})
        handler = hass.services.handlers[("stats_cleaner", "restore_backup")]
        call = SimpleNamespace(data={"backup": name, "dry_run": False},
                               context=SimpleNamespace(user_id=user_id), return_response=True)
        return await handler(call)

    with pytest.raises(ha_stubs.Unauthorized):
        asyncio.run(go("user"))
    assert snapshot(db) == deleted
    res = asyncio.run(go("admin"))
    assert res["results"]["sensor.wind"]["states"] == 18


def test_restore_rejects_symlink_out_of_backup_dir(db):
    """A link inside the backup folder must not let restore read a file elsewhere."""
    name = run(["sensor.wind"], at(10), at(11))["sensor.wind"]["backup"]
    outside = Path(db).parent / "outside.jsonl.gz"
    (backup_dir(db) / name).rename(outside)
    (backup_dir(db) / "link.jsonl.gz").symlink_to(outside)
    before = snapshot(db)
    with pytest.raises(bk.BackupError, match="not found"):
        restore("link.jsonl.gz")
    assert snapshot(db) == before



# --------------------------------------------------------------------------- Configure button

def test_configure_button_links_to_the_panel():
    flow_mod = ha_stubs.load_config_flow()
    options = flow_mod.StatsCleanerConfigFlow.async_get_options_flow(None)
    res = asyncio.run(options.async_step_init())
    assert res["type"] == "form" and res["step_id"] == "init" and "data_schema" not in res
    assert res["description_placeholders"] == {"panel_url": "/stats-cleaner"}
    assert asyncio.run(options.async_step_init({})) == {"type": "create_entry", "data": {}}
    form = asyncio.run(flow_mod.StatsCleanerConfigFlow().async_step_user())
    assert form["description_placeholders"] == {"panel_url": "/stats-cleaner"}


def test_translations_only_use_provided_placeholders():
    """A missing placeholder makes HA show the raw text; every language must match."""
    import re
    provided = {
        ("config", "step", "user", "description"): {"panel_url"},
        ("options", "step", "init", "description"): {"panel_url"},
    }
    base = ha_stubs.INTEGRATION_DIR
    for f in [base / "strings.json", *sorted((base / "translations").glob("*.json"))]:
        data = json.loads(f.read_text())
        # hassfest: an options flow needs options.step (an abort-only flow is rejected)
        assert set(data["options"]) == {"step"} and set(data["options"]["step"]) == {"init"}, f.name
        for path, allowed in provided.items():
            node = data
            for k in path:
                node = node[k]
            assert set(re.findall(r"\{(\w+)\}", node)) == allowed, (f.name, path)


def test_backup_chart_data_matches_the_deleted_rows(db):
    before = snapshot(db)
    name = run(["sensor.wind"], at(10), at(21))["sensor.wind"]["backup"]
    after = snapshot(db)
    chart = bk.chart_data(backup_dir(db), name)
    assert chart["ids"] == ["sensor.wind"] and chart["name"] == name
    d = chart["data"]["sensor.wind"]
    for table in ("statistics", "statistics_short_term"):
        gone = sorted(r for r in before[table] if r[0] in removed_ids(before, after, table))
        assert [(p["start"], p["mean"], p["min"], p["max"]) for p in d[table]] == [(r[3], r[4], r[5], r[6]) for r in gone]
    gone_states = sorted((r for r in before["states"] if r[0] in removed_ids(before, after)), key=lambda r: r[2])
    numeric = [(r[2], float(r[1])) for r in gone_states if r[1] not in ("unknown", "unavailable")]
    assert [(p["t"], p["v"]) for p in d["states"]] == numeric and len(numeric) < len(gone_states)
    with pytest.raises(bk.BackupError):
        bk.chart_data(backup_dir(db), "../" + name)
