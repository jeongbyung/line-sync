"""교대 인계 리포트: AI 사용 전(규칙 기반 나열) / 사용 후(GMS) 비교.

원칙: 예측·편차 계산은 모델과 통계가 하고, LLM은 DB 값을 사람이 읽을 인계서로 정리만 한다.
LLM 출력의 근거 ID가 입력에 없으면 그 항목은 버린다(환각 차단).
"""

import json
import time

import requests
from django.conf import settings
from django.utils import timezone

from . import prompts, screw_ml
from .models import ActionNote, FasteningResult, SupplyTask, WorkOrder
from .services import ACTIVE_STATUSES, risk_level, slack_sec

TOP_N = 5


def build_context(now=None):
    """인계서에 들어갈 사실만 모은다. LLM 입력이자 '사용 전' 화면의 원본."""
    now = now or timezone.now()
    tasks = SupplyTask.objects.filter(status__in=[SupplyTask.Status.PENDING, *ACTIVE_STATUSES]).select_related(
        "work_order", "part", "lot"
    )
    ranked = sorted(tasks, key=lambda t: slack_sec(t, now))[:TOP_N]
    supply = []
    for t in ranked:
        s = slack_sec(t, now)
        supply.append({
            "id": f"ST-{t.pk}",
            "work_order": t.work_order.code,
            "vehicle": t.work_order.vehicle_no,
            "part": f"{t.part.part_no} {t.part.name}",
            "lot": t.lot.lot_no if t.lot else None,
            "status": t.get_status_display(),
            "amr": t.amr_id or None,
            "slack_min": round(s / 60, 1),
            "risk": risk_level(s),
            "predicted_travel_min": round(t.predicted_travel_sec / 60, 1),
        })

    reviews = []
    for f in FasteningResult.objects.filter(judgement=FasteningResult.Judgement.REVIEW).select_related("work_order", "lot").order_by("-max_deviation"):
        reviews.append({
            "work_order": f.work_order.code,
            "vehicle": f.work_order.vehicle_no,
            "lot": f.lot.lot_no,
            "final_torque": f.final_torque,
            "final_angle": f.final_angle,
            "max_deviation": f.max_deviation,
            "quality_ai": screw_ml.assess_fastening(f) if f.screw_run_id else None,
        })

    holds = [
        {"work_order": w.code, "vehicle": w.vehicle_no, "reason": w.hold_reason}
        for w in WorkOrder.objects.filter(status=WorkOrder.Status.HOLD)
    ]

    notes = [
        {"work_order": n.work_order.code, "category": n.get_category_display(), "content": n.content}
        for n in ActionNote.objects.select_related("work_order")[:5]
    ]

    return {
        "generated_at": now.astimezone().strftime("%Y-%m-%d %H:%M"),
        "supply_risks": supply,
        "fastening_reviews": reviews,
        "holds": holds,
        "recent_notes": notes,
    }


def rule_based_report(context):
    """AI 사용 전: DB 값을 그대로 나열한 인계서."""
    lines = [f"[교대 인계] {context['generated_at']} 기준"]
    lines.append("■ 공급 지연 위험 (납기 여유 작은 순)")
    for s in context["supply_risks"]:
        lines.append(f"- {s['id']} {s['work_order']} {s['vehicle']} {s['part']} 여유 {s['slack_min']}분 상태 {s['status']}")
    lines.append("■ 체결 재검토")
    for r in context["fastening_reviews"]:
        lines.append(f"- {r['work_order']} {r['vehicle']} 로트 {r['lot']} 최대편차 {r['max_deviation']} 토크 {r['final_torque']}")
    lines.append("■ 대기 작업")
    for h in context["holds"]:
        lines.append(f"- {h['work_order']} {h['vehicle']} {h['reason']}")
    return "\n".join(lines)


def _known_refs(context):
    refs = set()
    for s in context["supply_risks"]:
        refs.update(filter(None, [s["id"], s["work_order"], s["vehicle"], s["lot"]]))
    for r in context["fastening_reviews"]:
        refs.update([r["work_order"], r["vehicle"], r["lot"]])
    for h in context["holds"]:
        refs.update([h["work_order"], h["vehicle"]])
    return refs


def validate_report(report, context):
    """스키마 맞추기 + 입력에 없는 근거 ID를 가진 항목 제거. (정제된 리포트, 버린 항목 수)."""
    known = _known_refs(context)
    clean = {"summary": str(report.get("summary", ""))[:300]}
    dropped = 0
    for key in ("supply_risks", "fastening_reviews", "holds"):
        items = []
        for item in report.get(key) or []:
            refs = [r for r in (item.get("ref") or []) if isinstance(r, str)]
            if not refs or not all(r in known for r in refs):
                dropped += 1
                continue
            items.append({"ref": refs, "issue": str(item.get("issue", "")), "action": str(item.get("action", ""))})
        clean[key] = items
    clean["next_shift_checklist"] = [str(x) for x in (report.get("next_shift_checklist") or [])][:6]
    return clean, dropped


def fallback_report(context):
    """GMS 실패 시 규칙 기반으로 같은 형식을 채운다."""
    return {
        "summary": f"공급 위험 {sum(s['risk'] != 'ok' for s in context['supply_risks'])}건, "
                   f"체결 재검토 {len(context['fastening_reviews'])}건, 대기 {len(context['holds'])}건입니다.",
        "supply_risks": [
            {"ref": [s["id"], s["work_order"]], "issue": f"납기 여유 {s['slack_min']}분 ({s['status']})",
             "action": "AMR 상태와 배차 순서 확인"}
            for s in context["supply_risks"] if s["risk"] != "ok"
        ],
        "fastening_reviews": [
            {"ref": [r["work_order"], r["lot"]], "issue": (f"ML 불량 위험 점수 {r['quality_ai']['score']:.3f}" if r.get("quality_ai") else f"기준 곡선 최대 편차 {r['max_deviation']}"),
             "action": "파형 확인 후 재체결 여부 판정"}
            for r in context["fastening_reviews"]
        ],
        "holds": [{"ref": [h["work_order"]], "issue": h["reason"], "action": "공급 로트 품번 재확인"} for h in context["holds"]],
        "next_shift_checklist": [],
    }


def call_gms(context, memo="", system=None):
    """GMS(OpenAI 호환) 호출. 반환: dict 리포트. 실패 시 예외. system을 주면 그 프롬프트로 호출한다(프롬프트 비교 실험용)."""
    if not settings.GMS_KEY:
        raise RuntimeError("GMS_KEY가 .env에 없습니다")
    body = {
        "model": settings.GMS_MODEL,
        "messages": [
            {"role": "system", "content": system or prompts.SYSTEM_PROMPT},
            {"role": "user", "content": prompts.user_prompt(json.dumps(context, ensure_ascii=False), memo)},
        ],
        "response_format": {"type": "json_object"},
        "reasoning_effort": settings.GMS_REASONING_EFFORT,
    }
    resp = requests.post(
        f"{settings.GMS_BASE_URL}/chat/completions",
        headers={"Authorization": f"Bearer {settings.GMS_KEY}", "Content-Type": "application/json"},
        json=body,
        timeout=60,
    )
    resp.raise_for_status()
    return json.loads(resp.json()["choices"][0]["message"]["content"])


def generate_report(memo="", now=None):
    """사용 전/후를 한 번에 돌려준다."""
    context = build_context(now)
    before = rule_based_report(context)
    meta = {"prompt_version": prompts.CURRENT_VERSION, "model": settings.GMS_MODEL}
    started = time.monotonic()
    try:
        raw = call_gms(context, memo)
        after, dropped = validate_report(raw, context)
        meta.update(source="gms", dropped_items=dropped)
    except Exception as exc:  # 네트워크·키·JSON 오류 모두 규칙 기반으로 대체
        after = fallback_report(context)
        meta.update(source="fallback", error=str(exc)[:200], dropped_items=0)
    meta["latency_sec"] = round(time.monotonic() - started, 2)
    return {"context": context, "before": before, "after": after, "meta": meta}
