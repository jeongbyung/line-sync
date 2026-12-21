"""공장 레이아웃 생성기: 창고 3곳 · 조립 셀 N개 · 완성품 창고 · 충전소 · 주차장 · 일방통행 순환 도로.

도로 (모두 일방통행, 노드 간격 3m)
  남쪽 도로 y=3  : 동쪽으로   ─┐
  동쪽 기둥 x=W  : 북쪽으로    │ 반시계 순환
  북쪽 도로 y=24 : 서쪽으로    │
  서쪽 기둥 x=0  : 남쪽으로   ─┘
  셀 사이 연결로: 북·남 방향을 번갈아 (지름길)

도크는 모두 '드라이브스루': 도로 노드 i → 도크 → 도로 노드 i+1.
들어가는 길과 나오는 길이 달라서, 막다른 지선에서 생기는 진입/진출 교착이 구조적으로 없다.
"""
from __future__ import annotations

import json
from pathlib import Path

STEP = 3.0
Y_S, Y_N = 3.0, 24.0


def generate(n_cells: int = 5, cell_pitch: int = 4, connectors: str = "alternate") -> dict:
    """cell_pitch: 셀 간격(노드 칸 수). 셀 중심 x = 9, 21, 33 ... (pitch 4 = 12m)"""
    cells_x = [9 + 12 * k for k in range(n_cells)]
    W = cells_x[-1] + 9                     # 동쪽 기둥 x
    nodes: dict[str, dict] = {}
    oneway: list[list[str]] = []
    meta: dict = {"cells": [], "warehouses": {}, "fg": [], "chargers": [], "parks": []}

    def node(nid, x, y, kind="lane", **extra):
        nodes[nid] = {"pos": [round(x, 2), round(y, 2)], "kind": kind, **extra}
        return nid

    def rn(x, y):  # 도로 노드 id
        return f"R{int(round(x))}_{int(round(y))}"

    xs = [STEP * i for i in range(int(W / STEP) + 1)]
    ys = [STEP * j for j in range(int(Y_S / STEP), int(Y_N / STEP) + 1)]
    for x in xs:
        node(rn(x, Y_S), x, Y_S)
        node(rn(x, Y_N), x, Y_N)
    for y in ys:
        node(rn(0, y), 0, y)
        node(rn(W, y), W, y)

    def chain(seq):
        for a, b in zip(seq, seq[1:]):
            oneway.append([a, b])

    chain([rn(x, Y_S) for x in xs])                    # 남쪽: 동쪽으로
    chain([rn(W, y) for y in ys])                      # 동쪽: 북쪽으로
    chain([rn(x, Y_N) for x in reversed(xs)])          # 북쪽: 서쪽으로
    chain([rn(0, y) for y in reversed(ys)])            # 서쪽: 남쪽으로

    # 셀 사이 연결로 (북/남 번갈아)
    for k in range(n_cells - 1):
        cx = (cells_x[k] + cells_x[k + 1]) / 2
        col = []
        for y in ys:
            col.append(node(rn(cx, y), cx, y) if not (y in (Y_S, Y_N)) else rn(cx, y))
        if connectors == "north":
            chain(col)
        elif connectors == "south":
            chain(list(reversed(col)))
        elif connectors == "both":                        # 연결로를 양방향 2차선으로 (서로 다른 노드열)
            chain(col if k % 2 == 0 else list(reversed(col)))
        else:
            chain(col if k % 2 == 0 else list(reversed(col)))

    # ---- 드라이브스루 도크 ----
    def dock(nid, up, down, offset, kind, **extra):
        a, b = nodes[up]["pos"], nodes[down]["pos"]
        x = (a[0] + b[0]) / 2 + offset[0]
        y = (a[1] + b[1]) / 2 + offset[1]
        node(nid, x, y, kind, **extra)
        oneway.append([up, nid])
        oneway.append([nid, down])
        return nid

    # 창고 (북쪽 도로 위, 서쪽으로 진행하므로 up=x+3, down=x)
    wh_slots = {"A": [9, 6, 3], "B": [30, 27, 24], "C": [51, 48, 45]}
    for name, starts in wh_slots.items():
        meta["warehouses"][name] = []
        for i, x0 in enumerate(starts):
            if x0 + STEP > W:
                continue
            d = dock(f"WH{name}{i + 1}", rn(x0 + STEP, Y_N), rn(x0, Y_N), (0, STEP), "wh", wh=name)
            meta["warehouses"][name].append(d)

    stations = {}
    for k, cx in enumerate(cells_x, 1):
        cin = dock(f"C{k}_IN", rn(cx + STEP, Y_N), rn(cx, Y_N), (0, -STEP), "cell_in", cell=k)
        cout = dock(f"C{k}_OUT", rn(cx, Y_S), rn(cx + STEP, Y_S), (0, STEP), "cell_out", cell=k)
        stations[cin] = {"transfer_sec": 12.0}
        meta["cells"].append({"id": k, "x": cx, "in": cin, "out": cout,
                              "wh": "ABC"[min(2, (k - 1) * 3 // n_cells)]})

    # 완성품 창고 (남쪽 도로 아래, 동쪽 끝)
    for i, x0 in enumerate([W - 12, W - 9, W - 6]):
        meta["fg"].append(dock(f"FG{i + 1}", rn(x0, Y_S), rn(x0 + STEP, Y_S), (0, -STEP), "fg"))
    # 주차 (남쪽 도로 아래, 서쪽부터)
    x0 = 0.0
    while x0 + STEP <= W - 12 - STEP:
        meta["parks"].append(dock(f"P{len(meta['parks']) + 1}", rn(x0, Y_S), rn(x0 + STEP, Y_S), (0, -STEP), "park"))
        x0 += STEP
    # 충전소 (서쪽 기둥 바깥, 남쪽으로 진행하므로 up=y+3, down=y)
    for i, y0 in enumerate([18.0, 15.0, 12.0, 9.0]):
        meta["chargers"].append(dock(f"CH{i + 1}", rn(0, y0 + STEP), rn(0, y0), (-STEP, 0), "charger"))

    return {"name": f"factory-{n_cells}cells", "description": __doc__.strip().splitlines()[0],
            "nodes": nodes, "edges": [], "oneway": oneway, "zones": {}, "stations": stations, "factory": meta}


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "layouts" / "factory5.json"
    d = generate(5)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    print(out, len(d["nodes"]), "nodes", len(d["oneway"]), "edges", len(d["factory"]["parks"]), "parks")
