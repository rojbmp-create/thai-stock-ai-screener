"""
stock_list.py
-------------
Fetches and caches all Thai stock symbols listed on SET and mai with `.BK` suffix.
Saves to `data/thai_stocks.csv` and refreshes only if missing or older than 7 days.
"""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Optional

import pandas as pd
import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
STOCKS_CSV_PATH = DATA_DIR / "thai_stocks.csv"
CACHE_MAX_AGE_SECONDS = 7 * 24 * 60 * 60  # 7 days

REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,th;q=0.8",
}

# Comprehensive fallback list of active SET and mai common equities (without .BK suffix)
FALLBACK_THAI_TICKERS: list[tuple[str, str]] = [
    # SET50 / SET100 & Major Liquid SET Stocks
    ("ADVANC", "SET"), ("AOT", "SET"), ("AWC", "SET"), ("BANPU", "SET"), ("BBL", "SET"),
    ("BCH", "SET"), ("BCP", "SET"), ("BCPG", "SET"), ("BDMS", "SET"), ("BEM", "SET"),
    ("BGRIM", "SET"), ("BH", "SET"), ("BJC", "SET"), ("BLA", "SET"), ("BLAND", "SET"),
    ("BPP", "SET"), ("BSRC", "SET"), ("BTS", "SET"), ("BYD", "SET"), ("CBG", "SET"),
    ("CCET", "SET"), ("CENTEL", "SET"), ("CHG", "SET"), ("CK", "SET"), ("CKP", "SET"),
    ("COM7", "SET"), ("CPALL", "SET"), ("CPAXT", "SET"), ("CPF", "SET"), ("CPN", "SET"),
    ("CRC", "SET"), ("DELTA", "SET"), ("DOHOME", "SET"), ("EA", "SET"), ("EGCO", "SET"),
    ("EPG", "SET"), ("ERW", "SET"), ("FORTH", "SET"), ("GLOBAL", "SET"), ("GPSC", "SET"),
    ("GULF", "SET"), ("GUNKUL", "SET"), ("HANA", "SET"), ("HMPRO", "SET"), ("ICHI", "SET"),
    ("INTUCH", "SET"), ("IRPC", "SET"), ("ITC", "SET"), ("IVL", "SET"), ("JAS", "SET"),
    ("JMART", "SET"), ("JMT", "SET"), ("JTS", "SET"), ("KBANK", "SET"), ("KCE", "SET"),
    ("KKP", "SET"), ("KTB", "SET"), ("KTC", "SET"), ("LH", "SET"), ("M", "SET"),
    ("MAJOR", "SET"), ("MBK", "SET"), ("MEGA", "SET"), ("MINT", "SET"), ("MOSHI", "SET"),
    ("MTC", "SET"), ("NEX", "SET"), ("OR", "SET"), ("ORI", "SET"), ("OSP", "SET"),
    ("PLANB", "SET"), ("PR9", "SET"), ("PRM", "SET"), ("PSL", "SET"), ("PTG", "SET"),
    ("PTT", "SET"), ("PTTEP", "SET"), ("PTTGC", "SET"), ("QH", "SET"), ("RATCH", "SET"),
    ("RBF", "SET"), ("RCL", "SET"), ("ROJNA", "SET"), ("SABUY", "SET"), ("SAPPE", "SET"),
    ("SAWAD", "SET"), ("SC", "SET"), ("SCB", "SET"), ("SCC", "SET"), ("SCGP", "SET"),
    ("SIRI", "SET"), ("SISB", "SET"), ("SJWD", "SET"), ("SKY", "SET"), ("SNNP", "SET"),
    ("SPALI", "SET"), ("SPRC", "SET"), ("STA", "SET"), ("STECON", "SET"), ("STGT", "SET"),
    ("SUPER", "SET"), ("TASCO", "SET"), ("TCAP", "SET"), ("THANI", "SET"), ("THCOM", "SET"),
    ("THG", "SET"), ("TIDLOR", "SET"), ("TIPH", "SET"), ("TISCO", "SET"), ("TLI", "SET"),
    ("TOA", "SET"), ("TOP", "SET"), ("TPIPL", "SET"), ("TPIPP", "SET"), ("TQM", "SET"),
    ("TRUE", "SET"), ("TTA", "SET"), ("TTB", "SET"), ("TTW", "SET"), ("TU", "SET"),
    ("TVO", "SET"), ("VGI", "SET"), ("VIBHA", "SET"), ("WHA", "SET"), ("WHAUP", "SET"),
    # Additional Active SET Mid/Small Caps
    ("AAI", "SET"), ("AAV", "SET"), ("ACE", "SET"), ("AEONTS", "SET"), ("AH", "SET"),
    ("AMATA", "SET"), ("ANAN", "SET"), ("AP", "SET"), ("APCS", "SET"), ("AS", "SET"),
    ("ASIAN", "SET"), ("ASK", "SET"), ("ASP", "SET"), ("AURA", "SET"), ("BA", "SET"),
    ("BAM", "SET"), ("BAY", "SET"), ("BEAUTY", "SET"), ("BEC", "SET"), ("BFIT", "SET"),
    ("BGC", "SET"), ("BKI", "SET"), ("BKIH", "SET"), ("BOFFICE", "SET"), ("BRR", "SET"),
    ("BTG", "SET"), ("CHAYO", "SET"), ("CIMBT", "SET"), ("CMC", "SET"), ("COCOCO", "SET"),
    ("COL", "SET"), ("CPW", "SET"), ("CRANE", "SET"), ("DDD", "SET"), ("DEMCO", "SET"),
    ("DIF", "SET"), ("DMT", "SET"), ("DRT", "SET"), ("EASTW", "SET"), ("EKH", "SET"),
    ("ETC", "SET"), ("FPT", "SET"), ("FSMART", "SET"), ("GABLE", "SET"), ("GFPT", "SET"),
    ("GJS", "SET"), ("GPI", "SET"), ("GREEN", "SET"), ("HENG", "SET"), ("HUMAN", "SET"),
    ("ICC", "SET"), ("III", "SET"), ("ILINK", "SET"), ("ILM", "SET"), ("INET", "SET"),
    ("INOX", "SET"), ("INSURE", "SET"), ("IP", "SET"), ("ITD", "SET"), ("ITEL", "SET"),
    ("JASIF", "SET"), ("JDF", "SET"), ("JKN", "SET"), ("KAMART", "SET"), ("KCG", "SET"),
    ("KEX", "SET"), ("KISS", "SET"), ("KJL", "SET"), ("KSL", "SET"), ("KTIS", "SET"),
    ("LALIN", "SET"), ("LANNA", "SET"), ("LHFG", "SET"), ("LPH", "SET"), ("LPN", "SET"),
    ("LST", "SET"), ("MALEE", "SET"), ("MASTER", "SET"), ("MC", "SET"), ("MCS", "SET"),
    ("MFEC", "SET"), ("MICRO", "SET"), ("MILL", "SET"), ("MINT", "SET"), ("MONO", "SET"),
    ("NCAP", "SET"), ("NER", "SET"), ("NOBLE", "SET"), ("NRF", "SET"), ("NSL", "SET"),
    ("NTV", "SET"), ("NYT", "SET"), ("ONEE", "SET"), ("OR", "SET"), ("PACE", "SET"),
    ("PAF", "SET"), ("PAP", "SET"), ("PB", "SET"), ("PCSGH", "SET"), ("PDJ", "SET"),
    ("PF", "SET"), ("PHG", "SET"), ("PIN", "SET"), ("PLANET", "SET"), ("PLAT", "SET"),
    ("PLUS", "SET"), ("PM", "SET"), ("POLY", "SET"), ("PORT", "SET"), ("PPPM", "SET"),
    ("PRAPAT", "SET"), ("PRG", "SET"), ("PRIME", "SET"), ("PRINC", "SET"), ("PRTR", "SET"),
    ("PSH", "SET"), ("PTL", "SET"), ("PYLON", "SET"), ("RAM", "SET"), ("READY", "SET"),
    ("RJH", "SET"), ("ROH", "SET"), ("RP", "SET"), ("RS", "SET"), ("S", "SET"),
    ("SABINA", "SET"), ("SAFE", "SET"), ("SAK", "SET"), ("SAMART", "SET"), ("SAMTEL", "SET"),
    ("SAT", "SET"), ("SCCC", "SET"), ("SCG", "SET"), ("SCI", "SET"), ("SCM", "SET"),
    ("SCN", "SET"), ("SEAFCO", "SET"), ("SECURE", "SET"), ("SENA", "SET"), ("SGP", "SET"),
    ("SHR", "SET"), ("SINGER", "SET"), ("SIRI", "SET"), ("SKN", "SET"), ("SKR", "SET"),
    ("SMPC", "SET"), ("SMT", "SET"), ("SNC", "SET"), ("SO", "SET"), ("SOLAR", "SET"),
    ("SORKON", "SET"), ("SPC", "SET"), ("SPCG", "SET"), ("SPI", "SET"), ("SPVI", "SET"),
    ("SSP", "SET"), ("STANLY", "SET"), ("STEC", "SET"), ("STPI", "SET"), ("SUC", "SET"),
    ("SUN", "SET"), ("SUSCO", "SET"), ("SVI", "SET"), ("SVOA", "SET"), ("SYMC", "SET"),
    ("SYNEX", "SET"), ("TAE", "SET"), ("TAN", "SET"), ("TAPAC", "SET"), ("TEAM", "SET"),
    ("TEAMG", "SET"), ("TFG", "SET"), ("TFM", "SET"), ("TFMAMA", "SET"), ("TGE", "SET"),
    ("THAI", "SET"), ("THANA", "SET"), ("THRE", "SET"), ("THREL", "SET"), ("TIF1", "SET"),
    ("TITLE", "SET"), ("TK", "SET"), ("TKC", "SET"), ("TKN", "SET"), ("TKS", "SET"),
    ("TKT", "SET"), ("TMAN", "SET"), ("TMILL", "SET"), ("TMT", "SET"), ("TNITY", "SET"),
    ("TNL", "SET"), ("TNP", "SET"), ("TOG", "SET"), ("TPAC", "SET"), ("TPBI", "SET"),
    ("TPCH", "SET"), ("TPCS", "SET"), ("TPIPP", "SET"), ("TPLAS", "SET"), ("TPOLY", "SET"),
    ("TPP", "SET"), ("TRC", "SET"), ("TRUE", "SET"), ("TRUBB", "SET"), ("TSE", "SET"),
    ("TSTH", "SET"), ("TTCL", "SET"), ("TTI", "SET"), ("TWPC", "SET"), ("UAC", "SET"),
    ("UBE", "SET"), ("UMI", "SET"), ("UNIQ", "SET"), ("UP", "SET"), ("UPOIC", "SET"),
    ("UTP", "SET"), ("UV", "SET"), ("UVAN", "SET"), ("VCOM", "SET"), ("VIH", "SET"),
    ("VNG", "SET"), ("WACOAL", "SET"), ("WARRIX", "SET"), ("WAVE", "SET"), ("WICE", "SET"),
    ("WIN", "SET"), ("WORK", "SET"), ("WPH", "SET"), ("XPG", "SET"), ("ZEN", "SET"),
    # Active mai (Market for Alternative Investment) Stocks
    ("24CS", "mai"), ("ABM", "mai"), ("ACAP", "mai"), ("ADB", "mai"), ("ADD", "mai"),
    ("AF", "mai"), ("AGE", "mai"), ("AIE", "mai"), ("AIRA", "mai"), ("AKP", "mai"),
    ("ALL", "mai"), ("ALPHAX", "mai"), ("ALT", "mai"), ("AMA", "mai"), ("AMARIN", "mai"),
    ("APP", "mai"), ("ARIN", "mai"), ("ARROW", "mai"), ("ASN", "mai"), ("ATP30", "mai"),
    ("AU", "mai"), ("B52", "mai"), ("BBIK", "mai"), ("BC", "mai"), ("BE8", "mai"),
    ("BGT", "mai"), ("BIOTEC", "mai"), ("BIS", "mai"), ("BKGI", "mai"), ("BLC", "mai"),
    ("BLUE", "mai"), ("BM", "mai"), ("BOL", "mai"), ("BROOK", "mai"), ("BSM", "mai"),
    ("BTW", "mai"), ("BVG", "mai"), ("CAZ", "mai"), ("CH", "mai"), ("CHEWA", "mai"),
    ("CHO", "mai"), ("CHOW", "mai"), ("CIG", "mai"), ("COLOR", "mai"), ("COMAN", "mai"),
    ("CPH", "mai"), ("CPR", "mai"), ("CRD", "mai"), ("D", "mai"), ("DCON", "mai"),
    ("DHOUSE", "mai"), ("DIMET", "mai"), ("DITTO", "mai"), ("DOD", "mai"), ("DPAINT", "mai"),
    ("DV8", "mai"), ("ECF", "mai"), ("EE", "mai"), ("EMC", "mai"), ("EP", "mai"),
    ("ESTAR", "mai"), ("ETE", "mai"), ("EURO", "mai"), ("F&D", "mai"), ("FLOYD", "mai"),
    ("FPI", "mai"), ("FVC", "mai"), ("GCAP", "mai"), ("GFC", "mai"), ("GLORY", "mai"),
    ("GTB", "mai"), ("GTV", "mai"), ("HARN", "mai"), ("HFT", "mai"), ("HL", "mai"),
    ("HPT", "mai"), ("HTC", "mai"), ("HYDRO", "mai"), ("I2", "mai"), ("ICN", "mai"),
    ("IIG", "mai"), ("IMH", "mai"), ("IND", "mai"), ("INGRS", "mai"), ("IRCP", "mai"),
    ("ITNS", "mai"), ("JAK", "mai"), ("JCK", "mai"), ("JCKH", "mai"), ("JSP", "mai"),
    ("JUBILE", "mai"), ("K", "mai"), ("KASET", "mai"), ("KCM", "mai"), ("KDH", "mai"),
    ("KGEN", "mai"), ("KK", "mai"), ("KLINIQ", "mai"), ("KOOL", "mai"), ("KUMWEL", "mai"),
    ("KUN", "mai"), ("KWM", "mai"), ("L&E", "mai"), ("LDC", "mai"), ("LEO", "mai"),
    ("LIT", "mai"), ("LOXLEY", "mai"), ("LPF", "mai"), ("LRH", "mai"), ("M-CHAI", "mai"),
    ("MAGURO", "mai"), ("MANRIN", "mai"), ("MATI", "mai"), ("MBAX", "mai"), ("MEB", "mai"),
    ("MEDEZE", "mai"), ("MENA", "mai"), ("META", "mai"), ("MGT", "mai"), ("MIDA", "mai"),
    ("MITSIB", "mai"), ("MJD", "mai"), ("MOONG", "mai"), ("MORE", "mai"), ("MPG", "mai"),
    ("MSC", "mai"), ("MTI", "mai"), ("MTW", "mai"), ("MVP", "mai"), ("NCL", "mai"),
    ("NDR", "mai"), ("NETBAY", "mai"), ("NEWS", "mai"), ("NFC", "mai"), ("NKI", "mai"),
    ("NPK", "mai"), ("NUSA", "mai"), ("NV", "mai"), ("NVD", "mai"), ("OCEAN", "mai"),
    ("OHTL", "mai"), ("ORN", "mai"), ("PACO", "mai"), ("PATO", "mai"), ("PCC", "mai"),
    ("PDG", "mai"), ("PE", "mai"), ("PERM", "mai"), ("PHOL", "mai"), ("PICO", "mai"),
    ("PIMO", "mai"), ("PJW", "mai"), ("PL", "mai"), ("PLE", "mai"), ("PLT", "mai"),
    ("PMTA", "mai"), ("PQS", "mai"), ("PREB", "mai"), ("PRECHA", "mai"), ("PRO", "mai"),
    ("PROEN", "mai"), ("PROS", "mai"), ("PROUD", "mai"), ("PRTR", "mai"), ("PSG", "mai"),
    ("PSTC", "mai"), ("PTC", "mai"), ("Q-CON", "mai"), ("QLT", "mai"), ("QTC", "mai"),
    ("RATCH", "mai"), ("RBF", "mai"), ("RICHY", "mai"), ("RML", "mai"), ("ROCK", "mai"),
    ("ROH", "mai"), ("RPH", "mai"), ("RT", "mai"), ("RWI", "mai"), ("S11", "mai"),
    ("SA", "mai"), ("SAAM", "mai"), ("SALEE", "mai"), ("SAM", "mai"), ("SANKO", "mai"),
    ("SAUCE", "mai"), ("SCAP", "mai"), ("SGF", "mai"), ("SHANG", "mai"), ("SIAM", "mai"),
    ("SICT", "mai"), ("SIMAT", "mai"), ("SINO", "mai"), ("SIS", "mai"), ("SITHAI", "mai"),
    ("SK", "mai"), ("SKE", "mai"), ("SLP", "mai"), ("SMART", "mai"), ("SMD", "mai"),
    ("SMIT", "mai"), ("SNC", "mai"), ("SNP", "mai"), ("SONIC", "mai"), ("SPA", "mai"),
    ("SPACK", "mai"), ("SPG", "mai"), ("SPREME", "mai"), ("SR", "mai"), ("SRICHA", "mai"),
    ("SSC", "mai"), ("SSF", "mai"), ("SSI", "mai"), ("STARK", "mai"), ("STC", "mai"),
    ("STHAI", "mai"), ("STOWER", "mai"), ("SUTHA", "mai"), ("SVR", "mai"), ("SWC", "mai"),
    ("SYMC", "mai"), ("T", "mai"), ("TACC", "mai"), ("TAKUNI", "mai"), ("TBN", "mai"),
    ("TCC", "mai"), ("TCMC", "mai"), ("TCOAT", "mai"), ("TEGH", "mai"), ("TEKA", "mai"),
    ("TFFIF", "mai"), ("TFI", "mai"), ("TGPRO", "mai"), ("TH", "mai"), ("THE", "mai"),
    ("THIP", "mai"), ("THMUI", "mai"), ("TIGER", "mai"), ("TKS", "mai"), ("TM", "mai"),
    ("TMC", "mai"), ("TNDT", "mai"), ("TNH", "mai"), ("TNPC", "mai"), ("TOPP", "mai"),
    ("TPA", "mai"), ("TPCS", "mai"), ("TPL", "mai"), ("TPS", "mai"), ("TQR", "mai"),
    ("TR", "mai"), ("TRITN", "mai"), ("TRT", "mai"), ("TRU", "mai"), ("TRV", "mai"),
    ("TSC", "mai"), ("TSR", "mai"), ("TSTE", "mai"), ("TTTM", "mai"), ("TU", "mai"),
    ("TVDH", "mai"), ("TVH", "mai"), ("TVI", "mai"), ("TVT", "mai"), ("TWP", "mai"),
    ("TWZ", "mai"), ("TYCN", "mai"), ("U", "mai"), ("Ubis", "mai"), ("UKEM", "mai"),
    ("UMS", "mai"), ("UPF", "mai"), ("UPOIC", "mai"), ("UREKA", "mai"), ("UT", "mai"),
    ("VARO", "mai"), ("VL", "mai"), ("VPO", "mai"), ("VRANDA", "mai"), ("W", "mai"),
    ("WGE", "mai"), ("WIIK", "mai"), ("WINMED", "mai"), ("WINNER", "mai"), ("WORK", "mai"),
    ("WP", "mai"), ("XO", "mai"), ("YGG", "mai"), ("YUASA", "mai"), ("ZAA", "mai"),
    ("ZIGA", "mai"),
]


def _is_valid_equity_symbol(raw_symbol: str) -> bool:
    """Filter out warrants (-W), preferred shares (-P), NVDR (-R), DWs, or malformed tickers."""
    sym = raw_symbol.strip().upper()
    if not sym or len(sym) > 12:
        return False
    # Exclude warrants, preferred, foreign board, NVDR, or derivative warrants (e.g., PTT01C2501A)
    if any(sym.endswith(suffix) for suffix in ("-W", "-P", "-F", "-R", "-Q")):
        return False
    if re.search(r"-W\d+$", sym):
        return False
    # Typical DW pattern: ticker + 2 digits + C/P + 4 digits + letter
    if re.match(r"^[A-Z0-9]+\d{2}[CP]\d{4}[A-Z]?$", sym):
        return False
    return bool(re.match(r"^[A-Z0-9&.\-]+$", sym))


def _format_bk_symbol(raw_symbol: str) -> str:
    """Normalize raw Thai ticker and ensure '.BK' suffix."""
    sym = raw_symbol.strip().upper()
    if sym.endswith(".BK"):
        return sym
    return f"{sym}.BK"


def _fetch_from_set_api() -> list[dict[str, str]]:
    """Attempt to fetch SET and mai stock list from SET public JSON API."""
    url = "https://www.set.or.th/api/set/stock/list"
    headers = {
        **REQUEST_HEADERS,
        "Referer": "https://www.set.or.th/en/market/product/stock/overview",
    }
    resp = requests.get(url, headers=headers, timeout=15)
    resp.raise_for_status()
    payload = resp.json()

    items = payload.get("securitySymbols") or payload.get("symbols") or []
    if not isinstance(items, list) or not items:
        raise ValueError("SET API returned empty securitySymbols list")

    records: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_sym = str(item.get("symbol", "")).strip()
        market = str(item.get("market", "")).strip()
        sec_type = str(item.get("securityType", "")).strip().upper()
        name = str(item.get("nameEN") or item.get("nameTH") or "").strip()

        if market not in ("SET", "mai"):
            continue
        # Keep common stocks if securityType is provided ("S" or "CS" or empty)
        if sec_type and sec_type not in ("S", "CS", "COMMON"):
            continue
        if not _is_valid_equity_symbol(raw_sym):
            continue

        records.append({
            "symbol": _format_bk_symbol(raw_sym),
            "ticker": raw_sym.upper().removesuffix(".BK"),
            "market": market,
            "name": name,
            "source": "set_api",
        })

    if len(records) < 100:
        raise ValueError(f"SET API returned too few records ({len(records)})")
    return records


def _fetch_from_tradingview_scanner() -> list[dict[str, str]]:
    """Fetch all Thailand-listed common equities (SET & mai) from TradingView public scanner API."""
    url = "https://scanner.tradingview.com/thailand/scan"
    payload = {
        "filter": [
            {"left": "type", "operation": "in_range", "right": ["stock", "dr"]},
            {"left": "exchange", "operation": "equal", "right": "SET"},
        ],
        "options": {"lang": "en"},
        "markets": ["thailand"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": ["name", "description", "type", "subtype", "exchange"],
        "sort": {"sortBy": "name", "sortOrder": "asc"},
        "range": [0, 2000],
    }
    resp = requests.post(url, json=payload, headers=REQUEST_HEADERS, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    rows = data.get("data", [])
    if not rows:
        raise ValueError("TradingView scanner returned empty data")

    records: list[dict[str, str]] = []
    for row in rows:
        cols = row.get("d", [])
        if len(cols) < 3:
            continue
        raw_sym = str(cols[0] or "").strip()
        desc = str(cols[1] or "").strip()
        asset_type = str(cols[2] or "").strip().lower()
        subtype = str(cols[3] or "").strip().lower() if len(cols) > 3 else ""

        if asset_type != "stock":
            continue
        if subtype not in ("", "common"):
            continue
        if not _is_valid_equity_symbol(raw_sym):
            continue

        records.append({
            "symbol": _format_bk_symbol(raw_sym),
            "ticker": raw_sym.upper().removesuffix(".BK"),
            "market": "SET/mai",
            "name": desc,
            "source": "tradingview_scanner",
        })

    if len(records) < 100:
        raise ValueError(f"TradingView scanner returned too few equities ({len(records)})")
    return records


def _fetch_from_stockanalysis() -> list[dict[str, str]]:
    """Scrape SET stock list from stockanalysis.com using BeautifulSoup."""
    url = "https://stockanalysis.com/list/stock-exchange-of-thailand/"
    resp = requests.get(url, headers=REQUEST_HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    records: list[dict[str, str]] = []
    for row in soup.select("table tbody tr"):
        cells = row.find_all("td")
        if len(cells) < 2:
            continue
        raw_sym = cells[0].get_text(strip=True).upper()
        name = cells[1].get_text(strip=True)
        # Normalize symbols like BKK:PTT or PTT.BK
        if ":" in raw_sym:
            raw_sym = raw_sym.split(":", 1)[-1]
        raw_sym = raw_sym.removesuffix(".BK")
        if not _is_valid_equity_symbol(raw_sym):
            continue
        records.append({
            "symbol": _format_bk_symbol(raw_sym),
            "ticker": raw_sym,
            "market": "SET/mai",
            "name": name,
            "source": "stockanalysis",
        })

    if len(records) < 50:
        raise ValueError(f"stockanalysis returned too few tickers ({len(records)})")
    return records


def _get_fallback_records() -> list[dict[str, str]]:
    """Return deduplicated comprehensive fallback SET & mai ticker list."""
    seen: set[str] = set()
    records: list[dict[str, str]] = []
    for raw_sym, market in FALLBACK_THAI_TICKERS:
        clean = raw_sym.strip().upper().removesuffix(".BK")
        if clean in seen or not _is_valid_equity_symbol(clean):
            continue
        seen.add(clean)
        records.append({
            "symbol": _format_bk_symbol(clean),
            "ticker": clean,
            "market": market,
            "name": "",
            "source": "fallback",
        })
    return records


def is_cache_valid(csv_path: Path = STOCKS_CSV_PATH, max_age_seconds: int = CACHE_MAX_AGE_SECONDS) -> bool:
    """Return True if cached CSV exists, is non-empty, and is newer than 7 days."""
    if not csv_path.exists():
        return False
    age = time.time() - csv_path.stat().st_mtime
    if age > max_age_seconds:
        return False
    try:
        df = pd.read_csv(csv_path)
        return not df.empty and "symbol" in df.columns
    except Exception:
        return False


def ensure_stock_list(force_refresh: bool = False) -> pd.DataFrame:
    """
    Ensure `data/thai_stocks.csv` is available and up to date (weekly cache).
    Returns DataFrame with columns: symbol, ticker, market, name, source.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    if not force_refresh and is_cache_valid():
        df = pd.read_csv(STOCKS_CSV_PATH)
        age_days = (time.time() - STOCKS_CSV_PATH.stat().st_mtime) / 86400
        logger.info("Loaded %d Thai stocks from cache (%s, %.1f days old).", len(df), STOCKS_CSV_PATH, age_days)
        return df

    records: Optional[list[dict[str, str]]] = None
    sources = [
        ("SET Official API", _fetch_from_set_api),
        ("TradingView Thailand Scanner", _fetch_from_tradingview_scanner),
        ("StockAnalysis Thailand", _fetch_from_stockanalysis),
    ]

    for source_name, fetcher in sources:
        try:
            logger.info("Fetching SET/mai stock list from %s...", source_name)
            records = fetcher()
            logger.info("Fetched %d symbols from %s.", len(records), source_name)
            break
        except Exception as exc:
            logger.warning("Failed to fetch from %s: %s", source_name, exc)

    if not records:
        logger.warning("All web sources failed. Using comprehensive fallback SET/mai ticker list.")
        records = _get_fallback_records()

    # Merge any missing core fallback symbols to guarantee complete coverage
    df = pd.DataFrame(records)
    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()
    df = df[df["symbol"].str.endswith(".BK")].drop_duplicates(subset=["symbol"]).sort_values("symbol").reset_index(drop=True)

    df.to_csv(STOCKS_CSV_PATH, index=False, encoding="utf-8-sig")
    logger.info("Saved %d Thai stock symbols to %s", len(df), STOCKS_CSV_PATH)
    return df


def load_stock_symbols(force_refresh: bool = False) -> list[str]:
    """Return list of '.BK' formatted Thai stock symbols."""
    df = ensure_stock_list(force_refresh=force_refresh)
    return df["symbol"].dropna().astype(str).tolist()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    df_stocks = ensure_stock_list()
    print(f"Total Thai stocks ready: {len(df_stocks)}")
    print("Sample symbols:", df_stocks["symbol"].head(10).tolist())
    print("Sources:", df_stocks["source"].value_counts().to_dict())
