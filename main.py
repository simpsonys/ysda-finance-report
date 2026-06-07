import datetime
import html
import io
import os
from zoneinfo import ZoneInfo

import functions_framework
import requests
import yfinance as yf
from google import genai
from google.genai import types

KST = ZoneInfo("Asia/Seoul")
DEFAULT_MODEL = "gemini-2.5-flash"
TELEGRAM_SAFE_LIMIT = 3500

WATCHLIST_TICKERS = {
    "KODEX 미국나스닥100": "245340.KS", "KODEX 미국S&P500": "379800.KS", "SPGI": "SPGI", "TIGER 200": "102110.KS",
    "미래에셋증권2우B": "00680K.KS", "신한알파리츠": "293940.KS", "AMD": "AMD", "SPYM": "SPYM", "TQQQ": "TQQQ",
    "삼성전자": "005930.KS", "한화3우B": "00088K.KS", "WELL": "WELL", "O": "O", "SPYG": "SPYG", "UPRO": "UPRO",
    "XOM": "XOM", "DGRO": "DGRO", "MAIN": "MAIN", "QQQM": "QQQM", "TIGER 반도체": "091160.KS", "SPG": "SPG",
    "SPHD": "SPHD", "삼성전자우": "005935.KS", "SOXL": "SOXL", "SOL 미국배당다우존스": "446770.KS", "MGM": "MGM",
    "BRK.B": "BRK-B", "현대차3우B": "005389.KS", "OKE": "OKE", "TIGER 2차전지테마": "305540.KS", "T": "T",
    "FTEC": "FTEC", "EPR": "EPR", "SCHD": "SCHD", "맥쿼리인프라": "088980.KS", "QYLG": "QYLG", "DIVB": "DIVB",
    "XLRE": "XLRE", "NH프라임리츠": "338100.KS", "ACE MSCI인도네시아(합성)": "415580.KS", "KODEX TRF3070": "329650.KS",
    "TIGER SOFTWARE": "157490.KS", "TIGER 미디어컨텐츠": "228800.KS", "SRVR": "SRVR", "UNH": "UNH", "V": "V",
    "WBD": "WBD", "GLDM": "GLDM", "HDV": "HDV", "USDKRW": "KRW=X"
}

ASSET_GROUPS = """\
- AI / Growth: AMD, QQQM, FTEC, SPYG, TQQQ, SOXL, KODEX 미국나스닥100, KODEX 미국S&P500, TIGER 반도체, 삼성전자, 삼성전자우
- Dividend / Income: SCHD, HDV, DGRO, MAIN, DIVB, SPYM, SPHD, QYLG, SOL 미국배당다우존스
- REIT / Infrastructure: O, WELL, SPG, EPR, SRVR, XLRE, 신한알파리츠, NH프라임리츠, 맥쿼리인프라
- Energy: XOM, OKE
- Financial / Quality: SPGI, V, BRK.B, 미래에셋증권2우B
- Korea / Domestic ETF: TIGER 200, TIGER SOFTWARE, TIGER 미디어컨텐츠, TIGER 2차전지테마, 현대차3우B, 한화3우B
- Defensive / Gold / Multi-Asset: GLDM, KODEX TRF3070
- International: ACE MSCI인도네시아(합성)
- FX: USDKRW
"""


def resolve_report_session(request) -> str:
    session = (request.args.get("session") or "").strip().lower()
    if session in ("morning", "am", "us", "pre-korea"): return "Morning"
    if session in ("afternoon", "pm", "kr", "post-korea"): return "Afternoon"
    now = datetime.datetime.now(KST)
    return "Morning" if now.hour < 12 else "Afternoon"


# 💡 주말 및 공휴일 데이터 유실을 원천 폐쇄하는 무결점 데이터 수집 엔진
def get_market_data() -> str:
    rows: list[str] = []
    errors: list[str] = []
    now_kst = datetime.datetime.now(KST)

    for name, ticker in WATCHLIST_TICKERS.items():
        hist = None
        # 1차 시도: period="5d" 전략 수립
        try:
            ticker_obj = yf.Ticker(ticker)
            hist = ticker_obj.history(period="5d")
        except Exception as e:
            hist = None

        # 2차 시도 (주말 가드레일): period 가 작동하지 않을 시 강제 날짜 슬라이싱 기믹 구동
        if hist is None or hist.empty:
            try:
                start_date = (now_kst - datetime.timedelta(days=10)).strftime("%Y-%m-%d")
                end_date = (now_kst + datetime.timedelta(days=1)).strftime("%Y-%m-%d")
                hist = ticker_obj.history(start=start_date, end=end_date)
            except Exception as exc:
                errors.append(f"{name}({ticker}): {type(exc).__name__}")
                rows.append(f"| {name} | {ticker} | N/A | N/A | fetch error |")
                continue

        # 유효 마지막 거래일 데이터 슬라이싱 및 검증
        try:
            if hist is not None and not hist.empty:
                valid_hist = hist.dropna(subset=["Close"])
                if len(valid_hist) >= 1:
                    current_price = float(valid_hist["Close"].iloc[-1])
                    if len(valid_hist) >= 2:
                        prev_close = float(valid_hist["Close"].iloc[-2])
                        change_pct = ((current_price - prev_close) / prev_close) * 100 if prev_close else 0.0
                        change = f"{change_pct:+.2f}%"
                    else:
                        change = "N/A"
                    rows.append(f"| {name} | {ticker} | {current_price:,.2f} | {change} | ok |")
                else:
                    rows.append(f"| {name} | {ticker} | N/A | N/A | data empty |")
            else:
                rows.append(f"| {name} | {ticker} | N/A | N/A | data unavailable |")
        except Exception as process_err:
            errors.append(f"{name}({ticker}) Process: {type(process_err).__name__}")
            rows.append(f"| {name} | {ticker} | N/A | N/A | parse error |")

    header = "| Holding | Ticker | Last Close | 1D Change | Status |\n|---|---:|---:|---:|---|"
    footer = "\n\n[Fetch errors]\n" + "\n".join(f"- {e}" for e in errors[:12]) if errors else ""
    return header + "\n" + "\n".join(rows) + footer


def build_combined_report_prompt(report_type: str, date_str: str, market_raw_data: str) -> str:
    emoji = "🌅" if report_type == "Morning" else "🌆"
    if report_type == "Morning":
        session_focus = "Summarize previous U.S. overnight macro/indices and define exact impact on today's Korean market open."
        required_sections = f"""
# SIMPSONYS FINANCE Morning Market Radar — {date_str}

## 1. One-Line Conclusion
- One actionable Korean sentence for today's Korean market open.

## 2. Macro Catalyst & U.S. Overnight Action
- High-level global macro recap (Treasury yields, USDKRW, Oil, Gold).
- S&P500 / Nasdaq direction and major indices tone. Do NOT list individual stock tickers here.

## 3. Portfolio Allocation Impact
- Analyze the structured data at a GROUP level (AI/Growth, Dividend, REIT, etc.).
- Do NOT list individual tickers mechanically. Focus strictly on group-level asset behavior.

## 4. Korea Open Playbook (Forward-Looking)
- Expected impact on Samsung Electronics, domestic ETFs, and local REITs based on overnight action.
- Actionable posture for the day: Ignore / Monitor / Brief Check / Action Needed.

## 5. Data Quality Notes
"""
    else:
        session_focus = "Summarize today's Korean market close and define preparation checklist for tonight's U.S. open."
        required_sections = f"""
# SIMPSONYS FINANCE Afternoon Market Radar — {date_str}

## 1. One-Line Conclusion
- One actionable Korean sentence for tonight's U.S. market open setup.

## 2. Domestic Market Close Summary
- KOSPI / KOSDAQ flow, Samsung/Semiconductor complex summary, and local macro indicators. Do NOT list individual tickers here.

## 3. Portfolio Allocation Impact
- Group-level analysis of Korean holdings and domestic income/REIT assets.
- Do NOT repeat ticker statistics mechanically. Focus on structural capital movement.

## 4. U.S. Session Setup (Forward-Looking)
- Macro setup and key checkpoints before tonight's U.S. open (Nasdaq, Yields, FX).
- Actionable posture for tonight: Ignore / Monitor / Brief Check / Action Needed.

## 5. Data Quality Notes
"""

    return f"""Prompt: SIMPSONYS_FINANCE {report_type} Detailed Market Report
Write a concise, high-density Markdown report in Korean for a long-term investor (2030 retirement target).

Date: {date_str} KST
Session focus: {session_focus}
Portfolio groups:\n{ASSET_GROUPS}

Required Markdown output format:
{required_sections}

Strict Rules for Report:
- Target length: 1,500-2,500 Korean characters. 
- Strict Rule: NEVER repeat the same stock ticker info or news insights across different sections. Keep each section mutually exclusive and collectively exhaustive (MECE).
- Focus on raw data quality for Obsidian knowledge base. Do not recommend active trading.

  ──────────────────────────────────────────────────
[CRITICAL INSTRUCTION: TELEGRAM COMPRESSION]
After finishing the complete Markdown report above, print exactly the token '===TELEGRAM_SUMMARY_START===' on a new line, and then generate a short Telegram briefing text strictly using the following schema:

<b>{emoji} [YSDAWAY] {report_type} Market Radar — {date_str}</b>

1줄 결론: [Write 1 conclusion sentence here]
핵심 요약:
- [Key point 1]
- [Key point 2]
- [Key point 3]
판단: [Ignore / Monitor / Brief Check / Action Needed 중 선택] - [Reason sentence]

Telegram rules: Korean only. No markdown formatting except <b>. Max 600 characters for summary text.

[Structured market data]
{market_raw_data}
"""


def generate_text(client: genai.Client, prompt: str, system_instruction: str, use_google_search: bool) -> str:
    tools = [types.Tool(google_search=types.GoogleSearch())] if use_google_search else None
    response = client.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(system_instruction=system_instruction, temperature=0.2, tools=tools),
    )
    text = (response.text or "").strip()
    if not text: raise RuntimeError("Gemini returned an empty response")
    return text


def build_telegram_payload(summary_text: str, report_id: str) -> str:
    return f"""{summary_text}

────────────────────
🆔 <b>REPORT_ID</b>: <code>{html.escape(report_id)}</code>"""


def send_telegram_message(tele_token: str, tele_chat_id: str, text: str) -> requests.Response:
    url = f"https://api.telegram.org/bot{tele_token}/sendMessage"
    payload = {"chat_id": tele_chat_id, "text": text[:TELEGRAM_SAFE_LIMIT], "parse_mode": "HTML", "disable_web_page_preview": True}
    return requests.post(url, json=payload, timeout=20)


def send_telegram_markdown_document(tele_token: str, tele_chat_id: str, filename: str, markdown_content: str, reply_to_message_id: int = None) -> requests.Response:
    url = f"https://api.telegram.org/bot{tele_token}/sendDocument"
    file_obj = io.BytesIO(markdown_content.encode("utf-8"))
    file_obj.name = filename
    data = {"chat_id": tele_chat_id, "parse_mode": "HTML", "disable_content_type_detection": "true"}
    if reply_to_message_id:
        data["reply_to_message_id"] = reply_to_message_id
    files = {"document": (filename, file_obj, "text/markdown; charset=utf-8")}
    return requests.post(url, data=data, files=files, timeout=30)


@functions_framework.http
def main_handler(request):
    try:
        gemini_key = os.environ.get("GEMINI_API_KEY")
        tele_token = os.environ.get("TELEGRAM_BOT_TOKEN")
        tele_chat_id = os.environ.get("TELEGRAM_CHAT_ID")

        if not gemini_key or not tele_token or not tele_chat_id:
            raise RuntimeError("Environment variables are missing")

        now = datetime.datetime.now(KST)
        report_type = resolve_report_session(request)
        date_str = now.strftime("%Y-%m-%d")
        timestamp_str = now.strftime("%Y%m%d_%H%M%S")
        title_slug = f"SIMPSONYS_FINANCE_{report_type}_Radar_{date_str}"
        report_id = f"{title_slug}_{timestamp_str}"
        attachment_filename = f"{title_slug}.md"

        # 수집단 교체 완료 (주말 레이어 탑재)
        market_raw_data = get_market_data()
        client = genai.Client(api_key=gemini_key)

        combined_response = generate_text(
            client, 
            build_combined_report_prompt(report_type, date_str, market_raw_data), 
            "You are a finance expert who outputs detailed reports and summary blocks separated by tokens.", 
            use_google_search=True
        )
        
        delimiter = "===TELEGRAM_SUMMARY_START==="
        if delimiter in combined_response:
            full_report, summary_text = combined_response.split(delimiter, 1)
            full_report = full_report.strip()
            summary_text = summary_text.strip()
        else:
            full_report = combined_response
            summary_text = f"<b>[YSDAWAY] {report_type} Market Radar — {date_str}</b>\n\n상세 리포트 생성이 완료되었습니다. 하단 문서를 참고하십시오."

        final_telegram_payload = build_telegram_payload(summary_text=summary_text, report_id=report_id)

        msg_res = send_telegram_message(tele_token, tele_chat_id, final_telegram_payload)
        if msg_res.status_code != 200: return f"MESSAGE ERROR: {msg_res.text}", 200

        try:
            reply_id = msg_res.json().get("result", {}).get("message_id")
        except Exception:
            reply_id = None

        doc_res = send_telegram_markdown_document(
            tele_token=tele_token,
            tele_chat_id=tele_chat_id,
            filename=attachment_filename,
            markdown_content=full_report,
            reply_to_message_id=reply_id
        )
        if doc_res.status_code != 200: return f"DOCUMENT ERROR: {doc_res.text}", 200

        return f"SUCCESS: {report_id}", 200

    except Exception as server_error:
        return f"CRITICAL CRASH TRACE: {type(server_error).__name__} -> {str(server_error)}", 200
