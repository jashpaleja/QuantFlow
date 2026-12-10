# QuantPulse — Real Yahoo Finance ETF & Stock Analytics

QuantPulse displays **100% real Yahoo Finance daily historical prices** — no synthetic or simulated price fallbacks are ever used.

## Option 1: GitHub Pages + GitHub Actions (Free, Always-Updated Real Data)
1. Push all files in this folder (`index.html`, `holding.txt`, `scripts/fetch_market_data.py`, `.github/workflows/update_market_data.yml`) to a GitHub repository.
2. In GitHub **Settings → Pages**, deploy from **`main`** / **`/ (root)`**.
3. In GitHub **Actions**, run **Update Yahoo Finance Market Data** once (it also runs automatically every weekday after US market close and whenever you edit `holding.txt`).
4. This generates `market_data.json` with exact Yahoo Finance daily closes, which `index.html` loads directly.

## Option 2: Run Locally with Python + Flask + SQLite
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the local server:
   ```bash
   python app.py
   ```
3. Open `http://127.0.0.1:5000`. Adding any ETF or Stock immediately pulls its 10-year Yahoo Finance history via `yfinance`, saves it to `holding.txt` and `quant_market_data.sqlite`, and refreshes all existing holdings.
