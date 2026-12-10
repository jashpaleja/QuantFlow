#!/usr/bin/env python3
"""
QuantPulse Local SQLite + Yahoo Finance + holding.txt Backend Server
====================================================================
Automatically synchronizes saved ETFs and Stocks between:
  1. `holding.txt` (human-readable persistent watchlist file for testing & reuse)
  2. `quant_market_data.sqlite` (local relational SQLite database)
  3. Yahoo Finance (`yfinance`) 10-year daily historical OHLCV data
"""
import os
import sqlite3
from datetime import datetime
from flask import Flask, jsonify, request, render_template, send_file

try:
    import yfinance as yf
except ImportError:
    yf = None

# File paths for the SQLite database and the persistent holding.txt file
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "quant_market_data.sqlite")
HOLDING_TXT_PATH = os.path.join(BASE_DIR, "holding.txt")

app = Flask(__name__)


def get_db():
    """
    Opens and returns a connection to the local SQLite database (`quant_market_data.sqlite`)
    configured with `sqlite3.Row` so columns can be accessed by name.
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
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


def init_and_sync_sqlite():
    """
    Initializes the SQLite database tables (`assets` and `daily_prices`), imports any
    saved ETFs/Stocks from `holding.txt`, and pulls the latest 10-year daily history
    from Yahoo Finance (`yfinance`) for each ticker.
    """
    conn = get_db()
    cur = conn.cursor()

    # Create the metadata table for tracked ETFs and Stocks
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

    # Create the historical daily price table (OHLCV + daily return)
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

    # Load any tickers saved in holding.txt into the SQLite assets table
    saved_holdings = read_tickers_from_holding_txt()
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    for item in saved_holdings:
        cur.execute(
            """
            INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item["ticker"], item["name"], item["asset_type"], 0.0, "", today_str),
        )
    conn.commit()

    # Sync historical daily prices from Yahoo Finance if yfinance is installed
    if yf is not None:
        cur.execute("SELECT ticker FROM assets")
        tickers = [r["ticker"] for r in cur.fetchall()]
        for t in tickers:
            sync_ticker_from_yfinance(conn, t)

    # Ensure holding.txt reflects the full current SQLite watchlist
    write_assets_to_holding_txt(conn)
    conn.close()


def sync_ticker_from_yfinance(conn, ticker):
    """
    Downloads 10 years of daily OHLCV bars for `ticker` from Yahoo Finance,
    computes daily percentage returns from split-adjusted close prices, and
    upserts all rows into the SQLite `daily_prices` table.
    """
    if yf is None:
        return
    try:
        tk = yf.Ticker(ticker)
        hist = tk.history(period="10y", auto_adjust=False)
        if hist is None or hist.empty:
            return
        cur = conn.cursor()
        prev_close = None
        for dt, row in hist.iterrows():
            date_str = dt.strftime("%Y-%m-%d")
            close_px = float(row["Close"])
            adj_px = float(row.get("Adj Close", close_px))
            ret = ((close_px / prev_close) - 1.0) if prev_close else 0.0
            prev_close = close_px
            cur.execute("""
                INSERT OR REPLACE INTO daily_prices
                (ticker, date, open, high, low, close, adj_close, volume, daily_return)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ticker, date_str,
                float(row["Open"]), float(row["High"]), float(row["Low"]),
                close_px, adj_px, int(row["Volume"]), ret
            ))
        cur.execute(
            "UPDATE assets SET last_sync_date = ? WHERE ticker = ?",
            (datetime.utcnow().strftime("%Y-%m-%d"), ticker)
        )
        conn.commit()
    except Exception as exc:
        print(f"[WARN] Could not sync {ticker}: {exc}")


@app.route("/")
def index():
    """Serves the main single-page QuantPulse analytics interface."""
    return render_template("index.html")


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
          and synchronizes the SQLite `assets` table.
    """
    ensure_holding_txt_exists()
    if request.method == "POST":
        data = request.get_json(force=True) or {}
        content = data.get("content", "")
        if content:
            with open(HOLDING_TXT_PATH, "w", encoding="utf-8") as f:
                f.write(content)
        items = read_tickers_from_holding_txt()
        conn = get_db()
        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        for item in items:
            conn.execute(
                """
                INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item["ticker"], item["name"], item["asset_type"], 0.0, "", today_str),
            )
        conn.commit()
        conn.close()
    with open(HOLDING_TXT_PATH, "r", encoding="utf-8") as f:
        raw_text = f.read()
    return jsonify({"status": "ok", "content": raw_text, "holdings": read_tickers_from_holding_txt()})


@app.route("/api/assets", methods=["GET"])
def api_list_assets():
    """Returns a JSON list of all holdings currently stored in the SQLite `assets` table."""
    conn = get_db()
    rows = conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/assets", methods=["POST"])
def api_add_asset():
    """
    Adds or updates an ETF/Stock in the SQLite `assets` table, pulls its 10-year
    daily price history from Yahoo Finance, and saves the updated list to `holding.txt`.
    """
    data = request.get_json(force=True)
    ticker = data.get("ticker", "").strip().upper()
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
            float(data.get("expense_ratio", 0.0)),
            data.get("description", ""),
            datetime.utcnow().strftime("%Y-%m-%d")
        )
    )
    conn.commit()
    sync_ticker_from_yfinance(conn, ticker)
    write_assets_to_holding_txt(conn)
    conn.close()
    return jsonify({"status": "ok", "ticker": ticker})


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
