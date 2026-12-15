# QuantPulse — 100% Free Real Yahoo Finance ETF & Stock Analytics

QuantPulse displays **100% real Yahoo Finance daily historical prices** with zero synthetic or simulated price fallbacks.

## 100% Free Hosting: GitHub Pages + GitHub Actions + Cloudflare Worker
1. **GitHub Pages (free frontend):** Push this folder to your GitHub repo's `main` branch and enable **Settings → Pages → Deploy from a branch (`main` / `/ (root)`)**.
2. **GitHub Actions (free daily `market_data.json`):** In **Settings → Actions → General → Workflow permissions**, enable **Read and write permissions**, then run **Update Yahoo Finance Market Data** once in the **Actions** tab.
3. **Cloudflare Worker (free live add-any-ticker proxy — 100k reqs/day, no credit card):**
   - Go to [dash.cloudflare.com](https://dash.cloudflare.com) → **Workers & Pages** → **Create** → **Create Worker**.
   - Paste `cloudflare-worker/worker.js` and click **Deploy**.
   - Copy your Worker URL (e.g., `https://quantpulse-yf.yourname.workers.dev`) and paste it into `CLOUDFLARE_WORKER_URL` near the top of `index.html`, then commit `index.html` to GitHub.
   - Now typing **any** new stock or ETF in the search bar pulls live 10-year Yahoo Finance data instantly.

## Local Mode (Free on Your Machine)
```bash
pip install -r requirements.txt
python app.py
```
Open `http://127.0.0.1:5000`.
