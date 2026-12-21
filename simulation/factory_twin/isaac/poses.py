"""보여주기용 프림의 자세를 모아 두었다가 화면을 그릴 때만 USD에 한꺼번에 쓴다.

운동학 AMR·적재물·자재 연출 물체·지게차는 물리와 상관없는 시각 모델이다. 이걸 물리 스텝(30Hz)마다
SingleXFormPrim.set_world_pose로 하나씩 쓰면 파이썬 호출 비용에 더해, 바뀐 프림마다 USD 변경 알림이
PhysX·Fabric으로 퍼져서 물리 스텝까지 느려진다. 그래서
  - set_world_pose는 메모리에만 적고(바뀐 것만 표시),
  - flush()에서 Sdf.ChangeBlock 하나로 바뀐 것만 레이어에 직접 쓴다(알림 한 번).
get_world_pose는 메모리 값을 돌려주므로, 그리지 않는 스텝에서도 연출 로직은 최신 자세를 본다.
"""
from __future__ import annotations

import numpy as np


class BufferedXForm:
    """SingleXFormPrim과 같은 set/get_world_pose를 갖지만 USD에는 flush 때 쓴다. 부모는 /World(단위 변환)라고 본다."""

    __slots__ = ("buf", "path", "pos", "quat", "dirty", "_xf")

    def __init__(self, buf: "PoseBuffer", xf):
        self.buf, self._xf = buf, xf
        self.path = xf.prim_path
        p, q = xf.get_world_pose()
        self.pos, self.quat = np.array(p, dtype=float), np.array(q, dtype=float)
        self.dirty = False

    @property
    def prim_path(self):
        return self.path

    def set_world_pose(self, position=None, orientation=None):
        changed = False
        if position is not None:
            p = np.asarray(position, dtype=float)
            if not np.array_equal(p, self.pos):
                self.pos, changed = p, True
        if orientation is not None:
            q = np.asarray(orientation, dtype=float)
            if not np.array_equal(q, self.quat):
                self.quat, changed = q, True
        if changed and not self.dirty:
            self.dirty = True
            self.buf.dirty.append(self)

    def get_world_pose(self):
        return self.pos.copy(), self.quat.copy()


class PoseBuffer:
    def __init__(self, stage=None):
        import omni.usd

        self.stage = stage or omni.usd.get_context().get_stage()
        self.dirty: list[BufferedXForm] = []
        self._ops: dict[str, tuple] = {}          # path → (translate 스펙/속성, orient 스펙/속성, quat 타입)
        self.flushes = self.writes = 0

    def wrap(self, xf) -> BufferedXForm:
        return BufferedXForm(self, xf)

    def _ops_of(self, path):
        ops = self._ops.get(path)
        if ops is None:
            from pxr import Gf, Sdf
            prim = self.stage.GetPrimAtPath(path)
            ta, oa = prim.GetAttribute("xformOp:translate"), prim.GetAttribute("xformOp:orient")
            layer = self.stage.GetEditTarget().GetLayer()
            ts = layer.GetAttributeAtPath(Sdf.Path(path).AppendProperty("xformOp:translate"))
            os_ = layer.GetAttributeAtPath(Sdf.Path(path).AppendProperty("xformOp:orient"))
            qtype = Gf.Quatf if str(oa.GetTypeName()) == "quatf" else Gf.Quatd
            vtype = Gf.Vec3f if str(ta.GetTypeName()) == "float3" else Gf.Vec3d
            ops = (ts, os_, ta, oa, qtype, vtype)
            self._ops[path] = ops
        return ops

    def flush(self) -> int:
        """바뀐 자세를 USD에 쓴다. 화면을 그리기 직전에 부른다."""
        if not self.dirty:
            return 0
        from pxr import Sdf
        items, self.dirty = self.dirty, []
        slow = []
        with Sdf.ChangeBlock():
            for it in items:
                it.dirty = False
                ts, os_, ta, oa, qtype, vtype = self._ops_of(it.path)
                v = vtype(*map(float, it.pos))
                q = qtype(float(it.quat[0]), float(it.quat[1]), float(it.quat[2]), float(it.quat[3]))
                if ts is not None and os_ is not None:
                    ts.default, os_.default = v, q
                else:
                    slow.append((ta, oa, v, q))
        for ta, oa, v, q in slow:            # 레이어에 스펙이 없는 드문 경우: USD API로 (변경 블록 밖)
            ta.Set(v)
            oa.Set(q)
        self.flushes += 1
        self.writes += len(items)
        return len(items)
