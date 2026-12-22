"""작업자 캐릭터의 동작(걷기·서 있기·밀기)을 만들어 assets/line/worker_clips.npz로 굽는다. 한 번만 돌리면 된다.

  ~/env_isaacsim/bin/python tools/bake_worker.py

Isaac의 걷기 동작은 81관절 뼈대용이고 작업복 캐릭터는 101관절 뼈대라 그대로는 붙지 않는다. 둘 다 팔을 벌린 자세가
기준이므로, 기준 자세에서 관절이 월드 기준으로 얼마나 돌았는지만 옮긴다. 짝이 없는 관절은 부모를 따라간다.
"""
from pathlib import Path

import numpy as np
from isaacsim import SimulationApp

app = SimulationApp({"headless": True})
from isaacsim.storage.native import get_assets_root_path
from pxr import Usd, UsdSkel

P = get_assets_root_path() + "/Isaac/People/"
CHAR = "Characters/male_adult_construction_01_new/male_adult_construction_01_new.usd"
OUT = Path(__file__).resolve().parent.parent / "assets" / "line" / "worker_clips.npz"
PAIR = {"Hip": "Pelvis", "Waist": "Spine1", "Spine01": "Spine2", "Spine02": "Chest", "NeckTwist01": "Neck1", "NeckTwist02": "Neck2",
        "Head": "Head"}
for s in "LR":
    PAIR.update({f"{s}_Thigh": f"{s}_UpLeg", f"{s}_Calf": f"{s}_LoLeg", f"{s}_Foot": f"{s}_Ankle", f"{s}_ToeBase": f"{s}_Ball",
                 f"{s}_Clavicle": f"{s}_Clavicle", f"{s}_Upperarm": f"{s}_UpArm", f"{s}_Forearm": f"{s}_LoArm", f"{s}_Hand": f"{s}_Wrist"})
C = np.array([[1.0, 0, 0], [0, 0, -1], [0, 1, 0]])          # 위가 y이고 +z를 보는 축 → 위가 z이고 -y를 보는 축


def skel(url):
    st = Usd.Stage.Open(url)
    k = UsdSkel.Skeleton(next(p for p in st.Traverse() if p.IsA(UsdSkel.Skeleton)))
    J = [str(x) for x in k.GetJointsAttr().Get()]
    return J, np.array(k.GetBindTransformsAttr().Get()), np.array(k.GetRestTransformsAttr().Get())


def mat(q):
    w, x, y, z = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
                     [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
                     [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])


def quat(R):
    w = np.array([1 + R[0, 0] + R[1, 1] + R[2, 2], 1 + R[0, 0] - R[1, 1] - R[2, 2], 1 - R[0, 0] + R[1, 1] - R[2, 2],
                  1 - R[0, 0] - R[1, 1] + R[2, 2]])
    i, r = int(w.argmax()), np.sqrt(max(w.max(), 0)) * 2
    q = [(r / 4, (R[2, 1] - R[1, 2]) / r, (R[0, 2] - R[2, 0]) / r, (R[1, 0] - R[0, 1]) / r),
         ((R[2, 1] - R[1, 2]) / r, r / 4, (R[0, 1] + R[1, 0]) / r, (R[0, 2] + R[2, 0]) / r),
         ((R[0, 2] - R[2, 0]) / r, (R[0, 1] + R[1, 0]) / r, r / 4, (R[1, 2] + R[2, 1]) / r),
         ((R[1, 0] - R[0, 1]) / r, (R[0, 2] + R[2, 0]) / r, (R[1, 2] + R[2, 1]) / r, r / 4)][i]
    return np.array(q)


def turn(a, b):
    """단위 벡터 a를 b로 돌리는 회전."""
    a, b = np.array(a, float) / np.linalg.norm(a), np.array(b, float) / np.linalg.norm(b)
    v, c = np.cross(a, b), a @ b
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K / (1 + c)


MJ, MB, MR = skel(P + CHAR)
BJ, BB, _ = skel(P + "Characters/Biped_Setup.usd")
name = [j.split("/")[-1] for j in MJ]
par = [MJ.index(j.rsplit("/", 1)[0]) if "/" in j else -1 for j in MJ]
bpar = [BJ.index(j.rsplit("/", 1)[0]) if "/" in j else -1 for j in BJ]
bidx = {j.split("/")[-1]: i for i, j in enumerate(BJ)}
bind = [np.linalg.qr(M[:3, :3].T)[0] * np.sign(np.diag(np.linalg.qr(M[:3, :3].T)[1])) for M in MB]
bbind = [M[:3, :3].T for M in BB]
scale = MB[name.index("Hip")][3, 2] / BB[bidx["Pelvis"]][3, 1]
ARMS = {"Upperarm": lambda s: turn((s, 0, 0), (0.05 * s, -0.75, -0.66)), "Forearm": lambda s: turn((s, 0, 0), (-0.05 * s, -0.97, -0.05)),
        "Hand": lambda s: turn((s, 0, 0), (0, -0.9, 0.35))}      # 두 팔을 앞으로 뻗어 짚는 자세


def bake(clip, push=False, step=2):
    st = Usd.Stage.Open(P + f"Animations/{clip}.skelanim.usd")
    a = UsdSkel.Animation(next(p for p in st.Traverse() if p.IsA(UsdSkel.Animation)))
    ts = a.GetRotationsAttr().GetTimeSamples()
    Q, H = [], []
    for t in ts[:-1:step]:
        q, tr = a.GetRotationsAttr().Get(t), a.GetTranslationsAttr().Get(t)
        W, X = [], []
        for i, p in enumerate(bpar):
            R, x = mat((q[i].GetReal(), *q[i].GetImaginary())), np.array(tr[i])
            W.append(R if p < 0 else W[p] @ R)
            X.append(x if p < 0 else X[p] + W[p] @ x)
        D = []                                                  # 관절마다 기준 자세에서 돈 양 (월드)
        for i, n in enumerate(name):
            d = D[par[i]] if par[i] >= 0 else np.eye(3)
            if n in PAIR:
                b = bidx[PAIR[n]]
                d = C @ W[b] @ bbind[b].T @ C.T
            if push and n[2:] in ARMS:
                d = ARMS[n[2:]](1 if n[0] == "L" else -1)
            D.append(d)
        A = [d @ b for d, b in zip(D, bind)]
        Q.append([quat(A[i] if par[i] < 0 else A[par[i]].T @ A[i]) for i in range(len(name))])
        H.append((X[bidx["Pelvis"]][1] - BB[bidx["Pelvis"]][3, 1]) * scale)
    return np.array(Q, np.float32), np.array(H, np.float32), (len(ts) - 1) / st.GetTimeCodesPerSecond()


out = {"joints": np.array(MJ), "rest_t": MR[:, 3, :3].astype(np.float32), "hip": name.index("Hip"), "walk_v": 2.889 * scale / (80 / 30)}
for key, clip, push in (("idle", "stand_idle_loop", False), ("walk", "stand_walk_loop_in_place", False), ("push", "stand_walk_loop_in_place", True),
                        ("work", "stand_idle_loop", True)):
    out[f"{key}_q"], out[f"{key}_h"], out[f"{key}_sec"] = bake(clip, push)
np.savez_compressed(OUT, **out)
print("BAKED", OUT, OUT.stat().st_size, "hip", MB[name.index("Hip")][3], "err", max(np.abs(b @ b.T - np.eye(3)).max() for b in bind), "v", out["walk_v"])
app.close()
