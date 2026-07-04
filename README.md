# 국가 R&D 규정 검토 웹 에이전트

국가연구개발혁신법 체계와 관련 행정규칙의 원문을 검색하고, 협약변경·연구개발비·기관변경 등의 사안을 검토하는 근거 중심 AI 의사결정 지원 서비스입니다.

이 서비스는 법률 자문이나 기관 결재를 자동화하지 않습니다. 검색된 조문, 판단 근거, 부족한 정보와 권고 조치를 제공하며 최종 판단은 담당자가 수행합니다.

## 주요 기능

- 국가법령정보센터 XML API를 이용한 최신 법령·행정규칙 조회
- 국가연구개발 관련 15개 규정 목록 관리
- 질문에서 쟁점 키워드 추출 및 동의어 확장
- 법률, 시행령, 시행규칙, 행정규칙 순서의 근거 검색
- 조문·항·호·별표 구조화 및 원문 출처 표시
- 검색 근거만 이용하는 OpenAI 기반 검토 결과 생성
- OpenAI를 사용할 수 없을 때 규칙 기반 초안 제공
- 승인 필요, 보고·통보 필요, 추가 확인 필요, 근거 부족 구분
- API 권한 및 XML 오류의 사용자 친화적 안내

## 처리 흐름

1. 사용자가 검토 사안과 선택 키워드를 입력합니다.
2. 서버가 질문을 검증하고 쟁점 키워드와 동의어를 확장합니다.
3. 국가법령정보센터에서 최신 문서 ID와 시행일을 확인합니다.
4. 관련 조문을 검색하고 법령 위계와 일치도를 기준으로 정렬합니다.
5. 상위 조문의 원문, 출처, 시행일을 근거 묶음으로 구성합니다.
6. OpenAI 키와 원문 근거가 모두 있으면 AI 검토를 수행합니다.
7. 결정 유형, 신뢰도, 근거 조문, 쟁점과 권고 조치를 화면에 표시합니다.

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
python app.py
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

- `.env`는 Git 추적에서 제외됩니다.
- API 키를 코드, README, 이슈 또는 채팅에 게시하지 마십시오.
- `LAW_API_KEY`가 없으면 원문 검색 대신 검토 대상 규정 후보만 표시합니다.
- `OPENAI_API_KEY`가 없거나 원문 근거가 없으면 규칙 기반 초안을 표시합니다.

## 국가법령정보센터 권한

OC 값이 입력됐다는 사실만으로 원문 조회가 가능한 것은 아닙니다. 공동활용 신청내역에서 다음 서비스가 승인돼야 합니다.

- 현행법령 목록 조회
- 현행법령 본문 조회
- 행정규칙 목록 조회
- 행정규칙 본문 조회

응답이 `미신청된 목록/본문에 대한 접근`인 경우 신청 상태, API 인증값, 목록·본문 구분 및 법령 종류 선택을 확인하십시오.

## API

- `GET /api/health`: 서버 및 키 설정 상태
- `GET /api/rules`: 등록된 규정 목록
- `POST /api/search`: 키워드 조문 검색
- `GET /api/provision?id=...`: 조문 상세 원문
- `POST /api/analyze`: 근거 검색과 종합 검토

## 프로젝트 구조

- `app.py`: 표준 라이브러리 HTTP 서버와 API 라우터
- `rnd_agent/config.py`: `.env`와 실행 설정
- `rnd_agent/rules.py`: 법령·행정규칙 manifest
- `rnd_agent/law_api.py`: 국가법령정보센터 조회, 재시도, XML 파싱
- `rnd_agent/retrieval.py`: 키워드 추론, 조문 검색, 근거 수집
- `rnd_agent/prompts.py`: 근거 제한형 AI 프롬프트
- `rnd_agent/agent.py`: 검색·규칙 판단·OpenAI 호출 조정
- `static/`: 웹 인터페이스
- `tests/`: 검색 및 법령 API 오류 처리 테스트
- `THESIS_DRAFT_KO.md`: 시스템을 기반으로 작성한 논문 초안

## 테스트

```powershell
python -m unittest discover -s tests
```

## 배포 시 고려사항

- HTTPS와 서버 측 비밀정보 관리
- 사용자 인증과 접근권한 제어
- 입력자료의 개인정보 비식별화
- 요청·판단 이력의 감사로그
- 운영환경의 요청 제한과 캐시 정책
- 기관별 내부규정 및 개별 협약 특약의 별도 확인

## 참고 및 면책

이 구현은 [smilemin07/korean-rnd-regs-mcp](https://github.com/smilemin07/korean-rnd-regs-mcp) 프로젝트의 규정 manifest, 국가법령정보센터 OpenAPI 조회, 조문 단위 검색 및 원문 유지 원칙을 참고해 웹 서비스 형태로 재구성했습니다.

본 결과는 규정 검토 보조 자료입니다. 최종 승인·불승인 판단 전 법령 원문, 협약서, 사업 공고문, 전문기관 지침 및 기관 내부 결재 기준을 확인해야 합니다.
