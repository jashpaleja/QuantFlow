#!/usr/bin/env python3
"""
QuantPulse Local Investment & Market Analytics App
==================================================
A 100% local Python + Flask + SQLite + Yahoo Finance (`yfinance`) web app.
All market data, watchlist tickers, and buy/sell trade logs stay on your machine:
  - `quant_market_data.sqlite` : Local SQLite database (`assets`, `daily_prices`, `transactions`)
  - `holding.txt`              : Persistent watchlist file (TICKER,ASSET_TYPE,NAME)
  - `transactions.csv`         : Persistent human-readable buy/sell trade ledger
"""
import csv
import math
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from flask import Flask, jsonify, request, send_file

try:
    import yfinance as yf
except ImportError:
    yf = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "quant_market_data.sqlite")
HOLDING_TXT_PATH = os.path.join(BASE_DIR, "holding.txt")
TRANSACTIONS_CSV_PATH = os.path.join(BASE_DIR, "transactions.csv")
INDEX_HTML_PATH = os.path.join(BASE_DIR, "index.html")

app = Flask(__name__)
_SCHEMA_INITIALIZED = False
_SYNC_LOCK = threading.Lock()
_SCHEDULER_STARTED = False
DAILY_SYNC_INTERVAL_HOURS = 24
WEEKLY_OVERWRITE_INTERVAL_DAYS = 7


def utc_today_str():
    """Returns today's UTC date string (YYYY-MM-DD), compatible with Python 3.12+/3.13."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _safe_float(val, default=0.0):
    """Converts value to float, returning `default` if None or NaN."""
    try:
        f = float(val)
        return default if math.isnan(f) else f
    except (TypeError, ValueError):
        return default


def _safe_int(val, default=0):
    """Converts value to int, returning `default` if None or NaN."""
    try:
        f = float(val)
        return default if math.isnan(f) else int(f)
    except (TypeError, ValueError):
        return default


def ensure_db_schema(conn):
    """Creates SQLite tables (`assets`, `daily_prices`, `transactions`) if they don't exist."""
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
    cur.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trade_date TEXT NOT NULL,
            ticker TEXT NOT NULL,
            action TEXT NOT NULL,
            shares REAL NOT NULL,
            price_per_share REAL NOT NULL,
            fees REAL DEFAULT 0.0,
            notes TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS sync_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
    """)
    conn.commit()
    _SCHEMA_INITIALIZED = True


def get_db():
    """Opens a SQLite connection to `quant_market_data.sqlite` with schema initialized."""
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    ensure_db_schema(conn)
    return conn


def ensure_holding_txt_exists():
    """Creates `holding.txt` if missing."""
    if not os.path.exists(HOLDING_TXT_PATH):
        with open(HOLDING_TXT_PATH, "w", encoding="utf-8") as f:
            f.write(
                "# QuantPulse Persistent Watchlist File (holding.txt)\n"
                "# Format: TICKER,ASSET_TYPE,NAME\n"
            )


def read_tickers_from_holding_txt():
    """Parses `holding.txt` into a list of `{ticker, asset_type, name}` dicts."""
    ensure_holding_txt_exists()
    items, seen = [], set()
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
    """Mirrors the SQLite `assets` table back to `holding.txt`."""
    rows = conn.execute("SELECT ticker, asset_type, name FROM assets ORDER BY rowid ASC").fetchall()
    lines = [
        "# QuantPulse Persistent Watchlist File (holding.txt)",
        "# Format: TICKER,ASSET_TYPE,NAME",
    ]
    for r in rows:
        lines.append(f"{r['ticker']},{r['asset_type']},{r['name']}")
    with open(HOLDING_TXT_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def write_transactions_to_csv(conn):
    """Mirrors the SQLite `transactions` table to `transactions.csv` for easy backup/Excel use."""
    rows = conn.execute(
        "SELECT id, trade_date, ticker, action, shares, price_per_share, fees, notes FROM transactions ORDER BY trade_date ASC, id ASC"
    ).fetchall()
    with open(TRANSACTIONS_CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "trade_date", "ticker", "action", "shares", "price_per_share", "fees", "notes"])
        for r in rows:
            writer.writerow([r["id"], r["trade_date"], r["ticker"], r["action"], r["shares"], r["price_per_share"], r["fees"], r["notes"]])


def import_transactions_from_csv_if_empty(conn):
    """Imports existing `transactions.csv` rows into SQLite if the `transactions` table is empty."""
    count = conn.execute("SELECT COUNT(*) AS c FROM transactions").fetchone()["c"]
    if count > 0 or not os.path.exists(TRANSACTIONS_CSV_PATH):
        return
    with open(TRANSACTIONS_CSV_PATH, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            t_date = (row.get("trade_date") or "").strip()
            ticker = (row.get("ticker") or "").strip().upper()
            action = (row.get("action") or "BUY").strip().upper()
            shares = _safe_float(row.get("shares"), 0.0)
            price = _safe_float(row.get("price_per_share"), 0.0)
            fees = _safe_float(row.get("fees"), 0.0)
            notes = (row.get("notes") or "").strip()
            if t_date and ticker and shares > 0 and price >= 0:
                conn.execute(
                    """
                    INSERT INTO transactions (trade_date, ticker, action, shares, price_per_share, fees, notes, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (t_date, ticker, action, shares, price, fees, notes, datetime.now(timezone.utc).isoformat()),
                )
    conn.commit()


def get_sync_meta(conn, key):
    """Reads a timestamp or value from the `sync_meta` table."""
    row = conn.execute("SELECT value FROM sync_meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_sync_meta(conn, key, value):
    """Upserts a key/value entry into `sync_meta`."""
    conn.execute("INSERT OR REPLACE INTO sync_meta (key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def _parse_iso_utc(ts_str):
    """Parses an ISO-8601 UTC timestamp string safely, returning None on failure."""
    if not ts_str:
        return None
    try:
        dt = datetime.fromisoformat(ts_str)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def is_weekly_overwrite_due(conn):
    """Returns True if >= 7 days have elapsed since the last full 10-year overwrite."""
    last_dt = _parse_iso_utc(get_sync_meta(conn, "last_weekly_overwrite_at"))
    if last_dt is None:
        return True
    return (datetime.now(timezone.utc) - last_dt) >= timedelta(days=WEEKLY_OVERWRITE_INTERVAL_DAYS)


def sync_ticker_from_yfinance(conn, ticker, monthly_overwrite=False):
    """
    Pulls real daily OHLCV bars for `ticker` from Yahoo Finance (`yfinance`) and
    upserts (`INSERT OR REPLACE`) into SQLite:
      - Uses `period="10y"` once for brand-new tickers with no history yet.
      - Uses `period="1mo"` during the weekly overwrite (or manual Sync All) to overwrite
        the last 1 month of data for any revised closes/adjustments.
      - Uses `period="14d"` on routine launch / 24-hour syncs.
    """
    if yf is None:
        return False
    try:
        existing_rows = conn.execute("SELECT COUNT(*) AS c FROM daily_prices WHERE ticker = ?", (ticker,)).fetchone()["c"]
        if existing_rows < 30:
            pull_period = "10y"
        elif monthly_overwrite:
            pull_period = "1mo"
        else:
            pull_period = "14d"
        tk = yf.Ticker(ticker)
        hist = tk.history(period=pull_period, auto_adjust=False)
        if hist is None or hist.empty:
            return False
        cur = conn.cursor()
        first_date = hist.index[0].strftime("%Y-%m-%d")
        prev_row = cur.execute(
            "SELECT adj_close FROM daily_prices WHERE ticker = ? AND date < ? ORDER BY date DESC LIMIT 1",
            (ticker, first_date),
        ).fetchone()
        prev_adj = float(prev_row["adj_close"]) if (prev_row and prev_row["adj_close"]) else None
        for dt, row in hist.iterrows():
            date_str = dt.strftime("%Y-%m-%d")
            close_px = _safe_float(row.get("Close"), None)
            if close_px is None or close_px <= 0:
                continue
            adj_px = _safe_float(row.get("Adj Close", close_px), close_px)
            ret = ((adj_px / prev_adj) - 1.0) if prev_adj else 0.0
            prev_adj = adj_px
            cur.execute("""
                INSERT OR REPLACE INTO daily_prices
                (ticker, date, open, high, low, close, adj_close, volume, daily_return)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ticker, date_str,
                round(_safe_float(row.get("Open"), close_px), 4),
                round(_safe_float(row.get("High"), close_px), 4),
                round(_safe_float(row.get("Low"), close_px), 4),
                round(close_px, 4),
                round(adj_px, 4),
                _safe_int(row.get("Volume"), 0),
                round(ret, 6),
            ))
        cur.execute("UPDATE assets SET last_sync_date = ? WHERE ticker = ?", (utc_today_str(), ticker))
        conn.commit()
        return True
    except Exception as exc:
        print(f"[WARN] Could not sync {ticker}: {exc}")
        return False


def sync_all_assets(conn, monthly_overwrite=None):
    """
    Refreshes Yahoo Finance history for all tickers in SQLite under `_SYNC_LOCK`.
    Automatically overwrites the last 1 month (`1mo`) at least once every 7 days
    (or when `monthly_overwrite=True`), and otherwise refreshes the recent 14-day window.
    """
    with _SYNC_LOCK:
        do_monthly = is_weekly_overwrite_due(conn) if monthly_overwrite is None else bool(monthly_overwrite)
        tickers = [r["ticker"] for r in conn.execute("SELECT ticker FROM assets ORDER BY rowid ASC").fetchall()]
        results = {t: sync_ticker_from_yfinance(conn, t, monthly_overwrite=do_monthly) for t in tickers}
        now_iso = datetime.now(timezone.utc).isoformat()
        set_sync_meta(conn, "last_daily_sync_at", now_iso)
        if do_monthly:
            set_sync_meta(conn, "last_weekly_overwrite_at", now_iso)
            print(f"[SYNC] Completed weekly 1-month overwrite for {len(tickers)} holding(s).")
        else:
            print(f"[SYNC] Completed daily 14-day overwrite refresh for {len(tickers)} holding(s).")
        return results


def start_background_sync_scheduler():
    """
    Starts a daemon background thread that checks every hour whether >= 24 hours
    have elapsed since the last sync (or >= 7 days since the last full 10y overwrite),
    and pulls updated Yahoo Finance data automatically while the app remains running.
    """
    global _SCHEDULER_STARTED
    if _SCHEDULER_STARTED:
        return
    _SCHEDULER_STARTED = True

    def _loop():
        while True:
            time.sleep(3600)
            try:
                conn = get_db()
                last_daily = _parse_iso_utc(get_sync_meta(conn, "last_daily_sync_at"))
                daily_due = last_daily is None or (datetime.now(timezone.utc) - last_daily) >= timedelta(hours=DAILY_SYNC_INTERVAL_HOURS)
                weekly_due = is_weekly_overwrite_due(conn)
                if daily_due or weekly_due:
                    sync_all_assets(conn, monthly_overwrite=weekly_due)
                conn.close()
            except Exception as exc:
                print(f"[WARN] Background auto-sync check failed: {exc}")

    t = threading.Thread(target=_loop, name="quantpulse-auto-sync", daemon=True)
    t.start()


def fetch_prices_payload(conn, tickers=None):
    """Returns `{ticker: {dates, prices, returns}}` from SQLite `daily_prices`."""
    if tickers is None:
        tickers = [r["ticker"] for r in conn.execute("SELECT ticker FROM assets ORDER BY rowid ASC").fetchall()]
    payload = {}
    for t in tickers:
        rows = conn.execute(
            "SELECT date, close, daily_return FROM daily_prices WHERE ticker = ? ORDER BY date ASC",
            (t,),
        ).fetchall()
        if rows:
            payload[t] = {
                "dates": [r["date"] for r in rows],
                "prices": [round(float(r["close"]), 2) for r in rows],
                "returns": [round(float(r["daily_return"] or 0.0), 6) for r in rows],
            }
    return payload


def init_and_sync_sqlite():
    """Initializes SQLite tables, imports `holding.txt` & `transactions.csv`, and syncs Yahoo Finance."""
    conn = get_db()
    today_str = utc_today_str()
    for item in read_tickers_from_holding_txt():
        conn.execute(
            """
            INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (item["ticker"], item["name"], item["asset_type"], 0.0, "", today_str),
        )
    conn.commit()
    import_transactions_from_csv_if_empty(conn)

    # Ensure every ticker referenced in transactions also exists in assets
    tx_tickers = [r["ticker"] for r in conn.execute("SELECT DISTINCT ticker FROM transactions").fetchall()]
    for t in tx_tickers:
        conn.execute(
            """
            INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (t, t, "Stock", 0.0, "", today_str),
        )
    conn.commit()

    if yf is not None:
        sync_all_assets(conn)
    write_assets_to_holding_txt(conn)
    write_transactions_to_csv(conn)
    conn.close()


@app.route("/")
def index():
    """Serves the local QuantPulse dashboard HTML directly."""
    if os.path.exists(INDEX_HTML_PATH):
        return send_file(INDEX_HTML_PATH, mimetype="text/html")
    return "index.html not found.", 404


@app.route("/api/health", methods=["GET"])
def api_health():
    """Health check confirming the local Flask + SQLite + yfinance server is running."""
    return jsonify({"status": "ok", "backend": "local-flask-sqlite-yfinance"})


@app.route("/api/bootstrap", methods=["GET"])
def api_bootstrap():
    """Returns all assets, daily_prices, and logged transactions in one fast call."""
    conn = get_db()
    assets_rows = [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()]
    tx_rows = [dict(r) for r in conn.execute("SELECT * FROM transactions ORDER BY trade_date DESC, id DESC").fetchall()]
    prices = fetch_prices_payload(conn)
    last_daily_sync = get_sync_meta(conn, "last_daily_sync_at")
    last_weekly_overwrite = get_sync_meta(conn, "last_weekly_overwrite_at")
    conn.close()
    return jsonify({
        "status": "ok",
        "assets": assets_rows,
        "prices": prices,
        "transactions": tx_rows,
        "sync_info": {
            "last_daily_sync_at": last_daily_sync,
            "last_weekly_overwrite_at": last_weekly_overwrite,
        },
    })


@app.route("/api/assets", methods=["POST"])
def api_add_asset():
    """Adds/updates an ETF or Stock, syncs all holdings via yfinance, updates holding.txt, and returns full state."""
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
            utc_today_str(),
        ),
    )
    conn.commit()
    if data.get("sync_all", True):
        sync_results = sync_all_assets(conn)
    else:
        sync_results = {ticker: sync_ticker_from_yfinance(conn, ticker)}
    write_assets_to_holding_txt(conn)
    assets_rows = [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()]
    prices = fetch_prices_payload(conn)
    conn.close()
    return jsonify({"status": "ok", "ticker": ticker, "sync_results": sync_results, "assets": assets_rows, "prices": prices})


@app.route("/api/assets/<ticker>", methods=["DELETE"])
def api_delete_asset(ticker):
    """Deletes a ticker from SQLite `assets` and `daily_prices` and updates `holding.txt`."""
    t = ticker.upper()
    conn = get_db()
    conn.execute("DELETE FROM assets WHERE ticker = ?", (t,))
    conn.execute("DELETE FROM daily_prices WHERE ticker = ?", (t,))
    conn.commit()
    write_assets_to_holding_txt(conn)
    conn.close()
    return jsonify({"status": "deleted", "ticker": t})


@app.route("/api/sync_all", methods=["POST"])
def api_sync_all():
    """Forces a full 10-year Yahoo Finance overwrite for all holdings and returns updated state."""
    conn = get_db()
    sync_results = sync_all_assets(conn, monthly_overwrite=True)
    assets_rows = [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()]
    prices = fetch_prices_payload(conn)
    conn.close()
    return jsonify({"status": "ok", "sync_results": sync_results, "assets": assets_rows, "prices": prices})


@app.route("/api/transactions", methods=["GET", "POST"])
def api_transactions():
    """
    GET : Returns all logged buy/sell/DRIP transactions ordered newest-first.
    POST: Logs a new trade, auto-adds & syncs the ticker if new, writes `transactions.csv`,
          and returns updated transactions, assets, and prices.
    """
    conn = get_db()
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        trade_date = str(data.get("trade_date", "")).strip()
        ticker = str(data.get("ticker", "")).strip().upper()
        action = str(data.get("action", "BUY")).strip().upper()
        shares = _safe_float(data.get("shares"), 0.0)
        price_per_share = _safe_float(data.get("price_per_share"), -1.0)
        fees = _safe_float(data.get("fees"), 0.0)
        notes = str(data.get("notes", "")).strip()

        if not trade_date or not ticker or shares <= 0 or price_per_share < 0:
            conn.close()
            return jsonify({"error": "Valid trade_date, ticker, shares (>0), and price_per_share (>=0) are required."}), 400
        if action not in ("BUY", "SELL", "DRIP"):
            action = "BUY"

        conn.execute(
            """
            INSERT INTO transactions (trade_date, ticker, action, shares, price_per_share, fees, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (trade_date, ticker, action, shares, price_per_share, fees, notes, datetime.now(timezone.utc).isoformat()),
        )
        # Ensure ticker is tracked in assets and synced from Yahoo Finance
        exists = conn.execute("SELECT ticker FROM assets WHERE ticker = ?", (ticker,)).fetchone()
        if not exists:
            asset_type = data.get("asset_type", "ETF" if ticker in ("VOO", "SPY", "QQQ", "SCHB", "SCHD", "VTI", "VXUS", "TLT", "GLD") else "Stock")
            conn.execute(
                """
                INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ticker, data.get("name", ticker), asset_type, 0.0, "", utc_today_str()),
            )
            conn.commit()
            sync_ticker_from_yfinance(conn, ticker)
            write_assets_to_holding_txt(conn)
        else:
            conn.commit()

        write_transactions_to_csv(conn)
        assets_rows = [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()]
        tx_rows = [dict(r) for r in conn.execute("SELECT * FROM transactions ORDER BY trade_date DESC, id DESC").fetchall()]
        prices = fetch_prices_payload(conn)
        conn.close()
        return jsonify({"status": "ok", "transactions": tx_rows, "assets": assets_rows, "prices": prices})

    tx_rows = [dict(r) for r in conn.execute("SELECT * FROM transactions ORDER BY trade_date DESC, id DESC").fetchall()]
    conn.close()
    return jsonify({"status": "ok", "transactions": tx_rows})


@app.route("/api/transactions/<int:tx_id>", methods=["PUT", "DELETE"])
def api_modify_transaction(tx_id):
    """Updates (PUT) or deletes (DELETE) a logged transaction by ID and syncs `transactions.csv`."""
    conn = get_db()
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        trade_date = str(data.get("trade_date", "")).strip()
        ticker = str(data.get("ticker", "")).strip().upper()
        action = str(data.get("action", "BUY")).strip().upper()
        shares = _safe_float(data.get("shares"), 0.0)
        price_per_share = _safe_float(data.get("price_per_share"), -1.0)
        fees = _safe_float(data.get("fees"), 0.0)
        notes = str(data.get("notes", "")).strip()

        if not trade_date or not ticker or shares <= 0 or price_per_share < 0:
            conn.close()
            return jsonify({"error": "Valid trade_date, ticker, shares (>0), and price_per_share (>=0) are required."}), 400
        if action not in ("BUY", "SELL", "DRIP"):
            action = "BUY"

        conn.execute(
            """
            UPDATE transactions
            SET trade_date = ?, ticker = ?, action = ?, shares = ?, price_per_share = ?, fees = ?, notes = ?
            WHERE id = ?
            """,
            (trade_date, ticker, action, shares, price_per_share, fees, notes, tx_id),
        )
        exists = conn.execute("SELECT ticker FROM assets WHERE ticker = ?", (ticker,)).fetchone()
        if not exists:
            asset_type = data.get("asset_type", "ETF" if ticker in ("VOO", "SPY", "QQQ", "SCHB", "SCHD", "VTI", "VXUS", "TLT", "GLD") else "Stock")
            conn.execute(
                """
                INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (ticker, data.get("name", ticker), asset_type, 0.0, "", utc_today_str()),
            )
            conn.commit()
            sync_ticker_from_yfinance(conn, ticker)
            write_assets_to_holding_txt(conn)
        else:
            conn.commit()

        write_transactions_to_csv(conn)
        assets_rows = [dict(r) for r in conn.execute("SELECT * FROM assets ORDER BY rowid ASC").fetchall()]
        tx_rows = [dict(r) for r in conn.execute("SELECT * FROM transactions ORDER BY trade_date DESC, id DESC").fetchall()]
        prices = fetch_prices_payload(conn)
        conn.close()
        return jsonify({"status": "updated", "id": tx_id, "transactions": tx_rows, "assets": assets_rows, "prices": prices})

    conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
    conn.commit()
    write_transactions_to_csv(conn)
    tx_rows = [dict(r) for r in conn.execute("SELECT * FROM transactions ORDER BY trade_date DESC, id DESC").fetchall()]
    conn.close()
    return jsonify({"status": "deleted", "id": tx_id, "transactions": tx_rows})


@app.route("/api/holding_txt", methods=["GET", "POST"])
def api_holding_txt():
    """Reads or updates `holding.txt` on disk and syncs SQLite."""
    ensure_holding_txt_exists()
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        content = data.get("content", "")
        if isinstance(content, str) and content.strip():
            with open(HOLDING_TXT_PATH, "w", encoding="utf-8") as f:
                f.write(content)
        conn = get_db()
        today_str = utc_today_str()
        for item in read_tickers_from_holding_txt():
            conn.execute(
                """
                INSERT OR IGNORE INTO assets (ticker, name, asset_type, expense_ratio, description, last_sync_date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (item["ticker"], item["name"], item["asset_type"], 0.0, "", today_str),
            )
        conn.commit()
        if data.get("sync", False):
            sync_all_assets(conn)
        conn.close()
    with open(HOLDING_TXT_PATH, "r", encoding="utf-8") as f:
        raw_text = f.read()
    return jsonify({"status": "ok", "content": raw_text})


if __name__ == "__main__":
    print("Initializing local SQLite database, reading holding.txt & transactions.csv, and syncing Yahoo Finance...")
    init_and_sync_sqlite()
    start_background_sync_scheduler()
    print("QuantPulse Local App running at http://127.0.0.1:5000 (auto-syncs every 24h; 1-month overwrite every 7 days)")
    app.run(host="127.0.0.1", port=5000, debug=False)
