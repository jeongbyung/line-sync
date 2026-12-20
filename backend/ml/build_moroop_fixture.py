"""MoRoOp 키트 공급 job → Django fixture (NF1303).

사용법: python ml/prepare_moroop.py <zip>  →  python ml/build_moroop_fixture.py
결과: cell/fixtures/moroop_jobs.json (1,038건) → python manage.py loaddata moroop_jobs
"""

import json
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent
SRC = BASE / "data" / "moroop_jobs.csv"
OUT = BASE.parent / "cell" / "fixtures" / "moroop_jobs.json"


def iso(v):
    return pd.Timestamp(v).tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def main():
    df = pd.read_csv(SRC)
    rows = []
    for i, r in enumerate(df.itertuples(), start=1):
        rows.append({"model": "cell.kitsupplyjob", "pk": i, "fields": {
            "job_id": r.job_id, "shift": r.shift, "kit_id": r.kit_id, "payload_qty": int(r.payload_qty),
            "released_at": iso(r.release), "started_at": iso(r.start), "finished_at": iso(r.finish),
            "due_at": iso(r.due), "queue_len": int(r.queue_len), "lead_sec": round(float(r.lead_sec), 2),
            "duration_sec": round(float(r.duration_sec), 2), "late": bool(r.late), "outcome": r.outcome,
        }})
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"fixture 저장: {OUT} ({len(rows)}건)")


if __name__ == "__main__":
    main()
