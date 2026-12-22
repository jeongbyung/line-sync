"""교대 인계 프롬프트 비교 실험 (AI 활용성 근거).

사용법 (backend 폴더, .env에 GMS_KEY 필요)
    python manage.py eval_prompts            # 시점 5개 × 반복 2회 × 프롬프트 2개 = GMS 20회 호출 (약 2~3분)
    python manage.py eval_prompts --reps 1   # 호출 수를 절반으로

비교하는 프롬프트
- v0 (기준): 역할과 출력 JSON 키만 알려 준 단순 프롬프트
- v1 (현재): prompts.SYSTEM_PROMPT. 입력 사실만 쓰기, 모든 항목에 근거 ID, 위험 순서 유지, 조치는 동사로 끝내기

같은 입력(교대 현황 스냅숏)에 두 프롬프트를 번갈아 보내고, 서버 검증(validate_report) 전의 원본 응답을 채점한다.
결과: 화면 출력 + docs/AI_프롬프트_평가.md (발표 자료의 숫자는 이 파일에서 가져온다)
"""

import json
import statistics
import time
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from cell import ai, prompts

BASELINE_PROMPT = """너는 자동차 의장 공장의 교대 인계서를 쓰는 담당자다.
입력 데이터를 보고 다음 교대에 넘길 인계서를 JSON으로 작성하라.
키: summary, supply_risks(각 항목 ref, issue, action), fastening_reviews(같은 형식), holds(같은 형식), next_shift_checklist"""

VERSIONS = [("v0 기준", BASELINE_PROMPT), (f"{prompts.CURRENT_VERSION} 현재", prompts.SYSTEM_PROMPT)]
KEYS = ("summary", "supply_risks", "fastening_reviews", "holds", "next_shift_checklist")
OFFSETS_MIN = [-20, -10, 0, 10, 20]   # 교대 현황을 찍는 시점. 시점마다 납기 여유와 위험 건이 달라진다


def expected_refs(ctx):
    """인계서에 반드시 나와야 할 건: 주의·위험 공급, 체결 재검토, 체결 대기."""
    exp = {s["id"] for s in ctx["supply_risks"] if s["risk"] != "ok"}
    exp |= {r["work_order"] for r in ctx["fastening_reviews"]}
    exp |= {h["work_order"] for h in ctx["holds"]}
    return exp


def score(raw, ctx):
    known = ai._known_refs(ctx)
    ok_json = isinstance(raw, dict) and all(k in raw for k in KEYS) and all(
        isinstance(raw.get(k), list) for k in KEYS if k != "summary")
    items = [it for k in ("supply_risks", "fastening_reviews", "holds") for it in (raw.get(k) or []) if isinstance(it, dict)]
    def refs(it):
        return [r for r in (it.get("ref") or []) if isinstance(r, str)]
    bad = [it for it in items if not refs(it) or not all(r in known for r in refs(it))]
    cited = {r for it in items for r in (it.get("ref") or []) if isinstance(r, str) and r in known}
    exp = expected_refs(ctx)
    # 공급 위험 순서: 응답에 나온 ST 번호가 입력의 납기 여유 순서를 지키는지
    order_in = [s["id"] for s in ctx["supply_risks"]]
    seen = [r for it in (raw.get("supply_risks") or []) if isinstance(it, dict) for r in (it.get("ref") or []) if r in order_in]
    order_ok = seen == sorted(seen, key=order_in.index)
    actions = [str(it.get("action", "")).strip() for it in items]
    verb_end = [a for a in actions if a.endswith(("확인", "요청", "점검", "조정", "판정", "교체", "공유", "보고", "확인한다", "요청한다"))]
    return {
        "json_ok": ok_json,
        "items": len(items),
        "ref_ok": len(items) - len(bad),
        "bad": len(bad),
        "coverage": (len(exp & cited) / len(exp)) if exp else 1.0,
        "order_ok": order_ok,
        "verb_end": (len(verb_end) / len(actions)) if actions else 1.0,
    }


class Command(BaseCommand):
    help = "교대 인계 프롬프트 v0(기준)과 현재 버전을 같은 입력으로 비교한다"

    def add_arguments(self, parser):
        parser.add_argument("--reps", type=int, default=2)

    def handle(self, *args, reps, **kw):
        if not settings.GMS_KEY:
            raise CommandError("backend/.env에 GMS_KEY가 없습니다")
        now = timezone.now()
        contexts = [ai.build_context(now + timedelta(minutes=m)) for m in OFFSETS_MIN]
        rows = {name: [] for name, _ in VERSIONS}
        for ci, ctx in enumerate(contexts):
            for rep in range(reps):
                for name, system in VERSIONS:
                    started = time.monotonic()
                    try:
                        raw = ai.call_gms(ctx, system=system)
                        s = score(raw, ctx)
                    except Exception as exc:   # JSON이 아니거나 호출 실패도 결과로 센다
                        s = {"json_ok": False, "items": 0, "ref_ok": 0, "bad": 0, "coverage": 0.0,
                             "order_ok": False, "verb_end": 0.0, "error": str(exc)[:120]}
                    s["sec"] = round(time.monotonic() - started, 2)
                    rows[name].append(s)
                    self.stdout.write(f"시점 {ci + 1} 반복 {rep + 1} {name}: {s}")

        summary = []
        for name, _ in VERSIONS:
            r = rows[name]
            items = sum(x["items"] for x in r)
            summary.append({
                "version": name,
                "calls": len(r),
                "json_ok_pct": round(100 * sum(x["json_ok"] for x in r) / len(r)),
                "ref_ok_pct": round(100 * sum(x["ref_ok"] for x in r) / items) if items else 0,
                "bad_items": sum(x["bad"] for x in r),
                "coverage_pct": round(100 * statistics.mean(x["coverage"] for x in r)),
                "order_ok_pct": round(100 * sum(x["order_ok"] for x in r) / len(r)),
                "verb_end_pct": round(100 * statistics.mean(x["verb_end"] for x in r)),
                "median_sec": statistics.median(x["sec"] for x in r),
            })

        head = "| 프롬프트 | 호출 | JSON 형식 준수 | 근거 ID가 맞는 항목 | 근거 없거나 틀린 항목 | 필수 건 포함률 | 위험 순서 유지 | 조치 문장 규칙 | 응답 시간(중앙값) |"
        lines = [head, "|" + "---|" * 9]
        for s in summary:
            lines.append(f"| {s['version']} | {s['calls']} | {s['json_ok_pct']}% | {s['ref_ok_pct']}% | {s['bad_items']}건 | "
                         f"{s['coverage_pct']}% | {s['order_ok_pct']}% | {s['verb_end_pct']}% | {s['median_sec']}초 |")
        md = "\n".join([
            "# 교대 인계 프롬프트 비교 결과",
            "",
            f"- 실행: {now.astimezone().strftime('%Y-%m-%d %H:%M')} · 모델 `{settings.GMS_MODEL}` · reasoning_effort `{settings.GMS_REASONING_EFFORT}`",
            f"- 입력: 같은 DB의 교대 현황을 {len(OFFSETS_MIN)}개 시점({', '.join(f'{m:+d}분' for m in OFFSETS_MIN)})에서 찍은 스냅숏, 시점마다 {reps}회 반복",
            "- 채점은 서버 검증(validate_report) 전의 원본 응답 기준. 서비스에서는 근거가 틀린 항목을 서버가 한 번 더 지운다.",
            "- 필수 건 = 주의·위험 공급 요청, 체결 재검토, 체결 대기. 포함률 = 그중 응답 근거 ID에 나온 비율.",
            "- 조치 문장 규칙 = '~확인', '~요청'처럼 할 일로 끝나는 조치의 비율.",
            "",
            *lines,
            "",
            "재실행: `python manage.py eval_prompts`",
            "",
        ])
        out = Path(settings.BASE_DIR).parent / "docs" / "AI_프롬프트_평가.md"
        out.write_text(md, encoding="utf-8")
        (out.with_suffix(".json")).write_text(json.dumps({"summary": summary, "runs": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
        self.stdout.write("\n" + "\n".join(lines))
        self.stdout.write(self.style.SUCCESS(f"\n저장: {out}"))
