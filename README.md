# YSDA Finance Report (Market Radar)

Google Cloud Scheduler와 Cloud Run Functions를 기반으로 작동하는 서버리스 주식/거시경제 자동 리포팅 시스템입니다. 
`yfinance` API로 시세를 수집하고, `google-genai` SDK를 사용해 Gemini 2.5 Flash가 투자 관점의 일일 마켓 레이더 보고서를 자동 작성합니다. 작성된 보고서는 텔레그램 봇을 통해 마크다운 첨부 파일과 1줄 요약 알림으로 동시 송신됩니다.

## 🎯 주요 기능

- **마켓 시세 수집 엔진**: 약 50여 개 국내외 ETF 및 주요 개별 종목 수집. 주말 및 휴일 데이터 유실 방지를 위한 5일 윈도우 조회 및 10일 자동 날짜 슬라이싱 가드레일 탑재.
- **Gemini AI 종합 분석**: 한국 시간 기준 오전(오버나이트 미장 요약 및 당일 국장 개장 시나리오)과 오후(국장 마감 및 당일 밤 미장 대비 요약) 세션을 분기하여 프롬프트를 동적 처리.
- **텔레그램 2-way 전송**: 메시지 제한(3500자)을 방지하기 위해, 본문엔 핵심 요약을 보낸 후 상세 마크다운 파일(`.md`)을 해당 메시지의 답장(Reply) 파일 첨부 형식으로 송신.

## 🛠️ 개발 및 배포 환경

- **언어**: Python 3.10+
- **주요 패키지**:
  - `functions-framework` (Cloud Functions 실행 프레임워크)
  - `yfinance` (금융 데이터 스크래퍼)
  - `google-genai` (구글 Gemini API 공식 신형 SDK)
  - `requests` (텔레그램 및 외부 API 송신)
- **클라우드 인프라**: Google Cloud Run Functions (gen2) & Google Cloud Scheduler

## ⚙️ 환경 변수 설정 (Cloud Run Functions Environment Variables)

서비스 정상 작동을 위해 GCP 콘솔 배포 환경 설정에 아래 환경 변수들을 등록해야 합니다.

- `GEMINI_API_KEY`: Google GenAI API 키
- `TELEGRAM_BOT_TOKEN`: 알림 전송용 텔레그램 봇 토큰
- `TELEGRAM_CHAT_ID`: 보고서를 받을 개인 텔레그램 Chat ID

## 🚀 배포 방법 (Deployment)

Google Cloud SDK (`gcloud`)가 설치된 PowerShell/Terminal 환경에서 아래와 같이 배포합니다.

```powershell
# deploy.ps1 실행 또는 직접 아래 명령어 입력
gcloud functions deploy finance-radar-handler `
  --gen2 `
  --runtime=python310 `
  --region=asia-northeast3 `
  --entry-point=main_handler `
  --trigger-http `
  --allow-unauthenticated
```

## 📅 Cloud Scheduler 크론 설정 예시

오전/오후 정기 호출을 위해 Cloud Scheduler에 각각 HTTP GET 트리거를 설정합니다.

- **Morning (오전 07:05 KST)**: 미증 마감 및 국장 대응용
  - URL: `https://[TRIGGER_URL]/?session=morning`
  - 크론식: `5 7 * * 1-5` (월~금 오전 07:05)
- **Afternoon (오후 16:05 KST)**: 국장 마감 및 미증 대응용
  - URL: `https://[TRIGGER_URL]/?session=afternoon`
  - 크론식: `5 16 * * 1-5` (월~금 오후 16:05)
