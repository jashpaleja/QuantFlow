# QuantPulse — Local Python Investment & Market Analytics

A 100% local Python + Flask + SQLite + Yahoo Finance (`yfinance`) dashboard. Everything stays on your computer—no cloud hosting, no API keys, and no synthetic prices.

## Quick Start
1. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the local app:
   ```bash
   python app.py
   ```
3. Open your browser to **`http://127.0.0.1:5000`**.

## Local Files Saved Automatically
- `quant_market_data.sqlite` — Local SQLite database storing your watchlist (`assets`), 10-year real daily Yahoo Finance OHLCV history (`daily_prices`), and buy/sell trade log (`transactions`).
- `holding.txt` — Human-readable watchlist file synced automatically whenever you add or remove an ETF/Stock.
- `transactions.csv` — Human-readable trade ledger (`trade_date, ticker, action, shares, price_per_share, fees, notes`) synced automatically whenever you log or delete a trade.
