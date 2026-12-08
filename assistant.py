"""
AI Shopping Assistant - core engine (Google Gemini).
"""

from __future__ import annotations

import os
import re
import json
import time
from typing import List
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from dotenv import load_dotenv

from google import genai
from google.genai import types

load_dotenv()

API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODEL = (os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite")

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
    "gemini-3-flash-preview",
]

_working_model: str | None = None
_dead_models: set[str] = set()
_grounding_ok: bool | None = False
_cache: dict[tuple[str, str, str], tuple[float, dict]] = {}
_CACHE_TTL_SECONDS = 900

REGIONS = {
    "IN": ("INR", "₹", "Amazon.in, Flipkart, Croma, Reliance Digital, Vijay Sales"),
    "US": ("USD", "$", "Amazon, Best Buy, Walmart, Target, B&H"),
    "UK": ("GBP", "£", "Amazon.co.uk, Currys, Argos, John Lewis"),
    "EU": ("EUR", "€", "Amazon.de, MediaMarkt, Fnac, Coolblue"),
    "AE": ("AED", "AED ", "Amazon.ae, Noon, Sharaf DG, Jumbo"),
}


class MissingKeyError(RuntimeError):
    pass


class QuotaError(RuntimeError):
    pass


_client: genai.Client | None = None


def get_client() -> genai.Client:
    global _client
    if not API_KEY or API_KEY.startswith("your-"):
        raise MissingKeyError(
            "GEMINI_API_KEY is not set. Copy .env.example to .env and paste your "
            "key from https://aistudio.google.com/apikey"
        )
    if _client is None:
        _client = genai.Client(api_key=API_KEY)
    return _client


def has_key() -> bool:
    return bool(API_KEY) and not API_KEY.startswith("your-")


def active_model() -> str:
    return _working_model or MODEL


def _classify_quota_error(text: str) -> tuple[str, int]:
    retry = 0
    m = re.search(r"'retryDelay':\s*'(\d+)s'", text)
    if m:
        retry = int(m.group(1))

    if re.search(r"limit:\s*0\b", text):
        return "none", retry
    if "PerDay" in text:
        return "day", retry
    if "PerMinute" in text:
        return "minute", retry
    return "other", retry


def _generate(contents: str, config: types.GenerateContentConfig,
              walk: bool = True, mark_dead: bool = True):
    global _working_model
    client = get_client()

    order = [m for m in ([_working_model or MODEL] + FALLBACK_MODELS) if m]
    seen, candidates = set(), []
    for m in order:
        if m not in seen and m not in _dead_models:
            seen.add(m)
            candidates.append(m)

    if not candidates:
        raise QuotaError(_quota_message())
    if not walk:
        candidates = candidates[:1]

    last_exc = None
    throttled: list[tuple[str, int]] = []

    for model in candidates:
        try:
            resp = client.models.generate_content(model=model, contents=contents, config=config)
            _working_model = model
            return resp
        except Exception as exc:
            last_exc = exc
            text = str(exc)

            if "404" in text or "NOT_FOUND" in text:
                if mark_dead:
                    _dead_models.add(model)
                print(f"[warn] {model}: not available to this key - skipping it from now on")
                continue

            if "503" in text or "UNAVAILABLE" in text:
                print(f"[warn] {model}: high demand (503) - retrying in 3s")
                time.sleep(3)
                try:
                    resp = client.models.generate_content(model=model, contents=contents, config=config)
                    _working_model = model
                    return resp
                except Exception as retry_exc:
                    last_exc = retry_exc
                    retry_text = str(retry_exc)
                    if "503" in retry_text or "UNAVAILABLE" in retry_text:
                        print(f"[warn] {model}: still 503 after retry - trying next model")
                        continue
                    text = retry_text
                    exc = retry_exc

            if "429" in text or "RESOURCE_EXHAUSTED" in text:
                kind, retry = _classify_quota_error(text)
                if kind in ("none", "day") and mark_dead:
                    _dead_models.add(model)
                    why = "free tier grants it 0 requests" if kind == "none" else "daily quota spent"
                    print(f"[warn] {model}: {why} - skipping it from now on")
                    if _working_model == model:
                        _working_model = None
                elif kind == "minute":
                    throttled.append((model, retry or 5))
                    print(f"[warn] {model}: per-minute limit hit, retry in ~{retry or 5}s")
                continue

            raise

    if throttled:
        model, wait = min(throttled, key=lambda t: t[1])
        wait = min(wait + 1, 60)
        print(f"[info] all models rate-limited; waiting {wait}s then retrying {model}")
        time.sleep(wait)
        try:
            resp = client.models.generate_content(model=model, contents=contents, config=config)
            _working_model = model
            return resp
        except Exception as exc:
            last_exc = exc

    if last_exc and ("503" in str(last_exc) or "UNAVAILABLE" in str(last_exc)):
        raise last_exc

    raise QuotaError(_quota_message()) from last_exc


def _quota_message() -> str:
    dead = ", ".join(sorted(_dead_models)) or "none"
    return (
        "The free API tier is out of quota for every model this key can call today "
        f"(exhausted: {dead}). Free keys get about 20 requests a day on the full "
        "flash models. Options: wait for the daily reset (midnight Pacific), set "
        "GEMINI_MODEL=gemini-3.5-flash-lite in .env for a much larger free "
        "allowance, or enable billing on your key."
    )


class StorePrice(BaseModel):
    store: str = Field(description="Retailer name, e.g. Amazon or Flipkart")
    price: float = Field(description="Numeric price, no symbols or separators")
    url: str = Field(default="", description="Product/search link if known, else ''")
    in_stock: bool = True
    note: str = Field(default="", description="Deal, offer or shipping note, <=8 words")


class Alternative(BaseModel):
    name: str
    price: float = Field(description="Approximate price in the same currency")
    why_better: str = Field(description="One sentence on why it may be the better buy")
    match_score: int = Field(description="0-100, how well it replaces the original")


class Spec(BaseModel):
    label: str
    value: str


class ProductAnalysis(BaseModel):
    product_name: str
    category: str
    currency: str = Field(description="ISO code, e.g. INR / USD")
    currency_symbol: str

    stores: List[StorePrice] = Field(description="3-6 retailers, cheapest first")
    fair_price: float = Field(description="What this product is genuinely worth today")
    price_note: str = Field(description="One line on where prices sit vs history")

    key_specs: List[Spec] = Field(description="4-6 headline specs")

    review_summary: str = Field(description="2-3 sentences summarising real reviews")
    pros: List[str] = Field(description="3-5 short pros drawn from reviews")
    cons: List[str] = Field(description="3-5 short cons drawn from reviews")
    red_flags: List[str] = Field(description="0-3 recurring complaints or risks")

    sentiment_score: int = Field(description="0-100 how positive reviews are")
    value_score: int = Field(description="0-100 value for money at the best price")
    confidence: int = Field(description="0-100 confidence in this analysis")

    worth_buying: bool
    verdict: str = Field(description="Exactly one of: BUY, WAIT, SKIP")
    verdict_reason: str = Field(description="2 sentences justifying the verdict")
    best_deal_store: str
    buy_timing_advice: str = Field(description="One line: buy now, or wait for what")

    alternatives: List[Alternative] = Field(description="2-4 better/cheaper options")


def _slug_from_url(url: str) -> str:
    parsed = urlparse(url)
    slug = re.sub(r"[-_/]+", " ", parsed.path)
    slug = re.sub(r"\b(dp|gp|product|p|itm|ref|www|html|htm)\b", " ", slug, flags=re.IGNORECASE)
    words = [w for w in slug.split() if len(w) > 2 and not w.isdigit()]
    return " ".join(words[:10])


def scrape_reviews(url: str, limit: int = 4000) -> str:
    if not url:
        return ""

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    try:
        response = requests.get(url, headers=headers, timeout=12)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        for junk in soup(["script", "style", "noscript", "svg"]):
            junk.decompose()

        chunks = [
            el.get_text(" ", strip=True)
            for el in soup.find_all(["h1", "h2", "h3", "p", "li", "span"])
        ]
        text = " ".join(c for c in chunks if len(c) > 25)
        cleaned = " ".join(text.split())[:limit]

        blocked_signals = ("captcha", "robot check", "access denied", "enable javascript")
        if len(cleaned) >= 180 and not any(sig in cleaned.lower() for sig in blocked_signals):
            print(f"[scrape] extracted {len(cleaned)} chars from product URL")
            return cleaned

        print("[warn] scrape: page blocked or returned sparse text; falling back to URL snippet lookup")
    except requests.exceptions.Timeout:
        print("[warn] scrape: website timed out; falling back to URL snippet lookup")
    except requests.exceptions.RequestException as exc:
        print(f"[warn] scrape failed ({exc}); falling back to URL snippet lookup")
    except Exception as exc:
        print(f"[warn] scrape parse failed ({exc}); falling back to URL snippet lookup")

    slug_query = _slug_from_url(url) or url
    notes, _ = web_search_fallback(f"{slug_query} price specs reviews", max_results=4)
    return notes[:limit]


def web_search_fallback(query: str, max_results: int = 6) -> tuple[str, List[dict]]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        resp = requests.get(
            "https://html.duckduckgo.com/html/",
            params={"q": query},
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        lines = []
        sources = []
        seen_urls = set()

        for item in soup.select(".result")[:max_results]:
            title_el = item.select_one(".result__title")
            snip_el = item.select_one(".result__snippet")
            link_el = item.select_one("a.result__a")

            title = title_el.get_text(" ", strip=True) if title_el else ""
            snip = snip_el.get_text(" ", strip=True) if snip_el else ""
            href = link_el.get("href", "").strip() if link_el else ""

            if title or snip:
                lines.append(f"- {title}: {snip}")
            if href and href not in seen_urls:
                seen_urls.add(href)
                sources.append({"title": title or href, "uri": href})

        return "\n".join(lines), sources[:6]
    except Exception as exc:
        print(f"[warn] fallback web search failed: {exc}")
        return "", []


RESEARCH_SYSTEM = (
    "You are a relentless product research analyst. You use Google Search to find "
    "CURRENT prices from real retailers and REAL customer review sentiment as of December 2026. "
    "You never invent a retailer or a price you did not see. If a figure is an "
    "estimate, you say so."
)


def research_product(product: str, region: str = "IN", page_text: str = "") -> dict:
    global _grounding_ok

    currency, symbol, retailers = REGIONS.get(region, REGIONS["IN"])
    get_client()

    if _grounding_ok is False:
        notes, sources = web_search_fallback(f"{product} {currency} price specs review 2026")
        return {"notes": notes, "sources": sources, "grounded": False}

    extra = ""
    if page_text:
        extra = "Extra context scraped from a product page the user supplied:\n" + page_text[:3500]

    prompt = f"""Research this product for a buyer in region "{region}" (prices in {currency}) as of December 2026.

PRODUCT: {product}

Find and report, using search:
1. Current selling price at each of these retailers where it is listed: {retailers}.
   Give the exact number in {currency} plus any live offer/discount.
2. What the price history looks like - is it near its lowest, or inflated right now?
3. What real customer reviews say: the 3-5 most repeated praises and the
   3-5 most repeated complaints. Note anything that looks like a defect pattern.
4. Approximate overall rating and how many reviews it is based on.
5. 2-4 competing products that a reviewer would recommend instead, with prices.
6. Key specifications that matter to a buyer.
7. Any upcoming sale, successor model or launch that makes waiting smarter.

{extra}

Answer as dense factual notes. Mark anything uncertain with (est)."""

    config = types.GenerateContentConfig(
        system_instruction=RESEARCH_SYSTEM,
        tools=[types.Tool(google_search=types.GoogleSearch())],
        temperature=0.25,
    )

    try:
        resp = _generate(prompt, config, walk=False, mark_dead=False)
        sources = _extract_sources(resp)
        _grounding_ok = True
        return {"notes": (resp.text or "").strip(), "sources": sources, "grounded": bool(sources)}
    except QuotaError:
        _grounding_ok = False
        print("[warn] Google Search grounding is not included in this key's quota")
        print("[info] using fallback search and model knowledge - verify live prices before buying")
        notes, sources = web_search_fallback(f"{product} {currency} price specs review 2026")
        return {"notes": notes, "sources": sources, "grounded": False}
    except Exception as exc:
        _grounding_ok = False
        print(f"[warn] grounded search failed ({str(exc)[:110]}); using fallback search and model knowledge")
        notes, sources = web_search_fallback(f"{product} {currency} price specs review 2026")
        return {"notes": notes, "sources": sources, "grounded": False}


def _extract_sources(resp) -> List[dict]:
    seen, out = set(), []
    try:
        for cand in resp.candidates or []:
            meta = getattr(cand, "grounding_metadata", None)
            for chunk in getattr(meta, "grounding_chunks", None) or []:
                web = getattr(chunk, "web", None)
                if not web or not getattr(web, "uri", None):
                    continue
                title = getattr(web, "title", "") or web.uri
                if title in seen:
                    continue
                seen.add(title)
                out.append({"title": title, "uri": web.uri})
    except Exception:
        pass
    return out[:10]


def _extract_json_dict(raw_text: str) -> dict:
    cleaned = re.sub(r"```(?:json)?|```", "", raw_text or "", flags=re.IGNORECASE).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


ANALYST_SYSTEM = (
    "You are a brutally honest AI shopping assistant operating in December 2026. "
    "You work for the buyer, never for the seller. You call out overpriced products, "
    "recurring defects and better-value rivals. Every number you emit is plausible "
    "and in the requested currency. Never claim a product is unreleased unless search "
    "results or scraped page text explicitly confirm it is unreleased. Output ONLY valid JSON "
    "matching the schema without extra commentary or markdown fences."
)


def analyze_product(product: str, region: str = "IN", research: dict | None = None,
                    page_text: str = "") -> ProductAnalysis:
    currency, symbol, retailers = REGIONS.get(region, REGIONS["IN"])
    get_client()
    notes = (research or {}).get("notes", "")
    grounded = bool((research or {}).get("grounded"))
    page_block = ("PRODUCT PAGE TEXT:\n" + page_text[:2500]) if page_text else ""
    grounding_note = (
        "Live search grounding was unavailable; note in price_note that prices are estimated from web snippets/model knowledge."
        if not grounded and not page_text
        else ""
    )

    prompt = f"""Produce the full shopping analysis (as of December 2026) for:

PRODUCT: {product}
REGION: {region}   CURRENCY: {currency} ({symbol})
PREFERRED RETAILERS: {retailers}

RESEARCH NOTES / WEB SNIPPETS:
{notes if notes else "(no web snippets available - use your product knowledge carefully and note price uncertainty in price_note)"}

{page_block}
{grounding_note}

Rules:
- stores: 3-6 real retailers for this region, cheapest first, price as a plain number in {currency}.
- fair_price: what the product is actually worth today, which may be BELOW every listed price.
- value_score: how good the deal is at the cheapest listed price, not how good the product is.
- verdict: "BUY" if worth buying now, "WAIT" if a sale/successor makes waiting smarter,
  "SKIP" if a rival simply beats it. worth_buying must agree with the verdict.
- alternatives: real, currently purchasable products with prices in {currency}.
- Keep every list item under 14 words. currency_symbol must be "{symbol}"."""

    config = types.GenerateContentConfig(
        system_instruction=ANALYST_SYSTEM,
        response_mime_type="application/json",
        response_schema=ProductAnalysis,
        temperature=0.45,
    )

    resp = _generate(prompt, config)

    parsed = getattr(resp, "parsed", None)
    if isinstance(parsed, ProductAnalysis):
        return _sanitize(parsed)
    return _sanitize(ProductAnalysis(**_extract_json_dict(resp.text or "")))


def _sanitize(a: ProductAnalysis) -> ProductAnalysis:
    a.sentiment_score = max(0, min(100, a.sentiment_score))
    a.value_score = max(0, min(100, a.value_score))
    a.confidence = max(0, min(100, a.confidence))
    a.verdict = (a.verdict or "").strip().upper()
    if a.verdict not in ("BUY", "WAIT", "SKIP"):
        a.verdict = "BUY" if a.worth_buying else "SKIP"
    a.stores = sorted([s for s in a.stores if s.price > 0], key=lambda s: s.price)
    for alt in a.alternatives:
        alt.match_score = max(0, min(100, alt.match_score))
    return a


def _normalize_cache_key(product: str, url: str, region: str) -> tuple[str, str, str]:
    norm_product = " ".join(product.strip().lower().split())
    norm_url = url.strip()
    norm_region = region.strip().upper() or "IN"
    return (norm_product, norm_url, norm_region)


def run_analysis(product: str, url: str = "", region: str = "IN") -> dict:
    key = _normalize_cache_key(product, url, region)
    now = time.time()
    cached = _cache.get(key)
    if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
        print(f"[cache] hit for '{key[0]}' ({key[2]})")
        return cached[1]

    page_text = scrape_reviews(url) if url else ""
    research = research_product(product, region, page_text)
    analysis = analyze_product(product, region, research, page_text)
    result = {
        "analysis": analysis.model_dump(),
        "sources": research["sources"],
        "grounded": research["grounded"],
        "model": active_model(),
        "demo": False,
    }
    _cache[key] = (now, result)
    print(f"[cache] stored '{key[0]}' ({key[2]})")
    return result


def demo_analysis(product: str = "Sony WH-1000XM5 Headphones", region: str = "IN") -> dict:
    currency, symbol, _ = REGIONS.get(region, REGIONS["IN"])
    a = ProductAnalysis(
        product_name=product,
        category="Over-ear noise cancelling headphones",
        currency=currency,
        currency_symbol=symbol,
        stores=[
            StorePrice(store="Amazon", price=26990, note="Bank offer applied"),
            StorePrice(store="Flipkart", price=27499, note="No cost EMI"),
            StorePrice(store="Croma", price=28990, note=""),
            StorePrice(store="Reliance Digital", price=29990, in_stock=False, note="Out of stock"),
        ],
        fair_price=25500,
        price_note="Sample data - add a Gemini API key to get live prices.",
        key_specs=[
            Spec(label="Battery", value="30 hours ANC on"),
            Spec(label="Weight", value="250 g"),
            Spec(label="Codecs", value="LDAC, AAC, SBC"),
            Spec(label="Charging", value="3 min = 3 hours"),
        ],
        review_summary=(
            "Reviewers consistently rate the noise cancellation best in class and the "
            "call quality a clear step up. The main gripe is the non-folding design and "
            "a plastic build that feels less premium than the price suggests."
        ),
        pros=["Class-leading noise cancellation", "Very comfortable for long sessions",
              "Excellent call clarity", "30 hour real-world battery"],
        cons=["Does not fold flat", "Plastic build at a premium price",
              "Touch controls misfire in the cold"],
        red_flags=["Some units report ear-cup creaking after a year"],
        sentiment_score=86,
        value_score=71,
        confidence=60,
        worth_buying=True,
        verdict="WAIT",
        verdict_reason=(
            "The product is excellent but current pricing sits above its usual sale low. "
            "Waiting for the next big sale should save a clear margin."
        ),
        best_deal_store="Amazon",
        buy_timing_advice="Wait for the next festive sale, or buy now if you need it today.",
        alternatives=[
            Alternative(name="Bose QuietComfort Ultra", price=29900,
                        why_better="Slightly better comfort and spatial audio", match_score=88),
            Alternative(name="Sennheiser Momentum 4", price=23990,
                        why_better="Cheaper with 60 hour battery life", match_score=82),
            Alternative(name="Sony WH-1000XM4", price=19990,
                        why_better="90% of the experience for far less money", match_score=79),
        ],
    )
    return {"analysis": a.model_dump(), "sources": [], "grounded": False,
            "model": "demo", "demo": True}