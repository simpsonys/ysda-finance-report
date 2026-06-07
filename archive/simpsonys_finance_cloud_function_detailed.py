import datetime
import html
import os
from zoneinfo import ZoneInfo

import functions_framework
import requests
import yfinance as yf
from google import genai
from google.genai import types

KST = ZoneInfo("Asia/Seoul")
DEFAULT_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
TELEGRAM_SAFE_LIMIT = 3600

WATCHLIST_TICKERS = {
    "KODEX 미국나스닥100": "245340.KS",
    "KODEX 미국S&P500": "379800.KS",
    "SPGI": "SPGI",
    "TIGER 200": "102110.KS",
    "미래에셋증권2우B": "00680K.KS",
    "신한알파리츠": "293940.KS",
    "AMD": "AMD",
    "SPYM": "SPYM",
    "TQQQ": "TQQQ",
    "삼성전자": "005930.KS",
    "한화3우B": "00088K.KS",
    "WELL": "WELL",
    "O": "O",
    "SPYG": "SPYG",
    "UPRO": "UPRO",
    "XOM": "XOM",
    "DGRO": "DGRO",
    "MAIN": "MAIN",
    "QQQM": "QQQM",
    "TIGER 반도체": "091160.KS",
    "SPG": "SPG",
    "SPHD": "SPHD",
    "삼성전자우": "005935.KS",
    "SOXL": "SOXL",
    "SOL 미국배당다우존스": "446770.KS",
    "MGM": "MGM",
    "BRK.B": "BRK-B",
    "현대차3우B": "005389.KS",
    "OKE": "OKE",
    "TIGER 2차전지테마": "305540.KS",
    "T": "T",
    "FTEC": "FTEC",
    "EPR": "EPR",
    "SCHD": "SCHD",
    "맥쿼리인프라": "088980.KS",
    "QYLG": "QYLG",
    "DIVB": "DIVB",
    "XLRE": "XLRE",
    "NH프라임리츠": "338100.KS",
    "ACE MSCI인도네시아(합성)": "415580.KS",
    "KODEX TRF3070": "329650.KS",
    "TIGER 소프트웨어": "157490.KS",
    "TIGER 미디어컨텐츠": "228800.KS",
    "SRVR": "SRVR",
    "UNH": "UNH",
    "V": "V",
    "WBD": "WBD",
    "GLDM": "GLDM",
    "HDV": "HDV",
    "USDKRW": "KRW=X",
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
    """Fetch 2-day close based price/change data from yfinance.

    This is reference data, not a final source of truth. The report prompt asks the
    model to flag stale/missing data instead of inventing precision.
    """
    rows: list[str] = []
    errors: list[str] = []

    for name, ticker in WATCHLIST_TICKERS.items():
        try:
            hist = yf.Ticker(ticker).history(period="2d")
            if hist.empty:
                rows.append(f"| {name} | {ticker} | N/A | N/A | data unavailable |")
                continue

            current_price = float(hist["Close"].iloc[-1])
            if len(hist) >= 2:
                prev_close = float(hist["Close"].iloc[-2])
                change_pct = ((current_price - prev_close) / prev_close) * 100 if prev_close else 0.0
                change = f"{change_pct:+.2f}%"
            else:
                change = "N/A"

            rows.append(f"| {name} | {ticker} | {current_price:,.2f} | {change} | ok |")
        except Exception as exc:  # noqa: BLE001 - keep one bad ticker from killing the report
            errors.append(f"{name}({ticker}): {type(exc).__name__}")
            rows.append(f"| {name} | {ticker} | N/A | N/A | fetch error |")

    header = "| Holding | Ticker | Last Close | 1D Change | Status |\n|---|---:|---:|---:|---|"
    footer = ""
    if errors:
        footer = "\n\n[Fetch errors]\n" + "\n".join(f"- {e}" for e in errors[:12])
    return header + "\n" + "\n".join(rows) + footer


def build_full_report_prompt(report_type: str, date_str: str, market_raw_data: str) -> str:
    session_focus = (
        "U.S. overnight action, after-hours moves, Treasury yields, oil/commodity moves, USDKRW, and likely spillover into Korean holdings"
        if report_type == "Morning"
        else "Korean market close, domestic ETFs, Samsung/semiconductor complex, Korean REIT/income assets, USDKRW, and U.S. overnight setup"
    )

    return f"""Prompt: SIMPSONYS_FINANCE {report_type} Detailed Market Report

Write a detailed Markdown report in Korean for a long-term buy-and-hold investor preparing for financial independence around 2030.

Date: {date_str} KST
Session focus: {session_focus}

Portfolio groups:
{ASSET_GROUPS}

Use the provided market data as the primary structured input. You may use Google Search grounding for current macro/news context, but do not invent precise market claims if current sources are weak or unavailable.

Required Markdown output:
# SIMPSONYS FINANCE {report_type} Market Radar — {date_str}

## 1. Executive Summary
- 3-5 bullets.
- First bullet must be the one-line conclusion.
- Separate "signal" from "noise".

## 2. Portfolio Heatmap
Create a compact Markdown table with columns:
| Group | Direction | Key Driver | Portfolio Meaning |
Cover every portfolio group listed above.

## 3. Top Movers / Pressure Points
- Morning: include U.S./global movers and expected Korea spillover.
- Afternoon: include Korean holdings/domestic ETFs first, then U.S. setup.
- Mention only holdings or direct drivers of holdings.
- Explain whether each move is thesis-relevant or daily noise.

## 4. Macro / Catalyst Check
Cover only material items among:
- Rates / Fed / inflation
- USDKRW / dollar
- Oil / energy
- AI / semiconductor cycle
- Korea policy / index / sector flow
- REIT and income asset sensitivity

## 5. Holding-Level Notes
- 5-10 concise bullets.
- Prioritize: SPGI, BRK.B, V, AMD, QQQM/FTEC/SPYG, SCHD/DGRO/HDV, O/WELL/SPG/EPR, GLDM, Samsung complex, Korean ETFs, USDKRW.
- Do not force every holding.

## 6. 2030 Plan Impact
Analyze impact on:
- Long-term compounding
- Dividend / cash-flow stability
- FX exposure
- Retirement optionality around 2030
- Whether the current move requires action, monitoring, or ignoring

## 7. Next Watch Items
- 3-7 bullets.
- Each bullet must be observable in the next trading session or this week.

## 8. Data Quality Notes
- Mention data gaps, stale prices, holiday/weekend effects, or yfinance limitations if relevant.
- If today is weekend/holiday or no fresh close exists, clearly say the report is based on latest available close and should not be over-interpreted.

Rules:
- Korean output.
- Do not give generic buy/sell advice.
- Do not overfit one-day moves.
- Prefer portfolio-level interpretation over market gossip.
- Be explicit when there is no material change.
- Target length: 2,500-4,500 Korean characters.
- Markdown must be clean and readable in raw .md and mobile apps.

[Structured market data]
{market_raw_data}
"""


def build_summary_prompt(report_type: str, date_str: str, full_report: str) -> str:
    return f"""Summarize the detailed report below into a Telegram-safe Korean message.

Output format:
1줄 결론: ...
핵심 3개:
- ...
- ...
- ...
오늘 판단: Ignore / Monitor / Brief Check / Action Needed 중 하나와 이유 1문장.

Rules:
- Korean only.
- 700 Korean characters max.
- No Markdown table.
- No external links.
- Do not add facts not present in the detailed report.

[Detailed report]
{full_report}
"""


def generate_text(
    client: genai.Client,
    prompt: str,
    system_instruction: str,
    *,
    use_google_search: bool,
    temperature: float = 0.2,
) -> str:
    tools = [types.Tool(google_search=types.GoogleSearch())] if use_google_search else None
    response = client.models.generate_content(
        model=DEFAULT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
            tools=tools,
        ),
    )
    text = (response.text or "").strip()
    if not text:
        raise RuntimeError("Gemini returned an empty response")
    return text


def upload_gist_markdown(content: str, title: str, gist_token: str) -> dict[str, str]:
    if not gist_token:
        raise RuntimeError("GITHUB_GIST_TOKEN is missing")

    headers = {
        "Authorization": f"Bearer {gist_token}",
        "Accept": "application/vnd.github+json",
    }
    payload = {
        "description": f"SIMPSONYS_FINANCE Detailed Briefing - {title}",
        "public": True,
        "files": {f"{title}.md": {"content": content}},
    }
    res = requests.post("https://api.github.com/gists", json=payload, headers=headers, timeout=20)
    if res.status_code != 201:
        raise RuntimeError(f"Gist upload failed: HTTP {res.status_code} {res.text[:300]}")

    body = res.json()
    # GitHub Gist raw_url normally ends with the original filename, e.g.
    # https://gist.githubusercontent.com/.../raw/<revision>/<title>.md
    # Keep this as a pure .md file URL so Android can offer installed Markdown-capable apps.
    raw_url = body["files"][f"{title}.md"]["raw_url"]
    html_url = body.get("html_url", raw_url)
    return {"raw_url": raw_url, "html_url": html_url}


def truncate_for_telegram(text: str, limit: int = TELEGRAM_SAFE_LIMIT) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def send_telegram_message(token: str, chat_id: str, text: str) -> None:
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is missing")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": truncate_for_telegram(text),
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    res = requests.post(url, json=payload, timeout=20)
    if res.status_code != 200:
        raise RuntimeError(f"Telegram send failed: HTTP {res.status_code} {res.text[:300]}")


def build_telegram_payload(report_type: str, date_str: str, summary_text: str, links: dict[str, str]) -> str:
    # Use HTML parse mode and escape model output to avoid Telegram Markdown parsing failures.
    safe_summary = html.escape(summary_text)
    raw_url = html.escape(links["raw_url"], quote=True)

    return f"""📅 <b>[YSDAWAY] {html.escape(report_type)} Market Radar ({html.escape(date_str)})</b>

{safe_summary}

────────────────────
📄 <b>Full Detailed Report (.md)</b>
<a href="{raw_url}">순수 .md 파일 URL 열기</a>"""


@functions_framework.http
def main_handler(request):
    try:
        gemini_key = os.environ.get("GEMINI_API_KEY")
        tele_token = os.environ.get("TELEGRAM_BOT_TOKEN")
        tele_chat_id = os.environ.get("TELEGRAM_CHAT_ID")
        gist_token = os.environ.get("GITHUB_GIST_TOKEN")

        if not gemini_key:
            raise RuntimeError("GEMINI_API_KEY is missing")

        now = datetime.datetime.now(KST)
        report_type = "Morning" if now.hour < 12 else "Afternoon"
        date_str = now.strftime("%Y-%m-%d")
        title_slug = f"SIMPSONYS_FINANCE_{report_type}_{date_str}"

        market_raw_data = get_market_data()
        client = genai.Client(api_key=gemini_key)

        detailed_system_instruction = (
            "You are a professional financial analyst for a Korean long-term investor. "
            "You write precise, evidence-aware Markdown reports. "
            "You separate signal from noise, do not overstate one-day moves, and avoid direct buy/sell advice."
        )
        full_report = generate_text(
            client,
            build_full_report_prompt(report_type, date_str, market_raw_data),
            detailed_system_instruction,
            use_google_search=True,
            temperature=0.2,
        )

        summary_system_instruction = (
            "You compress detailed financial reports into short Telegram briefings without adding new claims."
        )
        summary_text = generate_text(
            client,
            build_summary_prompt(report_type, date_str, full_report),
            summary_system_instruction,
            use_google_search=False,
            temperature=0.1,
        )

        links = upload_gist_markdown(full_report, title_slug, gist_token)
        final_telegram_payload = build_telegram_payload(report_type, date_str, summary_text, links)
        send_telegram_message(tele_token, tele_chat_id, final_telegram_payload)

        return (
            f"SUCCESS: {title_slug}\nraw={links['raw_url']}",
            200,
        )
    except Exception as server_error:  # noqa: BLE001 - Cloud Function should return diagnostics
        return f"CRITICAL CRASH: {type(server_error).__name__}: {server_error}", 200
