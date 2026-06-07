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


def resolve_report_session(request) -> str:
    """Resolve report session from Cloud Scheduler query parameter.

    Expected scheduler URLs:
    - /?session=morning   -> 07:00 KST, U.S. close summary + Korea open setup
    - /?session=afternoon -> 16:00 KST, Korea close summary + U.S. session setup

    Fallback keeps manual invocation working, but production Scheduler should pass session explicitly.
    """
    session = (request.args.get("session") or "").strip().lower()

    if session in ("morning", "am", "us", "pre-korea"):
        return "Morning"

    if session in ("afternoon", "pm", "kr", "post-korea"):
        return "Afternoon"

    now = datetime.datetime.now(KST)
    return "Morning" if now.hour < 12 else "Afternoon"


def get_market_data() -> str:
    rows: list[str] = []
    errors: list[str] = []

    for name, ticker in WATCHLIST_TICKERS.items():
        try:
            ticker_obj = yf.Ticker(ticker)
            hist = ticker_obj.history(period="5d")

            if hist.empty:
                start_date = (datetime.datetime.now(KST) - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
                hist = ticker_obj.history(start=start_date)

            if hist.empty:
                rows.append(f"| {name} | {ticker} | N/A | N/A | data unavailable |")
                continue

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
    footer = "\n\n[Fetch errors]\n" + "\n".join(f"- {e}" for e in errors[:12]) if errors else ""
    return header + "\n" + "\n".join(rows) + footer


def build_full_report_prompt(report_type: str, date_str: str, market_raw_data: str) -> str:
    if report_type == "Morning":
        session_focus = """
This is a 07:00 KST morning report.
Primary mission:
- Summarize the previous U.S. market session and overnight global market context.
- Translate that into likely impact on the Korean market open and Korean holdings.
- Focus on U.S. indices, Nasdaq/S&P500, AI/semiconductor, Big Tech, U.S. Treasury yields, USDKRW, oil, gold, and risk sentiment.
- Korean market discussion should be forward-looking: what to watch at today's open, not a review of yesterday.
"""
        required_sections = f"""
# SIMPSONYS FINANCE Morning Market Radar — {date_str}

## 1. One-Line Conclusion
- Start with one clear Korean sentence: "미장 결과 기준 오늘 국장에서는 무엇을 조심/기대해야 하는가?"

## 2. U.S. Overnight Summary
- S&P500 / Nasdaq / Dow direction
- AI / semiconductor / Big Tech tone
- Treasury yields, USD, oil, gold
- Risk-on / risk-off judgment

## 3. Portfolio Impact — U.S. Holdings
| Group | Signal | Key Driver | Portfolio Meaning |
|---|---|---|---|

## 4. Korea Open Playbook
- 삼성전자 / 반도체 ETF / KODEX Nasdaq100 / KODEX S&P500 예상 영향
- 환율이 국내 ETF와 원화 평가금액에 미칠 영향
- 국내 리츠/배당주에 대한 금리 영향

## 5. Watchlist for Today’s Korean Session
- 3-7 concrete watch items.
- Include KOSPI, semiconductor, USDKRW, Korean ETFs, REIT/income assets.

## 6. 2030 Plan Impact
- Long-term buy-and-hold implication.
- Do not overreact to daily moves.
- Mention whether this is Ignore / Monitor / Brief Check / Action Needed.

## 7. Data Quality Notes
- Mention missing, delayed, or stale market data clearly.
"""
    else:
        session_focus = """
This is a 16:00 KST afternoon report.
Primary mission:
- Summarize the Korean market close and domestic holding impact.
- Translate that into what to watch for the upcoming U.S. session tonight.
- Focus on KOSPI/KOSDAQ, Samsung/semiconductor complex, Korean ETFs, Korean REITs/income assets, USDKRW, local rates, and Asia market tone.
- U.S. discussion should be forward-looking: what matters before tonight's U.S. open.
"""
        required_sections = f"""
# SIMPSONYS FINANCE Afternoon Market Radar — {date_str}

## 1. One-Line Conclusion
- Start with one clear Korean sentence: "오늘 국장 결과 기준 오늘 밤 미장에서 무엇을 확인해야 하는가?"

## 2. Korean Market Close Summary
- KOSPI / KOSDAQ tone
- Samsung / semiconductor complex
- Domestic ETFs
- Korean REIT / dividend / income assets
- USDKRW and local macro tone

## 3. Portfolio Impact — Korean Holdings
| Group | Signal | Key Driver | Portfolio Meaning |
|---|---|---|---|

## 4. U.S. Session Setup
- What Korean/Asia market action implies for tonight's U.S. market.
- Focus on Nasdaq, AI/semiconductor, U.S. yields, oil, gold, USDKRW.
- Identify whether tonight is risk-on confirmation, risk-off warning, or noise.

## 5. Holding-Level Notes
- Mention only holdings with meaningful signal.
- Avoid listing every ticker mechanically.

## 6. 2030 Plan Impact
- Long-term buy-and-hold implication.
- Separate noise from real portfolio risk.
- Mention whether this is Ignore / Monitor / Brief Check / Action Needed.

## 7. Tomorrow / Next Watch Items
- 3-7 concrete watch items for tonight U.S. session and next Korean session.

## 8. Data Quality Notes
- Mention missing, delayed, or stale market data clearly.
"""

    return f"""Prompt: SIMPSONYS_FINANCE {report_type} Detailed Market Report

Write a detailed Markdown report in Korean for a long-term buy-and-hold investor preparing for financial independence around 2030.

Date: {date_str} KST

Session focus:
{session_focus}

Portfolio groups:
{ASSET_GROUPS}

Required Markdown output format:
{required_sections}

Rules:
- Korean output.
- Target length: 2,500-4,500 Korean characters.
- Clean Markdown.
- Be practical, not dramatic.
- Do not recommend frequent trading.
- Separate signal from noise.
- If data is unavailable, delayed, or stale, say so clearly.
- The report should help decide whether to Ignore / Monitor / Brief Check / Action Needed.

[Structured market data]
{market_raw_data}
"""


def build_summary_prompt(report_type: str, date_str: str, full_report: str) -> str:
    if report_type == "Morning":
        purpose = """
This is a 07:00 KST Telegram summary.
Focus:
- What happened in the U.S. overnight.
- What it means for today's Korean market open.
- What the user should watch during the Korean session.
"""
        output_format = f"""
Output format:
🌅 [YSDAWAY] Morning Market Radar — {date_str}

1줄 결론: ...
미장 결과:
- ...
국장 대비:
- ...
오늘 체크:
- ...
판단: Ignore / Monitor / Brief Check / Action Needed 중 하나와 이유 1문장.
"""
    else:
        purpose = """
This is a 16:00 KST Telegram summary.
Focus:
- What happened in the Korean market today.
- What it means for tonight's U.S. session.
- What the user should watch overnight.
"""
        output_format = f"""
Output format:
🌆 [YSDAWAY] Afternoon Market Radar — {date_str}

1줄 결론: ...
국장 결과:
- ...
미장 대비:
- ...
오늘 밤 체크:
- ...
판단: Ignore / Monitor / Brief Check / Action Needed 중 하나와 이유 1문장.
"""

    return f"""Summarize the detailed report below into a Telegram-safe Korean message.

{purpose}

{output_format}

Rules:
- Korean only.
- 700 Korean characters max.
- No tables.
- No external links.
- The detailed Markdown file will be attached separately, so keep this short and decision-oriented.

[Detailed report]
{full_report}
"""


def generate_text(client: genai.Client, prompt: str, system_instruction: str, use_google_search: bool) -> str:
    tools = [types.Tool(google_search=types.GoogleSearch())] if use_google_search else None
    response = client.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=0.2,
            tools=tools,
        ),
    )
    text = (response.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty response")
    return text


def build_telegram_payload(report_type: str, date_str: str, summary_text: str, report_id: str, attachment_filename: str) -> str:
    safe_summary = html.escape(summary_text)
    emoji = "🌅" if report_type == "Morning" else "🌆"

    return f"""{emoji} <b>[YSDAWAY] {html.escape(report_type)} Market Radar ({html.escape(date_str)})</b>

{safe_summary}

────────────────────
📎 <b>상세 Markdown 리포트 첨부</b>
파일: <code>{html.escape(attachment_filename)}</code>
REPORT_ID: <code>{html.escape(report_id)}</code>"""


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

        if not gemini_key:
            raise RuntimeError("GEMINI_API_KEY is missing")
        if not tele_token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is missing")
        if not tele_chat_id:
            raise RuntimeError("TELEGRAM_CHAT_ID is missing")

        now = datetime.datetime.now(KST)
        report_type = resolve_report_session(request)
        date_str = now.strftime("%Y-%m-%d")
        timestamp_str = now.strftime("%Y%m%d_%H%M%S")
        title_slug = f"SIMPSONYS_FINANCE_{report_type}_Radar_{date_str}"
        report_id = f"{title_slug}_{timestamp_str}"
        attachment_filename = f"{title_slug}.md"

        market_raw_data = get_market_data()
        client = genai.Client(api_key=gemini_key)

        full_report = generate_text(
            client,
            build_full_report_prompt(report_type, date_str, market_raw_data),
            "You are a practical financial analyst writing detailed portfolio-aware Markdown reports in Korean.",
            use_google_search=True,
        )
        summary_text = generate_text(
            client,
            build_summary_prompt(report_type, date_str, full_report),
            "You compress financial reports into short, decision-oriented Korean Telegram messages.",
            use_google_search=False,
        )

        final_telegram_payload = build_telegram_payload(
            report_type=report_type,
            date_str=date_str,
            summary_text=summary_text,
            report_id=report_id,
            attachment_filename=attachment_filename,
        )

        msg_res = send_telegram_message(tele_token, tele_chat_id, final_telegram_payload)
        if msg_res.status_code != 200:
            return f"TELEGRAM MESSAGE ERROR: HTTP {msg_res.status_code} - {msg_res.text}", 200

        doc_caption = (
            f"📄 <b>{html.escape(title_slug)}</b>\n"
            f"상세 Markdown 리포트 첨부\n"
            f"REPORT_ID: <code>{html.escape(report_id)}</code>"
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

        return f"SUCCESS: {report_id}\nSession: {report_type}\nAttachment: {attachment_filename}", 200

    except Exception as server_error:
        return f"CRITICAL CRASH TRACE: {type(server_error).__name__} -> {str(server_error)}", 200
