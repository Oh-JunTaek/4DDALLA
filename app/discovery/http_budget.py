"""공통 호출 예산 관리자 — 실제 외부 호출 경계 강제 (LONG-RUN-01 PART B.7).

공단 실API(P2-STORE-07) 같은 실제 HTTP 호출은 **모든 시도가 예산 관리기를
통과**해야 한다:

- 페이지 단위 재시도 제한만으로는 전체 예산을 보장하지 못하므로, 실제 전송
  경계에서 시도마다 1단위를 예약한다(래핑된 transport);
- 초당 상한은 1초 토큰 창으로, 동시성은 직렬화로 강제한다;
- 총량·초당·동시성 상한 도달 시 예약이 거부되어 호출이 일어나지 않는다;
- 재시도·오류 등 모든 시도가 같은 총예산에 포함된다.

기본값은 이번 POC의 **자체 안전 제한**이며 공급자 공식 한도가 아니다. 실제 값·
서비스 정책은 공급자 공식 자료·승인 근거로 확정한다.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

try:  # POSIX advisory lock; Windows fallback below.
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - exercised on Windows test hosts
    _fcntl = None

try:  # Windows advisory lock; POSIX uses the flock above.
    import msvcrt as _msvcrt
except ImportError:  # pragma: no cover - exercised on POSIX test hosts
    _msvcrt = None

__all__ = [
    "BUDGET_EXHAUSTED",
    "BUDGET_NOT_CONFIGURED",
    "POC_BUDGET_PARAMS",
    "HttpBudget",
]

# 구조적 오류 코드(비밀정보 없음)
BUDGET_EXHAUSTED = "budget.exhausted"
BUDGET_NOT_CONFIGURED = "budget.not_configured"

#: LONG-RUN-01 PART B.3 초기 안전 예산 — 자체 POC 제한(공급자 공식 한도 아님).
#: 실제 한도·동시성·기능별 수치는 공급자 공식 자료·승인 근거로 확정한다.
POC_BUDGET_PARAMS: dict[str, float] = {
    "total_calls": 100.0,
    "max_calls_per_second": 1.0,
    "max_concurrent": 1.0,
}


class HttpBudget:
    """호출 횟수·초당·동시성 상한을 갖는 스레드 안전 예산.

    `reserve()` 성공 시 1단위가 즉시 소비된다(호출 시도 회계). 레이트 창
    도달 시 다음 창까지 대기(미스라이브러리 주입 가능 — 테스트는 실제 잠
    없이 검증). 동시성은 직렬화(락)로 강제되어 상한 초과가 없다.
    """

    def __init__(
        self,
        *,
        total_calls: int,
        max_calls_per_second: float,
        max_concurrent: int = 1,
        clock=time.monotonic,
        sleeper=time.sleep,
        ledger_path: str | os.PathLike | None = None,
        initial_used: int = 0,
    ) -> None:
        for name, value, minimum in (
            ("total_calls", total_calls, 0),
            ("max_concurrent", max_concurrent, 1),
            ("initial_used", initial_used, 0),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise ValueError(f"{name} must be an int >= {minimum}")
        if initial_used > total_calls:
            raise ValueError("initial_used must not exceed total_calls")
        if (
            isinstance(max_calls_per_second, bool)
            or not isinstance(max_calls_per_second, (int, float))
            or max_calls_per_second <= 0
        ):
            raise ValueError("max_calls_per_second must be a positive number")
        self.total = total_calls
        self.rate = float(max_calls_per_second)
        self.max_concurrent = max_concurrent
        self._clock = clock
        self._sleeper = sleeper
        self._lock = threading.Lock()
        self._ledger_path = None if ledger_path is None else Path(ledger_path)
        self._ledger_existed = False
        self._used = initial_used
        self._active = 0
        self._window_started = clock()
        self._window_used = 0
        if self._ledger_path is not None:
            self._ledger_existed = self._ledger_path.exists()
            self._used = self._load_used(self._used)
        if self._used > self.total:
            raise ValueError("persisted call usage exceeds total_calls")

    def _load_used(self, fallback: int) -> int:
        if self._ledger_path is None:
            return fallback
        if not self._ledger_path.exists():
            if self._ledger_existed:
                raise ValueError("budget ledger disappeared")
            return fallback
        try:
            payload = json.loads(self._ledger_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"budget state file is unreadable: {self._ledger_path}"
            ) from exc
        value = payload.get("used")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError("budget state used must be a non-negative integer")
        return value

    @property
    def used(self) -> int:
        with self._lock:
            return self._used

    @property
    def remaining(self) -> int:
        with self._lock:
            return self.total - self._used

    @property
    def ledger_path(self) -> Path | None:
        """Optional persistent ledger path (None = accounting is process-local)."""
        return self._ledger_path

    def _persist(self) -> None:
        """Flush quota consumption to the local ledger atomically."""
        if self._ledger_path is None:
            return
        payload = {"version": 1, "total_calls": self.total, "used": self._used}
        directory = self._ledger_path.parent
        directory.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".budget-", dir=directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self._ledger_path)
            self._ledger_existed = True
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise

    @contextmanager
    def _write_lock(self) -> Iterator[None]:
        """Serialize ledger-widening operations across threads and processes.

        The JSON file itself is replaced atomically, but an atomic replace alone
        does not prevent two processes loading the same ``used`` value and each
        persisting the same ``used + 1``. This process-local lock protects
        callers within one interpreter; the sidecar lock file protects separate
        runners sharing the same ledger (for example, an accidental repeat of
        the same command).
        """
        if self._ledger_path is None:
            yield
            return
        lock_path = self._ledger_path.with_name(self._ledger_path.name + ".lock")
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if _fcntl is not None:
                _fcntl.flock(fd, _fcntl.LOCK_EX)
            elif _msvcrt is not None:
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\\0")
                os.lseek(fd, 0, os.SEEK_SET)
                _msvcrt.locking(fd, _msvcrt.LK_LOCK, 1)
            else:  # pragma: no cover - exotic Python builds
                raise RuntimeError("no cross-process file lock available")
            yield
        finally:
            try:
                if _fcntl is not None:
                    _fcntl.flock(fd, _fcntl.LOCK_UN)
                elif _msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    _msvcrt.locking(fd, _msvcrt.LK_UNLCK, 1)
            finally:
                os.close(fd)

    def reserve(self) -> bool:
        """예산 내 예약 시도(성공 시 1단위 소비). 실패 시 실제 호출 금지."""
        with self._lock, self._write_lock():
            self._reconcile_with_ledger()
            if self._used >= self.total:
                return False
            if self._active >= self.max_concurrent:
                return False
            now = self._clock()
            if now - self._window_started >= 1.0:
                self._window_started = now
                self._window_used = 0
            if self._window_used >= self.rate:
                # 레이트 창 도달: 다음 창까지 대기 후 재확인 — 그래도 초과면 거부.
                wait = 1.0 - (self._clock() - self._window_started)
                if wait > 0:
                    self._sleeper(wait)
                now = self._clock()
                if now - self._window_started >= 1.0:
                    self._window_started = now
                    self._window_used = 0
                if self._window_used >= self.rate:
                    return False
            self._used += 1
            self._active += 1
            self._window_used += 1
            try:
                self._persist()
            except Exception:
                self._used -= 1
                self._active -= 1
                self._window_used -= 1
                raise
            return True

    def _reconcile_with_ledger(self) -> None:
        """Adopt externally recorded usage; refuse a lossy ledger replacement.

        A second process may have advanced the durable counter after this
        instance loaded it. Taking the greater value keeps both increments;
        lowering an in-memory counter because an older file appeared would reset
        the quota and is therefore rejected instead of guessed around.
        """
        if self._ledger_path is None:
            return
        persisted = self._load_used(self._used)
        if persisted < self._used:
            raise ValueError("budget ledger usage decreased")
        self._used = persisted

    def release(self) -> None:
        """동시성 회계만 반납(사용량은 소비로 남는다)."""
        with self._lock:
            if self._active > 0:
                self._active -= 1
