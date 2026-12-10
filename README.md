# QuantPulse — ETF & Stock Historical SQLite Analytics WebApp


## Features
1. **Persistent Watchlist & SQLite Database (`quant_market_data.sqlite`)**:
   - Add any ETF or Stock by ticker or name.
   - Automatically pulls historical daily OHLCV data and updates to the latest market date as soon as you launch the app.
   - Holdings stay saved until you explicitly delete them.
2. **Top Multi-Select Focus Filter & Cascading Single-Asset Filter**:
   - Use the top Multi-Select filter bar to focus on any subset of your ETFs/Stocks.
   - All Single-Asset selectors (Monte Carlo, Bell Curve & Sigma Inspector) automatically restrict their options to the tickers currently checked in the top Multi-Select filter.
3. **ETF & Stock Profiles**:
   - Includes full fund/company description, exact annual Expense Ratio (`%` and `$/yr per $10k`), dividend yield, AUM/Market Cap, and category.
4. **Statistical Dispersion (Mean, Median, ±1σ, ±2σ, ±3σ)**:
   - View Mean, Median, Standard Deviation, ±1σ (68.27%), ±2σ (95.45%), and ±3σ (99.73%) ranges across Daily Returns (%), Annualized Returns (%), and Price Levels ($), plus an interactive Gaussian Bell Curve vs. Empirical Fat-Tail Histogram.
5. **Cross-Asset Correlation Matrix**:
   - Dynamic correlation heatmap across all selected holdings with an interactive Pairwise Scatter & OLS Beta Regression inspector.
6. **Monte Carlo Simulation Engine**:
   - Simulates up to 2,000 forward price paths (Geometric Brownian Motion or Historical Fat-Tail Bootstrap) with shaded ±1σ and ±2σ confidence fan cones, terminal price distribution histogram, and an interactive Target Price Probability calculator.
7. **Market Structure Lab**:
   - Normalized Growth of $10,000, Underwater Drawdown Chart, Risk-vs-Return Efficient Frontier Bubble Map, and Institutional Tail-Risk Scorecard (Sharpe, Sortino, VaR 95%, CVaR 95%, Skewness, Excess Kurtosis, Beta).

## Running Locally with Python + Native SQLite
```bash
pip install -r requirements.txt
python3 app.py
```
Then open `http://127.0.0.1:5000` in your browser, or open `templates/index.html` directly in any browser.
