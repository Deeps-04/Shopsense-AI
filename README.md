# ShopSense AI

AI-powered product evaluation and price-decision assistant built with **FastAPI**, **Google Gemini**, and a **carbon-glass HUD web interface**.

Enter a product name (and optional product link) to compare retailer pricing against an estimated fair-value benchmark, review pros, cons, and risk flags, explore alternatives, and get a clear **BUY**, **WAIT**, or **SKIP** call.

---

## Key Capabilities

- **Multi-Retailer Price & Fair-Value Comparison:** Compares prices across regional stores alongside a fair-price benchmark and price-delta indicators (`vs fair`).
- **Review Synthesis:** Summarizes sentiment, recurring pros and cons, and potential red flags in concise bullets.
- **Alternative Suggestions:** Highlights competing options with pricing and trade-offs.
- **Live Streaming Progress (SSE):** Streams pipeline stages (`scrape`, `search`, `reviews`, `verdict`) to the browser in real time.
- **Resilient Fallback & Caching:** Includes `503` high-demand retry handling, model fallback ordering, DuckDuckGo HTML fallback search, URL slug fallback lookup, and a 15-minute in-memory cache with cache hit/store logs.
- **One-Click Summary Copy:** Copy a concise product verdict and fair-price summary directly from the result card.

---

## Project Structure

- `main.py` — FastAPI server, `/api/analyze`, `/api/analyze/stream` (SSE), and `/api/health`
- `assistant.py` — Gemini client, Pydantic schemas, scraping/search fallbacks, caching, and analysis logic
- `cli.py` — Command-line runner for terminal checks
- `static/index.html` — HUD page layout
- `static/styles.css` — Carbon-glass theme, bento panels, meters, and motion
- `static/app.js` — SSE stream handler, result renderer, score meters, and copy-summary action
- `run.bat` — Windows startup script
- `requirements.txt` — Python dependencies
- `.env` — Local API key and runtime settings (gitignored)

---

## Quick Start

### 1. Install Dependencies
py -m pip install -r requirements.txt

### 2. Configure Environment Variables
Create a `.env` file in the project root (never commit `.env` to Git):

GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
HOST=127.0.0.1
PORT=8000

If `GEMINI_API_KEY` is not set, the app can still serve demo data so you can inspect the interface.

### 3. Run the Web App
py main.py

Or double-click `run.bat` on Windows. By default, the server starts at `http://127.0.0.1:8000`.

### CLI Usage
py cli.py "Sony WH-1000XM5" --region IN
py cli.py "iPhone 16 Pro" --url "https://www.amazon.in/dp/..." --region IN

---

## Supported Regions

- **IN** (India) — `INR` (`₹`)
- **US** (United States) — `USD` (`$`)
- **UK** (United Kingdom) — `GBP` (`£`)
- **EU** (Europe) — `EUR` (`€`)
- **AE** (UAE) — `AED` (`AED `)

---

## Notes & Limitations

- **Verify Before Buying:** Prices, availability, promotions, and review summaries are AI-generated or gathered from web snippets/model knowledge and may change or be approximate. Always confirm final pricing and stock on the retailer's site.
- **Scraping & Search Fallbacks:** Some e-commerce sites block automated requests or rely heavily on client-side rendering. When direct scraping is sparse or blocked, `scrape_reviews()` falls back to URL-derived search context, and `web_search_fallback()` uses DuckDuckGo HTML search when live search grounding is unavailable.
- **Security:** Keep `.env` and `.venv/` excluded via `.gitignore`, and never hardcode API keys or personal data in source files.