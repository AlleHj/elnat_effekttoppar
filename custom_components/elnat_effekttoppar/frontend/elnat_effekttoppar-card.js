/**
 * Version: 2026-12-06 - Skräddarsytt Lovelace-kort för Elnät Effekttoppar (VEAB-modellen)
 * Innehåller både visningskort (<elnat-effekttoppar-card>) och visuell editor (<elnat-effekttoppar-card-editor>).
 */

const CARD_TAG = "elnat-effekttoppar-card";
const EDITOR_TAG = "elnat-effekttoppar-card-editor";
const WS_DOMAIN = "elnat_effekttoppar";
const REFRESH_THROTTLE_MS = 30000;

/**
 * Formaterar ett flyttal med svensk kommateckennotation (t.ex. 6,18).
 */
function formatKw(value, decimals = 2) {
  const num = Number(value || 0);
  return num.toLocaleString("sv-SE", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

/**
 * Flyttar ett ISO-datum ("YYYY-MM-DD") bakåt eller framåt beroende på aktiv vy.
 */
function shiftIsoDate(isoDate, view, direction) {
  const parts = isoDate.split("-").map((p) => parseInt(p, 10));
  const year = parts[0];
  const month = parts[1] - 1;
  const day = parts[2];

  if (view === "day") {
    const dt = new Date(Date.UTC(year, month, day + direction));
    return dt.toISOString().slice(0, 10);
  }
  if (view === "week") {
    const dt = new Date(Date.UTC(year, month, day + direction * 7));
    return dt.toISOString().slice(0, 10);
  }
  if (view === "month") {
    const targetMonthIndex = year * 12 + month + direction;
    const newYear = Math.floor(targetMonthIndex / 12);
    const newMonth = ((targetMonthIndex % 12) + 12) % 12;
    const maxDay = new Date(Date.UTC(newYear, newMonth + 1, 0)).getUTCDate();
    const clampedDay = Math.min(day, maxDay);
    const dt = new Date(Date.UTC(newYear, newMonth, clampedDay));
    return dt.toISOString().slice(0, 10);
  }
  // Årsvy
  const newYear = year + direction;
  const maxDay = new Date(Date.UTC(newYear, month + 1, 0)).getUTCDate();
  const dt = new Date(Date.UTC(newYear, month, Math.min(day, maxDay)));
  return dt.toISOString().slice(0, 10);
}

/**
 * Kontrollerar om visad period redan innehåller dagens datum (för att dölja/visa "Idag"-knappen).
 */
function isViewingCurrentPeriod(targetIso, todayIso, view) {
  if (!targetIso || !todayIso) return true;
  if (view === "day") return targetIso === todayIso;
  if (view === "month") return targetIso.slice(0, 7) === todayIso.slice(0, 7);
  if (view === "year") return targetIso.slice(0, 4) === todayIso.slice(0, 4);
  if (view === "week") {
    const toMonday = (iso) => {
      const [y, m, d] = iso.split("-").map(Number);
      const dt = new Date(Date.UTC(y, m - 1, d));
      const wd = (dt.getUTCDay() + 6) % 7; // Mån=0..Sön=6
      dt.setUTCDate(dt.getUTCDate() - wd);
      return dt.toISOString().slice(0, 10);
    };
    return toMonday(targetIso) === toMonday(todayIso);
  }
  return false;
}

/**
 * Säkert HTML-escaping för text i attribut och tooltips.
 */
function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

class ElnatEffekttopparCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = {};
    this._view = "month";
    this._targetDate = null;
    this._data = null;
    this._error = null;
    this._loading = false;
    this._lastFetchTs = 0;
    this._activeTooltipIdx = null;
  }

  static getConfigElement() {
    return document.createElement(EDITOR_TAG);
  }

  static getStubConfig() {
    return {
      title: "Effekttoppar",
      default_view: "month",
    };
  }

  setConfig(config) {
    if (!config) {
      throw new Error("Ogiltig kortkonfiguration");
    }
    const prevDefaultView = this._config.default_view;
    const prevEntryId = this._config.entry_id;
    this._config = {
      title: "Effekttoppar",
      default_view: "month",
      ...config,
    };

    if (prevDefaultView !== this._config.default_view) {
      const allowed = ["day", "week", "month", "year"];
      this._view = allowed.includes(this._config.default_view)
        ? this._config.default_view
        : "month";
    }

    if (this._hass && prevEntryId !== this._config.entry_id) {
      this._fetchViewData(true);
    } else {
      this._render();
    }
  }

  set hass(hass) {
    const firstBind = !this._hass;
    this._hass = hass;
    const nowMs = Date.now();
    if (firstBind || nowMs - this._lastFetchTs >= REFRESH_THROTTLE_MS) {
      this._fetchViewData(false);
    }
  }

  getCardSize() {
    return 6;
  }

  async _fetchViewData(force = false) {
    if (!this._hass) return;
    if (this._loading && !force) return;

    this._loading = true;
    this._lastFetchTs = Date.now();

    const payload = {
      type: `${WS_DOMAIN}/get_view_data`,
      view: this._view,
    };
    if (this._config.entry_id) {
      payload.entry_id = this._config.entry_id;
    }
    if (this._targetDate) {
      payload.target_date = this._targetDate;
    }

    try {
      const result = await this._hass.callWS(payload);
      this._data = result;
      this._targetDate = result.target_date;
      this._error = null;
    } catch (err) {
      this._error = err?.message || "Kunde inte hämta effektdata från Home Assistant.";
    } finally {
      this._loading = false;
      this._render();
    }
  }

  _setView(newView, newDate = null) {
    this._view = newView;
    if (newDate) {
      this._targetDate = newDate;
    }
    this._activeTooltipIdx = null;
    this._fetchViewData(true);
  }

  _navigatePeriod(direction) {
    const baseDate =
      this._targetDate ||
      this._data?.today_date ||
      new Date().toISOString().slice(0, 10);
    this._targetDate = shiftIsoDate(baseDate, this._view, direction);
    this._activeTooltipIdx = null;
    this._fetchViewData(true);
  }

  _goToday() {
    this._targetDate = this._data?.today_date || null;
    this._activeTooltipIdx = null;
    this._fetchViewData(true);
  }

  _buildChartSvg(data) {
    const bars = data.bars || [];
    if (!bars.length) {
      return `<div class="empty-state">Ingen mätdata registrerad för perioden ännu.</div>`;
    }

    const view = data.view;
    const svgW = 720;
    const svgH = 246;
    const padLeft = 44;
    const padRight = 16;
    const padTop = 26;
    const padBottom = 34;
    const plotW = svgW - padLeft - padRight;
    const plotH = svgH - padTop - padBottom;

    // Bestäm maxvärde för Y-axeln med mjuk marginal upptill
    let maxVal = 1.0;
    for (const b of bars) {
      if (view === "day") {
        maxVal = Math.max(maxVal, b.kw || 0);
      } else if (view === "year") {
        maxVal = Math.max(maxVal, b.veab_avg_kw || 0, b.max_raw_kw || 0);
      } else {
        maxVal = Math.max(maxVal, b.valid_kw || 0, b.raw_kw || 0);
      }
    }
    if (view === "month" && data.is_active_month && data.monthly_average_kw > 0) {
      maxVal = Math.max(maxVal, data.monthly_average_kw);
    }

    const niceStep =
      maxVal <= 2 ? 0.5 : maxVal <= 5 ? 1 : maxVal <= 10 ? 2 : maxVal <= 20 ? 5 : 10;
    const yMax = Math.max(niceStep * 2, Math.ceil((maxVal * 1.12) / niceStep) * niceStep);

    const yPos = (val) => padTop + plotH - Math.min(1, Math.max(0, val / yMax)) * plotH;
    const barSlotW = plotW / bars.length;
    const barW = Math.max(
      2.5,
      Math.min(38, barSlotW * (bars.length > 40 ? 0.78 : bars.length > 20 ? 0.72 : 0.62))
    );
    const radius = Math.min(5, barW / 2);

    // Horisontella stödlinjer
    let gridLines = "";
    const stepsCount = 4;
    for (let i = 0; i <= stepsCount; i++) {
      const v = (yMax / stepsCount) * i;
      const y = yPos(v);
      const label = v % 1 === 0 ? `${v}` : formatKw(v, 1);
      gridLines += `
        <line x1="${padLeft}" y1="${y.toFixed(1)}" x2="${svgW - padRight}" y2="${y.toFixed(1)}" class="grid-line" />
        <text x="${padLeft - 8}" y="${(y + 4).toFixed(1)}" class="axis-y-label">${label}</text>
      `;
    }

    // Staplar + eventuella gråa skuggstaplar för högre natt-/helgtoppar
    let barsSvg = "";
    bars.forEach((b, idx) => {
      const cx = padLeft + idx * barSlotW + barSlotW / 2;
      const x = cx - barW / 2;

      let primaryKw = 0;
      let shadowKw = 0;
      let status = b.status;
      let rankBadge = b.month_rank;

      if (view === "day") {
        primaryKw = b.kw || 0;
      } else if (view === "year") {
        primaryKw = b.is_active_month ? b.veab_avg_kw || 0 : b.max_raw_kw || 0;
        shadowKw = b.has_higher_raw_peak ? b.max_raw_kw || 0 : 0;
        rankBadge = null;
      } else {
        // week eller month
        primaryKw = b.has_valid_window ? b.valid_kw || 0 : b.raw_kw || 0;
        shadowKw = b.has_higher_night_peak ? b.raw_kw || 0 : 0;
      }

      // Skuggstapel bakom vardagsstapeln om natt-toppen var högre än dag-toppen
      if (shadowKw > primaryKw && shadowKw > 0) {
        const sy = yPos(shadowKw);
        const sh = Math.max(2, padTop + plotH - sy);
        barsSvg += `
          <rect
            x="${x.toFixed(1)}"
            y="${sy.toFixed(1)}"
            width="${barW.toFixed(1)}"
            height="${sh.toFixed(1)}"
            rx="${radius.toFixed(1)}"
            class="bar-shadow-night"
          />
        `;
      }

      // Huvudstapel
      if (primaryKw > 0) {
        const py = yPos(primaryKw);
        const ph = Math.max(2.5, padTop + plotH - py);
        let fillAttr = "url(#grad-valid)";
        if (status === "top_peak" || (status === "day_peak" && b.is_month_top_n)) {
          fillAttr = "url(#grad-top-peak)";
        } else if (status === "day_peak") {
          fillAttr = "url(#grad-day-peak)";
        } else if (status === "inactive_gray") {
          fillAttr = "var(--veab-gray-bar)";
        }

        const currentCls = b.is_current_hour ? "bar-current-hour" : "";
        barsSvg += `
          <rect
            x="${x.toFixed(1)}"
            y="${py.toFixed(1)}"
            width="${barW.toFixed(1)}"
            height="${ph.toFixed(1)}"
            rx="${radius.toFixed(1)}"
            fill="${fillAttr}"
            class="bar-main ${currentCls}"
          />
        `;

        // Badge #1, #2, #3 ovanför månadens toppstaplar
        if (rankBadge && (view === "month" || view === "week" || view === "day")) {
          const badgeY = Math.max(12, py - 6);
          barsSvg += `
            <text x="${cx.toFixed(1)}" y="${badgeY.toFixed(1)}" class="peak-rank-badge">#${rankBadge}</text>
          `;
        }
      }

      // X-axeln: glesa ut etiketter snyggt vid många staplar (24/31/96)
      let showLabel = true;
      let axisText = b.label || "";
      if (view === "day") {
        if (bars.length > 24) {
          axisText = b.axis_label || "";
          showLabel = axisText !== "" && b.hour % 3 === 0;
        } else {
          axisText = String(b.hour).padStart(2, "0");
          showLabel = b.hour % 2 === 0;
        }
      } else if (view === "month") {
        showLabel =
          b.day_number === 1 ||
          b.day_number % 5 === 0 ||
          b.day_number === bars.length;
      }

      if (showLabel && axisText) {
        barsSvg += `
          <text x="${cx.toFixed(1)}" y="${(svgH - 11).toFixed(1)}" class="axis-x-label">${escapeHtml(axisText)}</text>
        `;
      }

      // Osynlig bred interaktionszon för hover, touch och drill-down-klick
      const clickableCls =
        view === "week" || view === "month" || view === "year" ? "clickable-zone" : "";
      barsSvg += `
        <rect
          x="${(padLeft + idx * barSlotW).toFixed(1)}"
          y="${padTop}"
          width="${barSlotW.toFixed(1)}"
          height="${plotH}"
          fill="transparent"
          class="bar-hit-zone ${clickableCls}"
          data-idx="${idx}"
        />
      `;
    });

    // Streckad horisontell referenslinje i månadsvyn för Månadens VEAB-snitt
    let avgLineSvg = "";
    if (view === "month" && data.is_active_month && data.monthly_average_kw > 0) {
      const ay = yPos(data.monthly_average_kw);
      avgLineSvg = `
        <line
          x1="${padLeft}"
          y1="${ay.toFixed(1)}"
          x2="${svgW - padRight}"
          y2="${ay.toFixed(1)}"
          class="avg-ref-line"
        />
        <g transform="translate(${svgW - padRight - 88}, ${(Math.max(padTop + 2, ay - 18)).toFixed(1)})">
          <rect width="86" height="16" rx="8" class="avg-ref-pill" />
          <text x="43" y="11.5" class="avg-ref-text">Snitt ${formatKw(data.monthly_average_kw)} kW</text>
        </g>
      `;
    }

    return `
      <div class="chart-wrapper">
        <svg viewBox="0 0 ${svgW} ${svgH}" preserveAspectRatio="none" class="veab-svg">
          <defs>
            <linearGradient id="grad-top-peak" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#F59E0B" />
              <stop offset="100%" stop-color="#EA580C" />
            </linearGradient>
            <linearGradient id="grad-day-peak" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#FBBF24" />
              <stop offset="100%" stop-color="#D97706" />
            </linearGradient>
            <linearGradient id="grad-valid" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#60A5FA" />
              <stop offset="100%" stop-color="#2563EB" />
            </linearGradient>
          </defs>
          ${gridLines}
          ${barsSvg}
          ${avgLineSvg}
        </svg>
        <div class="tooltip-layer" id="veab-tooltip" hidden></div>
      </div>
    `;
  }

  _buildTooltipHtml(bar, view) {
    if (!bar) return "";
    if (view === "day") {
      const meta = bar.tooltip_meta || {};
      const liveBadge = meta.is_current_hour ? `<span class="tt-live">Pågående</span>` : "";
      return `
        <div class="tt-title">${escapeHtml(meta.date_label)} • ${escapeHtml(bar.time_window)} ${liveBadge}</div>
        <div class="tt-value">${formatKw(bar.kw)} kW</div>
        <div class="tt-reason">${escapeHtml(meta.reason)}</div>
      `;
    }
    if (view === "year") {
      const mainVal = bar.is_active_month ? bar.veab_avg_kw : bar.max_raw_kw;
      const mainLbl = bar.is_active_month ? "VEAB månadssnitt" : "Högsta timme (sommar)";
      const extraRaw =
        bar.is_active_month && bar.max_raw_kw > 0
          ? `<div class="tt-sub">Högsta enskilda timme: ${formatKw(bar.max_raw_kw)} kW</div>`
          : "";
      const statusTxt = bar.is_active_month
        ? `Aktiv vintermånad (${bar.recorded_peaks_count} toppar)`
        : "Räknas ej av VEAB (Sommarperiod apr–okt)";
      return `
        <div class="tt-title">${escapeHtml(bar.full_label)}</div>
        <div class="tt-value">${formatKw(mainVal)} kW <span class="tt-unit-note">${mainLbl}</span></div>
        ${extraRaw}
        <div class="tt-reason">${escapeHtml(statusTxt)} • Klicka för månadsvy</div>
      `;
    }

    // week eller month
    const shownKw = bar.has_valid_window ? bar.valid_kw : bar.raw_kw;
    const shownWin = bar.has_valid_window
      ? bar.valid_window || "Ingen last 07–20"
      : bar.raw_window || "00:00–24:00";
    const nightNote = bar.has_higher_night_peak
      ? `<div class="tt-sub">Natt-/helgtopp (räknas ej): ${formatKw(bar.raw_kw)} kW (${escapeHtml(bar.raw_window || "")})</div>`
      : "";
    return `
      <div class="tt-title">${escapeHtml(bar.full_label)} • ${escapeHtml(shownWin)}</div>
      <div class="tt-value">${formatKw(shownKw)} kW</div>
      ${nightNote}
      <div class="tt-reason">${escapeHtml(bar.reason)} • Klicka för dagsvy</div>
    `;
  }

  _bindInteractions() {
    const root = this.shadowRoot;
    if (!root) return;

    root.querySelectorAll("[data-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const v = btn.getAttribute("data-view");
        if (v && v !== this._view) {
          this._setView(v);
        }
      });
    });

    const prevBtn = root.getElementById("nav-prev");
    const nextBtn = root.getElementById("nav-next");
    const todayBtn = root.getElementById("nav-today");
    if (prevBtn) prevBtn.addEventListener("click", () => this._navigatePeriod(-1));
    if (nextBtn) nextBtn.addEventListener("click", () => this._navigatePeriod(1));
    if (todayBtn) todayBtn.addEventListener("click", () => this._goToday());

    // Klick på Topp #1/#2/#3-brickorna hoppar direkt till den dagens Dagsvy
    root.querySelectorAll("[data-jump-date]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const jumpDate = chip.getAttribute("data-jump-date");
        if (jumpDate) {
          this._setView("day", jumpDate);
        }
      });
    });

    const tooltipEl = root.getElementById("veab-tooltip");
    const bars = this._data?.bars || [];
    const view = this._data?.view;

    const showTooltip = (idx) => {
      if (!tooltipEl || idx < 0 || idx >= bars.length) return;
      tooltipEl.innerHTML = this._buildTooltipHtml(bars[idx], view);
      tooltipEl.hidden = false;
      const pct = ((idx + 0.5) / bars.length) * 100;
      const clampedPct = Math.min(82, Math.max(18, pct));
      tooltipEl.style.left = `${clampedPct}%`;
    };

    const hideTooltip = () => {
      if (tooltipEl) tooltipEl.hidden = true;
    };

    root.querySelectorAll(".bar-hit-zone").forEach((zone) => {
      const idx = parseInt(zone.getAttribute("data-idx"), 10);
      zone.addEventListener("pointerenter", (ev) => {
        if (ev.pointerType === "mouse") showTooltip(idx);
      });
      zone.addEventListener("pointerleave", (ev) => {
        if (ev.pointerType === "mouse") hideTooltip();
      });
      zone.addEventListener("click", (ev) => {
        const bar = bars[idx];
        if (!bar) return;
        // På touch-enhet: första trycket visar tooltip, andra trycket (eller mus-klick) navigerar
        if (ev.pointerType && ev.pointerType !== "mouse" && this._activeTooltipIdx !== idx) {
          this._activeTooltipIdx = idx;
          showTooltip(idx);
          return;
        }
        if ((view === "week" || view === "month") && bar.date) {
          this._setView("day", bar.date);
        } else if (view === "year" && bar.target_date) {
          this._setView("month", bar.target_date);
        } else {
          showTooltip(idx);
        }
      });
    });
  }

  _render() {
    if (!this.shadowRoot) return;
    const title = this._config.title || this._data?.title || "Effekttoppar";
    const data = this._data;
    const isCurrentPeriod = data
      ? isViewingCurrentPeriod(data.target_date, data.today_date, this._view)
      : true;

    let bodyHtml = "";
    if (this._error) {
      bodyHtml = `<div class="error-banner">${escapeHtml(this._error)}</div>`;
    } else if (!data) {
      bodyHtml = `<div class="loading-state">Laddar effekttoppar…</div>`;
    } else {
      const peaks = data.top_peaks || [];
      const maxChips = Math.min(3, data.peaks_count || 3);
      let chipsHtml = "";
      for (let rank = 1; rank <= maxChips; rank++) {
        const p = peaks.find((item) => item.rank === rank);
        if (p) {
          const shortWin = (p.time_window || "").replace(":00", "").replace(":00", "");
          chipsHtml += `
            <button class="peak-chip active" data-jump-date="${escapeHtml(p.date)}" title="Klicka för att öppna ${escapeHtml(p.date)}">
              <span class="chip-rank">#${rank}</span>
              <span class="chip-kw">${formatKw(p.kw)} kW</span>
              <span class="chip-meta">${escapeHtml(p.day_month_label)} • ${escapeHtml(shortWin)}</span>
            </button>
          `;
        } else {
          chipsHtml += `
            <div class="peak-chip empty">
              <span class="chip-rank">#${rank}</span>
              <span class="chip-kw">– kW</span>
              <span class="chip-meta">${data.is_active_month ? "Ej registrerad än" : "Sommarfri"}</span>
            </div>
          `;
        }
      }

      const startH = String(data.settings?.day_start_hour ?? 7).padStart(2, "0");
      const endH = String(data.settings?.day_end_hour ?? 20).padStart(2, "0");

      const kpiHeroHtml = data.is_active_month
        ? `
          <div class="kpi-main">
            <div class="kpi-label">Månadens VEAB-snitt (${escapeHtml(data.month_label)})</div>
            <div class="kpi-value-row">
              <span class="kpi-number">${formatKw(data.monthly_average_kw)}</span>
              <span class="kpi-unit">kW</span>
              <span class="kpi-pill-active">Topp ${data.recorded_peaks_count}/${data.peaks_count} dygn</span>
            </div>
          </div>
        `
        : `
          <div class="kpi-main">
            <div class="kpi-label">Effektavgift (${escapeHtml(data.month_label)})</div>
            <div class="summer-badge">
              <span class="summer-dot"></span>
              Sommarperiod (apr–okt) – Ingen effektavgift
            </div>
          </div>
        `;

      bodyHtml = `
        <div class="date-nav-row">
          <div class="date-nav-controls">
            <button class="icon-btn" id="nav-prev" aria-label="Föregående period">‹</button>
            <span class="period-title">${escapeHtml(data.period_label)}</span>
            <button class="icon-btn" id="nav-next" aria-label="Nästa period">›</button>
          </div>
          ${!isCurrentPeriod ? `<button class="today-btn" id="nav-today">Idag</button>` : ""}
        </div>

        <div class="kpi-section">
          ${kpiHeroHtml}
          <div class="peaks-grid">
            ${chipsHtml}
          </div>
        </div>

        ${this._buildChartSvg(data)}

        <div class="legend-row">
          <span class="legend-item"><i class="dot dot-peak"></i>Topp 1–${data.peaks_count || 3} (VEAB)</span>
          <span class="legend-item"><i class="dot dot-valid"></i>Vardag ${startH}–${endH}</span>
          <span class="legend-item"><i class="dot dot-gray"></i>Räknas ej (Helg/Natt/Sommar)</span>
          ${this._view === "month" && data.is_active_month ? `<span class="legend-item"><i class="dash-sample"></i>Månadssnitt</span>` : ""}
        </div>
      `;
    }

    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          --veab-amber: #F59E0B;
          --veab-coral: #EA580C;
          --veab-blue: #3B82F6;
          --veab-gray-bar: rgba(148, 163, 184, 0.34);
          --veab-shadow-bar: rgba(148, 163, 184, 0.22);
          --veab-surface-subtle: rgba(148, 163, 184, 0.10);
        }
        ha-card {
          padding: 18px 18px 14px;
          overflow: hidden;
          color: var(--primary-text-color);
          background: var(--ha-card-background, var(--card-background-color, #1e1e24));
        }
        .header-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          flex-wrap: wrap;
          margin-bottom: 10px;
        }
        .card-title {
          font-size: 1.08rem;
          font-weight: 600;
          letter-spacing: -0.01em;
          margin: 0;
        }
        .segmented-control {
          display: inline-flex;
          background: var(--veab-surface-subtle);
          border-radius: 10px;
          padding: 3px;
          gap: 2px;
        }
        .seg-btn {
          border: none;
          background: transparent;
          color: var(--secondary-text-color);
          font-size: 0.78rem;
          font-weight: 600;
          padding: 5px 11px;
          border-radius: 7px;
          cursor: pointer;
          transition: background 0.16s ease, color 0.16s ease;
        }
        .seg-btn:hover {
          color: var(--primary-text-color);
        }
        .seg-btn.active {
          background: var(--primary-color, #3B82F6);
          color: #ffffff;
          box-shadow: 0 1px 4px rgba(0, 0, 0, 0.22);
        }
        .date-nav-row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          margin-bottom: 14px;
          min-height: 30px;
        }
        .date-nav-controls {
          display: inline-flex;
          align-items: center;
          gap: 8px;
        }
        .icon-btn {
          width: 28px;
          height: 28px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, rgba(148, 163, 184, 0.2));
          background: var(--veab-surface-subtle);
          color: var(--primary-text-color);
          font-size: 1.15rem;
          line-height: 1;
          cursor: pointer;
          display: inline-flex;
          align-items: center;
          justify-content: center;
        }
        .icon-btn:hover {
          border-color: var(--primary-color, #3B82F6);
        }
        .period-title {
          font-size: 0.92rem;
          font-weight: 600;
        }
        .today-btn {
          border: 1px solid var(--divider-color, rgba(148, 163, 184, 0.25));
          background: transparent;
          color: var(--primary-color, #3B82F6);
          font-size: 0.76rem;
          font-weight: 600;
          padding: 4px 10px;
          border-radius: 999px;
          cursor: pointer;
        }
        .kpi-section {
          display: flex;
          flex-direction: column;
          gap: 10px;
          padding: 12px 14px;
          border-radius: 12px;
          background: var(--veab-surface-subtle);
          border: 1px solid var(--divider-color, rgba(148, 163, 184, 0.14));
          margin-bottom: 14px;
        }
        .kpi-label {
          font-size: 0.75rem;
          text-transform: uppercase;
          letter-spacing: 0.04em;
          color: var(--secondary-text-color);
          margin-bottom: 3px;
          font-weight: 600;
        }
        .kpi-value-row {
          display: flex;
          align-items: baseline;
          gap: 6px;
          flex-wrap: wrap;
        }
        .kpi-number {
          font-size: 1.85rem;
          font-weight: 700;
          letter-spacing: -0.02em;
          line-height: 1.1;
        }
        .kpi-unit {
          font-size: 0.95rem;
          font-weight: 600;
          color: var(--secondary-text-color);
        }
        .kpi-pill-active {
          margin-left: auto;
          font-size: 0.73rem;
          font-weight: 600;
          padding: 3px 9px;
          border-radius: 999px;
          background: rgba(245, 158, 11, 0.16);
          color: #F59E0B;
        }
        .summer-badge {
          display: inline-flex;
          align-items: center;
          gap: 8px;
          padding: 6px 12px;
          border-radius: 999px;
          background: rgba(16, 185, 129, 0.15);
          color: #10B981;
          font-size: 0.83rem;
          font-weight: 600;
          margin-top: 2px;
          width: fit-content;
        }
        .summer-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          background: #10B981;
        }
        .peaks-grid {
          display: grid;
          grid-template-columns: repeat(3, minmax(0, 1fr));
          gap: 8px;
        }
        @media (max-width: 520px) {
          .peaks-grid {
            grid-template-columns: 1fr;
          }
        }
        .peak-chip {
          display: flex;
          flex-direction: column;
          align-items: flex-start;
          gap: 2px;
          padding: 8px 10px;
          border-radius: 10px;
          background: var(--ha-card-background, var(--card-background-color));
          border: 1px solid var(--divider-color, rgba(148, 163, 184, 0.16));
          text-align: left;
          color: var(--primary-text-color);
        }
        button.peak-chip.active {
          cursor: pointer;
          transition: border-color 0.15s ease, transform 0.15s ease;
        }
        button.peak-chip.active:hover {
          border-color: var(--veab-amber);
          transform: translateY(-1px);
        }
        .chip-rank {
          font-size: 0.7rem;
          font-weight: 700;
          color: var(--veab-amber);
        }
        .peak-chip.empty .chip-rank {
          color: var(--secondary-text-color);
        }
        .chip-kw {
          font-size: 0.96rem;
          font-weight: 700;
        }
        .chip-meta {
          font-size: 0.71rem;
          color: var(--secondary-text-color);
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
          max-width: 100%;
        }
        .chart-wrapper {
          position: relative;
          width: 100%;
          height: 236px;
          margin-bottom: 8px;
        }
        .veab-svg {
          width: 100%;
          height: 100%;
          overflow: visible;
        }
        .grid-line {
          stroke: var(--divider-color, rgba(148, 163, 184, 0.16));
          stroke-width: 1;
          stroke-dasharray: 3 3;
        }
        .axis-y-label {
          fill: var(--secondary-text-color);
          font-size: 11px;
          text-anchor: end;
        }
        .axis-x-label {
          fill: var(--secondary-text-color);
          font-size: 10.5px;
          text-anchor: middle;
        }
        .bar-main {
          transition: opacity 0.15s ease;
        }
        .bar-current-hour {
          stroke: var(--primary-text-color);
          stroke-width: 1.2;
          stroke-dasharray: 2 2;
        }
        .bar-shadow-night {
          fill: var(--veab-shadow-bar);
          stroke: rgba(148, 163, 184, 0.45);
          stroke-width: 1;
          stroke-dasharray: 2 2;
        }
        .peak-rank-badge {
          fill: var(--veab-amber);
          font-size: 10.5px;
          font-weight: 700;
          text-anchor: middle;
        }
        .avg-ref-line {
          stroke: var(--veab-amber);
          stroke-width: 1.5;
          stroke-dasharray: 5 4;
        }
        .avg-ref-pill {
          fill: rgba(245, 158, 11, 0.92);
        }
        .avg-ref-text {
          fill: #111827;
          font-size: 9.8px;
          font-weight: 700;
          text-anchor: middle;
        }
        .clickable-zone {
          cursor: pointer;
        }
        .tooltip-layer {
          position: absolute;
          top: 6px;
          transform: translateX(-50%);
          background: var(--ha-card-background, var(--card-background-color, #1f2937));
          color: var(--primary-text-color);
          border: 1px solid var(--divider-color, rgba(148, 163, 184, 0.35));
          box-shadow: 0 8px 24px rgba(0, 0, 0, 0.28);
          border-radius: 10px;
          padding: 8px 11px;
          font-size: 0.76rem;
          pointer-events: none;
          z-index: 5;
          min-width: 185px;
          max-width: 265px;
        }
        .tt-title {
          font-weight: 600;
          color: var(--secondary-text-color);
          margin-bottom: 2px;
        }
        .tt-live {
          background: rgba(59, 130, 246, 0.2);
          color: #60A5FA;
          padding: 1px 5px;
          border-radius: 4px;
          font-size: 0.68rem;
          margin-left: 4px;
        }
        .tt-value {
          font-size: 1.04rem;
          font-weight: 700;
          margin-bottom: 2px;
        }
        .tt-unit-note {
          font-size: 0.72rem;
          font-weight: 500;
          color: var(--secondary-text-color);
        }
        .tt-sub {
          font-size: 0.72rem;
          color: var(--veab-amber);
          margin-bottom: 2px;
        }
        .tt-reason {
          font-size: 0.71rem;
          color: var(--secondary-text-color);
        }
        .legend-row {
          display: flex;
          flex-wrap: wrap;
          gap: 12px;
          padding-top: 8px;
          border-top: 1px solid var(--divider-color, rgba(148, 163, 184, 0.14));
          font-size: 0.73rem;
          color: var(--secondary-text-color);
        }
        .legend-item {
          display: inline-flex;
          align-items: center;
          gap: 5px;
        }
        .dot {
          display: inline-block;
          width: 8px;
          height: 8px;
          border-radius: 50%;
        }
        .dot-peak {
          background: linear-gradient(180deg, #F59E0B, #EA580C);
        }
        .dot-valid {
          background: #3B82F6;
        }
        .dot-gray {
          background: rgba(148, 163, 184, 0.55);
        }
        .dash-sample {
          display: inline-block;
          width: 14px;
          border-top: 2px dashed #F59E0B;
        }
        .loading-state, .empty-state, .error-banner {
          padding: 28px 12px;
          text-align: center;
          font-size: 0.86rem;
          color: var(--secondary-text-color);
        }
        .error-banner {
          color: var(--error-color, #EF4444);
        }
      </style>
      <ha-card>
        <div class="header-row">
          <h2 class="card-title">${escapeHtml(title)}</h2>
          <div class="segmented-control" role="tablist" aria-label="Tidsperiod">
            <button class="seg-btn ${this._view === "day" ? "active" : ""}" data-view="day">Dag</button>
            <button class="seg-btn ${this._view === "week" ? "active" : ""}" data-view="week">Vecka</button>
            <button class="seg-btn ${this._view === "month" ? "active" : ""}" data-view="month">Månad</button>
            <button class="seg-btn ${this._view === "year" ? "active" : ""}" data-view="year">År</button>
          </div>
        </div>
        ${bodyHtml}
      </ha-card>
    `;

    this._bindInteractions();
  }
}

/**
 * Visuell kort-editor för Home Assistants "Lägg till kort"-dialog.
 */
class ElnatEffekttopparCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = {};
    this._entries = [];
    this._loadedEntries = false;
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._loadedEntries && hass) {
      this._loadedEntries = true;
      hass
        .callWS({ type: `${WS_DOMAIN}/list_entries` })
        .then((res) => {
          this._entries = res?.entries || [];
          this._render();
        })
        .catch(() => {
          this._entries = [];
        });
    }
  }

  _emitConfig(patch) {
    const updated = { ...this._config, ...patch };
    if (!updated.entry_id) {
      delete updated.entry_id;
    }
    this._config = updated;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: updated },
        bubbles: true,
        composed: true,
      })
    );
  }

  _render() {
    if (!this.shadowRoot) return;
    const curTitle = this._config.title ?? "Effekttoppar";
    const curView = this._config.default_view ?? "month";
    const curEntry = this._config.entry_id ?? "";

    const entryOptions = [
      `<option value="" ${curEntry === "" ? "selected" : ""}>Automatisk (första instansen)</option>`,
      ...this._entries.map(
        (e) =>
          `<option value="${escapeHtml(e.entry_id)}" ${curEntry === e.entry_id ? "selected" : ""}>${escapeHtml(e.title)} (${escapeHtml(e.source_entity)})</option>`
      ),
    ].join("");

    this.shadowRoot.innerHTML = `
      <style>
        .editor-form {
          display: flex;
          flex-direction: column;
          gap: 14px;
          padding: 8px 0;
          color: var(--primary-text-color);
        }
        label {
          display: flex;
          flex-direction: column;
          gap: 5px;
          font-size: 0.85rem;
          font-weight: 500;
        }
        input, select {
          padding: 8px 10px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, rgba(148, 163, 184, 0.4));
          background: var(--card-background-color, #1e1e24);
          color: var(--primary-text-color);
          font-size: 0.9rem;
        }
      </style>
      <div class="editor-form">
        <label>
          Kortrubrik
          <input type="text" id="ed-title" value="${escapeHtml(curTitle)}" />
        </label>
        <label>
          Mätinstans
          <select id="ed-entry">${entryOptions}</select>
        </label>
        <label>
          Standardvy vid öppning
          <select id="ed-view">
            <option value="day" ${curView === "day" ? "selected" : ""}>Dag</option>
            <option value="week" ${curView === "week" ? "selected" : ""}>Vecka</option>
            <option value="month" ${curView === "month" ? "selected" : ""}>Månad</option>
            <option value="year" ${curView === "year" ? "selected" : ""}>År</option>
          </select>
        </label>
      </div>
    `;

    this.shadowRoot.getElementById("ed-title")?.addEventListener("input", (e) => {
      this._emitConfig({ title: e.target.value });
    });
    this.shadowRoot.getElementById("ed-entry")?.addEventListener("change", (e) => {
      this._emitConfig({ entry_id: e.target.value });
    });
    this.shadowRoot.getElementById("ed-view")?.addEventListener("change", (e) => {
      this._emitConfig({ default_view: e.target.value });
    });
  }
}

if (!customElements.get(CARD_TAG)) {
  customElements.define(CARD_TAG, ElnatEffekttopparCard);
}
if (!customElements.get(EDITOR_TAG)) {
  customElements.define(EDITOR_TAG, ElnatEffekttopparCardEditor);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === CARD_TAG)) {
  window.customCards.push({
    type: CARD_TAG,
    name: "Elnät Effekttoppar (VEAB)",
    description:
      "Visar effekttoppar, månadssnitt och tariffstatus per dag, vecka, månad och år enligt Växjö Energis säsongsmodell.",
    preview: true,
  });
}
