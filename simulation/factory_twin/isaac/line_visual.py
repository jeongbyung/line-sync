"""3라인 공장의 화면 연출: 관제 상태(line3.Factory)를 읽어 차량·부품·로봇팔을 그 자리에 그린다.

상태를 새로 만들지 않는다. 부품이 어디에 있는지는 매 프레임 관제 상태에서 정하고(랙·AGV·로봇 손·완성품 랙),
로봇팔은 공정 시간표(Op)의 진행률에 맞춰 움직인다. 바뀌지 않은 묶음은 다시 계산하지 않는다.
"""
from __future__ import annotations

import math
from collections import defaultdict
from itertools import count

import numpy as np

from ..line3 import BAY_DX, BAY_SHIFT, BAY_Y, EMPTY_SLOT, FG_SLOTS, FORK_R, MARKET_X, NG_CAP, NG_POCKET, PALLET_CAP, PITCH, RACK_CAP, ST_X
from .flow_visual import mat2q, smooth
from .line_arms import (ARMS, DOOR_ON_AGV, NG_ITEM, NG_RACK, PALLET_ITEM, Arm, held, pallet_pose, part_on_door, plan, pose,
                        rack_item_local, rack_pose)
from .line_scene import LINE_DIR
from .ur10e import LINKS
from .worker import WorkerVisual

HIDE = (0.0, 0.0, -30.0)
RACK_USD = {"panel": "rack_low", "trim": "rack_low", "module": "rack_high", "speaker": "rack_high", "screw": "rack_high"}
IDENT = np.array([1.0, 0, 0, 0])


class LineVisual:
    def __init__(self, fac, scene, stage, poses):
        self.f, self.b, self.poses = fac, scene["builder"], poses
        self.stage, self.tower = stage, scene["tower"]
        self.free = defaultdict(list)
        self.made = defaultdict(int)
        self.nodes: dict[tuple, object] = {}            # (묶음, 이름) → (종류, 프림)
        self.groups: dict[tuple, tuple] = {}            # 묶음 → (서명, 이름 집합)
        self.push: dict[tuple, float] = {}              # 랙에서 밀려 나오는 부품의 현재 자리
        self.serial = count(1)
        self.stats = {"ik_fail": 0, "ops": 0}
        self.fail_log: list = []
        self.t = fac.now
        n = len(fac.lines)
        # 미리 만들어 두는 수 (모자라면 그때 만든다)
        for kind, k in {"agv_jig": 8, "rack_low": 6, "rack_high": 9, "door_panel": 38, "module_a": 17, "module_b": 17,
                        "speaker": 42, "trim_a": 12, "trim_b": 12, "door_done_a": 26, "door_done_b": 26, "pallet_rack": 9,
                        "screw_bin": 12, "result_ok": 1, "result_ng": 1, "amr": fac.p.n_amr + 1, "beacon_fault": 1, "beacon_service": 1, "fork": 1, "scan": 1, "lamp_g": 1,
                        "lamp_r": 1}.items():
            self.free[kind] = [self._new(kind) for _ in range(k * n)]
        self.workers = {ln.k: WorkerVisual(self.b, stage, poses, ln.k) for ln in fac.lines}
        self.arms = {}
        for (k, st, role), path in scene["arms"].items():
            arm = Arm(st, role)
            links = [poses.wrap(self.b.node(f"{path}/{ln}")) for ln in ("base_link", *LINKS)]
            self.arms[k, st, role] = (arm, links)
            self._draw_arm(k, arm, links)

    # ------------------------------------------------------------------ 프림 풀
    def _new(self, kind):
        i = self.made[kind]
        self.made[kind] += 1
        path = f"/World/Items/{kind}_{i}"
        b = self.b
        if kind == "amr":
            b.ref("/Isaac/Robots/Idealworks/iwhub/iw_hub_static.usd", path, HIDE)
        elif kind == "fork":
            b.ref("/Isaac/Props/Forklift/forklift.usd", path, HIDE)
        elif kind in ("scan", "lamp_g", "lamp_r"):
            self.stage.DefinePrim(path, "Xform")
            size, col, emit = {"scan": ((0.012, 0.012, 1.05), (0.1, 0.9, 1.0), 6.0),
                               "lamp_g": ((0.13, 0.13, 0.105), (0.05, 1.0, 0.3), 8.0),
                               "lamp_r": ((0.13, 0.13, 0.105), (1.0, 0.05, 0.03), 8.0)}[kind]
            b.box(path + "/b", (0, 0, 0), size, col, emit=emit)
        elif kind.startswith("door_done"):
            b.ref(f"file:{LINE_DIR}{kind}.usda", path, HIDE, instance=True)
        else:
            b.asset(kind, path, HIDE)
        return self.poses.wrap(b.node(path))

    def _group(self, name, sig, build) -> None:
        """서명이 바뀐 묶음만 다시 배치한다. build()는 (이름, 종류, 4x4 자세) 목록."""
        old = self.groups.get(name)
        if old is not None and old[0] == sig:
            return
        keep = set()
        for key, kind, M in build():
            full = (name, key)
            keep.add(full)
            cur = self.nodes.get(full)
            if cur is not None and cur[0] != kind:
                self._drop(full)
                cur = None
            if cur is None:
                node = self.free[kind].pop() if self.free[kind] else self._new(kind)
                cur = self.nodes[full] = (kind, node)
            cur[1].set_world_pose(M[:3, 3], mat2q(M[:3, :3]))
        for full in (old[1] if old else set()) - keep:
            self._drop(full)
        self.groups[name] = (sig, keep)

    def _drop(self, full) -> None:
        kind, node = self.nodes.pop(full)
        node.set_world_pose(np.array(HIDE), IDENT)
        self.free[kind].append(node)

    # ------------------------------------------------------------------ 매 프레임
    def update(self) -> None:
        dt, self.t = self.f.now - self.t, self.f.now
        for ln in self.f.lines:
            W = pose(0.0, ln.oy, 0.0)
            self._arms(ln)
            for a in ln.agvs:
                self._agv(ln, a, W)
            self._racks(ln, W, dt)
            self._pallets(ln, W, dt)
            self._ng(ln, W, dt)
            self._inspection(ln, W)
            for a in ln.amrs:
                sign = ("beacon_service" if a.phase == "OUT" else None) if a.fault is None else "beacon_fault" if a.fault.state in ("down", "retry", "called") else "beacon_service"
                self._group((ln.k, a.id), (a.x, a.y, a.yaw, sign), lambda a=a, sign=sign: [("body", "amr", pose(a.x, a.y, 0.0, a.yaw))]
                            + ([("sign", sign, pose(a.x, a.y, 1.75))] if sign else []))

            self.workers[ln.k].update(ln.worker, dt)

    def _slide(self, key, target, dt, v=0.45) -> float:
        """뒤 부품이 앞으로 밀려 나오는(또는 뒤로 밀려나는) 움직임."""
        cur = self.push.get(key)
        cur = target if cur is None else cur + max(-v * dt, min(v * dt, target - cur))
        self.push[key] = cur
        return cur

    # ---- AGV와 도어
    @staticmethod
    def _parts(parts, unit):
        if "trim" in parts:
            return [("door", f"door_done_{unit.car_type.lower()}")]
        return [(p, {"panel": "door_panel", "module": f"module_{unit.car_type.lower()}", "speaker": "speaker"}[p])
                for p in ("panel", "module", "speaker") if p in parts]

    def _agv(self, ln, a, W):
        def build():
            M = pose(a.x, a.y, 0.0, a.yaw)
            door = M @ DOOR_ON_AGV
            return [("body", "agv_jig", M)] + [(p, kind, part_on_door(door, p)) for p, kind in
                                               (self._parts(a.parts, a.unit) if a.parts else ())]
        self._group((ln.k, a.id), (a.x, a.y, a.yaw, tuple(sorted(a.parts)), a.unit.vehicle if a.unit else ""), build)

    # ---- 부품 랙: 공정 옆, AMR 위, 슈퍼마켓 교환 칸
    def _racks(self, ln, W, dt):
        for (st, slot), rk in ln.racks.items():
            self._rack(ln, ("st", st, slot), rk if rk.present else None, W @ rack_pose(st, slot), "station", dt)
        for a in ln.amrs:
            self._rack(ln, ("amr", a.id), a.rack, pose(a.x, a.y, 0.045, a.yaw - math.pi / 2), (a.x, a.y, a.yaw), dt)
        for kind, bay in ln.bays.items():
            x, moved = MARKET_X[kind], 0.0
            if bay.shift_t is not None:
                moved = smooth((self.f.now - bay.shift_t) / BAY_SHIFT)
            for i, rk in enumerate((bay.back, bay.out)):
                bx = x + BAY_DX[i] + (moved * (BAY_DX[1] - BAY_DX[0]) if i == 0 else 0.0)
                self._rack(ln, ("bay", kind, i), rk, W @ pose(bx, BAY_Y, 0.0, math.pi), round(bx, 4), dt)
        if len(self.push) > 1500:                        # 이미 쓴 부품의 기록 정리
            racks = [*ln.racks.values(), *(a.rack for a in ln.amrs), *(r for b in ln.bays.values() for r in (b.back, b.out))]
            live = {it.get("_id") for rk in racks if rk is not None for it in rk.items}
            self.push = {k: v for k, v in self.push.items() if k[0][0] != ln.k or k[1] in live or isinstance(k[1], str)}

    def _rack(self, ln, where, rk, M, psig, dt):
        """랙 하나와 그 위의 부품. rk가 None이면 그 자리는 비어 있다."""
        name = ("rack", ln.k) + where
        if rk is None:
            self._group(name, None, list)
            return
        key, cap, now = (ln.k,) + where, RACK_CAP[rk.kind], self.f.now
        dur = self.f.p.market_load if where[0] == "amr" else rk.fill_end - (rk.fill_t or 0.0)
        filling = where[0] != "st" and rk.fill_t is not None and now < rk.fill_t + dur
        local, moving = [], filling
        if rk.kind == "screw":
            for i in range(rk.level):
                local.append((f"b{i}", "screw_bin", ((-0.44 + 0.293 * i), 0.22, 0.745), i))
        else:
            taken = cap - len(rk.items) if where[0] == "st" else 0
            for i, it in enumerate(rk.items):
                x, y, z = rack_item_local(rk.kind, taken + i, taken)
                sid = it.setdefault("_id", next(self.serial))
                if where[0] != "st":
                    self.push[key, sid] = y
                yy = self._slide((key, sid), y, dt)
                moving |= abs(yy - y) > 1e-4
                kind = {"panel": "door_panel", "speaker": "speaker"}.get(rk.kind) or f"{rk.kind}_{it['car'].lower()}"
                local.append((sid, kind, (x, yy, z), i))
        sig = (psig, len(local), now if moving else 0, local[0][0] if local else None, rk.kind)

        def build():
            out = [("frame", RACK_USD[rk.kind], M)]
            for nm, kind, (x, y, z), i in local:
                P = M @ pose(x, y, z)
                if filling:                              # 뒤 선반(북쪽)에서 랙으로 하나씩 옮겨 온다
                    e = smooth((now - rk.fill_t - 0.6 * dur * i / max(1, cap - 1)) / (0.35 * dur))
                    if e <= 0:
                        continue
                    P = P.copy()
                    P[1, 3] += 1.1 * (1 - e)
                    P[2, 3] += 0.35 * math.sin(math.pi * e)
                out.append((nm, kind, P))
            return out
        self._group(name, sig, build)

    # ---- 완성품 랙·지게차
    def _doors(self, key, M, units, dt):
        y0, z, pitch = PALLET_ITEM
        out, moving = [], False
        for i, u in enumerate(units):
            y = self._slide((key, u.vehicle), y0 - pitch * i, dt, 0.35) if dt is not None else y0 - pitch * i
            moving |= abs(y - (y0 - pitch * i)) > 1e-4
            out.append((u.vehicle, f"door_done_{u.car_type.lower()}", M @ pose(0, y, z)))
        return out, moving

    def _pallets(self, ln, W, dt):
        for i, pl in enumerate(ln.pallets):
            key = ("pallet", ln.k, i)
            if not pl.present:
                self._group(key, None, list)
                continue
            M = W @ pallet_pose(i)
            doors, moving = self._doors((ln.k, f"P{i}"), M, pl.items, dt)
            self._group(key, (len(doors), doors[0][0] if doors else "", self.f.now if moving else 0),
                        lambda M=M, doors=doors: [("frame", "pallet_rack", M)] + doors)
        for i, units in enumerate(ln.stored):
            x, y = FG_SLOTS[i]
            M = pose(x, ln.oy + y, 0.0, -math.pi / 2)
            self._group(("fg", ln.k, i), units[0].vehicle if units else None,
                        lambda M=M, units=units: [("frame", "pallet_rack", M)] + self._doors(None, M, units, None)[0] if units else [])
        self._group(("empty", ln.k), 0, lambda: [("frame", "pallet_rack", pose(EMPTY_SLOT[0], ln.oy + EMPTY_SLOT[1], 0.0, -math.pi / 2))])
        fk = ln.fork
        kind = fk.load[0] if fk.load else None

        def build():
            out = [("body", "fork", pose(fk.x, fk.y, 0.0, fk.yaw + math.pi / 2))]    # 에셋의 앞은 -Y
            if kind:
                M = pose(fk.x + FORK_R * math.cos(fk.yaw), fk.y + FORK_R * math.sin(fk.yaw), 0.12, fk.yaw - math.pi / 2)
                out.append(("frame", "pallet_rack", M))
                if kind == "full":
                    out += self._doors(None, M, fk.load[1], None)[0]
            return out
        self._group(("fork", ln.k), (fk.x, fk.y, fk.yaw, kind), build)

    # ---- 불량 적치대·검사
    def _ng(self, ln, W, dt):
        y0, z, pitch = NG_ITEM
        M, out, moving = W @ NG_RACK, [], False
        for i, d in enumerate(ln.ng):
            u, tgt = d["unit"], y0 - pitch * i
            y = self._slide(((ln.k, "NG"), u.vehicle), tgt, dt, 0.35)
            moving |= abs(y - tgt) > 1e-4
            D = M @ pose(0, y, z)
            out += [(f"{u.vehicle}_{p}", kind, part_on_door(D, p)) for p, kind in self._parts(d["parts"], u)]
        self._group(("ng", ln.k), (len(ln.ng), ln.ng[0]["unit"].vehicle if ln.ng else "", self.f.now if moving else 0), lambda: out)

    def _inspection(self, ln, W):
        st, x = ln.st["ST30"], ST_X["ST30"]
        op = next((o for o in st.ops if o.name == "inspect"), None)
        out = []
        if op is not None:                               # 스캔 광선이 도어 앞을 왕복한다 (연출)
            k = min(1.0, max(0.0, (self.f.now - op.t0) / op.dur))
            out.append(("scan", "scan", W @ pose(x, 0.0, 0.0) @ DOOR_ON_AGV @ pose(0.58 * math.cos(2 * math.pi * k), 0.32, 0.50)))
        last = ln.last
        show = last is not None and self.f.now - last["t"] < 9.0
        if show:
            bad = last["result"] != "OK"
            tx, ty = self.tower[ln.k]
            out.append(("board", "result_ng" if bad else "result_ok", W @ pose(x, 0.95, 2.66)))
            out.append(("lamp", "lamp_r" if bad else "lamp_g", pose(tx, ty, 2.94 if bad else 2.72)))
        self._group(("inspect", ln.k), (self.f.now if op else 0, last["vehicle"] if show else ""), lambda: out)

    # ---- 로봇팔
    def _arms(self, ln):
        now = self.f.now
        for st, role in ARMS:
            arm, links = self.arms[ln.k, st, role]
            ops = ln.ng_ops if st == "NG" else ln.st[st].ops
            op = next((o for o in ops if o.arm == role and o.t0 <= now < o.t0 + o.dur), None)
            if op is not arm.op:
                if arm.op is not None and arm.keys:
                    arm.at(1.0)
                arm.op = op
                if op is not None:
                    self.stats["ops"] += 1
                    if not plan(arm, op):
                        arm.keys = []
                        self.stats["ik_fail"] += 1
                        self.fail_log.append((st, role, op.name, dict(op.data)))
                self._draw_arm(ln.k, arm, links)
            if op is not None and arm.keys:
                arm.at((now - op.t0) / op.dur)
                self._draw_arm(ln.k, arm, links)
            self._in_hand(ln, st, role, arm, op)

    def _draw_arm(self, k, arm, links):
        oy = PITCH * (k - 1)
        for node, T in zip(links, [arm.base, *arm.links()]):
            node.set_world_pose(T[:3, 3] + (0, oy, 0), mat2q(T[:3, :3]))

    def _in_hand(self, ln, st, role, arm, op):
        """집은 뒤(0.28) 놓기 전(0.84)까지 손에 붙어 있는 부품."""
        name = ("hand", ln.k, st, role)
        out = []
        if op is not None and not op.fired and arm.keys:
            F = pose(0, ln.oy, 0) @ arm.links()[-1]
            d = op.data
            if op.name == "pick" and "item" in d:
                part = d["part"]
                kind = {"panel": "door_panel", "speaker": "speaker"}.get(part) or f"{part}_{d['item']['car'].lower()}"
                out = [("part", kind, held(F, part, arm.tool))]
            elif op.name == "unload" and "unit" in d:
                out = [("part", f"door_done_{d['unit'].car_type.lower()}", held(F, "door", arm.tool))]
            elif op.name == "ng_unload" and "unit" in d:
                D = held(F, "ngdoor", arm.tool)
                out = [(p, kind, part_on_door(D, p)) for p, kind in self._parts(d["parts"], d["unit"])]
        self._group(name, self.f.now if out else None, lambda: out)




assert PALLET_CAP == 8 and NG_CAP == 6 and NG_POCKET
