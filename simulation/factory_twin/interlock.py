"""설비 인터록: AMR(능동 설비) ↔ 스테이션(수동 설비: 로봇팔+컨베이어) 핸드셰이크.

반도체 반송의 SEMI E84 병렬 I/O 신호 순서를 본뜬 모델이다. 표준 구현은 아니다:
두 제어기의 통신이 아니라 상태 하나로 양쪽 신호를 올리고, TA1~TA3의 뜻과 하역 신호 이름(표준은 설비에 실을 때 L_REQ)도 다르다.

  AMR      : VALID ──────────────┐      TR_REQ ──┐        BUSY ─────────────┐ COMPT ─┐
  Station  :        U_REQ ───────┼────────────── READY ───────────── (이송) ─┼──── READY off
             (받을 수 있음)                       (이송 시작 허가)

각 단계마다 타임아웃(TA1~TA3)이 있고, 넘기면 ALARM이 된다.
스테이션의 이송(로봇팔 집기)은 실패할 수 있고, 1회 재시도 후에도 실패하면 ALARM.
ALARM은 복구 시간(recovery_sec)이 지나면 리셋되고 핸드셰이크를 처음부터 다시 한다.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from enum import Enum


class HS(str, Enum):
    VALID_ON = "VALID_ON"        # AMR 도킹, VALID 켬
    U_REQ_ON = "U_REQ_ON"        # 스테이션이 받을 수 있음
    TR_REQ_ON = "TR_REQ_ON"      # AMR 이송 요청
    READY_ON = "READY_ON"        # 스테이션 이송 허가
    BUSY_ON = "BUSY_ON"          # 이송 중 (로봇팔이 AMR에서 부품을 집어 컨베이어로)
    COMPT_ON = "COMPT_ON"        # 이송 완료
    DONE = "DONE"
    ALARM = "ALARM"


@dataclass
class Timeouts:
    ta1_ureq: float = 10.0      # VALID -> U_REQ
    ta2_ready: float = 5.0      # TR_REQ -> READY
    ta3_transfer: float = 60.0  # BUSY -> 완료


@dataclass
class Station:
    id: str
    node: str
    transfer_sec: float = 12.0
    pick_fail_prob: float = 0.0
    recovery_sec: float = 30.0
    rng: random.Random = field(default_factory=random.Random)
    blocked_until: float = 0.0          # 설비 정지(고장 주입)용
    busy_time: float = 0.0
    alarms: int = 0
    retries: int = 0

    def available(self, now: float) -> bool:
        return now >= self.blocked_until


@dataclass
class Handshake:
    station: Station
    robot: str
    started: float
    timeouts: Timeouts = field(default_factory=Timeouts)
    state: HS = HS.VALID_ON
    t_state: float = 0.0
    transfer_done_at: float = 0.0
    attempts: int = 0
    alarm_reason: str = ""
    alarm_until: float = 0.0
    log: list[tuple[float, str, str]] = field(default_factory=list)

    def __post_init__(self):
        self.t_state = self.started
        self._sig(self.started, "AMR.VALID", "on")

    def step(self, now: float) -> HS:
        """시간을 now까지 진행. 같은 시각에 넘어갈 수 있는 단계는 한 번에 넘긴다."""
        while True:
            before = self.state
            self._advance(now)
            if self.state == before or self.state in (HS.DONE,):
                return self.state

    # ------------------------------------------------------------
    def _advance(self, now: float) -> None:
        s, st, to = self.state, self.station, self.timeouts
        waited = now - self.t_state

        if s == HS.ALARM:
            if now >= self.alarm_until:       # 작업자 리셋 → 처음부터
                self._sig(now, "RESET", self.alarm_reason)
                self.attempts = 0
                self._go(now, HS.VALID_ON)
                self._sig(now, "AMR.VALID", "on")
            return
        if s == HS.VALID_ON:
            if st.available(now):
                self._sig(now, "STN.U_REQ", "on")
                self._go(now, HS.U_REQ_ON)
            elif waited > to.ta1_ureq:
                self._alarm(now, "TA1: U_REQ timeout (station unavailable)")
            return
        if s == HS.U_REQ_ON:
            self._sig(now, "AMR.TR_REQ", "on")
            self._go(now, HS.TR_REQ_ON)
            return
        if s == HS.TR_REQ_ON:
            if st.available(now):
                self._sig(now, "STN.READY", "on")
                self._go(now, HS.READY_ON)
            elif waited > to.ta2_ready:
                self._alarm(now, "TA2: READY timeout")
            return
        if s == HS.READY_ON:
            self._sig(now, "AMR.BUSY", "on")
            self._start_transfer(now)
            self._go(now, HS.BUSY_ON)
            return
        if s == HS.BUSY_ON:
            if waited > to.ta3_transfer:
                self._alarm(now, "TA3: transfer timeout")
                return
            if now >= self.transfer_done_at:
                if self._pick_failed:
                    if self.attempts < 2:          # 1회 재시도
                        self.station.retries += 1
                        self._sig(now, "STN.RETRY", f"attempt {self.attempts + 1}")
                        self._start_transfer(now)
                    else:
                        self._alarm(now, "pick failed after retry")
                    return
                self.station.busy_time += now - self.t_state
                self._sig(now, "STN.U_REQ", "off")
                self._sig(now, "AMR.BUSY", "off")
                self._sig(now, "AMR.COMPT", "on")
                self._go(now, HS.COMPT_ON)
            return
        if s == HS.COMPT_ON:
            self._sig(now, "STN.READY", "off")
            self._sig(now, "AMR.VALID", "off")
            self._sig(now, "AMR.COMPT", "off")
            self._go(now, HS.DONE)

    def _start_transfer(self, now: float) -> None:
        self.attempts += 1
        self.transfer_done_at = now + self.station.transfer_sec
        self._pick_failed = self.station.rng.random() < self.station.pick_fail_prob

    def _alarm(self, now: float, reason: str) -> None:
        self.station.alarms += 1
        self.alarm_reason = reason
        self.alarm_until = now + self.station.recovery_sec
        self._sig(now, "ALARM", reason)
        self._go(now, HS.ALARM)

    def _go(self, now: float, s: HS) -> None:
        self.state, self.t_state = s, now

    def _sig(self, now: float, name: str, val: str) -> None:
        self.log.append((round(now, 2), name, val))
