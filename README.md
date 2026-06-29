# 국가 R&D 규정 검토 웹 에이전트

국가연구개발혁신법, 시행령, 시행규칙, 핵심 행정규칙을 국가법령정보센터 원문 기준으로 검색하고, 협약변경 승인 여부 같은 사안을 검토하는 작은 웹 서비스입니다.

## 실행

```powershell
cd C:\Users\apro\Documents\Codex\2026-06-29\361836\outputs\rnd-regs-agent-web
py -3.8 app.py
```

브라우저에서 `http://127.0.0.1:8088`을 엽니다.

## 환경 변수

`.env.example`을 `.env`로 복사한 뒤 값을 채우면 됩니다.

```text
LAW_API_KEY=국가법령정보센터_OC
OPENAI_API_KEY=OpenAI_API_Key
OPENAI_MODEL=gpt-5.5
```

- `LAW_API_KEY`가 없으면 조문 원문 검색은 수행되지 않고, 검토 대상 규정 후보만 표시됩니다.
- `OPENAI_API_KEY`가 없으면 AI 판단 대신 규칙 기반 초안이 표시됩니다.
- 서버 환경 변수로 키를 넣는 방식을 권장합니다. 화면의 OC 입력칸은 로컬 테스트용입니다.

## 구조

- `app.py`: 표준 라이브러리 HTTP 서버와 API 라우터
- `rnd_agent/law_api.py`: 국가법령정보센터 XML 조회 및 조문 파싱
- `rnd_agent/retrieval.py`: 키워드 추론, 조문 검색, 상세 원문 수집
- `rnd_agent/agent.py`: AI 호출 및 규칙 기반 판단 초안
- `static/`: 실제 웹 화면

## 배포 메모

운영 배포 시에는 HTTPS, 서버 측 환경 변수, 요청 로그 마스킹, 접근 제어를 적용하세요. 법령 원문은 런타임에 조회하며 장기 저장하지 않는 구성을 기본으로 했습니다.

## 참고

이 구현은 smilemin07님이 제공한 `korean-rnd-regs-mcp` 프로젝트의 구조를 참고했습니다. 특히 `rule_sets` manifest, 국가법령정보센터 OpenAPI 조회, 조문 단위 검색, 원문 유지 원칙을 웹 서비스 형태로 재구성했습니다.
https://github.com/smilemin07/korean-rnd-regs-mcp

본 서비스는 법률 자문이 아니며 최종 승인·불승인 판단은 원문, 협약서, 사업 공고문, 전문기관 지침, 기관 내부 결재 기준을 함께 확인해야 합니다.

