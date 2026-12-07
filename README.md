# Freelancer Settlement Agent

자연어 추출기는 `SettlementEvent`만 반환하고, 금액·무료 수정·세금·잔금·D+N은 `engine.py`의 순수 함수가 계산합니다.

실행:

```powershell
python -m unittest discover -s tests -v
```

구조:

- `settlement_agent/models.py`: 계약 규칙, 이벤트, 보류 항목, 출력 스키마
- `settlement_agent/engine.py`: event hash 멱등성 및 결정론적 계산
- `settlement_agent/pipeline.py`: LLM 재시도, 백업 추출기, 부분 성공, 외부 sink 오류 보존
- `settlement_agent/context.py`: 계약·대화 근거를 검색하는 로컬 RAG-lite와 피드백/미응답/법적 분쟁 맥락 스캔
- `settlement_agent/mcp_server.py`: 정산·카카오 케이스 MCP JSONL 어댑터
- `evals/golden_dataset.json`: 정상/초과 수정/단가 미정/중복/오류 주입 회귀 케이스

LLM 연결 시 `Extractor` 프로토콜을 구현하고, 실패 시 규칙 기반 또는 백업 모델 추출기를 주입하세요. `needs_review`가 존재하는 결과는 자동 확정·발송하지 않는 승인 게이트를 호출 측에서 유지해야 합니다.

맥락 판정은 금액 계산과 분리됩니다. `feedback_request`는 참고 맥락, `nonresponse`는 운영 경고, `legal_dispute`는 분쟁 플래그와 `needs_review`로 격리됩니다. 현재 RAG는 외부 벡터 DB 없이 계약 조건과 대화 원문을 토큰 겹침으로 검색하며, 이후 임베딩 저장소로 교체할 수 있는 경계입니다.

리마인드는 마지막 메시지의 발신자·요청 맥락·경과일이 모두 있을 때만 제안합니다. 기본 기준은 2일이며 `response_sla_days`로 조정할 수 있고, "오늘/긴급/마감" 같은 맥락은 1일 기준으로 낮춥니다. 실제 발송은 하지 않고 `reminder_suggestions`와 경고로 반환합니다.

## 실제 견적서 PDF 형식 채우기

`settlement_agent.quote_pdf`는 원본 견적서 PDF를 덮어쓰지 않고, 원본의 AcroForm 필드에 정산 결과를 매핑해 새 PDF를 생성합니다.

```python
from settlement_agent.quote_pdf import QuoteTemplate, fill_reference_pdf, quote_values

template = QuoteTemplate(
    source_pdf="input/견적서_원본.pdf",
    field_map={"client_name": "고객명", "total": "합계금액", "balance_due": "잔금"},
)
fill_reference_pdf(template, quote_values(result, client_name="홍길동"), "output/pdf/견적서_완성.pdf")
```

원본이 일반 이미지/비대화형 PDF라면 먼저 실제 PDF를 받아 좌표와 폰트를 검수한 뒤 overlay 템플릿으로 확장합니다. 현재 환경에서 폼 채움에는 `pypdf`가 필요합니다.

검수 반영 정책: 초과 입금 시 잔금은 `0.00`으로 제한하며, `source_id`가 달라도 동일 이벤트가 `occurred_at` 기준 60초 이내면 중복 제거합니다. 계약에 없는 수정 단가는 자동 적용하지 않고 `needs_review`로 분리합니다.

## 카카오톡 MCP

카카오톡 대화 내보내기 텍스트를 MCP JSONL 입력으로 넣으면 `kakao_settlement_draft` 도구가 메시지 파싱, 정산 이벤트 추출, 멱등성 검사, 보류 분리, 초안 반환까지 수행합니다.

```powershell
python -m settlement_agent.mcp_server
```

모바일 카카오 E2E 테스트용 DB·외주사·케이스는 다음으로 준비합니다.

```powershell
python scripts/bootstrap_mobile_test_case.py
```

스크립트는 재실행해도 동일 vendor/case를 재사용하며, 웹훅 서버에 넣을 PowerShell 환경변수와 `case_id`를 JSON으로 출력합니다.

MCP 요청 예시는 다음과 같습니다.

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"kakao_settlement_draft","arguments":{"base_fee":"150000","included_revisions":1,"revision_fee":"10000","chat_text":"2026. 12. 5. 오후 3:00, 고객 : 30000원 입금했습니다."}}}
```

공식 봇 웹훅 수신은 `POST /webhook/kakao`로 연결할 수 있습니다. `op/t/d` envelope의 `MESSAGE_CREATE`를 해석하고, 2xx 응답 후 메시지를 저장합니다. 첫 메시지의 `botGroupKey`를 해당 케이스 외주사의 발송 대상으로 저장합니다.

## 다중 외주사 케이스와 카카오 수신/발송 경계

`CaseStore`는 외주사, 케이스, 카카오 메시지, 답장 초안을 분리 저장합니다. `KakaoCaseService`는 카카오 웹훅 payload를 저장하고, 동일 `message_id` 재수신을 무시하며, 승인된 초안만 주입된 `KakaoTransport`로 보낼 수 있게 합니다.

```python
from settlement_agent.case_store import CaseStore
from settlement_agent.kakao_integration import KakaoCaseService

store = CaseStore("data/settlement.sqlite3")
store.add_vendor("vendor-a", "외주사 A", "kakao-recipient-id")
case_id = store.create_case("vendor-a", "카드뉴스", {"base_fee": "150000"})
service = KakaoCaseService(store)
service.ingest_webhook(case_id, {"message_id": "m-1", "sender": "client", "text": "30000원 입금했습니다."})
```

MCP 세션이 사용할 핵심 도구는 `kakao_case_ingest`, `kakao_chat_bind`, `kakao_reply_draft`, `kakao_reply_approve`입니다. 발송은 `send_approved_reply` 경계에서 승인 여부와 draft 멱등성을 검사합니다. 공식 봇 API 발송은 `KAKAO_BOT_TOKEN`을 사용하며, 필요하면 `KAKAO_SEND_URL`로 endpoint를 덮어쓸 수 있습니다.

웹훅 서버 실행 예:

```python
from settlement_agent.case_store import CaseStore
from settlement_agent.kakao_integration import KakaoCaseService
from settlement_agent.kakao_webhook import serve_webhook

serve_webhook(KakaoCaseService(CaseStore("data/settlement.sqlite3")), port=8787)
```
