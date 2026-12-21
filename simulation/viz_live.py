"""관제 로직을 2D로 실시간 시각화한다 (가짜 AMR).

예) python3 viz_live.py --layout cell --amr 3 --speed 4 --rate 150
    python3 viz_live.py --layout cell_loop --amr 3 --speed 4

화면
- 회색 선: 양방향 차선, 화살표: 일방통행
- 원: AMR (주황 네모 = 부품 싣는 중), 색 테두리 노드: 그 AMR이 예약한 노드
- 통로 구역 색: 구역을 잡은 AMR
- 스테이션: 회색=대기, 파랑=핸드셰이크 진행, 초록=이송(로봇팔), 빨강=알람
- 위쪽 빨간 글씨: 교착 감지와 해소 방법
"""
import argparse
import random
from pathlib import Path

import matplotlib

matplotlib.use("TkAgg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.animation import FuncAnimation
from matplotlib.patches import Circle, FancyArrowPatch, Rectangle

from factory_twin.dispatcher import Task, TaskState
from factory_twin.interlock import HS
from factory_twin.orchestrator import Config, Phase
from factory_twin.scenario import Scenario, build

for f in font_manager.findSystemFonts():
    if "NanumSquare" in f or "NanumGothic" in f:
        font_manager.fontManager.addfont(f)
plt.rcParams["font.family"] = ["NanumSquare", "NanumGothic", "DejaVu Sans"]

COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4"]
PHASE_KO = {"IDLE": "대기", "TO_PICKUP": "픽업 이동", "LOADING": "적재", "TO_DROPOFF": "운반 중",
            "DOCKED": "인계 중", "TO_PARK": "복귀", "UNLOADING": "하역", "TO_CHARGE": "충전 이동", "CHARGING": "충전 중"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--layout", default="cell")
    ap.add_argument("--amr", type=int, default=3)
    ap.add_argument("--speed", type=float, default=4.0, help="실시간 대비 배속")
    ap.add_argument("--rate", type=float, default=150.0)
    ap.add_argument("--buffer", choices=["on", "off"], default="off")
    ap.add_argument("--seed", type=int, default=3)
    args = ap.parse_args()
    factory = args.layout.startswith("factory")

    sc = Scenario(n_amr=args.amr, tasks_per_hour=args.rate, seed=args.seed,
                  cfg=Config(station_buffer=args.buffer == "on"),
                  layout_path=Path(__file__).resolve().parent / "layouts" / f"{args.layout}.json")
    prod = None
    if factory:
        from factory_twin.factory_sim import FactoryScenario, build_factory
        o, prod, log = build_factory(FactoryScenario(n_amr=args.amr, seed=args.seed, layout_path=sc.layout_path))
        rng = None
    else:
        o, log = build(sc)
        rng = o._rng
    pickups = o.layout.nodes_of_kind("pickup")
    st_node = next(iter(o.stations))
    state = {"next": rng.expovariate(sc.tasks_per_hour / 3600) if rng else 0.0, "k": 0, "msg": "", "msg_t": -99}

    def on_event(e):
        if e["type"] == "DEADLOCK":
            state["msg"], state["msg_t"] = f"교착 감지: {' ↔ '.join(e['robots'])}", e["t"]
        elif e["type"] == "DEADLOCK_RESOLVED":
            how = "우회" if e["how"] == "reroute" else f"{e.get('to')}로 비켜섬"
            state["msg"] += f"  →  {e['robot']} {how}"
        elif e["type"] == "ALARM":
            state["msg"], state["msg_t"] = f"알람: {e['reason']}", e["t"]
    o.bus.subscribe(on_event)

    lay = o.layout
    fig = plt.figure(figsize=(19.2, 10.0), facecolor="#14161a")
    if factory:
        ax = fig.add_axes([0.01, 0.03, 0.80, 0.90], facecolor="#14161a")
        side = fig.add_axes([0.82, 0.03, 0.17, 0.90], facecolor="#14161a")
    else:
        ax = fig.add_axes([0.02, 0.05, 0.70, 0.88], facecolor="#14161a")
        side = fig.add_axes([0.73, 0.05, 0.26, 0.88], facecolor="#14161a")
    side.axis("off")
    ax.set_aspect("equal")
    ax.axis("off")
    xs = [n.x for n in lay.nodes.values()]
    ys = [n.y for n in lay.nodes.values()]
    ax.set_xlim(min(xs) - 1.5, max(xs) + 1.5)
    ax.set_ylim(min(ys) - 1.5, max(ys) + 1.5)

    # 간선
    drawn = set()
    for a, nbrs in lay.adj.items():
        for b in nbrs:
            pa, pb = lay.nodes[a], lay.nodes[b]
            if a in lay.adj[b]:
                if (b, a) in drawn:
                    continue
                ax.plot([pa.x, pb.x], [pa.y, pb.y], color="#555c66", lw=6, solid_capstyle="round", zorder=1)
            else:
                ax.add_patch(FancyArrowPatch((pa.x, pa.y), (pb.x, pb.y), arrowstyle="-|>", mutation_scale=28,
                                             color="#6b7380", lw=5, shrinkA=14, shrinkB=14, zorder=1))
            drawn.add((a, b))
    # 구역 배경
    zone_patches = {}
    for z, members in lay.zones.items():
        mx = [lay.nodes[n].x for n in members]
        my = [lay.nodes[n].y for n in members]
        r = Rectangle((min(mx) - 0.6, min(my) - 0.6), max(mx) - min(mx) + 1.2, max(my) - min(my) + 1.2,
                      fc="none", ec="#888", lw=1.5, ls="--", zorder=0)
        ax.add_patch(r)
        ax.text(min(mx) - 0.55, max(my) + 0.7, z, color="#888", fontsize=10)
        zone_patches[z] = r
    # 노드
    kind_style = {"park": ("#2b2f36", "P"), "pickup": ("#5a4a1a", "W"), "station": ("#2b2f36", "S"),
                  "buffer": ("#1e3a4a", "Q"), "junction": ("#2b2f36", ""), "lane": ("#2b2f36", ""),
                  "wh": ("#5a4a1a", ""), "cell_in": ("#1f4d2e", ""), "cell_out": ("#1f3d4d", ""),
                  "fg": ("#4a2a4a", ""), "charger": ("#3a3a10", "")}
    node_rings = {}
    for nid, n in lay.nodes.items():
        fc, _ = kind_style.get(n.kind, ("#2b2f36", ""))
        size = 0.55 if n.kind in ("station",) else (0.22 if factory and n.kind == "lane" else 0.32)
        c = Circle((n.x, n.y), size, fc=fc, ec="#444", lw=2, zorder=2)
        ax.add_patch(c)
        node_rings[nid] = c
        if not (factory and n.kind == "lane"):
            ax.text(n.x, n.y - size - 0.25, nid, color="#9aa3ad", ha="center", va="top",
                    fontsize=7 if factory else 11, zorder=3)
    station_patch = node_rings[st_node]
    if not factory:
        ax.text(lay.nodes[st_node].x + 0.8, lay.nodes[st_node].y, "로봇팔+컨베이어", color="#9aa3ad", fontsize=11, va="center")
    else:
        meta = lay.raw["factory"]
        for c in meta["cells"]:
            ax.add_patch(Rectangle((c["x"] - 3.5, 8.0), 7.0, 11.5, fc="#1b2a22", ec="#2e5a40", lw=1.5, zorder=0))
            ax.text(c["x"], 13.7, f"CELL-{c['id']:02d}", color="#7fd1a0", ha="center", fontsize=12, fontweight="bold")
        for name, docks in meta["warehouses"].items():
            xs_ = [lay.nodes[d].x for d in docks]
            ax.add_patch(Rectangle((min(xs_) - 1.5, 28.0), max(xs_) - min(xs_) + 3, 2.2, fc="#3a2f1a", ec="#8a6a2a", zorder=0))
            ax.text((min(xs_) + max(xs_)) / 2, 30.6, f"창고 {name}", color="#e0b860", ha="center", fontsize=12)
        fx = [lay.nodes[d].x for d in meta["fg"]]
        ax.text(sum(fx) / len(fx), -2.4, "완성품 창고", color="#d08ad0", ha="center", fontsize=12)
        ax.text(-5.5, 14, "충전", color="#e0e060", ha="center", fontsize=12)

    # 로봇
    bots = {}
    cmap = plt.get_cmap("tab20")
    for i, a in enumerate(o.agents.values()):
        col = matplotlib.colors.to_hex(cmap(i % 20)) if factory else COLORS[i % len(COLORS)]
        body = Circle(a.robot.position(), 0.6 if factory else 0.42, fc=col, ec="white", lw=1.5, zorder=5)
        load = Rectangle((0, 0), 0.34, 0.34, fc="#ffb000", ec="black", lw=1, zorder=6, visible=False)
        label = ax.text(0, 0, a.id.replace("AMR", "").lstrip("0"), color="white", ha="center", va="center",
                        fontsize=8 if factory else 12, fontweight="bold", zorder=7)
        ax.add_patch(body)
        ax.add_patch(load)
        bots[a.id] = (body, load, label, col)

    title = fig.text(0.02, 0.95, "", color="white", fontsize=18, fontweight="bold")
    banner = fig.text(0.30, 0.95, "", color="#ff5c5c", fontsize=16)
    info = side.text(0.0, 1.0, "", color="#d8dee6", fontsize=13, va="top", family=plt.rcParams["font.family"],
                     linespacing=1.6)

    dt, frame_dt = 0.1, 0.05   # 화면 갱신 50ms

    def update(_):
        steps = max(1, int(round(args.speed * frame_dt / dt)))
        for _ in range(steps):
            if prod is not None:
                prod.tick(dt)
            while prod is None and o.now >= state["next"]:
                state["k"] += 1
                o.submit(Task(f"T{state['k']:04d}", rng.choice(pickups), st_node, created=o.now, due=o.now + 240))
                state["next"] += rng.expovariate(sc.tasks_per_hour / 3600)
            o.tick(dt)

        owner_col = {a: bots[a][3] for a in bots}
        for nid, c in node_rings.items():
            h = o.traffic.node_owner.get(nid)
            c.set_edgecolor(owner_col[h] if h else "#444")
            c.set_linewidth(4 if h else 2)
        for z, r in zone_patches.items():
            h = o.traffic.zone_owner.get(z)
            r.set_edgecolor(owner_col[h] if h else "#888")
            r.set_linewidth(3 if h else 1.5)

        hs_state = None
        for a in o.agents.values():
            body, load, label, col = bots[a.id]
            x, y = a.robot.position()
            body.center = (x, y)
            label.set_position((x, y))
            carrying = a.task is not None and a.task.state in (TaskState.LOADED, TaskState.AT_STATION)
            load.set_visible(carrying)
            load.set_xy((x + 0.25, y + 0.25))
            body.set_alpha(0.35 if a.robot.broken else 1.0)
            if a.handshake:
                hs_state = a.handshake.state
        station_patch.set_facecolor({None: "#2b2f36", HS.BUSY_ON: "#2e8b57", HS.ALARM: "#b22222"}.get(
            hs_state, "#2a5fa8"))

        done = sum(t.state == TaskState.DONE for t in o.tasks)
        backlog = sum(t.state == TaskState.PENDING for t in o.tasks)
        mm, ss = divmod(int(o.now), 60)
        title.set_text(f"{lay.name}   t = {mm:02d}:{ss:02d}   ×{args.speed:g}")
        banner.set_text(state["msg"] if o.now - state["msg_t"] < 4 else "")
        lines = [f"완료 {done}   대기 요청 {backlog}", f"처리량 {done / max(o.now, 1) * 3600:.0f}/h",
                 f"교착 {o.deadlocks}회   알람 {next(iter(o.stations.values())).alarms}회", ""]
        if factory:
            from collections import Counter
            ph = Counter(a.phase.value for a in o.agents.values())
            lines = [f"완성품 {prod.finished}개", f"운반 완료 {done}건  대기 {backlog}건",
                     f"교착 {o.deadlocks}회", ""] + [f"{PHASE_KO.get(k, k)}: {v}대" for k, v in ph.most_common()] + [""]
            for c in prod.cells:
                st = "가공" if c.busy_until >= 0 else ("막힘" if c.out_waiting >= prod.p.out_cap else "대기")
                lines.append(f"CELL-{c.k:02d} {st}  생산 {c.produced}")
            info.set_text("\n".join(lines))
            return []
        for a in o.agents.values():
            task = a.task.id if a.task else "-"
            hs = f" [{a.handshake.state.value}]" if a.handshake else ""
            wait = " (대기)" if a.id in o.traffic.waits_for else ""
            lines.append(f"● {a.id}  {PHASE_KO[a.phase.value]}{wait}{hs}")
            lines.append(f"    작업 {task}   목표 {a.goal or '-'}")
        info.set_text("\n".join(lines))
        return []

    _anim = FuncAnimation(fig, update, interval=int(frame_dt * 1000), blit=False, cache_frame_data=False)
    mgr = plt.get_current_fig_manager()
    try:
        mgr.window.wm_title("factory_twin — 관제 시각화")
        mgr.window.attributes("-zoomed", True)
    except Exception:
        pass
    plt.show()


if __name__ == "__main__":
    main()
