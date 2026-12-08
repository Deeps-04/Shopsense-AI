# 🛒 ShopSense AI — AI Shopping Assistant

Ask it about any product and it comes back with a straight answer: **buy it, wait, or skip it.**

- **Compares prices** across the retailers for your region, with a bar chart and a fair-price reference line
- **Summarises reviews** into real pros, cons and recurring red flags
- **Finds better alternatives** ranked by how well each one replaces your pick
- **Tells you if it's worth buying** — a value score, a verdict, and advice on *when* to buy
- Runs on **Google Gemini**, with a live-progress web UI (animated gauges, charts, motion graphics)

---

## Quick start

```bash
# 1. install
py -m pip install -r requirements.txt

# 2. add your key  (get one free at https://aistudio.google.com/apikey)
copy .env.example .env      #  then paste your key into GEMINI_API_KEY

# 3. run
py main.py
```

The browser opens on **http://127.0.0.1:8000** automatically.

On Windows you can just double-click **`run.bat`**.

### Terminal version

```bash
py cli.py "Sony WH-1000XM5" --region IN
py cli.py "iPhone 16 Pro" --url https://www.amazon.in/dp/XXXXXXX --region IN
```

---

## Files

| File | What it does |
|---|---|
| `assistant.py` | The engine — Gemini calls, the response schema, price research, review scraping |
| `main.py` | FastAPI web server + the SSE progress stream |
| `cli.py` | Same analysis, printed in the terminal |
| `static/index.html` | The page |
| `static/styles.css` | The dark-neon visual system, animations, chart styles |
| `static/app.js` | Particles, live progress, chart rendering, gauges, confetti |
| `.env` | Your API key and model (never commit this) |

---

## How the analysis works

Gemini cannot use Google Search grounding **and** a forced JSON schema in the same
call, so the pipeline is two passes:

```
scrape_reviews(url)     optional — reads a product page you paste in
        ↓
research_product()      pass 1: gather prices / reviews / rivals  (grounded if allowed)
        ↓
analyze_product()       pass 2: force the notes into the ProductAnalysis schema
        ↓
ProductAnalysis         typed object → JSON → the UI
```

Everything the UI shows is a field on `ProductAnalysis` in `assistant.py`. Add a
field there and it flows straight through the API; then render it in `app.js`.

---

## Configuration

`.env`:

| Key | Default | Notes |
|---|---|---|
| `GEMINI_API_KEY` | — | required for real results |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | large free allowance; see quotas below |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | web server |

### Free-tier quotas — read this before you hit a 429

Google meters each model separately, and the numbers are small:

| Model | Free tier | Use it when |
|---|---|---|
| `gemini-3.5-flash-lite` | large daily allowance | **default** — plenty for everyday use |
| `gemini-3.5-flash` | **~20 requests/day** | you want the sharpest analysis and will ration it |
| `gemini-2.0-flash`, `gemini-2.5-flash` | **0 / retired** | never — free keys cannot call these |
| Google Search grounding | **0 on free keys** | needs billing enabled |

**One analysis = one Gemini request** when grounding is unavailable (the usual free-key
case), so a free key goes a long way on the lite model.

**Model fallback.** If a model is retired (404), granted `limit: 0`, or has spent its
daily allowance, `_generate()` remembers that and stops calling it for the rest of the
process, then moves down `FALLBACK_MODELS`. A *per-minute* burst limit is treated
differently — it waits out the `retryDelay` and retries rather than giving up. When
nothing is left, you get one readable sentence telling you what to do, not a wall of
JSON.

**Regions.** `IN / US / UK / EU / AE` — each sets the currency and the retailer list
Gemini is told to price against. Add more in the `REGIONS` dict.

**No key?** The app still runs and serves a demo payload so you can see the UI.

---

## Known limits

- **Google Search grounding is not granted on free API tiers.** Without it, prices
  come from the model's training data and can be out of date — the UI labels this
  honestly with a **"Model knowledge"** chip instead of **"Live web prices"**, and
  lists its sources when grounding did work. Pasting a product link into the
  *Product link* field gives it real current page text to work from. The app tries
  grounding once per run; after that it stops asking, so no request is wasted.
- Prices are AI-gathered. Always confirm on the retailer's own page before buying.
- Scraping is deliberately simple (`requests` + BeautifulSoup); sites that render
  prices with JavaScript or block bots will return nothing, and the app degrades
  gracefully rather than erroring.

---

## Accessibility & design notes

- Chart colours come from a CVD-validated palette: one blue series, status green for
  the best price, status amber for the fair-price reference. Never colour alone —
  the best price also carries a ✓ **BEST** label, and every bar is directly labelled.
- A **table view** of the price data is one click away for screen readers and print.
- All motion is disabled under `prefers-reduced-motion`.
