# QuantPulse — Real Yahoo Finance ETF & Stock Analytics

QuantPulse displays **100% real Yahoo Finance daily historical prices** with zero synthetic or simulated price fallbacks.

## Option 1: Deploy Live on Render (Recommended — Instant Live Add & Sync for Any Ticker)
1. Push this folder to a GitHub repository.
2. Go to [render.com](https://render.com), click **New + → Blueprint** (or **Web Service**), and connect your repo.
3. Render automatically reads `render.yaml` (`pip install -r requirements.txt` and `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120`).
4. Once live, typing any stock or ETF in the search bar pulls real 10-year Yahoo Finance data immediately via `yfinance` and refreshes all existing holdings.

## Option 2: Run Locally with Python + Flask + SQLite
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Start the local server:
   ```bash
   python app.py
   ```
3. Open `http://127.0.0.1:5000`.

## Option 3: Static GitHub Pages + GitHub Actions
1. Push all files (including `.github/workflows/update_market_data.yml` and `scripts/fetch_market_data.py`) to your repo's `main` branch.
2. In **Settings → Pages**, deploy from **`main`** / **`/ (root)`**.
3. In **Settings → Actions → General → Workflow permissions**, select **Read and write permissions**.
4. In the **Actions** tab, run **Update Yahoo Finance Market Data** once. It writes real daily closes into `market_data.json` automatically every weekday after US market close and whenever you update `holding.txt`.
