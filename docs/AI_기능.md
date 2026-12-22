# AI 기능: 교대 인계 리포트 (GMS)

## 무엇을 하나

교대가 끝날 때 DB에 있는 공급 지연 위험, 체결 재검토, 체결 대기 건, 최근 8시간의 AMR 고장(정지 시간과 조치 결과)과 작성자 메모를 모아 다음 교대용 인계서를 만듭니다.

- **AI 사용 전**: DB 값을 규칙대로 나열한 텍스트 (`cell/ai.py · rule_based_report`)
- **AI 사용 후**: GMS(`gpt-6-luna`)가 정리한 인계서. 요약, 항목별 문제·조치, 다음 교대 확인 사항으로 나뉩니다. 근거 ID를 누르면 원본 화면으로 이동합니다.
- 화면: 교대 인계 → 인계서 쓰기 → 'AI 인계 리포트 만들기' → 우측 **AI 사용 전 / AI 사용 후** 토글

## 설계 원칙

1. **예측은 모델, 설명은 LLM**: 운반 시간 예측(MoRoOp 학습 모델)과 납기 여유 계산은 서버 코드가 합니다. LLM은 그 결과를 문장으로 정리만 합니다.
2. **근거 ID 필수**: 모든 항목에 `ref`(작업지시·공급작업·로트 ID)를 넣게 했습니다. 서버가 입력에 없는 ID를 쓴 항목을 지웁니다(`validate_report`). 화면에는 지운 개수를 표시합니다.
3. **JSON 출력 고정**: `response_format=json_object`와 스키마를 프롬프트에 넣었습니다.
4. **실패 대비**: 키가 없거나 응답이 실패하면 규칙 기반 리포트를 같은 형식으로 만들고, 출처를 '규칙 기반 대체'로 표시합니다.
5. **응답 속도**: `reasoning_effort=none` (`.env`의 `GMS_REASONING_EFFORT`로 변경 가능). 처음 쓰던 `gpt-5-nano`가 2026-12-11에 지원 종료되어 `gpt-6-luna`로 바꿨고, 새 모델이 `minimal` 값을 받지 않아 설정값으로 뺐습니다.

## 발표 PPT 캡처 목록

| 필수 항목 | 캡처할 곳 |
| --- | --- |
| 주요 프롬프트 | `backend/cell/prompts.py`의 `SYSTEM_PROMPT`, 프롬프트 수정 이력(`CHANGELOG`) |
| AI 사용 전/후 비교 | 인계서 쓰기 화면의 'AI 사용 전' 탭과 'AI 사용 후' 탭 |
| AI 구현 코드 | `backend/cell/ai.py`의 `build_context`, `call_gms`, `validate_report`, `generate_report` |
| 데이터 구성 | `backend/ml/prepare_moroop.py`, `train.py`, `ml/artifacts/metrics.json` (기준선 대비 MAE) |

프롬프트를 고칠 때마다 `prompts.py`의 `CHANGELOG`에 버전과 이유를 남기세요. 수정 이력 자체가 '프롬프트 작성 능력' 근거가 됩니다.
