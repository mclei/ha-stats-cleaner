"""Minimal stand-ins so the real cleaner.py runs against a real SQLite database.

- ``sqlalchemy``: a tiny compiler for exactly the constructs cleaner.py uses
  (select / delete / update / where / values / select_from / or_ / func.* /
  comparisons / in_) producing plain SQL with ``?`` parameters.
- ``homeassistant.*``: recorder task queue running tasks on a separate thread,
  session_scope with HA's commit/rollback semantics, dt_util with a real time zone,
  and the db_schema tables used by the integration.
The SQLite schema mirrors the HA recorder tables (columns, FKs, PRAGMA foreign_keys=ON).
"""

from __future__ import annotations

import abc
import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import importlib
import importlib.util
import sqlite3
import sys
import threading
import types
from pathlib import Path
from zoneinfo import ZoneInfo

INTEGRATION_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "stats_cleaner"
HA_TZ = ZoneInfo("Europe/Prague")

# --------------------------------------------------------------------------- sqlalchemy shim


class Expr:
    __hash__ = object.__hash__

    def _op(self, op, other):
        return BinOp(self, op, other)

    def __eq__(self, o):  # type: ignore[override]
        # Real SQLAlchemy turns `== None` into IS NULL; this shim would emit `= NULL`
        # (never true). Refuse it so such code cannot pass the tests by accident.
        assert o is not None, "comparison with None: use is_(None)"
        return self._op("=", o)

    def __gt__(self, o):
        return self._op(">", o)

    def __lt__(self, o):
        return self._op("<", o)

    def __ge__(self, o):
        return self._op(">=", o)

    def __le__(self, o):
        return self._op("<=", o)

    def in_(self, values):
        return InOp(self, list(values))


def _c(x, params):
    if isinstance(x, Expr):
        return x.compile(params)
    params.append(x)
    return "?"


def _tables(x):
    return x.tables() if isinstance(x, Expr) else set()


class Column(Expr):
    def __init__(self, table, name):
        self.table, self.name = table, name

    def compile(self, params):
        return f"{self.table._tname}.{self.name}"

    def tables(self):
        return {self.table}

    label = property(lambda self: self.name)


class BinOp(Expr):
    def __init__(self, a, op, b):
        self.a, self.op, self.b = a, op, b

    def compile(self, params):
        return f"({_c(self.a, params)} {self.op} {_c(self.b, params)})"

    def tables(self):
        return _tables(self.a) | _tables(self.b)


class InOp(Expr):
    def __init__(self, a, values):
        self.a, self.values = a, values

    def compile(self, params):
        left = _c(self.a, params)
        params.extend(self.values)
        return f"({left} IN ({', '.join('?' * len(self.values))}))"

    def tables(self):
        return _tables(self.a)


class BoolOp(Expr):
    def __init__(self, op, items):
        self.op, self.items = op, items

    def compile(self, params):
        return "(" + f" {self.op} ".join(_c(i, params) for i in self.items) + ")"

    def tables(self):
        return set().union(*(_tables(i) for i in self.items))


class Func(Expr):
    def __init__(self, name, args):
        self.name, self.args = name, args

    def compile(self, params):
        inner = ", ".join(_c(a, params) for a in self.args) if self.args else ("*" if self.name == "count" else "")
        return f"{self.name}({inner})"

    def tables(self):
        return set().union(set(), *(_tables(a) for a in self.args))

    label = None


class _FuncNS:
    def __getattr__(self, name):
        return lambda *args: Func(name, args)


class _Stmt:
    def __init__(self):
        self._where = []

    def where(self, *conds):
        self._where.extend(conds)
        return self

    def execution_options(self, **kw):
        return self

    def _where_sql(self, params):
        return (" WHERE " + " AND ".join(_c(c, params) for c in self._where)) if self._where else ""


class Select(_Stmt):
    def __init__(self, *cols):
        super().__init__()
        self.cols, self._from = cols, None

    def select_from(self, table):
        self._from = table
        return self

    def compile(self):
        params: list = []
        cols = ", ".join(_c(c, params) for c in self.cols)
        tables = {self._from} if self._from else set().union(*(_tables(c) for c in self.cols))
        for w in self._where:
            tables |= _tables(w)
        assert len(tables) == 1, tables
        where = self._where_sql(params)
        return f"SELECT {cols} FROM {next(iter(tables))._tname}{where}", params, [
            getattr(c, "label", None) or f"_c{i}" for i, c in enumerate(self.cols)
        ]


class Delete(_Stmt):
    def __init__(self, table):
        super().__init__()
        self.table = table

    def compile(self):
        params: list = []
        return f"DELETE FROM {self.table._tname}{self._where_sql(params)}", params, None


class Update(_Stmt):
    def __init__(self, table):
        super().__init__()
        self.table, self._values = table, {}

    def values(self, **kw):
        self._values = kw
        return self

    def compile(self):
        params: list = list(self._values.values())
        sets = ", ".join(f"{k} = ?" for k in self._values)
        return f"UPDATE {self.table._tname} SET {sets}{self._where_sql(params)}", params, None


class Insert:
    def __init__(self, table):
        self.table, self._values = table, {}

    def values(self, **kw):
        self._values = kw
        return self

    def compile(self):
        cols = list(self._values)
        return (
            f"INSERT INTO {self.table._tname} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            list(self._values.values()),
            None,
        )


class Row(tuple):
    def __new__(cls, values, labels):
        r = super().__new__(cls, values)
        r._labels = labels
        return r

    def __getattr__(self, name):
        try:
            return self[self._labels.index(name)]
        except ValueError:
            raise AttributeError(name) from None


class Result:
    def __init__(self, cursor, labels):
        self.rowcount = cursor.rowcount
        self.inserted_primary_key = (cursor.lastrowid,)
        self._rows = [Row(r, labels) for r in cursor.fetchall()] if labels is not None else []

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return list(self._rows)

    def scalar(self):
        return self._rows[0][0] if self._rows else None

    def scalar_one(self):
        assert len(self._rows) == 1
        return self._rows[0][0]


SQL_LOG: list[str] = []


class Session:
    def __init__(self, db_path):
        self.conn = sqlite3.connect(db_path, check_same_thread=False, isolation_level="DEFERRED")
        self.conn.execute("PRAGMA foreign_keys=ON")

    def execute(self, stmt):
        sql, params, labels = stmt.compile()
        SQL_LOG.append(sql)
        return Result(self.conn.execute(sql, params), labels)

    def commit(self):
        self.conn.commit()

    def rollback(self):
        self.conn.rollback()

    def close(self):
        self.conn.close()


class Table:
    def __init__(self, name, cols):
        self._tname = name
        self.columns = [Column(self, c) for c in cols]
        for c in self.columns:
            setattr(self, c.name, c)
        self.__table__ = self  # ORM class → Table, as in SQLAlchemy

    def __repr__(self):
        return self._tname


# --------------------------------------------------------------------------- HA schema

STAT_COLS = ["id", "created_ts", "metadata_id", "start_ts", "mean", "min", "max", "last_reset_ts", "state", "sum"]
TABLES = {
    "Statistics": Table("statistics", STAT_COLS),
    "StatisticsShortTerm": Table("statistics_short_term", STAT_COLS),
    "StatisticsMeta": Table("statistics_meta", ["id", "statistic_id", "source", "unit_of_measurement", "has_mean", "has_sum", "name"]),
    "States": Table("states", ["state_id", "state", "last_updated_ts", "last_changed_ts", "old_state_id", "attributes_id",
                               "metadata_id", "last_reported_ts", "context_id_bin"]),
    "StateAttributes": Table("state_attributes", ["attributes_id", "hash", "shared_attrs"]),
    "StatesMeta": Table("states_meta", ["metadata_id", "entity_id"]),
}

DDL = """
CREATE TABLE statistics_meta (id INTEGER PRIMARY KEY, statistic_id VARCHAR(255) UNIQUE, source VARCHAR(32),
  unit_of_measurement VARCHAR(255), has_mean BOOLEAN, has_sum BOOLEAN, name VARCHAR(255));
CREATE TABLE statistics (id INTEGER PRIMARY KEY, created_ts FLOAT,
  metadata_id INTEGER REFERENCES statistics_meta(id) ON DELETE CASCADE, start_ts FLOAT,
  mean FLOAT, min FLOAT, max FLOAT, last_reset_ts FLOAT, state FLOAT, sum FLOAT);
CREATE UNIQUE INDEX ix_statistics_statistic_id_start_ts ON statistics (metadata_id, start_ts);
CREATE TABLE statistics_short_term (id INTEGER PRIMARY KEY, created_ts FLOAT,
  metadata_id INTEGER REFERENCES statistics_meta(id) ON DELETE CASCADE, start_ts FLOAT,
  mean FLOAT, min FLOAT, max FLOAT, last_reset_ts FLOAT, state FLOAT, sum FLOAT);
CREATE UNIQUE INDEX ix_statistics_short_term_statistic_id_start_ts ON statistics_short_term (metadata_id, start_ts);
CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id VARCHAR(255));
CREATE TABLE state_attributes (attributes_id INTEGER PRIMARY KEY, hash BIGINT, shared_attrs TEXT);
CREATE INDEX ix_state_attributes_hash ON state_attributes (hash);
CREATE TABLE states (state_id INTEGER PRIMARY KEY, state VARCHAR(255), last_updated_ts FLOAT, last_changed_ts FLOAT,
  old_state_id INTEGER REFERENCES states(state_id), attributes_id INTEGER REFERENCES state_attributes(attributes_id),
  metadata_id INTEGER REFERENCES states_meta(metadata_id), last_reported_ts FLOAT, context_id_bin BLOB);
CREATE INDEX ix_states_metadata_id_last_updated_ts ON states (metadata_id, last_updated_ts);
CREATE INDEX ix_states_old_state_id ON states (old_state_id);
"""

# --------------------------------------------------------------------------- HA stand-ins


class HomeAssistantError(Exception):
    pass


class ServiceValidationError(HomeAssistantError):
    pass


class Unauthorized(HomeAssistantError):
    def __init__(self, context=None, user_id=None, **kw):
        super().__init__(f"Unauthorized user_id={user_id}")
        self.context, self.user_id = context, user_id


class UnknownUser(Unauthorized):
    pass


@dataclass(slots=True)
class RecorderTask(abc.ABC):
    commit_before = True

    @abc.abstractmethod
    def run(self, instance) -> None:
        """Handle the task."""


@contextmanager
def session_scope(*, session, exception_filter=None):
    """Same contract as HA: commit on success, rollback + re-raise on error, always close."""
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


class StatesManager:
    def __init__(self):
        self.evicted: set[int] = set()

    def evict_purged_state_ids(self, ids):
        self.evicted |= set(ids)


class FakeRecorder:
    def __init__(self, db_path):
        self.db_path = db_path
        self.states_manager = StatesManager()
        self.threads: list[threading.Thread] = []

    def get_session(self):
        return Session(self.db_path)

    def queue_task(self, task):
        # Like the real recorder: run on another thread, not the event loop.
        t = threading.Thread(target=task.run, args=(self,), name="Recorder")
        self.threads.append(t)
        t.start()


class _DtUtil(types.ModuleType):
    DEFAULT_TIME_ZONE = HA_TZ

    @staticmethod
    def as_utc(d: datetime) -> datetime:
        if d.tzinfo is None:
            d = d.replace(tzinfo=HA_TZ)
        return d.astimezone(timezone.utc)

    @staticmethod
    def as_local(d: datetime) -> datetime:
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(HA_TZ)

    @staticmethod
    def parse_datetime(s: str):
        try:
            return datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None

    @staticmethod
    def now():
        return datetime.now(HA_TZ)


def install(recorder_holder: dict) -> types.ModuleType:
    """Install the stubs and return the real stats_cleaner.cleaner module."""
    sa = types.ModuleType("sqlalchemy")
    sa.select = lambda *c: Select(*c)
    sa.delete = lambda t: Delete(t)
    sa.update = lambda t: Update(t)
    sa.insert = lambda t: Insert(t)
    sa.or_ = lambda *c: BoolOp("OR", c)
    sa.func = _FuncNS()
    sys.modules["sqlalchemy"] = sa

    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m

    dt = _DtUtil("homeassistant.util.dt")
    sys.modules["homeassistant.util.dt"] = dt
    mod("homeassistant")
    mod("homeassistant.util", dt=dt)
    mod("homeassistant.core", HomeAssistant=object)
    mod(
        "homeassistant.exceptions",
        HomeAssistantError=HomeAssistantError,
        ServiceValidationError=ServiceValidationError,
        Unauthorized=Unauthorized,
        UnknownUser=UnknownUser,
    )
    mod("homeassistant.components")
    mod("homeassistant.components.recorder", get_instance=lambda hass: recorder_holder["recorder"])
    mod("homeassistant.components.recorder.db_schema", **TABLES)
    mod("homeassistant.components.recorder.tasks", RecorderTask=RecorderTask)
    mod("homeassistant.components.recorder.util", session_scope=session_scope)

    # Load the integration package without running its __init__.py (which needs
    # the full HA runtime); cleaner.py only needs .const.
    pkg = types.ModuleType("stats_cleaner")
    pkg.__path__ = [str(INTEGRATION_DIR)]
    sys.modules["stats_cleaner"] = pkg
    return importlib.import_module("stats_cleaner.cleaner")


def load_integration_init() -> types.ModuleType:
    """Load the real custom_components/stats_cleaner/__init__.py (the action).

    Call after install(). voluptuous, config_validation and panel.py are replaced by
    inert stand-ins: the service schema is not exercised, only the handler.
    """
    if "stats_cleaner._init" in sys.modules:
        return sys.modules["stats_cleaner._init"]

    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m

    def inert(*args, **kwargs):
        return args[0] if args else None

    vol = mod("voluptuous")
    vol.__getattr__ = lambda name: inert
    cv = mod("homeassistant.helpers.config_validation")
    cv.__getattr__ = lambda name: inert
    timers = []
    event = mod("homeassistant.helpers.event", TIMERS=timers,
                async_track_time_interval=lambda hass, action, interval: timers.append((action, interval)))
    mod("homeassistant.helpers", config_validation=cv, event=event)
    mod("homeassistant.helpers.typing", ConfigType=dict)
    mod("homeassistant.config_entries", ConfigEntry=object)
    core = sys.modules["homeassistant.core"]
    core.ServiceCall = object
    core.ServiceResponse = dict
    core.SupportsResponse = types.SimpleNamespace(OPTIONAL="optional")
    core.callback = lambda f: f

    async def _noop(*a, **k):
        return None

    mod(
        "stats_cleaner.panel",
        async_register_panel=_noop,
        async_remove_panel=lambda *a: None,
        async_setup_static_and_ws=_noop,
    )
    # Load it as a plain module of the stats_cleaner package (not as a package of its
    # own), so `.cleaner` resolves to the already imported stats_cleaner.cleaner.
    spec = importlib.util.spec_from_file_location(
        "stats_cleaner._init", INTEGRATION_DIR / "__init__.py", submodule_search_locations=None
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.async_delete_range is sys.modules["stats_cleaner.cleaner"].async_delete_range
    sys.modules[spec.name] = module
    return module


def load_config_flow() -> types.ModuleType:
    """Load the real config_flow.py with minimal ConfigFlow / OptionsFlow stand-ins."""
    if "stats_cleaner.config_flow" in sys.modules:
        return sys.modules["stats_cleaner.config_flow"]

    class _Flow:
        def __init_subclass__(cls, **kwargs):
            super().__init_subclass__()

        def async_show_form(self, **kw):
            return {"type": "form", **kw}

        def async_create_entry(self, **kw):
            return {"type": "create_entry", **kw}

        def async_abort(self, **kw):
            return {"type": "abort", **kw}

    ce = sys.modules.get("homeassistant.config_entries") or types.ModuleType("homeassistant.config_entries")
    ce.ConfigEntry = getattr(ce, "ConfigEntry", object)
    ce.ConfigFlow = type("ConfigFlow", (_Flow,), {})
    ce.OptionsFlow = type("OptionsFlow", (_Flow,), {})
    ce.ConfigFlowResult = dict
    sys.modules["homeassistant.config_entries"] = ce
    core = sys.modules["homeassistant.core"]
    core.callback = getattr(core, "callback", lambda f: f)
    return importlib.import_module("stats_cleaner.config_flow")


class FakeHass:
    CONFIG_DIR = "."  # set per test to a temporary directory

    def __init__(self):
        self.loop = asyncio.get_running_loop()
        config_dir = self.CONFIG_DIR
        self.config = types.SimpleNamespace(path=lambda *p: str(Path(config_dir, *p)))

    async def async_add_executor_job(self, target, *args):
        return await self.loop.run_in_executor(None, target, *args)
