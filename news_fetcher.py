"""Fetch company-specific and sector/macro Google News RSS signals for Thai equities."""
from __future__ import annotations
import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Optional
import requests
import yfinance as yf

logger = logging.getLogger(__name__)
REQUEST_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"}
SECTOR_QUERY_MAP = {
    "energy": "พลังงาน น้ำมัน ก๊าซ ค่าไฟฟ้า นโยบายพลังงานไทย",
    "financial": "ธนาคารพาณิชย์ สินเชื่อ ดอกเบี้ย หนี้เสีย นโยบายการเงินไทย",
    "banks": "ธนาคารพาณิชย์ ดอกเบี้ย สินเชื่อ เศรษฐกิจไทย",
    "technology": "เทคโนโลยี ดิจิทัล data center semiconductor ไทย",
    "electronic": "อิเล็กทรอนิกส์ semiconductor ส่งออก ชิ้นส่วนไทย",
    "healthcare": "โรงพยาบาล การแพทย์ ประกันสุขภาพ นโยบายสาธารณสุขไทย",
    "consumer cyclical": "ค้าปลีก ท่องเที่ยว กำลังซื้อ ผู้บริโภคไทย",
    "consumer defensive": "สินค้าอุปโภคบริโภค อาหาร เครื่องดื่ม ราคาวัตถุดิบไทย",
    "basic materials": "ปิโตรเคมี เคมีภัณฑ์ วัสดุก่อสร้าง ราคา commodity ไทย",
    "industrials": "ขนส่ง โลจิสติกส์ นิคมอุตสาหกรรม การลงทุนภาครัฐไทย",
    "real estate": "อสังหาริมทรัพย์ ก่อสร้าง มาตรการอสังหาฯ ดอกเบี้ยไทย",
    "communication services": "โทรคมนาคม 5G ดิจิทัล data center ไทย",
    "utilities": "สาธารณูปโภค โรงไฟฟ้า ค่าไฟฟ้า ก๊าซธรรมชาติไทย",
}


def _dedup_key(text: str) -> str:
    return re.sub(r"[^\w\u0E00-\u0E7F ]+", "", re.sub(r"\s+", " ", text).strip().lower())


def _fetch_rss_query(query: str, days: int = 7, max_items: int = 5) -> list[str]:
    url = f"https://news.google.com/rss/search?q={urllib.parse.quote_plus(query + f' when:{days}d')}&hl=th&gl=TH&ceid=TH:th"
    try:
        response = requests.get(url, headers=REQUEST_HEADERS, timeout=15)
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except Exception as exc:
        logger.warning("Google News RSS failed for query %r: %s", query, exc)
        return []
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows: list[tuple[datetime, str]] = []
    seen: set[str] = set()
    for item in root.findall("./channel/item"):
        raw = (item.findtext("title") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        source = (item.findtext("source") or "").strip()
        if not raw or not pub:
            continue
        try:
            dt = parsedate_to_datetime(pub)
            dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except Exception:
            continue
        if dt < cutoff:
            continue
        headline = raw
        if " - " in raw:
            title_part, source_part = raw.rsplit(" - ", 1)
            if not source or source.lower() == source_part.lower():
                headline = title_part.strip()
                source = source or source_part.strip()
        key = _dedup_key(headline)
        if not key or key in seen:
            continue
        seen.add(key)
        rows.append((dt, f"[{dt:%Y-%m-%d}] {headline} - {source or 'Unknown'}"))
    rows.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in rows[:max_items]]


def get_company_sector_info(symbol: str) -> tuple[str, str]:
    try:
        info = yf.Ticker(symbol).info or {}
        return str(info.get("sector") or ""), str(info.get("industry") or "")
    except Exception as exc:
        logger.debug("Could not fetch sector/industry for %s: %s", symbol, exc)
        return "", ""


def build_sector_query(sector: str, industry: str) -> str:
    sector_key = sector.strip().lower()
    mapped = next((v for k, v in SECTOR_QUERY_MAP.items() if k in sector_key), "")
    parts = [industry.strip(), sector.strip(), mapped]
    unique = list(dict.fromkeys(p for p in parts if p))
    return " ".join(unique) + " เศรษฐกิจไทย นโยบายรัฐ" if unique else '"หุ้นไทย" "เศรษฐกิจไทย"'


def fetch_stock_news_bundle(symbol: str, days: int = 7, max_items: int = 5) -> dict:
    ticker = symbol.strip().upper().removesuffix(".BK")
    if not ticker:
        return {"sector": "", "industry": "", "company_news": [], "sector_trend_news": []}
    sector, industry = get_company_sector_info(symbol if symbol.upper().endswith(".BK") else f"{symbol}.BK")
    company_news = _fetch_rss_query(f'"{ticker}" หุ้น', days=days, max_items=max_items)
    sector_query = build_sector_query(sector, industry)
    sector_news = _fetch_rss_query(sector_query, days=days, max_items=max_items)
    return {"sector": sector, "industry": industry, "company_news": company_news, "sector_trend_news": sector_news}


def fetch_stock_news(symbol: str, days: int = 5, max_items: int = 8) -> list[str]:
    """Backward-compatible company-only news function used by older scripts."""
    ticker = symbol.strip().upper().removesuffix(".BK")
    return _fetch_rss_query(f'"{ticker}" หุ้น', days=days, max_items=max_items) if ticker else []


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    for ticker in ["PTT.BK", "ADVANC.BK"]:
        print(ticker, fetch_stock_news_bundle(ticker))
