# 국가 R&D 규정 검토 웹 에이전트 (개선판)

국가연구개발혁신법 체계와 관련 행정규칙의 원문을 실시간으로 검색하고, 협약변경·연구개발비·기관변경 등의 사안을 검토하는 근거 중심 AI 의사결정 지원 서비스입니다.

이 서비스는 법률 자문이나 기관 결재를 자동화하지 않습니다. 검색된 조문, 판단 근거, 부족한 정보와 권고 조치를 제공하며 최종 판단은 담당자가 수행합니다.

## 주요 기능

- 국가법령정보센터 XML API를 이용한 최신 법령·행정규칙 병렬 조회 및 프로세스 단위 공유 캐시
- 국가연구개발 관련 **16개** 규정 목록 관리 (Tier 1·Tier 2·Supplementary·Sector)
- 질문 주제 기반 규정 자동 선별 (국토교통 분야·보충 법령은 관련 맥락 또는 명시 옵션 시에만 포함)
- 질문에서 쟁점 키워드 추출 및 동의어 확장
- 본조뿐 아니라 **가지조문(`제11조의2` → `JO0011_02`)** 및 **법령·시행령·행정규칙 별표(`BP0001`)** 파싱·검색·상세조회 지원
- 관련도 점수(제목 일치·키워드 수·빈도) + **위계 균형 선별(Stratified Selection)**로 법률·시행령·시행규칙·행정규칙 근거를 고르게 확보
- 검색 근거만 이용하는 OpenAI 기반 검토 결과 생성 및 규칙 기반 폴백 초안 제공
- 웹 UI에서 **사안 검토 / 조문 직접 검색 / 등록 규정 목록 / 조문·항·호·목 전문 모달** 완전 연동
- 정적 파일 경로 이탈(Path Traversal) 차단, 로그 내 임시 API 키 마스킹, HTTP 보안 헤더 적용

## 처리 흐름

1. 사용자가 검토 사안과 선택 키워드(필요 시 국토교통 분야 옵션)를 입력합니다.
2. 서버가 질문을 검증하고 쟁점 키워드와 동의어를 확장하며 주제에 맞는 검토 대상 규정을 선별합니다.
3. 프로세스 공유 캐시를 확인하고, 미캐시 규정은 국가법령정보센터에서 최신 문서 ID와 XML 원문을 병렬 조회합니다.
4. 본조·가지조문·별표를 구조화한 뒤 관련도 점수와 위계 균형 선별 기준으로 상위 근거를 구성합니다.
5. OpenAI 키와 원문 근거가 모두 있으면 근거 제한형 AI 검토를 수행하고, 없으면 규칙 기반 초안을 생성합니다.
6. 결정 유형, 신뢰도, 선별된 탐색 범위, 근거 조문(전문 보기 모달 지원), 쟁점과 권고 조치를 화면에 표시합니다.

## 요구사항

- Python 3.8 이상
- `requests` 2.x
- 국가법령정보센터 공동활용 OC
- AI 분석을 사용할 경우 OpenAI API 키

## 설치 및 실행

```powershell
cd C:\...\rnd-regs-agent-web
python -m pip install -r requirements.txt
Copy-Item .env.example .env
py -3.8 app.py
```

브라우저에서 [http://127.0.0.1:8088](http://127.0.0.1:8088)을 엽니다.

### Windows Anaconda SSL 오류

`ImportError: DLL load failed while importing _ssl` 오류가 발생하면 Anaconda의 SSL 라이브러리 경로를 포함해 실행합니다.

```powershell
$env:PATH="$env:USERPROFILE\anaconda3;$env:USERPROFILE\anaconda3\Scripts;$env:USERPROFILE\anaconda3\Library\bin;$env:PATH"
py -3.8 -B app.py
```

## 환경 변수

`.env.example`을 `.env`로 복사하고 필요한 값을 설정합니다.

```text
LAW_API_KEY=국가법령정보센터_OC
LAW_API_URL=https://www.law.go.kr/DRF
OPENAI_API_KEY=OpenAI_API_Key
OPENAI_MODEL=gpt-5.5
HOST=127.0.0.1
PORT=8088
```

- `.env`는 Git 추적에서 제외되며, 웹 서버의 `/static/` 경로에서 상위 디렉터리 접근이 엄격히 차단됩니다.
- 임시 OC 키는 브라우저 `sessionStorage`에만 저장되며 요청 시 `X-Law-Api-Key` HTTP 헤더로 전송됩니다.
- `LAW_API_KEY`가 없으면 원문 검색 대신 주제별로 선별된 검토 대상 규정 후보를 표시합니다.
- `OPENAI_API_KEY`가 없거나 원문 근거가 없으면 규칙 기반 초안을 표시합니다.

## API

- `GET /api/health`: 서버, 키 설정 및 공유 캐시 상태
- `GET /api/rules`: 등록된 16개 규정 목록 및 자동 선별 정책
- `POST /api/search`: 키워드 조문·가지조문·별표 직접 검색 (`ruleSetIds`, `includeAll` 지원)
- `POST /api/provision` / `GET /api/provision?id=...`: 조문·가지조문·별표 상세 원문 (권장: `POST` + `X-Law-Api-Key` 헤더)
- `POST /api/analyze`: 주제 기반 규정 선별, 병렬 근거 검색 및 종합 검토

## 프로젝트 구조

- `app.py`: 표준 라이브러리 HTTP 서버, 보안 정적 서빙, 로그 마스킹, API 라우터
- `rnd_agent/config.py`: `.env` 및 캐시/동시성 실행 설정
- `rnd_agent/rules.py`: 16개 법령·행정규칙 manifest 및 주제별 선별 정책
- `rnd_agent/law_api.py`: 국가법령정보센터 조회, 스레드 안전 공유 캐시, 재시도, 가지조문·별표 XML 파싱
- `rnd_agent/retrieval.py`: 키워드 추론, 주제별 규정 선별, 병렬 조회, 관련도 점수 및 위계 균형 근거 선별
- `rnd_agent/prompts.py`: 근거 제한형 AI 프롬프트
- `rnd_agent/agent.py`: 검색·규칙 판단·OpenAI 호출 조정
- `static/`: 사안 검토·조문 검색·규정 목록·조문 전문 모달 웹 인터페이스
- `tests/`: 보안(Path Traversal/로그 마스킹), 캐시 공유, 가지조문/별표 파싱, 규정 선별·위계 균형 랭킹 테스트
- `THESIS_DRAFT_KO.md`: 시스템을 기반으로 작성한 논문 초안

## 테스트

```powershell
py -3.8 -B -m unittest discover -s tests -v
```

## 참고 및 면책

이 구현은 [HaramKim0608/rnd-regs-agent-web](https://github.com/HaramKim0608/rnd-regs-agent-web) 및 [smilemin07/korean-rnd-regs-mcp](https://github.com/smilemin07/korean-rnd-regs-mcp)을 기반으로 보안·성능·검색 정확도·법령 파싱·UI 연동을 보완하여 재구성했습니다.

본 결과는 규정 검토 보조 자료입니다. 최종 승인·불승인 판단 전 법령 원문, 협약서, 사업 공고문, 전문기관 지침 및 기관 내부 결재 기준을 확인해야 합니다.
