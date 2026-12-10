# QuantPulse — Local SQLite + Yahoo Finance ETF & Stock Analytics

## Quick Start
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Run the local server:
   ```bash
   python app.py
   ```
3. Open your browser to `http://127.0.0.1:5000`.

## Persistent `holding.txt`
Every ETF or Stock you add in the UI is automatically saved to `holding.txt` and `quant_market_data.sqlite`, so your watchlist stays intact across restarts and testing.
