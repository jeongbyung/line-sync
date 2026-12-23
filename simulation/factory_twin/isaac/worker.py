"""라인마다 한 명인 보전 작업자를 그린다. 자리와 하는 일은 line3.Worker가 정하고, 여기서는 걷는 동작만 입힌다.

동작은 tools/bake_worker.py가 만든 assets/line/worker_clips.npz에서 읽는다. 걸음은 시간이 아니라 실제로 걸은 거리로
넘기므로 속도가 달라져도 발이 미끄러지지 않는다.
"""
import math

import numpy as np
from pxr import Usd, UsdSkel, Vt

from .line_scene import LINE_DIR

CHAR = "/Isaac/People/Characters/male_adult_construction_01_new/male_adult_construction_01_new.usd"
BLEND = 4.0            # 동작이 바뀔 때 섞는 빠르기 (1/초)


class WorkerVisual:
    clips = None

    def __init__(self, builder, stage, poses, k: int):
        if WorkerVisual.clips is None:
            WorkerVisual.clips = dict(np.load(LINE_DIR + "worker_clips.npz"))
        Z = self.clips
        path = f"/World/Items/worker_{k}"
        stage.DefinePrim(path, "Xform")
        builder.ref(CHAR, path + "/man", (0.0, 0.0, 0.0))
        skel = next(p for p in Usd.PrimRange(stage.GetPrimAtPath(path)) if p.IsA(UsdSkel.Skeleton))
        self.anim = UsdSkel.Animation.Define(stage, path + "/anim")
        self.anim.CreateJointsAttr([str(j) for j in Z["joints"]])
        self.anim.CreateScalesAttr(Vt.Vec3hArray.FromNumpy(np.ones((len(Z["joints"]), 3), np.float16)))
        self.rot, self.tr = self.anim.CreateRotationsAttr(), self.anim.CreateTranslationsAttr()
        UsdSkel.BindingAPI.Apply(skel).CreateAnimationSourceRel().SetTargets([self.anim.GetPath()])
        self.node = poses.wrap(builder.node(path))
        self.at, self.dist, self.sec = None, 0.0, 0.0
        self.mode, self.mix, self.wait = "idle", 1.0, 0.0
        self.q, self.h = Z["idle_q"][0].copy(), float(Z["idle_h"][0])
        self._pose()

    def _pose(self) -> None:
        Z = self.clips
        t = Z["rest_t"].copy()
        t[int(Z["hip"])][2] += self.h
        self.rot.Set(Vt.QuatfArray.FromNumpy(self.q[:, [1, 2, 3, 0]].astype(np.float32)))      # (x, y, z, w) 순서
        self.tr.Set(Vt.Vec3fArray.FromNumpy(t))

    def update(self, w, dt: float) -> None:
        now = (w.x, w.y, w.yaw)
        if self.at is None or self.at != now:
            if self.at is not None:
                self.dist += math.dist(self.at[:2], now[:2])
            self.at, half = now, (w.yaw + math.pi / 2) / 2                                     # 캐릭터는 -y를 본다
            self.node.set_world_pose(np.array([w.x, w.y, 0.0]), np.array([math.cos(half), 0.0, 0.0, math.sin(half)]))
        self.sec += dt
        self.wait -= dt
        if w.mode == self.mode == "idle" and self.mix >= 1.0 and self.wait > 0:        # 가만히 서 있을 때는 드문드문 그린다
            return
        self.wait = 0.15
        Z, m = self.clips, w.mode
        sec = float(Z[m + "_sec"])
        f = (self.dist / float(Z["walk_v"]) if m in ("walk", "push") else self.sec) % sec / sec * len(Z[m + "_q"])
        i, u = int(f) % len(Z[m + "_q"]), f - int(f)
        j = (i + 1) % len(Z[m + "_q"])
        if m != self.mode:                              # 동작이 바뀌면 잠깐 섞는다
            self.mode, self.mix = m, 0.0
        self.mix = min(1.0, self.mix + BLEND * dt)
        k = 1.0 if self.mix >= 1.0 else self.mix
        want = self._mix(Z[m + "_q"][i], Z[m + "_q"][j], u)
        self.q = self._mix(self.q, want, k)
        self.h += ((1 - u) * float(Z[m + "_h"][i]) + u * float(Z[m + "_h"][j]) - self.h) * k
        self._pose()

    @staticmethod
    def _mix(a, b, u):
        q = a + (b * np.where((a * b).sum(1, keepdims=True) < 0, -1, 1) - a) * u
        return q / np.linalg.norm(q, axis=1, keepdims=True)
