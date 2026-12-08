"""
AI Shopping Assistant - terminal version.

Usage:
    py cli.py "Sony WH-1000XM5" --region IN
    py cli.py "iPhone 16" --url https://www.amazon.in/dp/XXXX
"""

import sys
import argparse

# Windows consoles default to cp1252, which cannot print ₹ / € / emoji.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import assistant
from assistant import MissingKeyError

BAR = "=" * 62


def main():
    ap = argparse.ArgumentParser(description="AI Shopping Assistant (Gemini)")
    ap.add_argument("product", help="What you want to buy")
    ap.add_argument("--url", default="", help="Optional product page to scrape")
    ap.add_argument("--region", default="IN", choices=list(assistant.REGIONS.keys()))
    args = ap.parse_args()

    print(f"\n🔍 Researching: {args.product}  ({args.region})")
    try:
        data = assistant.run_analysis(args.product, args.url, args.region)
    except MissingKeyError as exc:
        print(f"\n❌ {exc}\n")
        return
    except Exception as exc:
        print(f"\n❌ Analysis failed: {exc}\n")
        return

    a = data["analysis"]
    sym = a["currency_symbol"]

    print("\n" + BAR)
    print(f"🛒  {a['product_name']}  —  {a['category']}")
    print(BAR)

    print("\n💰 PRICES")
    for s in a["stores"]:
        stock = "" if s["in_stock"] else "  (out of stock)"
        note = f"  · {s['note']}" if s["note"] else ""
        print(f"   {s['store']:<22} {sym}{s['price']:,.0f}{note}{stock}")
    print(f"   {'fair price':<22} {sym}{a['fair_price']:,.0f}")
    print(f"   {a['price_note']}")

    print("\n✅ PROS")
    for p in a["pros"]:
        print(f"   + {p}")
    print("\n❌ CONS")
    for c in a["cons"]:
        print(f"   - {c}")
    if a["red_flags"]:
        print("\n🚩 RED FLAGS")
        for r in a["red_flags"]:
            print(f"   ! {r}")

    print(f"\n📝 REVIEWS  (sentiment {a['sentiment_score']}/100)")
    print(f"   {a['review_summary']}")

    print(f"\n🤔 VERDICT: {a['verdict']}   value {a['value_score']}/100"
          f"   confidence {a['confidence']}/100")
    print(f"   {a['verdict_reason']}")
    print(f"   Best deal: {a['best_deal_store']}")
    print(f"   Timing: {a['buy_timing_advice']}")

    print("\n🔄 BETTER ALTERNATIVES")
    for alt in a["alternatives"]:
        print(f"   • {alt['name']}  {sym}{alt['price']:,.0f}  ({alt['match_score']}% match)")
        print(f"     {alt['why_better']}")

    if data["sources"]:
        print("\n🔗 SOURCES")
        for s in data["sources"][:6]:
            print(f"   - {s['title']}")
    print(BAR + "\n")


if __name__ == "__main__":
    main()
