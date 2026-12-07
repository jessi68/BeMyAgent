# Hosted MCP release gate

호스팅 Builder에서 새 릴리즈를 만들기 전에 아래 명령을 실행한다.

```powershell
git push origin main
.\scripts\release_preflight.ps1
```

`PASS`가 나오기 전에는 Builder 릴리즈를 만들지 않는다.

이 검사는 다음을 고정한다.

- 로컬 `HEAD`가 `origin/main`에 실제로 올라갔는지 확인
- Docker 이미지가 빌드되는지 확인
- 컨테이너가 포트 8000에서 기동되는지 확인
- `/health` 응답 확인
- MCP `initialize`와 `tools/list` 확인

실패 시 Builder의 `BackoffLimitExceeded`를 재시도하지 말고, 터미널의 첫 번째 실패 원인을 먼저 해결한다. `site/`는 별도 로컬 산출물로 허용하지만, 다른 미커밋 변경은 릴리즈 전에 정리한다.
