"""커뮤니티 샘플 fixture 생성 (합성 데이터, F1303 'fixture 형태로 데이터 일부 포함').

사용법: python scripts/build_community_fixture.py  →  cell/fixtures/community.json
내용: 시연 계정 4명, 교대 인계글 6건, 댓글, 좋아요, 팔로우, 관심 항목.
모든 글은 팀이 작성한 시연용 예시이며 실제 공장 기록이 아니다. 비밀번호는 모두 ssafy1234!
"""

import json
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django  # noqa: E402

django.setup()
from django.contrib.auth.hashers import make_password  # noqa: E402

PW = make_password("ssafy1234!", salt="cellsyncdemo")
USERS = [
    (1, "jeonghun", "김정훈"),
    (2, "byeonggwan", "김병관"),
    (3, "night_lead", "야간 조장(예시)"),
    (4, "quality01", "품질 담당(예시)"),
]
T = "2026-12-1{d}T{h}:00:00Z"
HANDOVERS = [
    (1, 2, "DAY", "12/15 주간 → 야간 인계", "AMR-2 배터리 잔량 낮음, 야간 시작 전 충전 확인 바랍니다.", T.format(d=5, h="08")),
    (2, 3, "NIGHT", "12/16 야간 → 주간 인계", "교차로 대기 시간이 평소보다 길었습니다. 2대 동시 운반 시 AMR-1 우선 통과로 조정했습니다.", T.format(d=5, h="22")),
    (3, 1, "DAY", "12/16 주간 → 야간 인계", "B차종 도어 모듈 로트 교체 시점입니다. L016 잔량 2개 남았습니다.", T.format(d=6, h="08")),
    (4, 4, "DAY", "체결 재검토 2건 공유", "접촉면 파손 유형과 비슷한 파형이 2건 나왔습니다. 지그 접촉면 점검 요청합니다.", T.format(d=6, h="10")),
    (5, 2, "NIGHT", "12/17 야간 → 주간 인계", "컨베이어 투입 센서 감지 지연 1회. 재시작 후 정상입니다.", T.format(d=6, h="22")),
    (6, 1, "DAY", "12/18 주간 → 야간 인계", "공급 지연 위험 상위 건은 모두 처리했습니다. 대기열 2건 이상이면 우선순위 조정 필요합니다.", T.format(d=7, h="08")),
]
COMMENTS = [
    (1, 1, 1, "확인했습니다. 충전 스테이션 상태 같이 볼게요."),
    (2, 1, 3, "야간 시작 전 충전 완료했습니다."),
    (3, 2, 2, "우선 통과 조정 좋네요. 내일 SimPy 실험 조건에도 반영하겠습니다."),
    (4, 3, 4, "L017 입고 확인했습니다."),
    (5, 4, 1, "재검토 사유에 지그 점검 결과 남겨 주세요."),
    (6, 4, 2, "접촉면 점검했고 이상 없었습니다. 나사 로트 확인 중입니다."),
    (7, 5, 3, "센서 위치 재조정했습니다."),
    (8, 6, 4, "확인했습니다."),
]
LIKES = {1: [1, 3], 2: [1, 2, 4], 3: [2], 4: [1, 2, 3], 5: [1], 6: [2, 3, 4]}
FOLLOWS = [(1, 2), (2, 1), (1, 4), (3, 1), (4, 2)]
INTERESTS = [(1, 1, "part", "DM-B01"), (2, 1, "defect", "202_broken-contact-surface"),
             (3, 2, "part", "DM-A01"), (4, 4, "defect", "205_different-material")]


def main():
    out = []
    for pk, username, name in USERS:
        out.append({"model": "auth.user", "pk": pk, "fields": {
            "username": username, "first_name": name, "password": PW, "is_active": True,
            "date_joined": "2026-12-10T00:00:00Z"}})
    for pk, author, shift, title, memo, at in HANDOVERS:
        out.append({"model": "cell.handover", "pk": pk, "fields": {
            "author": author, "shift": shift, "title": title, "memo": memo, "ai_report": None,
            "ai_meta": {}, "likes": LIKES.get(pk, []), "created_at": at}})
    for pk, h, author, content in COMMENTS:
        out.append({"model": "cell.handovercomment", "pk": pk, "fields": {
            "handover": h, "author": author, "content": content, "created_at": "2026-12-18T09:00:00Z"}})
    for i, (a, b) in enumerate(FOLLOWS, start=1):
        out.append({"model": "cell.follow", "pk": i, "fields": {
            "follower": a, "following": b, "created_at": "2026-12-12T00:00:00Z"}})
    for pk, user, kind, value in INTERESTS:
        out.append({"model": "cell.interest", "pk": pk, "fields": {
            "user": user, "kind": kind, "value": value, "created_at": "2026-12-12T00:00:00Z"}})
    path = BASE / "cell" / "fixtures" / "community.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"fixture 저장: {path} ({len(out)}건)")


if __name__ == "__main__":
    main()
