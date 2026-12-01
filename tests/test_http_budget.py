"""HTTP 예산 관리자 테스트 (LONG-RUN-01 PART B.7, DB-free·네트워크 없음).

- 예약 회계: 성공 1단위 소비·총량 도달 거부·remaining/used.
- 레이트 창: 주입 clock/sleeper로 초당 상한 대기·초과 거부 검증(실제 대기 없음).
- 동시성: 상한 직렬화.
- 파라미터 검증(불리언·음수·0속도 거부).
"""

from __future__ import annotations

import pytest

from app.discovery.http_budget import (
    BUDGET_EXHAUSTED,
    BUDGET_NOT_CONFIGURED,
    POC_BUDGET_PARAMS,
    HttpBudget,
)


class _FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_reserve_consumes_and_exhausts() -> None:
    budget = HttpBudget(total_calls=2, max_calls_per_second=100)
    assert budget.remaining == 2
    assert budget.reserve() is True
    assert budget.used == 1 and budget.remaining == 1
    assert budget.reserve() is False  # 동시성 상한(기본 1) — release 없이 재예약 불가
    budget.release()
    assert budget.reserve() is True
    assert budget.used == 2 and budget.remaining == 0
    budget.release()
    assert budget.reserve() is False  # 전면 차단
    budget.release()
    assert budget.reserve() is False  # release는 사용분을 되돌리지 않는다


def test_zero_budget_refuses_everything() -> None:
    budget = HttpBudget(total_calls=0, max_calls_per_second=1)
    assert budget.reserve() is False
    assert budget.used == 0


def test_rate_window_waits_then_allows() -> None:
    clock = _FakeClock()
    slept: list[float] = []

    def sleeper(seconds: float) -> None:
        slept.append(seconds)
        clock.advance(seconds)

    budget = HttpBudget(
        total_calls=10, max_calls_per_second=1, clock=clock, sleeper=sleeper
    )
    assert budget.reserve() is True
    budget.release()  # 동시성 반납(사용량은 소비로 남음)
    # 레이트 창(1/s) 도달 → 다음 창까지 대기 후 예약 가능(테스트 clock 진행).
    assert budget.reserve() is True
    assert slept and slept[0] > 0
    budget.release()
    assert budget.used == 2


def test_rate_exceeded_without_clock_progress_refuses() -> None:
    """시계가 진전하지 않는(테스트적) 상황에서 무한 대기 대신 거부."""

    class _StuckClock:
        def __call__(self) -> float:
            return 0.0

    budget = HttpBudget(
        total_calls=5,
        max_calls_per_second=1,
        clock=_StuckClock(),
        sleeper=lambda seconds: None,
    )
    assert budget.reserve() is True
    assert budget.reserve() is False


def test_concurrency_serialization() -> None:
    budget = HttpBudget(total_calls=10, max_calls_per_second=100, max_concurrent=1)
    assert budget.reserve() is True
    assert budget.reserve() is False  # 동시 1 초과 → 거부
    budget.release()
    assert budget.reserve() is True
    budget.release()
    assert budget.reserve() is True  # 순차 재예약 가능(총량 내)
    budget.release()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"total_calls": True, "max_calls_per_second": 1},
        {"total_calls": -1, "max_calls_per_second": 1},
        {"total_calls": 1, "max_calls_per_second": 0},
        {"total_calls": 1, "max_calls_per_second": -2},
        {"total_calls": 1, "max_calls_per_second": 1, "max_concurrent": 0},
        {"total_calls": 1.5, "max_calls_per_second": 1},
    ],
)
def test_invalid_params_rejected(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        HttpBudget(**kwargs)  # type: ignore[arg-type]


def test_poc_preset_is_the_documented_safety_limit() -> None:
    assert POC_BUDGET_PARAMS["total_calls"] == 100.0
    assert POC_BUDGET_PARAMS["max_calls_per_second"] == 1.0
    assert POC_BUDGET_PARAMS["max_concurrent"] == 1.0
    # 자체 제한이며 공급자 공식 한도가 아님을 문서화(현 문서 단독 진술)
    from app.discovery import http_budget as module

    assert "자체 안전 제한" in module.__doc__ and "아니다" in module.__doc__


def test_error_codes_stable() -> None:
    assert BUDGET_EXHAUSTED == "budget.exhausted"
    assert BUDGET_NOT_CONFIGURED == "budget.not_configured"
