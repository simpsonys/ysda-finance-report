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
# 💡 호출 안전성을 위해 2026년 현재 가장 확실하게 지원되는 플래그십 엔진으로 가드레일 고정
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
    "TIGER 소프트웨어": "157490.KS", "TIGER 미디어컨텐츠": "228800.KS", "SRVR": "SRVR", "UNH": "UNH", "V": "V",
    "WBD": "WBD", "GLDM": "GLDM", "HDV": "HDV", "USDKRW": "KRW=X"
}

ASSET_GROUPS = """\
- AI / Growth: AMD, QQQM, FTEC, SPYG, TQQQ, SOXL, KODEX 미국나스닥100, KODEX 미국S&P500, TIGER 반도체, 삼성전자, 삼성전자우
- Dividend / Income: SCHD, HDV, DGRO, MAIN, DIVB, SPYM, SPHD, QYLG, SOL 미국배당다우존스
- REIT / Infrastructure: O, WELL, SPG, EPR, SRVR, XLRE, 신한알파리츠, NH프라임리츠, 맥쿼리인프라
- Energy: XOM, OKE
- Financial / Quality: SPGI, V, BRK.B, 미래에셋증권2우B
- Korea / Domestic ETF: TIGER 200, TIGER 소프트웨어, TIGER 미디어컨텐츠, TIGER 2차전지테마, 현대차3우B, 한화3우B
- Defensive / Gold / Multi-Asset: GLDM, KODEX TRF3070
- International: ACE MSCI인도네시아(합성)
- FX: USDKRW
"""

def get_market_data() -> str:
    rows: list[str] = []
    errors: list[str] = []
    
    for name, ticker in WATCHLIST_TICKERS.items():
        try:
            ticker_obj = yf.Ticker(ticker)
            # 💡 주말/연휴 공백기에도 데이터 유실을 막기 위해 period를 5일로 넉넉하게 확장
            hist = ticker_obj.history(period="5d")
            
            # GCP 인프라 특유의 IP 임시 블로킹 방어용 2차 백업 노크 기믹
            if hist.empty:
                start_date = (datetime.datetime.now(KST) - datetime.timedelta(days=7)).strftime('%Y-%m-%d')
                hist = ticker_obj.history(start=start_date)
                
            if hist.empty:
                rows.append(f"| {name} | {ticker} | N/A | N/A | data unavailable |")
                continue

            # 최근 가져온 시계열 중 결측치를 제외한 유효 마지막 거래일 데이터 슬라이싱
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
                
        except Exception as exc:
            errors.append(f"{name}({ticker}): {type(exc).__name__}")
            rows.append(f"| {name} | {ticker} | N/A | N/A | fetch error |")
            
    header = "| Holding | Ticker | Last Close | 1D Change | Status |\n|---|---:|---:|---:|---|"
    footer = f"\n\n[Fetch errors]\n" + "\n".join(f"- {e}" for e in errors[:12]) if errors else ""
    return header + "\n" + "\n".join(rows) + footer

def build_full_report_prompt(report_type: str, date_str: str, market_raw_data: str) -> str:
    session_focus = ("U.S. overnight action, after-hours moves, Treasury yields, oil/commodity moves, USDKRW, and likely spillover into Korean holdings" 
                     if report_type == "Morning" else 
                     "Korean market close, domestic ETFs, Samsung/semiconductor complex, Korean REIT/income assets, USDKRW, and U.S. overnight setup")
    return f"""Prompt: SIMPSONYS_FINANCE {report_type} Detailed Market Report
Write a detailed Markdown report in Korean for a long-term buy-and-hold investor preparing for financial independence around 2030.
Date: {date_str} KST
Session focus: {session_focus}
Portfolio groups:\n{ASSET_GROUPS}

Required Markdown output format:
# SIMPSONYS FINANCE {report_type} Market Radar — {date_str}
## 1. Executive Summary
- 3-5 bullets. First bullet must be the one-line conclusion.
## 2. Portfolio Heatmap
| Group | Direction | Key Driver | Portfolio Meaning |
## 3. Top Movers / Pressure Points
## 4. Macro / Catalyst Check
## 5. Holding-Level Notes
## 6. 2030 Plan Impact
## 7. Next Watch Items
## 8. Data Quality Notes

Rules: Korean output. Target length: 2,500-4,500 Korean characters. Clean markdown.
[Structured market data]\n{market_raw_data}"""

def build_summary_prompt(report_type: str, date_str: str, full_report: str) -> str:
    return f"""Summarize the detailed report below into a Telegram-safe Korean message.
Output format:
1줄 결론: ...
핵심 3개:
- ...
오늘 판단: Ignore / Monitor / Brief Check / Action Needed 중 하나와 이유 1문장.

Rules: Korean only. 700 Korean characters max. No tables. No external links.
[Detailed report]\n{full_report}"""

def generate_text(client: genai.Client, prompt: str, system_instruction: str, use_google_search: bool) -> str:
    tools = [types.Tool(google_search=types.GoogleSearch())] if use_google_search else None
    response = client.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(system_instruction=system_instruction, temperature=0.2, tools=tools)
    )
    text = (response.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty response")
    return text

def build_telegram_payload(report_type: str, date_str: str, summary_text: str, attachment_filename: str) -> str:
    safe_summary = html.escape(summary_text)
    safe_filename = html.escape(attachment_filename)

    return f"""📅 <b>[YSDAWAY] {html.escape(report_type)} Market Radar ({html.escape(date_str)})</b>

{safe_summary}

────────────────────
📎 <b>상세 Markdown 리포트 첨부</b>
파일명: <code>{safe_filename}</code>

브라우저/Gist 링크 대신 Telegram 첨부 파일로 전달합니다."""


def send_telegram_message(tele_token: str, tele_chat_id: str, text: str) -> requests.Response:
    url = f"https://api.telegram.org/bot{tele_token}/sendMessage"
    payload = {
        "chat_id": tele_chat_id,
        "text": text[:TELEGRAM_SAFE_LIMIT],
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    return requests.post(url, json=payload, timeout=20)


def send_telegram_markdown_document(
    tele_token: str,
    tele_chat_id: str,
    filename: str,
    markdown_content: str,
    caption: str,
) -> requests.Response:
    url = f"https://api.telegram.org/bot{tele_token}/sendDocument"

    file_obj = io.BytesIO(markdown_content.encode("utf-8"))
    file_obj.name = filename

    data = {
        "chat_id": tele_chat_id,
        "caption": caption[:1000],
        "parse_mode": "HTML",
        # .md를 문서 첨부로 유지하기 위해 Telegram 서버 측 content-type 추정을 끈다.
        "disable_content_type_detection": "true",
    }

    files = {
        "document": (
            filename,
            file_obj,
            "text/markdown; charset=utf-8",
        )
    }

    return requests.post(url, data=data, files=files, timeout=30)


@functions_framework.http
def main_handler(request):
    try:
        gemini_key = os.environ.get("GEMINI_API_KEY")
        tele_token = os.environ.get("TELEGRAM_BOT_TOKEN")
        tele_chat_id = os.environ.get("TELEGRAM_CHAT_ID")
        if not gemini_key: raise RuntimeError("GEMINI_API_KEY is missing")
        if not tele_token: raise RuntimeError("TELEGRAM_BOT_TOKEN is missing")
        if not tele_chat_id: raise RuntimeError("TELEGRAM_CHAT_ID is missing")

        now = datetime.datetime.now(KST)
        report_type = "Morning" if now.hour < 12 else "Afternoon"
        date_str = now.strftime("%Y-%m-%d")
        title_slug = f"SIMPSONYS_FINANCE_{report_type}_{date_str}"

        market_raw_data = get_market_data()
        client = genai.Client(api_key=gemini_key)

        full_report = generate_text(client, build_full_report_prompt(report_type, date_str, market_raw_data), "You are a financial analyst writing detailed reports.", use_google_search=True)
        summary_text = generate_text(client, build_summary_prompt(report_type, date_str, full_report), "You compress reports into short text.", use_google_search=False)

        attachment_filename = f"{title_slug}.md"
        final_telegram_payload = build_telegram_payload(report_type, date_str, summary_text, attachment_filename)

        msg_res = send_telegram_message(tele_token, tele_chat_id, final_telegram_payload)
        if msg_res.status_code != 200:
            return f"TELEGRAM MESSAGE ERROR: HTTP {msg_res.status_code} - {msg_res.text}", 200

        doc_caption = (
            f"📄 <b>{html.escape(title_slug)}</b>\n"
            "상세 Markdown 리포트 첨부"
        )
        doc_res = send_telegram_markdown_document(
            tele_token=tele_token,
            tele_chat_id=tele_chat_id,
            filename=attachment_filename,
            markdown_content=full_report,
            caption=doc_caption,
        )
        if doc_res.status_code != 200:
            return f"TELEGRAM DOCUMENT ERROR: HTTP {doc_res.status_code} - {doc_res.text}", 200

        return f"SUCCESS: {title_slug}\nAttachment: {attachment_filename}", 200

    except Exception as server_error:
        return f"CRITICAL CRASH TRACE: {type(server_error).__name__} -> {str(server_error)}", 200