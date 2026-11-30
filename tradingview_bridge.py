from __future__ import annotations

import re
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime

import database

TIMEFRAME_OPTIONS: list[str] = ["15S", "1m", "5m", "15m", "30m"]

INTERVAL_URL_CODES: dict[str, str] = {
    "15S": "15S",
    "15s": "15S",
    "5S": "5S",
    "5s": "5S",
    "30S": "30S",
    "30s": "30S",
    "1m": "1",
    "3m": "3",
    "5m": "5",
    "15m": "15",
    "30m": "30",
    "1h": "60",
    "4h": "240",
    "1D": "D",
}

DEFAULT_TV_SYMBOLS: dict[str, str] = {
    "ES": "CME_MINI:ES1!",
    "MES": "CME_MINI:MES1!",
    "NQ": "CME_MINI:NQ1!",
    "MNQ": "CME_MINI:MNQ1!",
    "YM": "CBOT_MINI:YM1!",
    "MYM": "CBOT_MINI:MYM1!",
    "RTY": "CME_MINI:RTY1!",
    "GC": "COMEX:GC1!",
    "MGC": "COMEX:MGC1!",
    "CL": "NYMEX:CL1!",
    "MCL": "NYMEX:MCL1!",
    "GBPUSD": "OANDA:GBPUSD",
    "USDJPY": "OANDA:USDJPY",
    "EURUSD": "OANDA:EURUSD",
    "AUDUSD": "OANDA:AUDUSD",
    "USDCAD": "OANDA:USDCAD",
    "XAUUSD": "OANDA:XAUUSD",
}

_TV_SHARE_RE = re.compile(
    r"https?://(?:www\.)?tradingview\.com/x/([A-Za-z0-9]+)/?",
    re.IGNORECASE,
)
_TV_S3_RE = re.compile(
    r"https?://s3\.tradingview\.com/snapshots/[a-z0-9]/([A-Za-z0-9]+)\.png",
    re.IGNORECASE,
)
_OG_IMG_RE = re.compile(
    r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
    re.IGNORECASE,
)


def map_to_tv_symbol(symbol: str) -> str:
    clean = (symbol or "").strip().upper().lstrip("/")
    if not clean:
        return "CME_MINI:ES1!"
    if ":" in clean:
        return clean
    if clean in DEFAULT_TV_SYMBOLS:
        return DEFAULT_TV_SYMBOLS[clean]
    for root in sorted(DEFAULT_TV_SYMBOLS.keys(), key=len, reverse=True):
        if clean.startswith(root) and re.fullmatch(r"([12]!|[FGHJKMNQUVXZ]\d{1,4})", clean[len(root):]):
            prefix = DEFAULT_TV_SYMBOLS[root].split(":")[0]
            return f"{prefix}:{clean}"
    return clean


def interval_to_tv_code(tf: str) -> str:
    clean = (tf or "15S").strip()
    return INTERVAL_URL_CODES.get(clean, INTERVAL_URL_CODES.get(clean.upper(), "15S"))


def normalize_tv_layout_base(raw_layout_url: str) -> str:
    raw = (raw_layout_url or "").strip()
    if not raw:
        return "https://www.tradingview.com/chart/"
    if re.fullmatch(r"[A-Za-z0-9_-]{6,20}", raw):
        return f"https://www.tradingview.com/chart/{raw}/"
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme in ("http", "https") and "tradingview.com" in parsed.netloc.lower():
        path = parsed.path if parsed.path.endswith("/") else (parsed.path + "/")
        if "/chart/" in path:
            return f"{parsed.scheme}://{parsed.netloc}{path}"
    return "https://www.tradingview.com/chart/"


def build_live_tv_url(symbol: str, timeframe: str = "15S", layout_url: str = "") -> str:
    base = normalize_tv_layout_base(layout_url)
    tv_sym = map_to_tv_symbol(symbol)
    tv_int = interval_to_tv_code(timeframe)
    query = urllib.parse.urlencode({"symbol": tv_sym, "interval": tv_int})
    return f"{base}?{query}"


def extract_tv_snapshot_url(text: str) -> str | None:
    raw = (text or "").strip()
    if not raw:
        return None
    m_share = _TV_SHARE_RE.search(raw)
    if m_share:
        return f"https://www.tradingview.com/x/{m_share.group(1)}/"
    m_s3 = _TV_S3_RE.search(raw)
    if m_s3:
        return m_s3.group(0)
    return None


def download_tv_snapshot_png(url_text: str, linked_type: str = "trade") -> tuple[str | None, str, str]:
    """Download the raw lossless PNG from a TradingView Alt+S link straight to local disk."""
    cleaned = extract_tv_snapshot_url(url_text)
    if not cleaned:
        return None, "", "Not a valid TradingView snapshot link (expected https://www.tradingview.com/x/...)."

    share_url = cleaned
    candidate_png_urls: list[str] = []

    m_s3 = _TV_S3_RE.match(cleaned)
    m_share = _TV_SHARE_RE.match(cleaned)
    if m_s3:
        snap_id = m_s3.group(1)
        share_url = f"https://www.tradingview.com/x/{snap_id}/"
        candidate_png_urls.append(cleaned)
    elif m_share:
        snap_id = m_share.group(1)
        candidate_png_urls.append(f"https://s3.tradingview.com/snapshots/{snap_id[0].lower()}/{snap_id}.png")

    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15"
    }

    def _fetch_png_bytes(target_url: str) -> bytes | None:
        req = urllib.request.Request(target_url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = resp.read()
            if data and data[:8] == b"\x89PNG\r\n\x1a\n":
                return data
        return None

    png_bytes: bytes | None = None
    last_err = ""

    for png_url in candidate_png_urls:
        try:
            png_bytes = _fetch_png_bytes(png_url)
            if png_bytes:
                break
        except Exception as exc:
            last_err = str(exc)

    if png_bytes is None and m_share:
        try:
            req = urllib.request.Request(share_url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            m_og = _OG_IMG_RE.search(html)
            if m_og:
                png_bytes = _fetch_png_bytes(m_og.group(1))
        except Exception as exc:
            last_err = str(exc)

    if not png_bytes:
        return None, share_url, f"Could not download PNG from TradingView snapshot.\n{last_err or 'Check connection or link.'}"

    dest, rel_path = database.allocate_image_path(linked_type, ".png")
    dest.write_bytes(png_bytes)
    return rel_path, share_url, ""


def open_live_tv_chart(symbol: str, timeframe: str, date_time_str: str) -> tuple[str, str]:
    layout_url = database.get_setting("tv_layout_url", "")
    tf = (timeframe or "15S").strip()
    url = build_live_tv_url(symbol, tf, layout_url=layout_url)
    webbrowser.open(url)

    ts = (date_time_str or "").strip()[:16]
    is_seconds = interval_to_tv_code(tf).endswith("S")
    is_older = False
    try:
        dt = datetime.strptime(ts, "%Y-%m-%d %H:%M")
        is_older = (datetime.now() - dt).total_seconds() / 86400.0 > 3.5
    except Exception:
        pass

    if is_seconds and is_older:
        hint = (
            f"Opened {map_to_tv_symbol(symbol)} ({tf}) & copied {ts}. "
            "Older 15s trade: click Bar Replay (◁◁) → Select Date & paste (⌘V)."
        )
    else:
        hint = (
            f"Opened {map_to_tv_symbol(symbol)} ({tf}) & copied {ts}. "
            "Press Alt+G in TradingView and paste (⌘V) to jump to this bar."
        )
    return ts, hint
