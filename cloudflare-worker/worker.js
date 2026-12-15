/**
 * QuantPulse Free Cloudflare Worker — Yahoo Finance CORS Proxy
 * ============================================================
 * Free tier: 100,000 requests/day, zero sleep, no credit card required.
 *
 * Setup (takes ~2 minutes):
 *   1. Sign up free at https://dash.cloudflare.com -> Workers & Pages -> Create Worker
 *   2. Paste this entire file into the Worker editor and click "Deploy"
 *   3. Copy your Worker URL (e.g. https://quantpulse-yf.yourname.workers.dev)
 *   4. Paste that URL into CLOUDFLARE_WORKER_URL near the top of index.html
 */
export default {
  async fetch(request) {
    const corsHeaders = {
      "Access-Control-Allow-Origin": "*",
      "Access-Control-Allow-Methods": "GET, OPTIONS",
      "Access-Control-Allow-Headers": "Content-Type",
      "Content-Type": "application/json",
    };

    if (request.method === "OPTIONS") {
      return new Response(null, { headers: corsHeaders });
    }

    const url = new URL(request.url);
    const ticker = (url.searchParams.get("ticker") || "").trim().toUpperCase();
    const range = url.searchParams.get("range") || "10y";

    if (!ticker || !/^[A-Z0-9.-]{1,12}$/.test(ticker)) {
      return new Response(JSON.stringify({ error: "Valid ?ticker= parameter required" }), {
        status: 400,
        headers: corsHeaders,
      });
    }

    const yfUrl = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}?range=${encodeURIComponent(range)}&interval=1d`;

    try {
      const resp = await fetch(yfUrl, {
        headers: {
          "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
          "Accept": "application/json",
        },
      });
      const body = await resp.text();
      return new Response(body, {
        status: resp.status,
        headers: {
          ...corsHeaders,
          "Cache-Control": "public, max-age=300",
        },
      });
    } catch (err) {
      return new Response(JSON.stringify({ error: "Upstream Yahoo Finance fetch failed" }), {
        status: 502,
        headers: corsHeaders,
      });
    }
  },
};
