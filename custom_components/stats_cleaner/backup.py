"""Backup files of deleted rows (no SQL here – see cleaner.py).

Every real deletion first writes all rows it removes to
``<config>/stats_cleaner_backups/<time>_<id>.jsonl.gz``; the deletion commits only
after the file is safely on disk. A backup can be restored with the
``restore_backup`` action or from the panel. Files older than
``RETENTION_DAYS`` are removed automatically.

Format (gzip, one JSON object per line):
- line 1: header ``{"format": "stats_cleaner_backup", "version": 1, ...}``
- then one line per row: ``{"table": ..., "id": <statistic/entity id>, "row": {...}}``
  or per cleared link: ``{"table": "old_state_link", "id": ..., "row": {"state_id", "old_state_id"}}``.
Bytes are stored as ``{"$b64": ...}`` and datetimes as ``{"$dt": iso}``.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import gzip
import json
import math
import os
from pathlib import Path
import re
import time
from typing import Any

from homeassistant.exceptions import ServiceValidationError

BACKUP_DIR = "stats_cleaner_backups"
RETENTION_DAYS = 30
FORMAT = "stats_cleaner_backup"
FORMAT_VERSION = 1
SUFFIX = ".jsonl.gz"
_NAME_RE = re.compile(r"^[A-Za-z0-9_.+-]+\.jsonl\.gz$")


class BackupError(ServiceValidationError):
    """The backup file is missing, invalid or unreadable."""


def _encode(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"$b64": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, datetime):
        return {"$dt": value.isoformat()}
    return value


def _decode(value: Any) -> Any:
    if isinstance(value, dict):
        if "$b64" in value:
            return base64.b64decode(value["$b64"])
        if "$dt" in value:
            return datetime.fromisoformat(value["$dt"])
    return value


def encode_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _encode(v) for k, v in row.items()}


def decode_row(row: dict[str, Any]) -> dict[str, Any]:
    return {k: _decode(v) for k, v in row.items()}


def _file_name(ids: list[str], now: datetime) -> str:
    first = re.sub(r"[^A-Za-z0-9_.-]", "_", ids[0])[:80] if ids else "data"
    more = f"+{len(ids) - 1}" if len(ids) > 1 else ""
    return f"{now:%Y%m%d-%H%M%S}_{first}{more}{SUFFIX}"


def write_backup(
    directory: str | Path, header: dict[str, Any], entries: list[dict[str, Any]]
) -> str:
    """Write the file atomically and fsync it. Returns the file name.

    Runs on the recorder thread before the deletion commits; an exception here
    rolls the deletion back.
    """
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    name = _file_name(header.get("ids", []), now)
    path = directory / name
    n = 1
    while path.exists():
        n += 1
        path = directory / name.replace(SUFFIX, f"-{n}{SUFFIX}")
    tmp = path.with_name(path.name + ".tmp")
    head = {"format": FORMAT, "version": FORMAT_VERSION, "created": now.isoformat(), **header}
    counts: dict[str, dict[str, int]] = {}
    for e in entries:
        c = counts.setdefault(e["id"], {})
        c[e["table"]] = c.get(e["table"], 0) + 1
    head["counts"] = counts
    try:
        with open(tmp, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
                gz.write((json.dumps(head, ensure_ascii=False) + "\n").encode())
                for e in entries:
                    line = {"table": e["table"], "id": e["id"], "row": encode_row(e["row"])}
                    gz.write((json.dumps(line, ensure_ascii=False) + "\n").encode())
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(tmp, path)
        _fsync_dir(directory)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path.name


def _fsync_dir(directory: Path) -> None:
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def resolve(directory: str | Path, name: str) -> Path:
    """Path of an existing backup; only plain file names inside the directory."""
    if not isinstance(name, str) or not _NAME_RE.match(name) or name.startswith("."):
        raise BackupError(f"Invalid backup file name: {name!r}")
    directory = Path(directory).resolve()
    path = (directory / name).resolve()
    if path.parent != directory or not path.is_file():
        raise BackupError(f"Backup not found: {name}")
    return path


def read_backup(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return (header, entries) with decoded rows."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            header = json.loads(f.readline())
            if header.get("format") != FORMAT:
                raise BackupError(f"{path.name} is not a Stats Cleaner backup")
            if header.get("version") != FORMAT_VERSION:
                raise BackupError(
                    f"{path.name}: unsupported backup version {header.get('version')}"
                )
            entries = []
            for line in f:
                if line.strip():
                    e = json.loads(line)
                    e["row"] = decode_row(e["row"])
                    entries.append(e)
    except (OSError, EOFError, ValueError) as err:
        raise BackupError(f"Cannot read backup {path.name}: {err}") from err
    return header, entries


def _number(value: Any) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def chart_data(directory: str | Path, name: str) -> dict[str, Any]:
    """Values of a backup for the panel chart (what a restore would put back).

    Times are Unix seconds; non-numeric states (unknown, unavailable) are left out.
    """
    header, entries = read_backup(resolve(directory, name))
    data: dict[str, dict[str, list]] = {
        sid: {"statistics": [], "statistics_short_term": [], "states": []}
        for sid in header.get("ids", [])
    }
    for e in entries:
        series = data.get(e["id"])
        row = e["row"]
        if series is None:
            continue
        if e["table"] in ("statistics", "statistics_short_term"):
            series[e["table"]].append(
                {
                    "start": row.get("start_ts"),
                    "mean": _number(row.get("mean")),
                    "min": _number(row.get("min")),
                    "max": _number(row.get("max")),
                    "state": _number(row.get("state")),
                }
            )
        elif e["table"] == "states" and (v := _number(row.get("state"))) is not None:
            series["states"].append({"t": row.get("last_updated_ts"), "v": v})
    for series in data.values():
        for key in ("statistics", "statistics_short_term"):
            series[key].sort(key=lambda r: r["start"])
        series["states"].sort(key=lambda r: r["t"])
    return {
        "name": name,
        "ids": header.get("ids", []),
        "start_time": header.get("start_time"),
        "end_time": header.get("end_time"),
        "data": data,
    }


def read_header(path: Path) -> dict[str, Any] | None:
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            header = json.loads(f.readline())
    except (OSError, EOFError, ValueError):
        return None
    return header if header.get("format") == FORMAT else None


def list_backups(directory: str | Path) -> list[dict[str, Any]]:
    """Newest first: file name, size and the header fields useful for a list."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    out = []
    for path in directory.glob(f"*{SUFFIX}"):
        header = read_header(path)
        if header is None:
            continue
        out.append(
            {
                "name": path.name,
                "size": path.stat().st_size,
                "created": header.get("created"),
                "ids": header.get("ids", []),
                "start_time": header.get("start_time"),
                "end_time": header.get("end_time"),
                "above": header.get("above"),
                "below": header.get("below"),
                "counts": header.get("counts", {}),
            }
        )
    out.sort(key=lambda b: b["created"] or "", reverse=True)
    return out


def cleanup(directory: str | Path, days: int = RETENTION_DAYS) -> list[str]:
    """Delete backups (and stale temp files) older than ``days``. Returns removed names."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    limit = time.time() - days * 86400
    removed = []
    for path in list(directory.glob(f"*{SUFFIX}")) + list(directory.glob(f"*{SUFFIX}.tmp")):
        try:
            if path.stat().st_mtime < limit:
                path.unlink()
                removed.append(path.name)
        except OSError:
            continue
    return removed
