"""UR10e 기구학 (numpy만 사용): 관절 각도 → 링크 자세, 손끝 자세 → 관절 각도(해석해).

값은 Isaac의 ur10e.usd 관절 프레임과 같다. 물리 엔진의 관절 구동 대신 링크 자세를 직접 계산해 놓으므로
팔이 많아도 가볍다. 해석해는 최대 8개가 나오고, 직전 자세에서 가장 적게 움직이는 것을 고른다.
"""
from __future__ import annotations

import math

import numpy as np

D1, A2, A3, D4, D5, D6 = 0.1807, -0.6127, -0.57155, 0.17415, 0.11985, 0.11655
LINKS = ("shoulder_link", "upper_arm_link", "forearm_link", "wrist_1_link", "wrist_2_link", "wrist_3_link")


def _t(x, y, z):
    T = np.eye(4)
    T[:3, 3] = x, y, z
    return T


def _rx(s):                       # ±90도
    return np.array([[1, 0, 0, 0], [0, 0, -s, 0], [0, s, 0, 0], [0, 0, 0, 1.0]])


def _rz(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.0]])


# 관절마다: 앞 링크에서 본 고정 변환 (그 뒤에 관절 회전 Rz(q))
FIXED = (_t(0, 0, D1) @ _rz(math.pi), _rx(1), _t(A2, 0, 0), _t(A3, 0, D4), _t(0, -D5, 0) @ _rx(1), _t(0, D6, 0) @ _rx(-1))


def fk(q, base=None) -> list[np.ndarray]:
    """링크 6개의 4x4 자세 (마지막이 플랜지 tool0, +Z가 공구 방향)."""
    T = np.eye(4) if base is None else base
    out = []
    for F, a in zip(FIXED, q):
        T = T @ F @ _rz(a)
        out.append(T)
    return out


def ik_all(T06, cfg=None) -> list[np.ndarray]:
    """플랜지 자세(로봇 밑동 기준)에 닿는 관절 각도 해 전부. cfg=(어깨 ±1, 손목 ±1)이면 그 자세 계열만."""
    T = _rz(-math.pi) @ T06                      # DH 밑동 프레임으로
    R, p = T[:3, :3], T[:3, 3]
    p5 = p - D6 * R[:, 2]
    rxy = math.hypot(p5[0], p5[1])
    if rxy < abs(D4):
        return []
    sols = []
    for s1 in ((1, -1) if cfg is None else cfg[:1]):
        q1 = math.atan2(p5[1], p5[0]) + s1 * math.acos(D4 / rxy) + math.pi / 2
        c1, n1 = math.cos(q1), math.sin(q1)
        c5 = (p[0] * n1 - p[1] * c1 - D4) / D6
        if abs(c5) > 1 + 1e-9:
            continue
        for s5 in ((1, -1) if cfg is None else cfg[1:]):
            q5 = s5 * math.acos(max(-1.0, min(1.0, c5)))
            n5 = math.sin(q5)
            if abs(n5) < 1e-6:
                q6 = 0.0
            else:
                q6 = math.atan2((-R[0, 1] * n1 + R[1, 1] * c1) / n5, (R[0, 0] * n1 - R[1, 0] * c1) / n5)
            T01 = _t(0, 0, D1) @ _rz(q1)
            T46 = _t(0, -D5, 0) @ _rx(1) @ _rz(q5) @ _t(0, D6, 0) @ _rx(-1) @ _rz(q6)
            T14 = np.linalg.inv(T01) @ T @ np.linalg.inv(T46)
            P = _rx(-1) @ T14                     # 어깨 관절 평면 (x, y)
            x, y = P[0, 3], P[1, 3]
            d2 = x * x + y * y
            c3 = (d2 - A2 * A2 - A3 * A3) / (2 * A2 * A3)
            if abs(c3) > 1:
                continue
            for s3 in (1, -1):
                q3 = s3 * math.acos(c3)
                q2 = math.atan2(y, x) - math.atan2(A3 * math.sin(q3), A2 + A3 * math.cos(q3))
                q234 = math.atan2(P[1, 0], P[0, 0])
                sols.append(np.array([q1, q2, q3, q234 - q2 - q3, q5, q6]))
    return sols


WEIGHT = np.array([1.4, 1.2, 1.2, 0.8, 0.8, 0.35])


def ik(target, base, seed, cfg=None) -> np.ndarray | None:
    """월드 기준 플랜지 자세 target에 닿는 해 중 seed에서 가장 가까운 것. 팔꿈치가 위인 해만 쓴다."""
    best, bd = None, 1e9
    for q in ik_all(np.linalg.inv(base) @ target, cfg):
        q = seed + (q - seed + math.pi) % (2 * math.pi) - math.pi       # 같은 자세 중 가장 덜 도는 각
        if np.abs(q[0]) > 2 * math.pi or np.any(np.abs(q[1:5]) > 2 * math.pi):
            continue
        L = fk(q, base)
        if L[2][2, 3] < L[0][2, 3] - 0.05 and L[2][2, 3] < L[3][2, 3]:   # 팔꿈치가 어깨 아래로 처지는 해는 뺀다
            continue
        d = float(np.sum(WEIGHT * np.abs(q - seed)))
        if d < bd:
            best, bd = q, d
    return best
