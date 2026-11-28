"""Serialized, rate-limited and audited panel mutation boundary."""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Callable, TypeVar

from . import audit, joblock
from .db import DB_PATH


T = TypeVar("T")
ACTION_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
STATE_PATH = DB_PATH.parent / "panel_operations.json"
BLOCKING_JOBS = ("daily", "fetch-closing")


class OperationError(RuntimeError):
    pass


class OperationBusy(OperationError):
    pass


class RateLimited(OperationError):
    pass


class DuplicateOperation(OperationError):
    pass


def _read_state(path: Path) -> dict:
    if path.is_symlink():
        raise OperationError("Islem durum dosyasi symlink olamaz.")
    if not path.exists():
        return {"last_success": {}, "idempotency": {}}
    if path.stat().st_size > 1024 * 1024:
        raise OperationError("Islem durum dosyasi boyut sinirini asti.")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise OperationError("Islem durum dosyasi okunamiyor; mutasyon reddedildi.") from exc
    if not isinstance(value, dict):
        raise OperationError("Islem durum dosyasi gecersiz.")
    value.setdefault("last_success", {})
    value.setdefault("idempotency", {})
    return value


def _write_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(state, stream, sort_keys=True, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        try:
            path.chmod(0o600)
        except OSError:
            pass
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def run_mutation(
    action: str,
    actor: str,
    operation: Callable[[], T],
    *,
    details: dict | None = None,
    cooldown_seconds: float = 0,
    idempotency_key: str | None = None,
    lock_dir: Path | None = None,
    state_path: Path | None = None,
    audit_path: Path | None = None,
    now: Callable[[], float] = time.time,
) -> T:
    """Run one mutation after auth, audit, lock, cooldown and replay checks."""
    if not ACTION_RE.fullmatch(action):
        raise ValueError(f"Gecersiz islem adi: {action!r}")
    if not actor.strip():
        raise ValueError("Actor bos olamaz")

    audit.ensure_ready(audit_path)
    for other in BLOCKING_JOBS:
        if joblock.active(other, lock_dir=lock_dir):
            raise OperationBusy(f"'{other}' isi aktif; panel islemi reddedildi.")

    lock = joblock.acquire("mutation", lock_dir=lock_dir)
    if lock is None:
        raise OperationBusy("Baska bir panel mutasyonu aktif; islem yinelenmedi.")
    request_id = uuid.uuid4().hex
    path = Path(state_path or STATE_PATH)
    try:
        state = _read_state(path)
        timestamp = float(now())
        previous = float(state["last_success"].get(action, 0))
        remaining = cooldown_seconds - (timestamp - previous)
        if remaining > 0:
            raise RateLimited(f"'{action}' icin {remaining:.0f} saniye bekleyin.")
        if idempotency_key:
            replay_key = f"{action}:{idempotency_key}"
            seen = float(state["idempotency"].get(replay_key, 0))
            if replay_key in state["idempotency"] and timestamp - seen < 24 * 3600:
                raise DuplicateOperation("Ayni idempotency anahtariyla islem zaten tamamlandi.")

        audit.append_event(
            actor=actor,
            action=action,
            outcome="attempt",
            request_id=request_id,
            details=details,
            path=audit_path,
        )
        try:
            result = operation()
        except Exception as exc:
            audit.append_event(
                actor=actor,
                action=action,
                outcome="failed",
                request_id=request_id,
                details={**(details or {}), "error_type": type(exc).__name__},
                path=audit_path,
            )
            raise

        state["last_success"][action] = timestamp
        if idempotency_key:
            state["idempotency"][f"{action}:{idempotency_key}"] = timestamp
        state["idempotency"] = {
            key: value
            for key, value in state["idempotency"].items()
            if timestamp - float(value) < 24 * 3600
        }
        _write_state(path, state)
        audit.append_event(
            actor=actor,
            action=action,
            outcome="succeeded",
            request_id=request_id,
            details=details,
            path=audit_path,
        )
        return result
    finally:
        lock.release()
