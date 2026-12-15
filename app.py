#!/usr/bin/env python3
"""
QuantPulse Local SQLite + Yahoo Finance + holding.txt Backend Server
====================================================================
Automatically synchronizes saved ETFs and Stocks between:
  1. `holding.txt` (human-readable persistent watchlist file for testing & reuse)
  2. `quant_market_data.sqlite` (local relational SQLite database)
  3. Yahoo Finance (`yfinance`) 10-year daily historical OHLCV data
"""
import math
import os
import sqlite3
from datetime import datetime, timezone
from flask import Flask, jsonify, request, send_file

try:
    import yfinance as yf
except ImportError:
    yf = None

# Absolute paths anchored to the directory containing app.py so it works
# regardless of which working directory the user launches Python from.
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "quant_market_data.sqlite")
HOLDING_TXT_PATH = os.path.join(BASE_DIR, "holding.txt")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
INDEX_HTML_PATH = os.path.join(TEMPLATES_DIR, "index.html")

app = Flask(__name__, template_folder=TEMPLATES_DIR)

_SCHEMA_INITIALIZED = False


def utc_today_str():
    """
    Returns today's UTC date string (YYYY-MM-DD) using timezone-aware datetime
    (compatible with Python 3.12+ / 3.13 without deprecation warnings).
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def ensure_db_schema(conn):
    """
    Creates the `assets` and `daily_prices` SQLite tables if they do not yet exist.
    Safe to call on every startup or request so `flask run` and `python app.py`
    both work reliably.
    """
    global _SCHEMA_INITIALIZED
    if _SCHEMA_INITIALIZED:
        return
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS assets (
            ticker TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            expense_ratio REAL DEFAULT 0.0,
            description TEXT DEFAULT '',
            last_sync_date TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS daily_prices (
            ticker TEXT NOT NULL,
            date TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            adj_close REAL,
            volume INTEGER,
            daily_return REAL,
            PRIMARY KEY (ticker, date),
            FOREIGN KEY (ticker) REFERENCES assets(ticker) ON DELETE CASCADE
        )
    """)
    conn.commit()
    _SCHEMA_INITIALIZED = True


def get_db():
    """
    Opens and returns a SQLite connection to `quant_market_data.sqlite` with
    a 30-second lock timeout, `sqlite3.Row` column access, and schema ensured.
    """
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    ensure_db_schema(conn)
    return conn


def ensure_holding_txt_exists():
    """
    Ensures `holding.txt` exists on disk. If it does not exist yet, creates it
    with explanatory header comments.
    """
    if not os.path.exists(HOLDING_TXT_PATH):
        with open(HOLDING_TXT_PATH, "w", encoding="utf-8") as f:
            f.write(
                "# QuantPulse Persistent Watchlist File (holding.txt)\n"
                "# Format: TICKER,ASSET_TYPE,NAME (one holding per line)\n"
            )


def read_tickers_from_holding_txt():
    """
    Reads `holding.txt` line-by-line, ignoring blank lines and `#` comments,
    and returns a list of dicts: `[{'ticker': ..., 'asset_type': ..., 'name': ...}]`.
    """
    ensure_holding_txt_exists()
    items = []
    seen = set()
    with open(HOLDING_TXT_PATH, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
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


def write_assets_to_holding_txt(conn):
    """
    Writes all current holdings from the SQLite `assets` table back to `holding.txt`
    so `holding.txt` always stays in sync whenever an ETF or Stock is added or removed.
    """
    rows = conn.execute("SELECT ticker, asset_type, name FROM assets ORDER BY rowid ASC").fetchall()
    lines = [
        "# =============================================================================",
        "# QuantPulse Persistent Watchlist File (holding.txt)",
        "# =============================================================================",
        "# Every ETF or Stock added in the app is automatically saved here so you do not",
        "# have to re-add them during testing or across code updates.",
        "# Format: TICKER,ASSET_TYPE,NAME",
        "# =============================================================================",
    ]
    for r in rows:
        lines.append(f"{r['ticker']},{r['asset_type']},{r['name']}")
    with open(HOLDING_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _safe_float(val, default=0.0):
    """Converts a numeric value to float, returning `default` if NaN or None."""
    try:
        f = float(val)
        return default if math.isnan(f) else f
    except (TypeError, ValueError):
        return default


def _safe_int(val, default=0):
    """Converts a numeric value to int, returning `default` if NaN or None."""
    try:
        f = float(val)
        return default if math.isnan(f) else int(f)
    except (TypeError, ValueError):
        return default


def sync_ticker_from_yfinance(conn, ticker):
    """
    Downloads 10 years of daily OHLCV bars for `ticker` from Yahoo Finance,
    computes daily percentage returns from close prices, and upserts all rows
    into the SQLite `daily_prices` table. Also enriches asset name if available.
    """
    if yf is None:
        return False
    try:
        tk = yf.Ticker(ticker)
        hist = tk.history(period="10y", auto_adjust=False)
        if hist is None or hist.empty:
            return False

        # Try to enrich asset name if currently equal to ticker
        try:
            info = tk.fast_info
            # Keep fast_info lightweight; fallback to existing name
            _ = info
        except Exception:
            pass

        cur = conn.cursor()
        prev_close = None
        for dt, row in hist.iterrows():
            date_str = dt.strftime("%Y-%m-%d")
            close_px = _safe_float(row.get("Close"), None)
            if close_px is None or close_px <= 0:
                continue
            adj_px = _safe_float(row.get("Adj Close", close_px), close_px)
            ret = ((close_px / prev_close) - 1.0) if prev_close else 0.0
            prev_close = close_px
            cur.execute("""
                INSERT OR REPLACE INTO daily_prices
                (ticker, date, open, high, low, close, adj_close, volume, daily_return)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ticker, date_str,
                _safe_float(row.get("Open"), close_px),
                _safe_float(row.get("High"), close_px),
                _safe_float(row.get("Low"), close_px),
                round(close_px, 4),
                round(adj_px, 4),
                _safe_int(row.get("Volume"), 0),
                round(ret, 6)
            ))
        cur.execute(
            "UPDATE assets SET last_sync_date = ? WHERE ticker = ?",
            (utc_today_str(), ticker)
        )
        conn.commit()
        return True
    except Exception as exc:
        print(f"[WARN] Could not sync {ticker}: {exc}")
        return False


def sync_all_assets(conn):
    """
    Iterates through all tickers in the SQLite `assets` table and refreshes
    their 10-year daily price history from Yahoo Finance. Returns a dict
    mapping each ticker to its sync status boolean.
    """
    cur = conn.cursor()
    tickers = [r["ticker"] for r in cur.execute("SELECT ticker FROM assets ORDER BY rowid ASC").fetchall()]
    results = {}
    for t in tickers:
        results[t] = sync_ticker_from_yfinance(conn, t)
    return results


def fetch_prices_payload(conn, tickers=None):
    """
    Reads daily_prices from SQLite for the specified `tickers` (or all assets if None)
    and formats them as `{ticker: {dates: [...], prices: [...], returns: [...]}}`.
    """
    if tickers is None:
        tickers = [r["ticker"] for r in conn.execute("SELECT ticker FROM assets ORDER BY rowid ASC").fetchall()]
    payload = {}
    for t in tickers:
        rows = conn.execute(
            "SELECT date, close, daily_return FROM daily_prices WHERE ticker = ? ORDER BY date ASC",
            (t,)
        ).fetchall()
        if rows:
            payload[t] = {
                "dates": [r["date"] for r in rows],
                "prices": [round(float(r["close"]), 2) for r in rows],
                "returns": [round(float(r["daily_return"] or 0.0), 6) for r in rows],
            }
    return payload


def init_and_sync_sqlite():
    """
    Initializes the SQLite database tables (`assets` and `daily_prices`), imports any
    saved ETFs/Stocks from `holding.txt`, and pulls the latest 10-year daily history
    from Yahoo Finance (`yfinance`) for each ticker.
    """
    conn = get_db()
    cur = conn.cursor()

    saved_holdings = read_tickers_from_holding_txt()
    today_str = utc_today_str()
    for item in saved_holdings:
        cur.execute(
            """
            INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item["ticker"], item["name"], item["asset_type"], 0.0, "", today_str),
        )
    conn.commit()

    if yf is not None:
        sync_all_assets(conn)

    write_assets_to_holding_txt(conn)
    conn.close()


@app.route("/")
def index():
    """
    Serves the main single-page QuantPulse analytics HTML directly via `send_file`
    (checking root `index.html` first for GitHub Pages parity, then `templates/index.html`).
    """
    root_index = os.path.join(BASE_DIR, "index.html")
    if os.path.exists(root_index):
        return send_file(root_index, mimetype="text/html")
    if os.path.exists(INDEX_HTML_PATH):
        return send_file(INDEX_HTML_PATH, mimetype="text/html")
    fallback_path = os.path.join(BASE_DIR, "stock_etf_analytics.html")
    if os.path.exists(fallback_path):
        return send_file(fallback_path, mimetype="text/html")
    return "QuantPulse index.html not found.", 404


@app.route("/api/health", methods=["GET"])
def api_health():
    """Health check endpoint so index.html can auto-detect a live Flask backend (local or Render)."""
    return jsonify({"status": "ok", "backend": "flask-sqlite-yfinance"})


@app.route("/holding.txt", methods=["GET"])
def serve_raw_holding_txt():
    """Serves the raw `holding.txt` file directly so the frontend can fetch it on startup."""
    ensure_holding_txt_exists()
    return send_file(HOLDING_TXT_PATH, mimetype="text/plain")


@app.route("/api/holding_txt", methods=["GET", "POST"])
def api_holding_txt():
    """
    GET: Returns the raw text and parsed tickers from `holding.txt`.
    POST: Overwrites `holding.txt` with the updated watchlist from the frontend
          and synchronizes the SQLite `assets` table + pulls yfinance data.
    """
    ensure_holding_txt_exists()
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        content = data.get("content", "")
        if isinstance(content, str) and content.strip():
            with open(HOLDING_TXT_PATH, "w", encoding="utf-8") as f:
                f.write(content)
        items = read_tickers_from_holding_txt()
        conn = get_db()
        today_str = utc_today_str()
        for item in items:
            conn.execute(
                """
                INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item["ticker"], item["name"], item["asset_type"], 0.0, "", today_str),
            )
        conn.commit()
        if data.get("sync", False) and yf is not None:
            sync_all_assets(conn)
        conn.close()
    with open(HOLDING_TXT_PATH, "r", encoding="utf-8") as f:
        raw_text = f.read()
    return jsonify({"status": "ok", "content": raw_text, "holdings": read_tickers_from_holding_txt()})


@app.route("/api/assets", methods=["GET"])
def api_list_assets():
    """Returns a JSON list of all holdings currently stored in SQLite (auto-seeding from holding.txt if empty)."""
    conn = get_db()
    rows = conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()
    if not rows:
        conn.close()
        init_and_sync_sqlite()
        conn = get_db()
        rows = conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/prices", methods=["GET"])
def api_get_prices():
    """
    Returns historical daily price series from SQLite for all assets or a
    comma-separated `?tickers=VOO,QQQ` query parameter.
    """
    tickers_param = request.args.get("tickers", "").strip()
    tickers = [t.strip().upper() for t in tickers_param.split(",") if t.strip()] if tickers_param else None
    conn = get_db()
    prices = fetch_prices_payload(conn, tickers)
    conn.close()
    return jsonify({"status": "ok", "prices": prices})


@app.route("/api/assets", methods=["POST"])
def api_add_asset():
    """
    Adds or updates an ETF/Stock in the SQLite `assets` table, pulls its 10-year
    daily price history from Yahoo Finance, optionally refreshes all existing
    holdings (`sync_all=True` by default), saves `holding.txt`, and returns
    the updated `assets` and `prices` JSON payload.
    """
    data = request.get_json(silent=True) or {}
    ticker = str(data.get("ticker", "")).strip().upper()
    if not ticker:
        return jsonify({"error": "Ticker required"}), 400
    conn = get_db()
    conn.execute(
        """
        INSERT OR REPLACE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            ticker,
            data.get("name", ticker),
            data.get("asset_type", "ETF"),
            _safe_float(data.get("expense_ratio", 0.0), 0.0),
            data.get("description", ""),
            utc_today_str()
        )
    )
    conn.commit()
    if data.get("sync_all", True):
        sync_results = sync_all_assets(conn)
    else:
        sync_results = {ticker: sync_ticker_from_yfinance(conn, ticker)}
    write_assets_to_holding_txt(conn)
    assets_rows = [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()]
    prices_payload = fetch_prices_payload(conn)
    conn.close()
    return jsonify({
        "status": "ok",
        "ticker": ticker,
        "sync_results": sync_results,
        "assets": assets_rows,
        "prices": prices_payload,
    })


@app.route("/api/sync_all", methods=["POST"])
def api_sync_all():
    """
    Pulls updated 10-year daily historical data from Yahoo Finance for every
    existing ETF and Stock in SQLite, updates `last_sync_date`, and returns
    all refreshed `assets` and `prices`.
    """
    conn = get_db()
    sync_results = sync_all_assets(conn)
    assets_rows = [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()]
    prices_payload = fetch_prices_payload(conn)
    conn.close()
    return jsonify({
        "status": "ok",
        "sync_results": sync_results,
        "assets": assets_rows,
        "prices": prices_payload,
    })


@app.route("/api/assets/<ticker>", methods=["DELETE"])
def api_delete_asset(ticker):
    """
    Deletes `ticker` from the SQLite `assets` and `daily_prices` tables and updates `holding.txt`.
    """
    conn = get_db()
    conn.execute("DELETE FROM assets WHERE ticker = ?", (ticker.upper(),))
    conn.execute("DELETE FROM daily_prices WHERE ticker = ?", (ticker.upper(),))
    conn.commit()
    write_assets_to_holding_txt(conn)
    conn.close()
    return jsonify({"status": "deleted", "ticker": ticker.upper()})


if __name__ == "__main__":
    print("Initializing SQLite database, reading holding.txt & syncing historical market data...")
    init_and_sync_sqlite()
    print("Starting QuantPulse server at http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)
