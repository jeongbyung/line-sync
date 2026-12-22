"""로봇팔 사이의 간격 계산 (numpy만 사용).

팔을 굵기가 있는 선분(캡슐)으로 보고 두 팔의 표면 사이 거리를 잰다. 음수면 겹친 것이다.
UR10e는 상완과 전완이 관절 축 방향으로 어긋나 있어서(0.176 m, 0.039 m) 그 자리까지 넣는다.
"""
from __future__ import annotations

import numpy as np

from .line_arms import TIP, held

UPPER, FORE = 0.176, 0.039
HALF = {"module": (0.33, 0.19), "speaker": (0.09, 0.09), "trim": (0.45, 0.28)}      # 손에 든 부품의 반폭, 반높이


def capsules(arm, part=None) -> list[tuple[np.ndarray, np.ndarray, float]]:
    """지금 자세의 (한쪽 끝, 다른 쪽 끝, 반지름) 목록."""
    L = arm.links()
    p = lambda i, x=0.0, y=0.0, z=0.0: (L[i] @ [x, y, z, 1.0])[:3]
    b = np.array(arm.xyz)
    a2, a3 = -0.6127, -0.57155
    tip = TIP[arm.tool]
    out = [(b * (1, 1, 0), b, 0.15), (b, p(0), 0.095), (p(1), p(1, 0, 0, UPPER), 0.09), (p(1, 0, 0, UPPER), p(1, a2, 0, UPPER), 0.07),
           (p(2, 0, 0, UPPER), p(2, 0, 0, FORE), 0.075), (p(2, 0, 0, FORE), p(2, a3, 0, FORE), 0.06),
           (p(2, a3, 0, FORE), p(3), 0.06), (p(3), p(4), 0.055), (p(4), p(5), 0.055), (p(5), p(5, 0, 0, tip), 0.04)]
    if arm.tool == "vacuum":                                 # 흡착판 네 개가 달린 틀
        out += [(p(5, -0.14, y, tip - 0.05), p(5, 0.14, y, tip - 0.05), 0.04) for y in (-0.08, 0.08)]
    if part in HALF:
        w, h = HALF[part]
        M = held(L[5], part, arm.tool)
        out += [((M @ [-w, 0, z, 1.0])[:3], (M @ [w, 0, z, 1.0])[:3], 0.04) for z in np.linspace(-h, h, 5)]
    return out


def _seg(a0, a1, b0, b1) -> float:
    """선분 사이 최단 거리."""
    u, v, w = a1 - a0, b1 - b0, a0 - b0
    a, b, c, d, e = u @ u, u @ v, v @ v, u @ w, v @ w
    den = a * c - b * b
    s = min(1.0, max(0.0, (b * e - c * d) / den)) if den > 1e-12 else 0.0
    t = (b * s + e) / c if c > 1e-12 else 0.0
    if t < 0.0 or t > 1.0:
        t = min(1.0, max(0.0, t))
        s = min(1.0, max(0.0, (b * t - d) / a)) if a > 1e-12 else 0.0
    return float(np.linalg.norm(w + s * u - t * v))


def gap(A, B) -> float:
    return min(_seg(a0, a1, b0, b1) - ra - rb for a0, a1, ra in A for b0, b1, rb in B)
