document.addEventListener("DOMContentLoaded", () => {
  const productInput = document.getElementById("productInput");
  const urlInput = document.getElementById("urlInput");
  const regionSelect = document.getElementById("regionSelect");
  const analyseBtn = document.getElementById("analyseBtn");
  const quickTags = document.querySelectorAll(".tag");
  const resultsContainer = document.getElementById("resultsContainer");

  if (!analyseBtn || !productInput || !resultsContainer) return;

  let activeSource = null;

  quickTags.forEach((tag) => {
    tag.addEventListener("click", () => {
      productInput.value = tag.textContent.trim();
      triggerAnalysis();
    });
  });

  analyseBtn.addEventListener("click", triggerAnalysis);

  productInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      triggerAnalysis();
    }
  });

  function setLoading(isLoading) {
    analyseBtn.disabled = isLoading;
    analyseBtn.innerHTML = isLoading
      ? `<span class="loader-ring"></span><span>Scanning...</span>`
      : `<span class="btn-label">Analyse</span><span class="arrow">→</span>`;
  }

  function triggerAnalysis() {
    const product = productInput.value.trim();
    const url = urlInput ? urlInput.value.trim() : "";
    const region = regionSelect ? regionSelect.value : "IN";

    if (!product) {
      productInput.focus();
      resultsContainer.innerHTML = `
        <div class="hud-card error-card">
          <div class="error-title">Enter a product first</div>
          <p class="stream-status">Type a product name or click one of the quick-test tags above.</p>
        </div>
      `;
      return;
    }

    if (activeSource) {
      activeSource.close();
      activeSource = null;
    }

    setLoading(true);
    resultsContainer.innerHTML = `
      <div class="hud-card">
        <div class="stream-header">
          <div class="stream-title">
            <span class="loader-ring"></span>
            <span>Running Shopping Intelligence</span>
          </div>
          <span class="quick-label">${escapeHtml(region)}</span>
        </div>
        <p id="statusLabel" class="stream-status">Connecting to analysis pipeline...</p>
      </div>
    `;
    resultsContainer.scrollIntoView({ behavior: "smooth", block: "nearest" });

    const params = new URLSearchParams({ product, url, region });
    const eventSource = new EventSource(`/api/analyze/stream?${params.toString()}`);
    activeSource = eventSource;

    eventSource.addEventListener("stage", (e) => {
      try {
        const data = JSON.parse(e.data);
        const statusEl = document.getElementById("statusLabel");
        if (statusEl && data.label) {
          statusEl.textContent = data.label;
        }
      } catch (_) {}
    });

    eventSource.addEventListener("result", (e) => {
      eventSource.close();
      activeSource = null;
      setLoading(false);
      try {
        const data = JSON.parse(e.data);
        renderResults(data);
      } catch (err) {
        renderError("Received an unreadable response from the server.");
      }
    });

    eventSource.addEventListener("error", (e) => {
      eventSource.close();
      activeSource = null;
      setLoading(false);
      let msg = "Unable to complete analysis right now. Please try again.";
      if (e && e.data) {
        try {
          const parsed = JSON.parse(e.data);
          if (parsed.message) msg = parsed.message;
        } catch (_) {}
      }
      renderError(msg);
    });
  }

  function renderError(message) {
    resultsContainer.innerHTML = `
      <div class="hud-card error-card">
        <div class="error-title">Analysis Interrupted</div>
        <p class="stream-status">${escapeHtml(message)}</p>
      </div>
    `;
  }

  function formatMoney(num, sym) {
    const val = Number(num);
    if (Number.isNaN(val)) return `${sym}0`;
    return `${sym}${val.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;
  }

  function renderResults(data) {
    const a = data.analysis || {};
    const sym = a.currency_symbol || "₹";
    const fairPrice = Number(a.fair_price) || 0;
    const verdict = ["BUY", "WAIT", "SKIP"].includes((a.verdict || "").toUpperCase())
      ? a.verdict.toUpperCase()
      : "WAIT";

    const stores = Array.isArray(a.stores) ? a.stores : [];
    const storesHtml = stores.length
      ? stores
          .map((s) => {
            const price = Number(s.price) || 0;
            const diff = fairPrice > 0 ? price - fairPrice : 0;
            let deltaHtml = "";
            if (fairPrice > 0 && price > 0) {
              if (diff <= 0) {
                deltaHtml = `<span class="delta-pill delta-good">-${formatMoney(Math.abs(diff), sym)} vs fair</span>`;
              } else {
                deltaHtml = `<span class="delta-pill delta-high">+${formatMoney(diff, sym)} vs fair</span>`;
              }
            }
            return `
              <div class="store-row">
                <div>
                  <span class="store-name">${escapeHtml(s.store || "Retailer")}</span>
                  ${s.note ? `<span class="store-note">${escapeHtml(s.note)}</span>` : ""}
                </div>
                <div class="store-price-wrap">
                  <div class="store-price">${formatMoney(price, sym)}</div>
                  ${deltaHtml}
                </div>
              </div>
            `;
          })
          .join("")
      : `<p class="stream-status">No store price breakdown returned.</p>`;

    const pros = (Array.isArray(a.pros) ? a.pros : [])
      .map((p) => `<li class="pro-item">+ ${escapeHtml(p)}</li>`)
      .join("");
    const cons = (Array.isArray(a.cons) ? a.cons : [])
      .map((c) => `<li class="con-item">− ${escapeHtml(c)}</li>`)
      .join("");
    const flags = (Array.isArray(a.red_flags) ? a.red_flags : [])
      .map((f) => `<li class="flag-item">! ${escapeHtml(f)}</li>`)
      .join("");

    const alts = Array.isArray(a.alternatives) ? a.alternatives : [];
    const altsHtml = alts.length
      ? `
        <div class="bento-panel">
          <div class="panel-title">
            <span>Smarter Alternatives</span>
            <span class="quick-label">${alts.length} options</span>
          </div>
          <div class="alt-grid">
            ${alts
              .map(
                (alt) => `
              <div class="alt-card">
                <div class="alt-top">
                  <span>${escapeHtml(alt.name || "Alternative")}</span>
                  <span class="alt-price">${formatMoney(alt.price, sym)}</span>
                </div>
                <p class="alt-why">${escapeHtml(alt.why_better || "")}</p>
              </div>
            `
              )
              .join("")}
          </div>
        </div>
      `
      : "";

    const sentiment = clampScore(a.sentiment_score);
    const valueScore = clampScore(a.value_score);
    const confidence = clampScore(a.confidence);

    const summaryText = `${a.product_name || "Product"} — Verdict: ${verdict}. ${a.verdict_reason || ""} Fair price: ${formatMoney(fairPrice, sym)}.`;

    resultsContainer.innerHTML = `
      <div class="hud-card">
        <div class="verdict-banner">
          <div>
            <div class="category-tag">${escapeHtml(a.category || "Product Analysis")} · ${escapeHtml(data.model || "AI")}</div>
            <h2 class="product-heading">${escapeHtml(a.product_name || productInput.value.trim())}</h2>
          </div>
          <div class="verdict-actions">
            <span class="verdict-badge verdict-${verdict}">VERDICT: ${verdict}</span>
            <button id="copyVerdictBtn" class="btn-ghost" type="button">Copy summary</button>
          </div>
        </div>

        <p class="verdict-reason">${escapeHtml(a.verdict_reason || "")}</p>

        <div class="score-grid">
          <div class="score-box">
            <div class="score-label">Deal Value Score</div>
            <div class="score-val">${valueScore}/100</div>
            <div class="meter-track"><div class="meter-fill" style="width:${valueScore}%"></div></div>
          </div>
          <div class="score-box">
            <div class="score-label">Review Sentiment</div>
            <div class="score-val">${sentiment}/100</div>
            <div class="meter-track"><div class="meter-fill" style="width:${sentiment}%"></div></div>
          </div>
          <div class="score-box">
            <div class="score-label">Analysis Confidence</div>
            <div class="score-val">${confidence}/100</div>
            <div class="meter-track"><div class="meter-fill" style="width:${confidence}%"></div></div>
          </div>
        </div>

        <div class="bento-two">
          <div class="bento-panel">
            <div class="panel-title">
              <span>Retailer Prices</span>
              <span class="quick-label">${escapeHtml(a.best_deal_store ? `Best: ${a.best_deal_store}` : "")}</span>
            </div>
            ${storesHtml}
            <div class="fair-box">
              <div>Fair value benchmark: <strong>${formatMoney(fairPrice, sym)}</strong></div>
              ${a.price_note ? `<div class="store-note">${escapeHtml(a.price_note)}</div>` : ""}
            </div>
          </div>

          <div class="bento-panel">
            <div class="panel-title">
              <span>Review Signal</span>
              <span class="quick-label">${escapeHtml(a.buy_timing_advice || "")}</span>
            </div>
            ${a.review_summary ? `<p class="review-summary">${escapeHtml(a.review_summary)}</p>` : ""}
            <ul class="point-list">
              ${pros}
              ${cons}
              ${flags}
            </ul>
          </div>
        </div>

        ${altsHtml}
      </div>
    `;

    const copyBtn = document.getElementById("copyVerdictBtn");
    if (copyBtn && navigator.clipboard) {
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(summaryText);
          copyBtn.textContent = "Copied ✓";
          setTimeout(() => {
            copyBtn.textContent = "Copy summary";
          }, 1600);
        } catch (_) {}
      });
    }
  }

  function clampScore(val) {
    const n = Number(val);
    if (Number.isNaN(n)) return 0;
    return Math.max(0, Math.min(100, Math.round(n)));
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }
});