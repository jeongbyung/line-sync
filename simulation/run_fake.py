"""가짜 AMR로 관제 로직을 돌려 KPI를 비교한다.

예) python3 run_fake.py --amr 1 2 3 --rule edd fifo --hours 1 --rate 60
"""
import argparse
import itertools
from pathlib import Path

from factory_twin.orchestrator import Config
from factory_twin.scenario import Scenario, run

LAYOUTS = Path(__file__).resolve().parent / "layouts"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--amr", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--rule", nargs="+", default=["edd"], help="task rule: edd | fifo")
    ap.add_argument("--robot-rule", nargs="+", default=["nearest"], help="nearest | first")
    ap.add_argument("--zones", choices=["on", "off", "both"], default="on")
    ap.add_argument("--buffer", choices=["on", "off", "both"], default="on", help="스테이션 버퍼 대기(접근 제어)")
    ap.add_argument("--hours", type=float, default=1.0)
    ap.add_argument("--rate", type=float, default=60.0, help="tasks per hour")
    ap.add_argument("--seeds", type=int, default=1)
    ap.add_argument("--pick-fail", type=float, default=0.0)
    ap.add_argument("--db", default=":memory:")
    ap.add_argument("--layout", nargs="+", default=["cell"], help="layouts/<이름>.json (cell | cell_loop)")
    args = ap.parse_args()

    zones = {"on": [True], "off": [False], "both": [True, False]}[args.zones]
    buffers = {"on": [True], "off": [False], "both": [True, False]}[args.buffer]
    cols = ["layout", "amr", "rule", "zones", "buffer", "created", "done", "throughput_per_h", "avg_lead_s", "on_time_pct",
            "avg_wait_s", "amr_util_pct", "station_util_pct", "backlog", "deadlocks", "alarms"]
    print(" | ".join(cols))
    for lay, n, tr, rr, z, b in itertools.product(args.layout, args.amr, args.rule, args.robot_rule, zones, buffers):
        rows = []
        for s in range(args.seeds):
            cfg = Config(task_rule=tr, robot_rule=rr, use_zones=z, station_buffer=b)
            rows.append(run(Scenario(n_amr=n, duration_sec=args.hours * 3600, tasks_per_hour=args.rate, seed=s,
                                     pick_fail_prob=args.pick_fail, cfg=cfg, db_path=args.db,
                                     layout_path=LAYOUTS / f"{lay}.json")))
        avg = {}
        for c in cols:
            vals = [r[c] for r in rows]
            if isinstance(vals[0], (int, float)) and not isinstance(vals[0], bool) and None not in vals:
                avg[c] = round(sum(vals) / len(vals), 1)
            else:
                avg[c] = vals[0]
        avg["rule"] = f"{tr}/{rr}"
        avg["layout"] = lay
        print(" | ".join(str(avg[c]) for c in cols), flush=True)


if __name__ == "__main__":
    main()
