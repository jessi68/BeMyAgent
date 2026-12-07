# API 연결을 위해 사람이 할 일

현재 Agent 코드 연결은 완료되어 있습니다. 아래 항목은 API 키와 배포 환경을 가진 사람이 한 번만 설정하면 됩니다.

## 1. Agent 환경변수 등록

Agent 관리 화면의 환경변수 또는 Secrets 영역에 다음 값을 등록합니다.

```env
NTS_SERVICE_KEY=국세청_사업자상태조회_API_키
JUSO_CONFM_KEY=도로명주소_검색_API_키
SBIZ_SERVICE_KEY=소상공인시장진흥공단_상권정보_API_키
SUPPORT_PROGRAM_CSV_URL=중소벤처기업부_지원사업목록_CSV_다운로드_URL
```

주의사항:

- 실제 키 값은 GitHub, 문서, 채팅, 코드에 기록하지 않습니다.
- `.env.example`에는 변수 이름만 있고 실제 키는 넣지 않습니다.
- `SBIZ_SERVICE_KEY`는 이미 활용 신청이 승인된 상권정보 API의 개발계정 키를 사용합니다.
- 지원사업 CSV는 별도 신청 버튼을 누르는 API가 아니라, 공식 파일데이터의 다운로드 URL을 등록합니다.

## 2. 공공데이터포털에서 확인할 것

### 상권정보 API

[소상공인시장진흥공단 상가(상권)정보 API](https://www.data.go.kr/data/15012005/openapi.do)

- 활용 신청 상태가 `승인`인지 확인합니다.
- 개발계정 인증키를 복사합니다.
- 이미 승인된 상태이므로 다시 활용 신청하지 않습니다.

### 지원사업 CSV

[중소벤처기업부 중소기업지원사업목록](https://www.data.go.kr/data/3034791/fileData.do)

- CSV 파일의 다운로드 주소를 확인합니다.
- 다운로드 주소를 `SUPPORT_PROGRAM_CSV_URL`에 넣습니다.
- 파일이 갱신되면 URL이 바뀌었는지 다시 확인합니다.

국세청 사업자 상태조회와 도로명주소 검색 키도 같은 방식으로 Agent 환경변수에 등록합니다.

## 3. 연결 확인

배포된 Agent 주소에서 아래 주소를 열어 정상 여부를 확인합니다.

```text
GET https://{agent-slug}.{domain}/health
```

정상 응답 예시는 다음과 같습니다.

```json
{"ok": true, "agent": "sajangnim-nextstep"}
```

## 4. 기능별 테스트

Agent 실행 엔드포인트는 다음과 같습니다.

```text
POST https://{agent-slug}.{domain}/agent/v1/run
Content-Type: application/json
```

### 자연어 상담

```json
{
  "query": "서울 마포구 카페인데 직원 2명이고 임대차 계약이 남았어. 폐업 전에 할 일과 지원을 알려줘."
}
```

### 사업자 상태조회

```json
{
  "action": "business_status_check",
  "arguments": {
    "business_registration_number": "123-45-67890"
  }
}
```

### 주소 검색

```json
{
  "action": "address_search",
  "arguments": {
    "keyword": "서울 마포구 월드컵북로"
  }
}
```

### 상권 업소 검색

```json
{
  "action": "store_search",
  "arguments": {
    "div_id": "signguCd",
    "key": "11680",
    "count": 20
  }
}
```

### 지원사업 CSV 검색

```json
{
  "action": "support_catalog_search",
  "arguments": {
    "region": "서울 마포구",
    "industry": "카페",
    "limit": 10
  }
}
```

## 5. 사람이 확인할 판정 기준

- 키가 없으면 성공으로 처리하지 않고 `connected: false`가 반환되는지 확인합니다.
- API 오류가 나면 원인과 출처가 응답에 남는지 확인합니다.
- 지원사업 후보는 자격·마감일을 공식 공고에서 다시 확인합니다.
- Agent는 폐업 신고, 세무 신고, 지원금 신청을 대신 제출하지 않습니다.
- `needs_review` 또는 공식 확인이 필요한 항목은 사용자 확인 후 진행합니다.

## 현재 상태

- 코드 연결: 완료
- 로컬 `/health` 확인: 완료
- 로컬 자연어 상담 실행: 완료
- 회귀 테스트: 58개 통과
- 실제 운영 API 호출: Agent 환경변수 등록 후 확인 필요
