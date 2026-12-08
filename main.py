"""
AI Shopping Assistant - web server.

Run:  py main.py      ->  http://127.0.0.1:8000
"""

from __future__ import annotations

import os
import sys
import json
import time
import asyncio
import webbrowser
import threading
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from dotenv import load_dotenv

import assistant
from assistant import MissingKeyError, QuotaError

load_dotenv()

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="AI Shopping Assistant", version="1.0.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class AnalyzeRequest(BaseModel):
    product: str
    url: str = ""
    region: str = "IN"


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "key_configured": assistant.has_key(),
        "model": assistant.active_model(),
        "regions": {k: {"currency": v[0], "symbol": v[1]} for k, v in assistant.REGIONS.items()},
    }


@app.post("/api/analyze")
async def analyze(req: AnalyzeRequest):
    product = req.product.strip()
    if not product:
        return JSONResponse({"error": "Tell me what you want to buy."}, status_code=400)

    if not assistant.has_key():
        return assistant.demo_analysis(product, req.region)

    try:
        return await asyncio.to_thread(assistant.run_analysis, product, req.url, req.region)
    except MissingKeyError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except QuotaError as exc:
        return JSONResponse({"error": str(exc)}, status_code=429)
    except Exception as exc:
        return JSONResponse({"error": _friendly(exc)}, status_code=500)


def _friendly(exc: Exception) -> str:
    text = str(exc)
    if "503" in text or "UNAVAILABLE" in text:
        return (
            "Gemini is temporarily experiencing high demand (503 UNAVAILABLE). "
            "Please wait a few seconds and try again, or change GEMINI_MODEL in .env."
        )
    if "429" in text or "RESOURCE_EXHAUSTED" in text:
        return assistant._quota_message()
    if "404" in text or "NOT_FOUND" in text:
        return (
            "That model is not available to your API key. Set GEMINI_MODEL in "
            ".env to gemini-3.5-flash-lite and restart."
        )
    if "API key" in text or "PERMISSION_DENIED" in text or "401" in text:
        return "The API rejected your key. Check GEMINI_API_KEY in .env."
    return f"Analysis failed: {text[:200]}"


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.get("/api/analyze/stream")
async def analyze_stream(product: str, url: str = "", region: str = "IN"):
    async def gen():
        product_q = product.strip()
        if not product_q:
            yield _sse("error", {"message": "Tell me what you want to buy."})
            return

        if not assistant.has_key():
            yield _sse("stage", {"id": "demo", "label": "No API key found - showing demo data"})
            await asyncio.sleep(0.6)
            yield _sse("result", assistant.demo_analysis(product_q, region))
            return

        try:
            cache_key = assistant._normalize_cache_key(product_q, url, region)
            cached = assistant._cache.get(cache_key)
            if cached and (time.time() - cached[0]) < assistant._CACHE_TTL_SECONDS:
                print(f"[cache] stream hit for '{cache_key[0]}' ({cache_key[2]})")
                yield _sse("stage", {"id": "verdict", "label": "Loaded recent analysis"})
                yield _sse("result", cached[1])
                return

            page_text = ""
            if url:
                yield _sse("stage", {"id": "scrape", "label": "Reading the product page"})
                page_text = await asyncio.to_thread(assistant.scrape_reviews, url)

            yield _sse("stage", {"id": "search", "label": "Searching live prices and reviews"})
            research = await asyncio.to_thread(
                assistant.research_product, product_q, region, page_text
            )

            if research["sources"]:
                yield _sse("sources", {"sources": research["sources"]})
            yield _sse("stage", {"id": "reviews", "label": "Digesting customer reviews"})
            await asyncio.sleep(0.15)

            yield _sse("stage", {"id": "verdict", "label": "Scoring value and writing the verdict"})
            analysis = await asyncio.to_thread(
                assistant.analyze_product, product_q, region, research, page_text
            )

            result_payload = {
                "analysis": analysis.model_dump(),
                "sources": research["sources"],
                "grounded": research["grounded"],
                "model": assistant.active_model(),
                "demo": False,
            }
            assistant._cache[cache_key] = (time.time(), result_payload)
            print(f"[cache] stream stored '{cache_key[0]}' ({cache_key[2]})")
            yield _sse("result", result_payload)

        except MissingKeyError as exc:
            yield _sse("error", {"message": str(exc)})
        except QuotaError as exc:
            yield _sse("error", {"message": str(exc), "kind": "quota"})
        except Exception as exc:
            yield _sse("error", {"message": _friendly(exc)})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _open_browser(url: str):
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    url = f"http://{host}:{port}"

    print("\n  \033[95m◆ AI SHOPPING ASSISTANT\033[0m")
    print(f"  model      : {assistant.MODEL}")
    print(f"  gemini key : {'configured' if assistant.has_key() else 'MISSING (demo mode)'}")
    print(f"  running on : {url}\n")

    _open_browser(url)
    uvicorn.run(app, host=host, port=port, log_level="warning")