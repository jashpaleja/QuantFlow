#!/usr/bin/env python3
"""
QuantPulse Static Market Data Builder (for GitHub Pages + GitHub Actions)
=========================================================================
Reads every ticker from `holding.txt`, downloads 10 years of real daily
Yahoo Finance historical closes via `yfinance`, and writes `market_data.json`
to the repository root so GitHub Pages serves 100% real market data with
zero synthetic prices and zero CORS proxy failures.
"""
import json
import math
import os
from datetime import datetime, timezone
import yfinance as yf

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOLDING_TXT_PATH = os.path.join(ROOT_DIR, "holding.txt")
OUTPUT_JSON_PATH = os.path.join(ROOT_DIR, "market_data.json")


def safe_float(val, default=None):
    """Converts value to float, returning default if None or NaN."""
    try:
        f = float(val)
        return default if math.isnan(f) else f
    except (TypeError, ValueError):
        return default


def read_holding_txt():
    """Parses holding.txt into a list of {ticker, asset_type, name} dicts."""
    items = []
    seen = set()
    if not os.path.exists(HOLDING_TXT_PATH):
        return items
    with open(HOLDING_TXT_PATH, "r", encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(",")]
            ticker = parts[0].upper()
            if not ticker or ticker in seen:
                continue
            seen.add(ticker)
            asset_type = parts[1] if len(parts) > 1 and parts[1] in ("ETF", "Stock") else "ETF"
            name = parts[2] if len(parts) > 2 and parts[2] else ticker
            items.append({"ticker": ticker, "asset_type": asset_type, "name": name})
    return items


def build_market_data():
    """Fetches real 10-year daily Yahoo Finance history for all tickers in holding.txt."""
    holdings = read_holding_txt()
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assets_out = {}
    prices_out = {}

    for item in holdings:
        ticker = item["ticker"]
        print(f"Fetching 10y daily Yahoo Finance data for {ticker}...")
        try:
            tk = yf.Ticker(ticker)
            hist = tk.history(period="10y", auto_adjust=False)
            if hist is None or hist.empty:
                print(f"  [WARN] No history returned for {ticker}")
                continue
            dates, prices, returns = [], [], []
            prev_adj = None
            for dt, row in hist.iterrows():
                close_px = safe_float(row.get("Close"))
                if close_px is None or close_px <= 0:
                    continue
                adj_px = safe_float(row.get("Adj Close"), close_px)
                ret = ((adj_px / prev_adj) - 1.0) if prev_adj else 0.0
                prev_adj = adj_px
                dates.append(dt.strftime("%Y-%m-%d"))
                prices.append(round(close_px, 2))
                returns.append(round(ret, 6))

            if len(prices) < 2:
                print(f"  [WARN] Insufficient rows for {ticker}")
                continue

            assets_out[ticker] = {
                "ticker": ticker,
                "name": item["name"],
                "asset_type": item["asset_type"],
                "latest_price": prices[-1],
                "last_sync_date": dates[-1],
                "total_rows": len(prices),
                "data_source": "Yahoo Finance (GitHub Actions)",
            }
            prices_out[ticker] = {
                "dates": dates,
                "prices": prices,
                "returns": returns,
            }
            print(f"  [OK] {ticker}: {len(prices)} days, latest close ${prices[-1]} ({dates[-1]})")
        except Exception as exc:
            print(f"  [ERROR] Failed to fetch {ticker}: {exc}")

    payload = {
        "generated_at_utc": now_iso,
        "source": "Yahoo Finance (yfinance)",
        "assets": assets_out,
        "prices": prices_out,
    }
    with open(OUTPUT_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))
    print(f"Wrote {OUTPUT_JSON_PATH} ({len(assets_out)} holdings).")


if __name__ == "__main__":
    build_market_data()
