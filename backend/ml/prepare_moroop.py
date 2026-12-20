"""MoRoOp job 기록 → 학습용 CSV (WBS 2.1).

사용법
    python ml/prepare_moroop.py <MoRoOp_V_1_1_0.zip 경로>            # ml/data/moroop_jobs.csv 생성
    python ml/prepare_moroop.py <zip> --inspect                       # 컬럼만 확인

MoRoOp: KTH IPU Lab AMR 운영 데이터, 9개 교대(2026-07-27~31), CC BY 4.0.
https://datarepository.kth.se/records/sng0b-6s915
원본은 저장소에 올리지 않고(ml/data/raw/), 정리된 CSV와 학습 결과만 쓴다.

특징은 웹(Django)에서도 알 수 있는 값만 고른다.
- hour        : 작업 시작 시각(시, 소수)
- queue_len   : 그 작업이 요청될 때 이미 요청됐지만 끝나지 않은 다른 작업 수(빈 박스 회수·충전 포함)
- payload_qty : 키트 구성품 수량 합 (kits.parquet)
목표값
- lead_sec     : 요청(release) → 완료(finish). 대기 시간 + 실행 시간
- duration_sec : 시작 → 완료 (실행 시간만, 참고용)
- late         : 완료가 납기(due)보다 늦었는지
"""

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parent / "data" / "moroop_jobs.csv"


def _pick(cols, *keys):
    """이름에 keys가 모두 들어간 첫 컬럼."""
    for c in cols:
        lc = c.lower()
        if all(k in lc for k in keys):
            return c
    return None


def read_kits(src: Path) -> dict:
    """kit_id → 키트 구성품 수량 합 (data/kits.parquet)."""
    if src.suffix != ".zip":
        p = next(src.rglob("kits.parquet"), None)
        k = pd.read_parquet(p) if p else None
    else:
        with zipfile.ZipFile(src) as z:
            name = next((n for n in z.namelist() if n.endswith("kits.parquet")), None)
            k = pd.read_parquet(io.BytesIO(z.read(name))) if name else None
    return {} if k is None else k.groupby("kit_id")["quantity"].sum().to_dict()


def read_jobs(src: Path) -> pd.DataFrame:
    frames = []
    if src.suffix == ".zip":
        with zipfile.ZipFile(src) as z:
            names = [n for n in z.namelist() if n.endswith("_jobs.parquet")]
            for n in sorted(names):
                df = pd.read_parquet(io.BytesIO(z.read(n)))
                df["shift"] = Path(n).stem.replace("_jobs", "")
                frames.append(df)
    else:
        for p in sorted(src.rglob("*_jobs.parquet")):
            df = pd.read_parquet(p)
            df["shift"] = p.stem.replace("_jobs", "")
            frames.append(df)
    if not frames:
        sys.exit("*_jobs.parquet 파일을 찾지 못했습니다.")
    return pd.concat(frames, ignore_index=True)


def payload_qty(v):
    """payload가 JSON/리스트/숫자 어떤 형식이어도 수량 합으로 바꾼다."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return 1
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return 1
    if isinstance(v, dict):
        q = v.get("quantity") or v.get("qty")
        return float(q) if q is not None else max(len(v), 1)
    if hasattr(v, "__len__"):
        total = 0.0
        for item in v:
            if isinstance(item, dict) and (item.get("quantity") or item.get("qty")):
                total += float(item.get("quantity") or item.get("qty"))
            else:
                total += 1
        return total or 1
    return 1


def build(jobs: pd.DataFrame, kits: dict) -> pd.DataFrame:
    # MoRoOp job은 키트 공급(kit supply)·빈 박스 회수(empty_box_refill)·충전(charging) 3종.
    # 의장 셀 부품 공급과 맞는 키트 공급만 쓴다.
    info = jobs["payload"].map(lambda v: json.loads(v) if isinstance(v, str) else {})
    jobs = jobs.assign(job_type=info.map(lambda d: d.get("job_type")), kit_id=info.map(lambda d: d.get("kit_id")))
    print("job 종류:", jobs["job_type"].value_counts().to_dict())
    # 대기열 길이: 이 job이 요청(release)될 때 이미 요청됐지만 아직 안 끝난 다른 job 수 (종류 무관)
    rel = pd.to_datetime(jobs["release_date"], utc=True)
    fin = pd.to_datetime(jobs["finish_time"], utc=True)
    jobs["queue_len"] = 0
    for _, idx in jobs.groupby("shift").groups.items():
        r, f = rel[idx].values, fin[idx].values
        jobs.loc[idx, "queue_len"] = [int(((r < x) & (f > x)).sum()) for x in r]
    jobs = jobs[jobs["job_type"] == "kit supply"].copy()
    jobs["payload"] = jobs["kit_id"].map(kits).fillna(1)
    cols = list(jobs.columns)
    c_start = _pick(cols, "start")
    c_finish = _pick(cols, "finish") or _pick(cols, "end")
    c_due = _pick(cols, "due")
    c_release = _pick(cols, "release")
    c_payload = _pick(cols, "payload")
    c_outcome = _pick(cols, "outcome") or _pick(cols, "state")
    if not (c_start and c_finish):
        sys.exit(f"시작/종료 컬럼을 찾지 못했습니다. 컬럼: {cols}")

    df = pd.DataFrame({
        "job_id": jobs["id"] if "id" in cols else jobs[cols[0]],
        "kit_id": jobs["kit_id"].values,
        "shift": jobs["shift"],
        "start": pd.to_datetime(jobs[c_start], utc=True, errors="coerce"),
        "finish": pd.to_datetime(jobs[c_finish], utc=True, errors="coerce"),
        "due": pd.to_datetime(jobs[c_due], utc=True, errors="coerce") if c_due else pd.NaT,
        "release": pd.to_datetime(jobs[c_release], utc=True, errors="coerce") if c_release else pd.NaT,
        "outcome": jobs[c_outcome].astype(str) if c_outcome else "",
        "payload_qty": jobs[c_payload].map(payload_qty) if c_payload else 1.0,
        "queue_len": jobs["queue_len"].values,
    })
    before = len(df)
    df = df.dropna(subset=["start", "finish"])
    df["duration_sec"] = (df["finish"] - df["start"]).dt.total_seconds()      # 실행 시간
    df["lead_sec"] = (df["finish"] - df["release"]).dt.total_seconds()        # 요청 → 완료 (대기 포함)
    df["due_window_sec"] = (df["due"] - df["release"]).dt.total_seconds()     # 요청 → 납기
    df = df[(df["duration_sec"] > 0) & (df["lead_sec"] > 0)]

    # 시작 시각의 진행 중 작업 수 (같은 교대 안에서)
    df = df.sort_values("start").reset_index(drop=True)

    local = df["start"].dt.tz_convert("Europe/Stockholm")
    df["hour"] = local.dt.hour + local.dt.minute / 60
    df["late"] = (df["finish"] > df["due"]).astype(int) if df["due"].notna().any() else 0
    print(f"job {before}건 → 학습용 {len(df)}건 (시작·종료 시각 없음 또는 0초 이하 제외)")
    print(f"사용한 컬럼: start={c_start}, finish={c_finish}, due={c_due}, payload={c_payload}, outcome={c_outcome}")
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", type=Path, help="MoRoOp zip 또는 압축 푼 폴더")
    ap.add_argument("--inspect", action="store_true")
    args = ap.parse_args()
    jobs = read_jobs(args.src)
    kits = read_kits(args.src)
    if args.inspect:
        print(jobs.dtypes.to_string())
        print(jobs.head(3).T.to_string())
        return
    df = build(jobs, kits)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"저장: {OUT}")
    print(df[["lead_sec", "duration_sec", "queue_len", "payload_qty", "late"]].describe().round(2).to_string())


if __name__ == "__main__":
    main()
