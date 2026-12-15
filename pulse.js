/* ==========================================================================
   The Pulse — renders data/pulse.json into <section id="pulse">
   No libraries. Re-checks for fresh data every 10 minutes while the page is open.
   ========================================================================== */
(function () {
  "use strict";

  var root = document.getElementById("pulse");
  if (!root) return;
  var DATA_URL = root.getAttribute("data-src") || "data/pulse.json";
  var lastStamp = null;

  /* ---------- small helpers ---------- */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function safeUrl(u) { return /^https?:\/\//i.test(u || "") ? esc(u) : "#"; }
  function num(v, dp) {
    if (v == null || isNaN(v)) return "–";
    return Number(v).toLocaleString("en-US", { minimumFractionDigits: dp, maximumFractionDigits: dp });
  }
  function ago(iso) {
    if (!iso) return "";
    var mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
    if (mins < 1) return "just now";
    if (mins < 60) return mins + " min ago";
    var h = Math.round(mins / 60);
    if (h < 24) return h + (h === 1 ? " hour ago" : " hours ago");
    var d = Math.round(h / 24);
    return d + (d === 1 ? " day ago" : " days ago");
  }
  function niceDate(iso) {
    if (!iso) return "";
    var d = new Date(iso.length === 10 ? iso + "T12:00:00" : iso);
    return d.toLocaleDateString("en-ZA", { day: "numeric", month: "short", year: "numeric" });
  }
  function monthYear(iso) {
    if (!iso) return "";
    var d = new Date(iso.slice(0, 10) + "T12:00:00");
    return d.toLocaleDateString("en-ZA", { month: "long", year: "numeric" });
  }
  function spark(values, rising) {
    if (!values || values.length < 3) return '<svg class="pulse-spark" aria-hidden="true"></svg>';
    var min = Math.min.apply(null, values), max = Math.max.apply(null, values), span = max - min || 1;
    var pts = values.map(function (v, i) {
      return (i / (values.length - 1) * 62 + 1).toFixed(1) + "," + (24 - (v - min) / span * 22).toFixed(1);
    }).join(" ");
    var col = rising ? "#00d639" : "#ff5a5f";
    return '<svg class="pulse-spark" viewBox="0 0 64 26" aria-hidden="true"><polyline fill="none" stroke="' + col +
      '" stroke-width="1.6" stroke-linejoin="round" stroke-linecap="round" points="' + pts + '"/></svg>';
  }
  function arrow(dir) {
    if (dir > 0) return '<span class="pulse-arrow-up" title="Up on previous reading">▲</span>';
    if (dir < 0) return '<span class="pulse-arrow-down" title="Down on previous reading">▼</span>';
    return "";
  }
  function stale(item) { return item && item.stale ? ' <span class="pulse-stale" title="Source unavailable on last run — showing last good value">• delayed</span>' : ""; }

  /* ---------- section renderers ---------- */
  function renderIndicators(d) {
    var ind = d.indicators || {};
    var order = [
      ["repo", 2, true, "date"], ["cpi", 1, true, "month"], ["real_repo", 2, false, "month"], ["prime", 2, false, "date"],
      ["bond10", 2, false, "date"], ["ppi", 1, false, "month"]
    ];
    var html = order.map(function (o) {
      var it = ind[o[0]];
      if (!it || it.value == null) return "";
      var when = o[3] === "month" ? monthYear(it.date) : niceDate(it.date);
      return '<div class="pulse-kpi pulse-glass pulse-reveal' + (o[2] ? " is-key" : "") + '">' +
        '<div class="pulse-kpi-label">' + esc(it.label) + "</div>" +
        '<div class="pulse-kpi-value">' + num(it.value, o[1]) + '<span class="unit">' + esc(it.unit) + "</span></div>" +
        '<div class="pulse-kpi-meta">' + arrow(it.direction) + "<span>" + esc(it.source) + " · " + esc(when) + "</span>" + stale(it) + "</div></div>";
    }).join("");
    (d.quarterly || []).forEach(function (q) {
      var dir = q.previous == null ? 0 : (q.value > q.previous ? 1 : q.value < q.previous ? -1 : 0);
      html += '<div class="pulse-kpi pulse-glass pulse-reveal">' +
        '<div class="pulse-kpi-label">' + esc(q.label) + "</div>" +
        '<div class="pulse-kpi-value">' + num(q.value, 1) + '<span class="unit">' + esc(q.unit) + "</span></div>" +
        '<div class="pulse-kpi-meta">' + arrow(dir) + "<span>" + esc(q.source) + " · " + esc(q.period) +
        (q.previous != null ? " (prev " + num(q.previous, 1) + q.unit + ")" : "") + "</span></div></div>";
    });
    return html || '<div class="pulse-empty">Indicators are loading — check back shortly.</div>';
  }

  function marketRows(items, kind) {
    if (!items || !items.length) return '<div class="pulse-empty">Updating…</div>';
    return items.map(function (m) {
      var pctUnit = m.unit === "%";
      var dp = kind === "fx" ? (m.value < 5 ? 3 : 2) : (m.value >= 1000 ? 0 : 2);
      var prefix = kind === "fx" ? "R" : (kind === "commodities" ? "$" : "");
      var suffix = pctUnit ? "%" : "";
      var c = m.change_pct;
      // For rand crosses a rising number means a WEAKER rand, so colour it red.
      var good = c == null ? null : (kind === "fx" ? c < 0 : c > 0);
      var cls = c == null || Math.abs(c) < 0.005 ? "" : (good ? " good" : " bad");
      var chg = c == null ? "–" : (c > 0 ? "+" : "") + num(c, 2) + "%";
      var series = m.spark || [];
      var rising = series.length > 1 ? series[series.length - 1] >= series[0] : true;
      if (kind === "fx") rising = !rising;
      return '<div class="pulse-row"><div class="pulse-row-name">' + esc(m.label) +
        "<small>" + esc(pctUnit ? "yield" : m.unit || (m.official ? "SARB fix R" + num(m.official, 2) : "")) + stale(m) + "</small></div>" +
        '<div class="pulse-row-val">' + prefix + num(m.value, dp) + suffix + "</div>" +
        '<div class="pulse-chg' + cls + '">' + chg + "</div>" + spark(series, rising) + "</div>";
    }).join("");
  }

  function renderMarkets(d) {
    var mk = d.markets || {};
    return '<div class="pulse-market pulse-glass pulse-reveal"><h4>The rand</h4>' + marketRows(mk.fx, "fx") +
      '<div class="pulse-note">Red = rand weaker today. 1-month trend shown.</div></div>' +
      '<div class="pulse-market pulse-glass pulse-reveal"><h4>Commodities</h4>' + marketRows(mk.commodities, "commodities") + "</div>" +
      '<div class="pulse-market pulse-glass pulse-reveal"><h4>Markets</h4>' + marketRows(mk.equities, "equities") + "</div>";
  }

  function stories(list) {
    if (!list || !list.length) return '<div class="pulse-empty">Fetching the latest headlines…</div>';
    return list.map(function (n) {
      var tags = (n.hot ? '<span class="pulse-tag hot">Breaking</span>' : "") + (n.new && !n.hot ? '<span class="pulse-tag new">New</span>' : "");
      return '<a class="pulse-story pulse-glass pulse-reveal" href="' + safeUrl(n.link) + '" target="_blank" rel="noopener">' +
        '<div class="pulse-story-meta">' + tags + "<span>" + esc(n.source) + " · " + esc(ago(n.published)) + "</span></div>" +
        '<p class="pulse-story-title">' + esc(n.title) + "</p>" +
        (n.summary ? '<p class="pulse-story-sum">' + esc(n.summary) + "</p>" : "") +
        '<span class="pulse-story-link">Read the full article →</span></a>';
    }).join("");
  }

  function renderNews(d) {
    var nw = d.news || {};
    var sarb = (d.sarb_news || []).map(function (s) {
      return '<a href="' + safeUrl(s.link) + '" target="_blank" rel="noopener">' + esc(s.title) + "<span>" + esc(niceDate(s.published)) + "</span></a>";
    }).join("");
    return '<div><h4>South Africa</h4>' + stories(nw.local) +
      (sarb ? '<div class="pulse-sarb pulse-glass pulse-reveal"><h4>From the Reserve Bank</h4>' + sarb + "</div>" : "") + "</div>" +
      '<div><h4>The world</h4>' + stories(nw.international) + "</div>";
  }

  /* Below The Headline: fills the site's own Writing section (outside #pulse).
     Newest post becomes the big featured card; the static cards stay as a fallback. */
  function renderWriting(d) {
    var box = document.querySelector("[data-pulse='writing']");
    var posts = (d.writing || []).filter(function (p) { return p.title && p.link; });
    if (!box || !posts.length) return;
    box.innerHTML = posts.slice(0, 4).map(function (p, i) {
      var month = p.published ? new Date(p.published).toLocaleDateString("en-ZA", { month: "long", year: "numeric" }) : "";
      return '<a class="essay ' + (i ? "sm " : "") + 'glass rise" href="' + safeUrl(p.link) + '" target="_blank" rel="noopener">' +
        '<div class="k">Below The Headline · ' + (i ? esc(month) : "Latest") + "</div>" +
        "<blockquote>" + esc(p.title) + "</blockquote>" +
        (p.subtitle && p.title.toLowerCase().indexOf(p.subtitle.replace(/[.…]+$/, "").toLowerCase()) !== 0 ? "<p>" + esc(p.subtitle) + "</p>" : "") +
        '<div class="go">Read on Below The Headline →</div></a>';
    }).join("");
    var els = box.querySelectorAll(".rise");
    if (!("IntersectionObserver" in window)) { Array.prototype.forEach.call(els, function (e) { e.classList.add("in"); }); return; }
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
    }, { threshold: 0.15 });
    Array.prototype.forEach.call(els, function (e) { io.observe(e); });
  }

  function renderTicker(d) {
    var el = root.querySelector("[data-pulse='ticker']");
    var notes = d.highlights || [];
    if (!notes.length) { el.hidden = true; return; }
    el.hidden = false;
    var items = notes.map(function (n) { return "<span>" + esc(n) + "</span>"; }).join("");
    el.innerHTML = '<div class="pulse-ticker-track">' + items + items + "</div>"; // doubled for a seamless loop
  }

  /* ---------- reveal on scroll ---------- */
  var observer = "IntersectionObserver" in window ? new IntersectionObserver(function (entries) {
    entries.forEach(function (e) {
      if (e.isIntersecting) { e.target.classList.add("is-in"); observer.unobserve(e.target); }
    });
  }, { threshold: 0.12 }) : null;

  function armReveal() {
    var els = root.querySelectorAll(".pulse-reveal:not(.is-in)");
    Array.prototype.forEach.call(els, function (el, i) {
      el.style.transitionDelay = Math.min(i % 6, 5) * 70 + "ms";
      if (observer) observer.observe(el); else el.classList.add("is-in");
    });
  }

  function setUpdated(iso) {
    var el = root.querySelector("[data-pulse='updated']");
    if (el) el.innerHTML = "Updated <b>" + esc(ago(iso)) + "</b>";
  }

  function render(d) {
    root.querySelector("[data-pulse='kpis']").innerHTML = renderIndicators(d);
    root.querySelector("[data-pulse='markets']").innerHTML = renderMarkets(d);
    root.querySelector("[data-pulse='news']").innerHTML = renderNews(d);
    renderWriting(d);
    renderTicker(d);
    setUpdated(d.updated_at);
    armReveal();
  }

  function load() {
    // cache-buster so visitors see the hourly update, not a stale CDN copy
    fetch(DATA_URL + "?t=" + Math.floor(Date.now() / 300000), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        if (d.updated_at !== lastStamp) { lastStamp = d.updated_at; render(d); }
      })
      .catch(function () {
        var el = root.querySelector("[data-pulse='updated']");
        if (el && !lastStamp) el.textContent = "Live data unavailable right now";
      });
  }

  load();
  setInterval(load, 10 * 60 * 1000);
  setInterval(function () { if (lastStamp) setUpdated(lastStamp); }, 60 * 1000);
})();
