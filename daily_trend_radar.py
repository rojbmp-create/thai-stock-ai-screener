"""Top-down daily Thai macro/news trend mapper powered by one Gemini structured call."""
from __future__ import annotations

import logging
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from email.utils import parsedate_to_datetime
from typing import Literal

import requests
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
RSS_URLS = [
    "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=th&gl=TH&ceid=TH:th",
    "https://news.google.com/rss/search?q=" + urllib.parse.quote_plus('"หุ้นไทย" OR "เศรษฐกิจไทย" OR "นโยบายรัฐ" when:2d') + "&hl=th&gl=TH&ceid=TH:th",
]


class DailyTrendTheme(BaseModel):
    theme_title: str = Field(description="ชื่อธีมเศรษฐกิจหรือตลาดภาษาไทย กระชับ")
    news_summary: str = Field(description="สรุปข่าวและบริบทของธีมเป็นภาษาไทย")
    impact_direction: Literal["Positive", "Negative", "Mixed"] = Field(description="ทิศทางผลกระทบต่อหุ้นที่ระบุ")
    beneficiary_tickers: list[str] = Field(min_length=2, max_length=4, description="หุ้นไทย SET/mai 2-4 ticker โดยใช้รูปแบบ SYMBOL.BK")
    mechanism_explanation: str = Field(description="อธิบายกลไกผลกระทบต่อรายได้ ต้นทุน margin หรือความเสี่ยงของแต่ละหุ้นเป็นภาษาไทย")


class DailyTrendRadarSchema(BaseModel):
    themes: list[DailyTrendTheme] = Field(min_length=3, max_length=5, description="3 ถึง 5 ธีมข่าวเด่นประจำวัน เรียงตามความสำคัญ")


def fetch_trending_headlines(max_items: int = 25) -> list[dict[str, str]]:
    """Fetch and merge business and supplementary Thai-market RSS headlines."""
    found: dict[str, dict[str, str]] = {}
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ThaiStockAIRadar/1.0)"}
    for url in RSS_URLS:
        try:
            response = requests.get(url, headers=headers, timeout=20)
            response.raise_for_status()
            root = ET.fromstring(response.content)
        except Exception as exc:
            logger.warning("Daily trend RSS fetch failed: %s", exc)
            continue
        for item in root.findall("./channel/item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            source = (item.findtext("source") or "Google News").strip()
            if not title:
                continue
            try:
                dt = parsedate_to_datetime(pub).astimezone(timezone.utc) if pub else datetime.min.replace(tzinfo=timezone.utc)
            except Exception:
                dt = datetime.min.replace(tzinfo=timezone.utc)
            clean = re.sub(r"\s+", " ", title).strip()
            key = re.sub(r"[^\w\u0E00-\u0E7F]", "", clean.lower())
            found.setdefault(key, {"title": clean, "source": source, "published_at": dt.isoformat(), "link": link, "_sort": dt.isoformat()})
    rows = sorted(found.values(), key=lambda x: x["_sort"], reverse=True)[:max_items]
    for row in rows:
        row.pop("_sort", None)
    return rows


def _normalise_ticker(ticker: str) -> str:
    value = re.sub(r"[^A-Z0-9&._-]", "", ticker.upper().strip())
    return value if value.endswith(".BK") else f"{value}.BK"


def run_daily_trend_radar(max_headlines: int = 25) -> dict:
    """Perform exactly one Gemini structured-output request over the fetched RSS headlines."""
    headlines = fetch_trending_headlines(max_headlines)
    if not headlines:
        return {"generated_at": datetime.now().astimezone().isoformat(), "headlines": [], "themes": []}
    load_dotenv(BASE_DIR / ".env")
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "your_api_key_here":
        logger.warning("GEMINI_API_KEY missing; radar returns RSS headlines without AI mapping")
        return {"generated_at": datetime.now().astimezone().isoformat(), "headlines": headlines, "themes": [], "error": "missing_api_key"}

    lines = [f"{i}. [{x['published_at']}] {x['title']} (Source: {x['source']})" for i, x in enumerate(headlines, 1)]
    prompt = """คุณเป็นนักวิเคราะห์ตลาดทุนไทยแบบ Top-Down จงอ่านพาดหัวข่าวเศรษฐกิจ ธุรกิจ นโยบายรัฐ และตลาดทุนไทยด้านล่าง แล้วสรุป HOT MACRO/MARKET TRENDS ประจำวันนี้ 3-5 ธีม (ไม่สร้างข่าวหรือข้อเท็จจริงที่ไม่มีในพาดหัว)
สำหรับแต่ละธีม ระบุหุ้นไทย SET/mai จำนวน 2-4 ticker ในรูป SYMBOL.BK ที่มีโอกาสได้ประโยชน์หรือเสียประโยชน์จริง อธิบายกลไกเชิงธุรกิจที่เชื่อมโยงข่าวกับรายได้ ต้นทุน margin หรือความเสี่ยงของแต่ละหุ้น หลีกเลี่ยงการสุ่ม ticker และหากหลักฐานไม่พอให้เลือกหุ้นที่เชื่อมโยงได้อย่างระมัดระวัง
impact_direction ใช้ Positive เมื่อเป็นบวกต่อกลุ่มหุ้นที่เลือก, Negative เมื่อเป็นลบ, Mixed เมื่อมีทั้งผู้ได้และเสียประโยชน์ ตอบภาษาไทยในทุกช่องข้อความ และส่ง beneficiary_tickers เป็น ticker พร้อม .BK เท่านั้น\n\nข่าววันนี้:\n""" + "\n".join(lines)
    try:
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=30_000),
        )
        response = client.models.generate_content(
            model=MODEL, contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=DailyTrendRadarSchema,
                temperature=0.2,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=2),
            ),
        )
        parsed = getattr(response, "parsed", None)
        if parsed is None and getattr(response, "text", None):
            parsed = DailyTrendRadarSchema.model_validate_json(response.text)
        if parsed is None:
            raise ValueError("Gemini returned no structured DailyTrendRadarSchema")
        themes = []
        for theme in parsed.themes[:5]:
            item = theme.model_dump()
            item["beneficiary_tickers"] = list(dict.fromkeys(_normalise_ticker(t) for t in item["beneficiary_tickers"] if t.strip()))[:4]
            if len(item["beneficiary_tickers"]) >= 2:
                themes.append(item)
        return {"generated_at": datetime.now().astimezone().isoformat(), "headlines": headlines, "themes": themes}
    except Exception as exc:
        logger.exception("Daily trend radar Gemini analysis failed: %s", exc)
        return {"generated_at": datetime.now().astimezone().isoformat(), "headlines": headlines, "themes": [], "error": str(exc)}


def get_radar_tickers(radar_result: dict) -> list[str]:
    return list(dict.fromkeys(t for theme in radar_result.get("themes", []) for t in theme.get("beneficiary_tickers", [])))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    result = run_daily_trend_radar()
    print(f"RSS headlines: {len(result['headlines'])}; hot trends: {len(result['themes'])}")
    for theme in result["themes"]:
        print(theme["theme_title"], theme["beneficiary_tickers"])
