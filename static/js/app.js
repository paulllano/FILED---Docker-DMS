/* FILED. — front-end behaviour (vanilla JS, no build step).
 *
 * Everything here is an enhancement: every link and form still works with
 * JavaScript off, because the server renders full pages for each URL.
 *
 *   theme ........ day / night switch, saved in localStorage
 *   toasts ....... dismiss Django messages, show client-side notices
 *   health ....... polls /health/ to show whether the database is reachable
 *   records ...... three-pane selection, sliding marker, history, keyboard
 *   filter ....... instant filter of the rows on the page while typing
 *   dialogs ...... remove confirmation, quick look, command palette
 *   filing ....... drop files anywhere (multi-file queue) + single upload form
 */
(function () {
  "use strict";

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  // Set by the head script: follows the device's "reduce motion" setting unless the user chose (Ctrl K → animations)
  var reduceMotion = document.documentElement.classList.contains("still");

  function setMotion(on) {
    var root = document.documentElement;
    try { localStorage.setItem("filed-motion", on ? "on" : "off"); } catch (e) {}
    root.classList.toggle("still", !on);
    root.classList.toggle("motion-on", on);
    reduceMotion = !on;
  }
  var NEW_KEY = "filed-new-ids";
  var FLASH_KEY = "filed-flash";

  function csrfToken() {
    var input = $("form[data-csrf] input[name=csrfmiddlewaretoken]") || $("input[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  function humanSize(bytes) {
    if (bytes < 1024) return bytes + " bytes";
    var units = ["KB", "MB", "GB"], i = -1;
    do { bytes /= 1024; i++; } while (bytes >= 1024 && i < units.length - 1);
    return bytes.toFixed(bytes < 10 ? 1 : 0) + " " + units[i];
  }

  function extOf(name) {
    var dot = name.lastIndexOf(".");
    return dot > -1 ? name.slice(dot + 1).toLowerCase() : "";
  }

  function kindOf(ext) {
    var map = { pdf: "pdf", doc: "doc", docx: "doc", xls: "sheet", xlsx: "sheet", csv: "sheet",
      ppt: "slide", pptx: "slide", png: "image", jpg: "image", jpeg: "image", gif: "image", txt: "text", zip: "archive" };
    return map[ext] || "";
  }

  function titleFromFilename(name) {
    var base = name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
    return (base.charAt(0).toUpperCase() + base.slice(1)).slice(0, 200) || "Untitled";
  }

  function isTyping(el) {
    if (!el) return false;
    var tag = el.tagName;
    return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
  }

  /* ------------------------------------------------------------------ theme */
  function initTheme() {
    var root = document.documentElement;
    $$("[data-theme-toggle]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var next = root.dataset.theme === "night" ? "day" : "night";
        function apply() {
          root.dataset.theme = next;
          try { localStorage.setItem("filed-theme", next); } catch (e) {}
        }
        // The new theme sweeps across on a slant behind a red edge (view transition)
        if (reduceMotion || !document.startViewTransition) { apply(); return; }
        root.classList.add("theme-wipe");
        var done = function () { root.classList.remove("theme-wipe"); };
        document.startViewTransition(apply).finished.then(done, done);
      });
    });
  }

  /* ----------------------------------------------------------------- motion */
  var BANNER_KEY = "filed-banner";
  var bannerShown = false;

  // Record numbers roll into place like a mechanical numbering stamp
  function rollNumber(el, delay) {
    if (!el || reduceMotion) return;
    var text = el.textContent.trim();
    if (!/\d/.test(text)) return;
    var reels = [];
    el.textContent = "";
    el.classList.add("odometer");
    text.split("").forEach(function (ch) {
      if (!/\d/.test(ch)) { el.appendChild(document.createTextNode(ch)); return; }
      var wheel = document.createElement("span");
      var reel = document.createElement("span");
      wheel.className = "odo";
      reel.className = "odo-reel";
      for (var k = 0; k < 20; k++) reel.appendChild(document.createElement("span")).textContent = String(k % 10);
      wheel.appendChild(reel);
      el.appendChild(wheel);
      reels.push({ reel: reel, digit: Number(ch) });
    });
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        reels.forEach(function (r, i) {
          r.reel.style.transitionDelay = (delay + i * 90) + "ms";
          r.reel.style.transform = "translateY(" + (-(10 + r.digit) * 1.25) + "em)";
        });
      });
    });
    setTimeout(function () { el.textContent = text; el.classList.remove("odometer"); }, delay + reels.length * 90 + 1100);
  }

  // After filing: a slanted band slams across with a big FILED!
  function queueBanner(ref, line) {
    try { sessionStorage.setItem(BANNER_KEY, JSON.stringify({ ref: ref || "", line: line || "" })); } catch (e) {}
  }

  function initBanner() {
    var data = null;
    try { data = JSON.parse(sessionStorage.getItem(BANNER_KEY) || "null"); sessionStorage.removeItem(BANNER_KEY); } catch (e) {}
    if (!data || reduceMotion) return;
    var banner = document.createElement("div");
    banner.className = "banner";
    banner.setAttribute("aria-hidden", "true");
    banner.innerHTML = '<span class="banner-band banner-red"></span><span class="banner-band banner-ink"></span>' +
      '<div class="banner-text"><p class="banner-word">FILED<b>!</b></p><p class="banner-sub mono"></p></div>';
    var sub = $(".banner-sub", banner);
    if (data.ref) {
      var ref = document.createElement("span");
      ref.className = "banner-ref";
      ref.textContent = data.ref;
      sub.appendChild(ref);
    }
    if (data.line) sub.appendChild(document.createTextNode(" " + data.line));
    document.body.appendChild(banner);
    document.documentElement.classList.add("banner-on");
    bannerShown = true;
    rollNumber($(".banner-ref", banner), 380);
    setTimeout(function () { banner.remove(); }, 1500);
  }

  // A tiny sheet flies from the filing queue into the folder it was filed under
  function bumpCount(link) {
    var count = link && $(".count", link);
    if (!count) return;
    var n = parseInt(count.textContent, 10);
    count.textContent = String(isNaN(n) ? 1 : n + 1);
    count.classList.remove("bump"); void count.offsetWidth; count.classList.add("bump");
  }

  function flyToFolder(fromEl, folderId, kind, label) {
    var all = $('.folders [data-folder-id=""]');
    var target = $('.folders [data-folder-id="' + (folderId || "") + '"]') || all;
    function land() { bumpCount(target); if (target !== all) bumpCount(all); }
    if (!target) return;
    var a = fromEl.getBoundingClientRect(), b = target.getBoundingClientRect();
    if (reduceMotion || !document.body.animate || !b.width) { land(); return; }
    var sheet = document.createElement("span");
    sheet.className = "mini flyer";
    sheet.dataset.kind = kind || "";
    sheet.innerHTML = "<b></b>";
    sheet.firstChild.textContent = label || "";
    sheet.style.left = a.left + "px";
    sheet.style.top = (a.top + a.height / 2 - 19) + "px";
    document.body.appendChild(sheet);
    var dx = b.left + 22 - a.left, dy = b.top + b.height / 2 - (a.top + a.height / 2);
    var flight = sheet.animate([
      { transform: "translate(0, 0) rotate(0deg) scale(1)", opacity: 1 },
      { transform: "translate(" + (dx * 0.45 + 90) + "px, " + dy * 0.45 + "px) rotate(-14deg) scale(1.15)", opacity: 1, offset: 0.45 },
      { transform: "translate(" + dx + "px, " + dy + "px) rotate(-26deg) scale(.3)", opacity: 0.25 }
    ], { duration: 760, easing: "cubic-bezier(.45, 0, .25, 1)" });
    flight.onfinish = function () { sheet.remove(); land(); };
  }

  // REJECTED / ON FILE stamps that slam down on a refused file
  function slamStamp(host, text, tone) {
    if (!host) return;
    var old = $(".slam", host);
    if (old) old.remove();
    var stamp = document.createElement("span");
    stamp.className = "slam" + (tone ? " slam-" + tone : "");
    stamp.textContent = text;
    host.appendChild(stamp);
  }

  // Activity log: entries (and the timeline line) appear as they scroll into view
  function initReveal() {
    var list = $(".timeline-page");
    if (!list || reduceMotion || !("IntersectionObserver" in window)) return;
    list.classList.add("is-observed");
    var observer = new IntersectionObserver(function (entries) {
      var n = 0;
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        entry.target.style.setProperty("--d", Math.min(n++, 10) * 45 + "ms");
        entry.target.classList.add("in-view");
        observer.unobserve(entry.target);
      });
    }, { rootMargin: "0px 0px -5% 0px" });
    $$("li", list).forEach(function (li) { observer.observe(li); });
  }

  /* ----------------------------------------------------------------- toasts */
  var toastBox = null;

  function dismissToast(toast) {
    if (!toast || toast.classList.contains("is-leaving")) return;
    toast.classList.add("is-leaving");
    setTimeout(function () { toast.remove(); }, reduceMotion ? 0 : 260);
  }

  function wireToast(toast) {
    var close = $(".toast-close", toast);
    if (close) close.addEventListener("click", function () { dismissToast(toast); });
    setTimeout(function () { dismissToast(toast); }, toast.classList.contains("toast-error") ? 9000 : 5000);
  }

  function toast(message, level) {
    if (!toastBox) return;
    var el = document.createElement("div");
    el.className = "toast toast-" + (level || "success");
    el.setAttribute("role", "status");
    var text = document.createElement("span");
    text.textContent = message;
    var close = document.createElement("button");
    close.className = "toast-close";
    close.type = "button";
    close.setAttribute("aria-label", "Dismiss");
    close.innerHTML = '<svg class="i"><use href="#i-x"/></svg>';
    el.appendChild(text);
    el.appendChild(close);
    toastBox.appendChild(el);
    wireToast(el);
  }

  function initToasts() {
    toastBox = $("#toasts");
    $$(".toast", toastBox).forEach(wireToast);
    try {
      var flash = sessionStorage.getItem(FLASH_KEY);
      if (flash) { sessionStorage.removeItem(FLASH_KEY); toast(flash); }
    } catch (e) {}
  }

  /* ----------------------------------------------------------------- health */
  function initHealth() {
    var box = $("[data-health-url]");
    if (!box) return;
    var text = $("[data-status-text]", box);
    var worker = $("[data-worker-status]");
    var workerText = worker && $("[data-worker-text]", worker);
    var url = box.dataset.healthUrl;
    var lastBusy = -1;

    function setWorker(queue) {
      if (!worker) return;
      if (!queue) {
        worker.classList.remove("is-ok"); worker.classList.add("is-down");
        workerText.textContent = "worker unknown";
        return;
      }
      var busy = queue.queued + queue.running;
      var alive = queue.workers.length;
      worker.classList.toggle("is-ok", alive > 0);
      worker.classList.toggle("is-down", alive === 0);
      workerText.textContent = alive
        ? "worker ×" + alive + " · " + (busy ? busy + " in queue" : "idle")
        : "worker offline" + (queue.queued ? " · " + queue.queued + " waiting" : "");
      worker.title = alive ? "Running in: " + queue.workers.join(", ") : "No worker container is running. Uploads wait in the queue.";
      // The queue just drained: show the results on rows still marked as being read
      if (busy === 0 && (lastBusy > 0 || $(".row.is-processing"))) refreshProcessingRows();
      lastBusy = busy;
    }

    function check() {
      fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" })
        .then(function (r) { return r.json().catch(function () { return {}; }); })
        .then(function (data) {
          var db = data.database || {};
          var ok = !!db.connected;
          box.classList.toggle("is-ok", ok);
          box.classList.toggle("is-down", !ok);
          text.textContent = ok ? db.engine + " @ " + db.host + " · live" : "database unreachable";
          setWorker(ok ? data.queue : null);
        })
        .catch(function () {
          box.classList.remove("is-ok");
          box.classList.add("is-down");
          text.textContent = "web server unreachable";
          setWorker(null);
        });
    }
    check();
    setInterval(check, 4000);
  }

  // Swap in fresh thumbnails/dates for rows the worker has finished with
  var refreshing = false;
  function refreshProcessingRows() {
    var pending = $$(".row.is-processing");
    if (!pending.length || refreshing) return;
    refreshing = true;
    fetch(location.href, { headers: { "X-Requested-With": "fetch" }, cache: "no-store" })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        var fresh = new DOMParser().parseFromString(html, "text/html");
        pending.forEach(function (row) {
          var next = fresh.querySelector('.row[data-id="' + row.dataset.id + '"]');
          if (!next || next.classList.contains("is-processing")) return;
          [".mini", ".c-date", ".c-title-text"].forEach(function (sel) {
            var a = $(sel, row), b = next.querySelector(sel);
            if (a && b) a.innerHTML = b.innerHTML;
          });
          row.classList.remove("is-processing");
          row.classList.add("just-read");
        });
      })
      .catch(function () {})
      .then(function () { refreshing = false; });
  }

  /* ---------------------------------------------------------------- dialogs */
  function openDialog(dialog) {
    if (!dialog || dialog.open) return;
    dialog.classList.remove("is-closing");
    dialog.showModal();
  }

  function closeDialog(dialog) {
    if (!dialog || !dialog.open) return;
    if (reduceMotion) { dialog.close(); return; }
    dialog.classList.add("is-closing");
    setTimeout(function () { dialog.classList.remove("is-closing"); dialog.close(); }, 150);
  }

  function initDialogs() {
    $$("dialog.modal").forEach(function (dialog) {
      // Esc: animate out instead of the browser's instant close
      dialog.addEventListener("cancel", function (e) { e.preventDefault(); closeDialog(dialog); });
      // Click on the backdrop closes
      dialog.addEventListener("click", function (e) { if (e.target === dialog) closeDialog(dialog); });
      $$("[data-close]", dialog).forEach(function (btn) {
        btn.addEventListener("click", function () { closeDialog(dialog); });
      });
    });

    // Remove confirmation: any [data-confirm] link or button opens it
    var confirmModal = $("#confirm-modal");
    document.addEventListener("click", function (e) {
      var trigger = e.target.closest("[data-confirm]");
      if (!trigger || !confirmModal) return;
      e.preventDefault();
      openConfirm(trigger.dataset);
    });

    // Quick look buttons in the record pane
    document.addEventListener("click", function (e) {
      var trigger = e.target.closest("[data-quicklook]");
      if (!trigger) return;
      e.preventDefault();
      openLook(trigger.dataset);
    });

    // "See more" on a document's text preview: expand to the full text, then collapse again
    document.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-text-more]");
      if (!btn) return;
      var card = btn.closest(".text-card");
      var body = card && $(".text-card-body", card);
      if (!card || !body) return;
      var open = !card.classList.contains("is-open");
      card.classList.toggle("is-open", open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      btn.innerHTML = open ? 'See less <span aria-hidden="true">↑</span>' : 'See more <span aria-hidden="true">↓</span>';
      body.scrollTop = 0;
      if (!open) card.scrollIntoView({ block: "nearest", behavior: reduceMotion ? "auto" : "smooth" });
    });
  }

  var pendingToss = null;

  function openConfirm(data) {
    var modal = $("#confirm-modal");
    if (!modal) return;
    $("[data-confirm-form]", modal).action = data.url;
    $("[data-confirm-ref]", modal).textContent = data.ref || "";
    $("[data-confirm-title]", modal).textContent = data.title || "Are you sure?";
    $("[data-confirm-message]", modal).textContent = data.message || "";
    $("[data-confirm-submit]", modal).textContent = data.submit || "Remove";
    // After trashing from the records page, come back to the same folder/search
    var next = $("[data-confirm-next]", modal);
    next.value = data.rowId && records.ledger ? $(".brand").getAttribute("href") + location.search : "";
    pendingToss = data.rowId ? rowById(data.rowId) : null;
    openDialog(modal);
  }

  function initConfirmSubmit() {
    var form = $("[data-confirm-form]");
    if (!form) return;
    form.addEventListener("submit", function (e) {
      var row = pendingToss;
      if (!row || reduceMotion) return;
      e.preventDefault();
      closeDialog($("#confirm-modal"));
      row.classList.add("is-tossed");          // the row is thrown toward the trash...
      var count = $("[data-trash-count]");
      if (count) {                              // ...and the trash counter bumps
        count.textContent = String((parseInt(count.textContent, 10) || 0) + 1);
        count.classList.remove("bump"); void count.offsetWidth; count.classList.add("bump");
      }
      setTimeout(function () { form.submit(); }, 340);
    });
  }

  function openLook(data) {
    var modal = $("#look-modal");
    if (!modal) return;
    var body = $("[data-look-body]", modal);
    $("[data-look-ref]", modal).textContent = data.ref || "";
    $("[data-look-title]", modal).textContent = data.title || "";
    $("[data-look-download]", modal).href = data.download || "#";
    body.innerHTML = "";

    if (!data.url) {
      body.innerHTML = '<div class="look-none"><p class="empty-line">This file type can’t be shown in the browser.</p><p class="muted">Download it to open it.</p></div>';
    } else {
      var loading = document.createElement("p");
      loading.className = "look-loading";
      loading.textContent = "Fetching from the archive…";
      var media = document.createElement(data.type === "image" ? "img" : "iframe");
      media.className = "look-media is-loading";
      media.src = data.url;
      if (data.type === "image") media.alt = data.title || "";
      else media.title = data.title || "Preview";
      media.addEventListener("load", function () { media.classList.remove("is-loading"); loading.remove(); });
      body.appendChild(loading);
      body.appendChild(media);
    }
    openDialog(modal);
  }

  // Stop iframes (PDF viewers) when the quick look closes
  function initLookCleanup() {
    var modal = $("#look-modal");
    if (modal) modal.addEventListener("close", function () { $("[data-look-body]", modal).innerHTML = ""; });
  }

  /* ---------------------------------------------------------------- records */
  var records = {
    body: null, marker: null, pane: null, rows: [], selected: null, request: 0
  };

  function visibleRows() {
    return records.rows.filter(function (r) { return !r.hidden; });
  }

  function moveMarker(row) {
    var m = records.marker;
    if (!m) return;
    if (!row || row.hidden) { m.classList.remove("is-on"); return; }
    m.style.transform = "translateY(" + row.offsetTop + "px)";
    m.style.height = row.offsetHeight + "px";
    m.classList.add("is-on");
  }

  function markSelected(row) {
    records.rows.forEach(function (r) {
      var on = r === row;
      r.classList.toggle("is-selected", on);
      if (on) r.setAttribute("aria-current", "true"); else r.removeAttribute("aria-current");
    });
    records.selected = row;
    moveMarker(row);
  }

  function swapPane(html, keepScroll) {
    var pane = records.pane;
    var scroll = pane.scrollTop;
    pane.innerHTML = html;          // the new .pane element plays its slanted wipe (CSS)
    pane.scrollTop = keepScroll ? scroll : 0;
    paneReady(pane, !!keepScroll);
  }

  // Everything a freshly rendered pane needs: bars, counters, tabs, processing watch
  function paneReady(root, quiet) {
    readyBars(root);
    if (!quiet) countUp(root);
    showTab(root, currentTab);
    watchProcessing(root);
  }

  /* Tabs in the record pane; the chosen tab sticks while moving between records */
  var currentTab = "details";
  function showTab(root, name) {
    var tabs = $$("[data-tab]", root);
    if (!tabs.length) return;
    if (!$('[data-tab="' + name + '"]', root)) name = "details";
    tabs.forEach(function (t) {
      var on = t.dataset.tab === name;
      t.classList.toggle("is-active", on);
      t.setAttribute("aria-selected", on ? "true" : "false");
    });
    $$("[data-panel]", root).forEach(function (p) { p.classList.toggle("is-active", p.dataset.panel === name); });
  }

  function initTabs() {
    document.addEventListener("click", function (e) {
      var tab = e.target.closest("[data-tab]");
      if (!tab) return;
      currentTab = tab.dataset.tab;
      showTab(tab.closest(".pane") || document, currentTab);
    });
  }

  /* While the worker reads the open record, check back and refresh when it is done */
  var processingTimer = null;
  function watchProcessing(root) {
    clearTimeout(processingTimer);
    var article = $("[data-processing]", root);
    if (!article) return;
    var url = article.dataset.processing;
    var id = article.dataset.paneId;
    processingTimer = setTimeout(function poll() {
      fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" }, cache: "no-store" })
        .then(function (r) { return r.ok ? r.text() : Promise.reject(r.status); })
        .then(function (html) {
          var current = $("[data-pane-id]", records.pane);
          if (!current || current.dataset.paneId !== id) return;      // user moved on
          if (html.indexOf("data-processing=") > -1) { processingTimer = setTimeout(poll, 2500); return; }
          swapPane(html, true);
          var preview = $(".pane-preview", records.pane);
          if (preview) preview.classList.add("just-read");   // the thumbnail "develops"
          refreshProcessingRows();
        })
        .catch(function () { processingTimer = setTimeout(poll, 5000); });
    }, 2500);
  }

  /* Figures count up quickly when the overview appears */
  function countUp(root) {
    if (reduceMotion) return;
    $$("[data-count-up]", root).forEach(function (el) {
      var target = parseInt(el.dataset.countUp, 10) || 0;
      if (target < 2) return;
      var start = performance.now(), duration = 650;
      (function frame(now) {
        var t = Math.min(1, (now - start) / duration);
        el.textContent = String(Math.round(target * (1 - Math.pow(1 - t, 3))));
        if (t < 1) requestAnimationFrame(frame);
      })(start);
    });
  }

  function loadPane(url) {
    var ticket = ++records.request;
    return fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) { if (ticket === records.request) swapPane(html); });
  }

  function select(row, opts) {
    opts = opts || {};
    if (!row) return;
    markSelected(row);
    if (opts.focus !== false) row.focus({ preventScroll: true });
    row.scrollIntoView({ block: "nearest" });
    document.title = row.dataset.record + " " + row.dataset.title + " · FILED.";
    if (opts.push !== false && location.pathname + location.search !== row.getAttribute("href")) {
      history.pushState({ id: row.dataset.id }, "", row.getAttribute("href"));
    }
    loadPane(row.dataset.pane).catch(function () { location.href = row.getAttribute("href"); });
  }

  function deselect(opts) {
    opts = opts || {};
    if (!records.selected) return;
    markSelected(null);
    var url = new URL(location.href);
    var target = $(".brand").getAttribute("href") + url.search;
    if (opts.push !== false) history.pushState({ id: null }, "", target);
    document.title = (records.ledger.dataset.folderName || "All records") + " · FILED.";
    if (records.ledger.dataset.filtered) {
      // Same as the server renders for a filtered list with nothing open
      records.request++;
      swapPane('<article class="pane pane-empty"><p class="empty-line">Select a record to see it here.</p>' +
        '<p class="hint">Use <kbd>↑</kbd> <kbd>↓</kbd> to move through the list and <kbd>Space</kbd> to preview.</p></article>');
    } else {
      loadPane(records.overviewUrl);
    }
  }

  function rowById(id) {
    return records.rows.filter(function (r) { return r.dataset.id === String(id); })[0] || null;
  }

  function step(delta) {
    var rows = visibleRows();
    if (!rows.length) return;
    var i = rows.indexOf(records.selected);
    var next = i === -1 ? (delta > 0 ? rows[0] : rows[rows.length - 1]) : rows[Math.min(rows.length - 1, Math.max(0, i + delta))];
    if (next !== records.selected) select(next);
  }

  function quickLookSelected() {
    var r = records.selected;
    if (!r) return;
    openLook({ url: r.dataset.preview, type: r.dataset.previewType, title: r.dataset.title, ref: r.dataset.record, download: r.dataset.download });
  }

  function confirmSelected() {
    var r = records.selected;
    if (!r) return;
    openConfirm({
      url: r.dataset.delete, ref: r.dataset.record, rowId: r.dataset.id, submit: "Move to trash",
      title: "Move “" + r.dataset.title + "” to the trash?",
      message: "It leaves the list now. You can restore it from the trash for 30 days, then it is removed for good."
    });
  }

  function initRecords() {
    records.ledger = $("[data-ledger]");
    records.pane = $("[data-pane-root]");
    if (!records.ledger || !records.pane) return;
    records.body = $("[data-ledger-body]");
    records.marker = $("[data-marker]");
    records.rows = $$("[data-row]");
    records.overviewUrl = records.ledger.dataset.overviewUrl;
    records.selected = $(".row.is-selected");

    // Rows filed a moment ago (by the drop queue or the upload form) get a stamp
    try {
      var fresh = JSON.parse(sessionStorage.getItem(NEW_KEY) || "[]");
      sessionStorage.removeItem(NEW_KEY);
      fresh.forEach(function (id) {
        var r = rowById(id);
        if (!r) return;
        r.classList.add("is-new");
        rollNumber($(".c-no", r), bannerShown ? 1250 : 380);
      });
    } catch (e) {}

    if (records.marker) {
      records.marker.style.transition = "none";
      moveMarker(records.selected);
      requestAnimationFrame(function () { records.marker.style.transition = ""; });
      window.addEventListener("resize", function () { moveMarker(records.selected); });
    }
    if (records.selected) records.selected.scrollIntoView({ block: "nearest" });

    records.rows.forEach(function (row) {
      row.addEventListener("click", function (e) {
        if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return; // let "open in new tab" work
        e.preventDefault();
        if (row === records.selected) return;
        select(row);
      });
      row.addEventListener("dblclick", function (e) { e.preventDefault(); quickLookSelected(); });
    });

    // "Recently filed" links in the overview pane select the row if it's on the page
    records.pane.addEventListener("click", function (e) {
      var link = e.target.closest("[data-select-id]");
      if (!link) return;
      var row = rowById(link.dataset.selectId);
      if (row && !row.hidden) { e.preventDefault(); select(row); }
    });

    window.addEventListener("popstate", function () {
      var m = location.pathname.match(/\/documents\/(\d+)\/?$/);
      if (m) {
        var row = rowById(m[1]);
        if (row) select(row, { push: false });
        else location.reload();
      } else {
        deselect({ push: false });
      }
    });

    paneReady(records.pane);
  }

  // Folder bars grow once, after the pane is on screen
  function readyBars(root) {
    var bars = $(".folder-bars", root);
    if (!bars) return;
    requestAnimationFrame(function () { requestAnimationFrame(function () { bars.classList.add("is-ready"); }); });
  }

  /* ------------------------------------------------------------ live filter */
  function initFilter() {
    var input = $("[data-live-filter]");
    if (!input || !records.rows.length) return;
    var empty = $("[data-filter-empty]");
    var count = $(".folder-tab .mono");
    var total = records.rows.length;

    input.addEventListener("input", function () {
      var terms = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
      var shown = 0;
      records.rows.forEach(function (row) {
        var hay = row.dataset.search;
        var match = terms.every(function (t) { return hay.indexOf(t) > -1; });
        row.hidden = !match;
        if (match) shown++;
      });
      if (empty) empty.hidden = shown > 0;
      if (count) count.textContent = terms.length ? shown + " of " + total : String(total);
      moveMarker(records.selected);
    });
  }

  /* --------------------------------------------------------------- keyboard */
  function initKeyboard() {
    document.addEventListener("keydown", function (e) {
      var anyOpen = $("dialog[open]");
      var key = e.key;

      // Ctrl/Cmd+K opens the palette from anywhere
      if ((e.ctrlKey || e.metaKey) && key.toLowerCase() === "k") {
        e.preventDefault();
        if (anyOpen && anyOpen.id === "palette") closeDialog(anyOpen);
        else { if (anyOpen) closeDialog(anyOpen); openPalette(); }
        return;
      }
      if (anyOpen) {
        // Space toggles quick look closed again, like a desktop file viewer
        if (anyOpen.id === "look-modal" && key === " ") { e.preventDefault(); closeDialog(anyOpen); }
        return;
      }

      var search = $("[data-shortcut-search]");
      if (isTyping(e.target)) {
        if (key === "Escape" && e.target === search) {
          search.blur();
          if (search.value && records.rows.length) { search.value = ""; search.dispatchEvent(new Event("input")); }
        }
        if (key === "ArrowDown" && e.target === search && records.rows.length) {
          e.preventDefault();
          if (records.selected && !records.selected.hidden) records.selected.focus();
          else select(visibleRows()[0]);
        }
        return;
      }
      if (e.altKey || e.ctrlKey || e.metaKey) return;

      if (key === "/") { if (search) { e.preventDefault(); search.focus(); search.select(); } return; }
      if (!records.rows.length) return;
      // Space on a focused button or link presses it (e.g. "See more"), not quick look
      if (key === " " && e.target !== records.selected && e.target.closest && e.target.closest("button, a[href]")) return;

      switch (key) {
        case "ArrowDown": case "j": e.preventDefault(); step(1); break;
        case "ArrowUp": case "k": e.preventDefault(); step(-1); break;
        case "Home": e.preventDefault(); select(visibleRows()[0]); break;
        case "End": e.preventDefault(); var v = visibleRows(); select(v[v.length - 1]); break;
        case " ": if (records.selected) { e.preventDefault(); quickLookSelected(); } break;
        case "Enter": if (records.selected && document.activeElement === records.selected) { e.preventDefault(); quickLookSelected(); } break;
        case "e": case "E": if (records.selected) location.href = records.selected.dataset.edit; break;
        case "d": case "D": if (records.selected) location.href = records.selected.dataset.download; break;
        case "Delete": case "Backspace": if (records.selected) { e.preventDefault(); confirmSelected(); } break;
        case "Escape": deselect(); break;
      }
    });
  }

  /* -------------------------------------------------------- command palette */
  var palette = { dialog: null, input: null, list: null, items: [], active: 0 };

  function paletteCommands() {
    var cmds = [];
    var upload = $("[data-file-picker]");
    cmds.push({ group: "Actions", label: "File documents…", hint: "upload", run: function () { pickFiles(); } });
    if (upload) cmds.push({ group: "Actions", label: "Open the upload form", hint: "form", href: upload.getAttribute("href") });
    cmds.push({ group: "Actions", label: "Switch day / night", hint: "theme", run: function () { $("[data-theme-toggle]").click(); } });
    cmds.push({
      group: "Actions", label: reduceMotion ? "Turn animations on" : "Turn animations off", hint: "motion", search: "animation motion effects",
      run: function () {
        var on = reduceMotion;
        setMotion(on);
        toast(on ? "Animations are on for FILED. on this browser." : "Animations are off. FILED. stays still on this browser.");
      }
    });
    $$(".sidebar .side-link").forEach(function (link) {
      cmds.push({ group: "Go to", label: $(".folder-name", link).textContent, hint: link.getAttribute("href"), href: link.getAttribute("href") });
    });
    cmds.push({ group: "Actions", label: "Search the whole archive", hint: "/", run: function () { var s = $("[data-shortcut-search]"); if (s) { s.focus(); s.select(); } } });
    cmds.push({ group: "Actions", label: "Check service health (JSON)", hint: "/health/", href: $("[data-health-url]").dataset.healthUrl });

    $$(".folders .folder:not(.side-link)").forEach(function (f) {
      cmds.push({ group: "Folders", label: $(".folder-name", f).textContent, hint: $(".count", f).textContent + " records", href: f.getAttribute("href") });
    });
    records.rows.forEach(function (row) {
      cmds.push({ group: "Records on this page", label: row.dataset.title, ref: row.dataset.record, search: row.dataset.search,
        run: function () { select(row); } });
    });
    return cmds;
  }

  function renderPalette() {
    var q = palette.input.value.toLowerCase().trim();
    var terms = q.split(/\s+/).filter(Boolean);
    var all = paletteCommands();
    var matches = all.filter(function (c) {
      var hay = (c.label + " " + (c.ref || "") + " " + (c.search || "") + " " + c.group).toLowerCase();
      return terms.every(function (t) { return hay.indexOf(t) > -1; });
    });
    if (!q) matches = matches.filter(function (c) { return c.group !== "Records on this page"; }).concat(
      matches.filter(function (c) { return c.group === "Records on this page"; }).slice(0, 6));

    palette.items = matches;
    palette.active = 0;
    var list = palette.list;
    list.innerHTML = "";
    if (q) {
      matches.push({ group: "Search", label: "Search all records for “" + palette.input.value.trim() + "”", hint: "Enter",
        href: $(".brand").getAttribute("href") + "?q=" + encodeURIComponent(palette.input.value.trim()) });
    }
    if (!matches.length) {
      list.innerHTML = '<li class="palette-none">Nothing matches.</li>';
      return;
    }
    var group = null;
    matches.forEach(function (c, i) {
      if (c.group !== group) {
        group = c.group;
        var g = document.createElement("li");
        g.className = "palette-group";
        g.textContent = group;
        g.setAttribute("role", "presentation");
        list.appendChild(g);
      }
      var li = document.createElement("li");
      li.className = "palette-item";
      li.setAttribute("role", "option");
      li.dataset.index = i;
      li.style.setProperty("--i", i);
      if (c.ref) { var ref = document.createElement("span"); ref.className = "mono"; ref.textContent = c.ref; li.appendChild(ref); }
      var label = document.createElement("span");
      label.textContent = c.label;
      li.appendChild(label);
      if (c.hint) { var hint = document.createElement("span"); hint.className = "hint-right"; hint.textContent = c.hint; li.appendChild(hint); }
      list.appendChild(li);
    });
    highlightPalette(0);
  }

  function highlightPalette(i) {
    var options = $$(".palette-item", palette.list);
    if (!options.length) return;
    palette.active = (i + options.length) % options.length;
    options.forEach(function (o, n) { o.setAttribute("aria-selected", n === palette.active ? "true" : "false"); });
    options[palette.active].scrollIntoView({ block: "nearest" });
  }

  function runPalette(i) {
    var cmd = palette.items[i];
    if (!cmd) return;
    closeDialog(palette.dialog);
    setTimeout(function () {
      if (cmd.run) cmd.run();
      else if (cmd.href) location.href = cmd.href;
    }, reduceMotion ? 0 : 160);
  }

  function openPalette() {
    if (!palette.dialog) return;
    palette.input.value = "";
    renderPalette();
    openDialog(palette.dialog);
    palette.input.focus();
  }

  function initPalette() {
    palette.dialog = $("#palette");
    if (!palette.dialog) return;
    palette.input = $("[data-palette-input]", palette.dialog);
    palette.list = $("[data-palette-list]", palette.dialog);
    palette.input.addEventListener("input", renderPalette);
    palette.input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown") { e.preventDefault(); highlightPalette(palette.active + 1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); highlightPalette(palette.active - 1); }
      else if (e.key === "Enter") { e.preventDefault(); runPalette(palette.active); }
    });
    palette.list.addEventListener("click", function (e) {
      var item = e.target.closest(".palette-item");
      if (item) runPalette(Number(item.dataset.index));
    });
    palette.list.addEventListener("mousemove", function (e) {
      var item = e.target.closest(".palette-item");
      if (item && Number(item.dataset.index) !== palette.active) highlightPalette(Number(item.dataset.index));
    });
    $$("[data-palette-open]").forEach(function (b) { b.addEventListener("click", openPalette); });
  }

  /* ---------------------------------------------------------------- filing */
  var filing = { input: null, overlay: null, queue: null, list: null, title: null, depth: 0, uploadUrl: "" };

  function pickFiles() {
    if (filing.input) filing.input.click();
  }

  function hasFiles(e) {
    return e.dataTransfer && Array.prototype.indexOf.call(e.dataTransfer.types || [], "Files") > -1;
  }

  function currentFolder() {
    var ledger = $("[data-ledger]");
    return {
      id: ledger ? ledger.dataset.folderId : "",
      name: ledger ? ledger.dataset.folderName : "All records"
    };
  }

  function queueItem(file) {
    var li = document.createElement("li");
    li.className = "queue-item";
    var type = document.createElement("span");
    type.className = "type";
    type.dataset.kind = kindOf(extOf(file.name));
    type.textContent = (extOf(file.name) || "file").toUpperCase();
    var name = document.createElement("span");
    name.className = "queue-name";
    name.textContent = file.name;
    var state = document.createElement("span");
    state.className = "queue-state";
    state.textContent = "waiting";
    var bar = document.createElement("span");
    bar.className = "queue-bar";
    bar.innerHTML = "<span></span>";
    var msg = document.createElement("span");
    msg.className = "queue-msg";
    msg.hidden = true;
    li.appendChild(type); li.appendChild(name); li.appendChild(state); li.appendChild(bar); li.appendChild(msg);
    filing.list.appendChild(li);
    return { li: li, type: type, state: state, fill: bar.firstChild, msg: msg };
  }

  function refuse(ui, stampText, tone, message) {
    ui.li.classList.add("is-error");
    if (tone) ui.li.classList.add("is-dupe");
    ui.state.textContent = "";
    slamStamp(ui.state, stampText, tone);
    ui.msg.textContent = message;
    ui.msg.hidden = false;
    ui.li.title = message;
    ui.li.classList.remove("shake"); void ui.li.offsetWidth; ui.li.classList.add("shake");
  }

  function sendFile(file, folderId, ui) {
    return new Promise(function (resolve) {
      var data = new FormData();
      data.append("title", titleFromFilename(file.name));
      data.append("description", "");
      data.append("category", folderId || "");
      data.append("file", file);

      var xhr = new XMLHttpRequest();
      xhr.open("POST", filing.uploadUrl);
      xhr.setRequestHeader("X-CSRFToken", csrfToken());
      xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
      xhr.upload.addEventListener("progress", function (e) {
        if (!e.lengthComputable) return;
        var pct = Math.round((e.loaded / e.total) * 100);
        ui.fill.style.width = pct + "%";
        ui.state.textContent = pct < 100 ? pct + "%" : "saving";
      });
      xhr.addEventListener("load", function () {
        var res = null;
        try { res = JSON.parse(xhr.responseText); } catch (err) {}
        if (res && res.ok) {
          ui.li.classList.add("is-done");
          ui.fill.style.width = "100%";
          ui.state.textContent = "FL-" + String(res.id).padStart(4, "0");
          flyToFolder(ui.type, folderId, ui.type.dataset.kind, ui.type.textContent);
          resolve({ ok: true, id: res.id });
        } else if (res && res.duplicate) {
          // Same bytes already on file: not an error, just not filed twice
          refuse(ui, "On file", "ink", "Already filed as " + res.duplicate.ref + " “" + res.duplicate.title + "”.");
          resolve({ ok: false });
        } else {
          var msg = "The server refused this file.";
          if (res && res.errors) {
            var first = Object.keys(res.errors)[0];
            if (first) msg = res.errors[first][0];
          } else if (xhr.status === 413) {
            msg = "The file is larger than the server accepts.";
          }
          refuse(ui, "Rejected", "", msg);
          resolve({ ok: false });
        }
      });
      xhr.addEventListener("error", function () {
        refuse(ui, "Rejected", "", "Lost the connection to the server.");
        resolve({ ok: false });
      });
      xhr.send(data);
    });
  }

  function fileMany(fileList) {
    var files = Array.prototype.slice.call(fileList || []);
    if (!files.length || !filing.queue) return;
    var folder = currentFolder();
    filing.list.innerHTML = "";
    filing.queue.hidden = false;
    filing.title.textContent = "Filing " + files.length + (files.length === 1 ? " document" : " documents") + " under " + folder.name;
    var items = files.map(queueItem);
    var done = [];

    // One at a time, so the progress reads like a stack being filed
    files.reduce(function (chain, file, i) {
      return chain.then(function () {
        return sendFile(file, folder.id, items[i]).then(function (r) { if (r.ok) done.push(r.id); });
      });
    }, Promise.resolve()).then(function () {
      var failed = files.length - done.length;
      filing.title.textContent = done.length + " filed" + (failed ? ", " + failed + " refused" : "") + ".";
      if (!done.length) {
        setTimeout(function () { filing.queue.hidden = true; }, 6000);
        return;
      }
      try {
        sessionStorage.setItem(NEW_KEY, JSON.stringify(done));
        sessionStorage.setItem(FLASH_KEY, done.length === 1
          ? "Filed FL-" + String(done[0]).padStart(4, "0") + "."
          : "Filed " + done.length + " documents under " + folder.name + ".");
      } catch (e) {}
      if (done.length === 1) queueBanner("FL-" + String(done[0]).padStart(4, "0"), "· " + folder.name);
      else queueBanner("", done.length + " documents · " + folder.name);
      setTimeout(function () { location.reload(); }, failed ? 2600 : 900);
    });
  }

  function initFiling() {
    filing.input = $("[data-file-input]");
    filing.overlay = $("[data-drop-overlay]");
    filing.queue = $("[data-queue]");
    filing.list = $("[data-queue-list]");
    filing.title = $("[data-queue-title]");
    var picker = $("[data-file-picker]");
    filing.uploadUrl = picker ? picker.getAttribute("href") : "/documents/upload/";

    // The upload page has its own dropzone; leave drops to it there
    var onUploadPage = !!$("[data-upload-form]");

    if (picker && !onUploadPage) {
      picker.addEventListener("click", function (e) {
        if (e.ctrlKey || e.metaKey || e.shiftKey) return;
        e.preventDefault();
        pickFiles();
      });
    }
    if (filing.input) filing.input.addEventListener("change", function () { fileMany(filing.input.files); filing.input.value = ""; });
    if (onUploadPage || !filing.overlay) return;

    var folderName = $("[data-drop-folder]", filing.overlay);
    window.addEventListener("dragenter", function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      filing.depth++;
      folderName.textContent = currentFolder().name;
      filing.overlay.hidden = false;
    });
    window.addEventListener("dragover", function (e) { if (hasFiles(e)) e.preventDefault(); });
    window.addEventListener("dragleave", function (e) {
      if (!hasFiles(e)) return;
      filing.depth = Math.max(0, filing.depth - 1);
      if (!filing.depth) filing.overlay.hidden = true;
    });
    window.addEventListener("drop", function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      filing.depth = 0;
      filing.overlay.hidden = true;
      fileMany(e.dataTransfer.files);
    });
  }

  /* ---------------------------------------------------- single upload form */
  function initUploadForm() {
    var form = $("[data-upload-form]");
    if (!form) return;
    var zone = $("[data-dropzone]", form);
    var input = $("input[type=file]", form);
    var card = $("[data-dz-file]", form);
    var title = $("input[name=title]", form);
    var submit = $("[data-submit]", form);
    var progress = $("[data-progress]", form);
    var fill = $("[data-progress-fill]", form);
    var label = $("[data-progress-label]", form);
    var allowed = (form.dataset.allowed || "").split(",").map(function (s) { return s.replace(/^\./, "").trim(); }).filter(Boolean);
    var maxBytes = Number(form.dataset.maxBytes || 0);
    var titleTouched = !!(title && title.value);
    if (title) title.addEventListener("input", function () { titleTouched = true; });

    function setError(field, text) {
      var el = $('[data-error-for="' + field + '"]', form);
      if (!el) return;
      el.textContent = text || "";
      if (field === "__all__") el.hidden = !text;
    }
    function clearErrors() { $$("[data-error-for]", form).forEach(function (el) { setError(el.dataset.errorFor, ""); }); }

    // "Already on file": same SHA-256 as an existing record
    var dupe = $("[data-duplicate]", form);
    var allowDuplicate = $("[data-allow-duplicate]", form);
    function showDuplicate(info) {
      if (!dupe) return;
      var where = info.trashed ? "in the trash" : "on file";
      var text = $("[data-duplicate-text]", dupe);
      text.textContent = "This exact file is already " + where + " as ";
      var strong = document.createElement("strong");
      strong.textContent = info.ref + " “" + info.title + "”";
      text.appendChild(strong);
      text.appendChild(document.createTextNode("."));
      var link = $("[data-duplicate-link]", dupe);
      link.href = info.url;
      link.textContent = info.trashed ? "Open the trash" : "Open " + info.ref;
      $("[data-duplicate-anyway]", dupe).hidden = false;
      dupe.hidden = false;
      dupe.style.animation = "none"; void dupe.offsetWidth; dupe.style.animation = "";
    }
    if (dupe) {
      $("[data-duplicate-anyway]", dupe).addEventListener("click", function () {
        allowDuplicate.disabled = false;
        allowDuplicate.value = "on";
        dupe.hidden = true;
        if (form.requestSubmit) form.requestSubmit(); else form.dispatchEvent(new Event("submit", { cancelable: true }));
      });
      input.addEventListener("change", function () { dupe.hidden = true; allowDuplicate.value = ""; });
    }

    function check(file) {
      var ext = extOf(file.name);
      if (allowed.length && allowed.indexOf(ext) === -1) return "." + (ext || "?") + " files aren't accepted. Allowed: " + allowed.join(", ") + ".";
      if (maxBytes && file.size > maxBytes) return "This file is " + humanSize(file.size) + "; the limit is " + humanSize(maxBytes) + ".";
      return "";
    }

    function showFile(file) {
      if (!file) {
        card.hidden = true;
        zone.classList.remove("has-file");
        return;
      }
      var ext = extOf(file.name);
      var type = $("[data-dz-type]", card);
      type.textContent = (ext || "file").toUpperCase();
      type.dataset.kind = kindOf(ext);
      $("[data-dz-name]", card).textContent = file.name;
      $("[data-dz-size]", card).textContent = humanSize(file.size);
      card.hidden = false;
      zone.classList.add("has-file");
      if (title && !titleTouched) title.value = titleFromFilename(file.name);
    }

    var zoneFace = $(".dz-inner", zone) || zone;
    function reject(text, tone) {
      slamStamp(zoneFace, text, tone);
      zone.classList.remove("shake"); void zone.offsetWidth; zone.classList.add("shake");
    }
    function clearStamp() { var s = $(".slam", zoneFace); if (s) s.remove(); }

    function accept(file) {
      setError("file", "");
      var problem = check(file);
      if (problem) {
        setError("file", problem);
        input.value = "";
        showFile(null);
        reject("Rejected");
        return;
      }
      clearStamp();
      showFile(file);
    }

    input.addEventListener("change", function () { if (input.files[0]) accept(input.files[0]); else showFile(null); });
    $("[data-dz-clear]", card).addEventListener("click", function () { input.value = ""; showFile(null); clearStamp(); });

    ["dragenter", "dragover"].forEach(function (t) {
      zone.addEventListener(t, function (e) { if (!hasFiles(e)) return; e.preventDefault(); zone.classList.add("is-dragging"); });
    });
    ["dragleave", "drop"].forEach(function (t) {
      zone.addEventListener(t, function () { zone.classList.remove("is-dragging"); });
    });
    zone.addEventListener("drop", function (e) {
      if (!hasFiles(e)) return;
      e.preventDefault();
      var file = e.dataTransfer.files[0];
      if (!file) return;
      try { var dt = new DataTransfer(); dt.items.add(file); input.files = dt.files; } catch (err) {}
      accept(file);
    });
    // Dropping a file beside the zone shouldn't make the browser open it
    window.addEventListener("dragover", function (e) { if (hasFiles(e)) e.preventDefault(); });
    window.addEventListener("drop", function (e) { if (hasFiles(e) && !zone.contains(e.target)) e.preventDefault(); });

    form.addEventListener("submit", function (e) {
      if (!window.FormData || !window.XMLHttpRequest) return;
      e.preventDefault();
      clearErrors();
      if (form.dataset.mode !== "edit" && !input.files.length) {
        setError("file", "Choose a file to file.");
        zone.classList.remove("shake"); void zone.offsetWidth; zone.classList.add("shake");
        return;
      }
      if (title && !title.value.trim()) { setError("title", "Give the record a title."); title.focus(); return; }

      var xhr = new XMLHttpRequest();
      xhr.open("POST", form.action || location.href);
      xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
      submit.disabled = true;
      progress.hidden = false;
      progress.classList.remove("is-done");
      fill.style.width = "0%";
      label.textContent = input.files.length ? "0%" : "Saving…";

      xhr.upload.addEventListener("progress", function (ev) {
        if (!ev.lengthComputable || !input.files.length) return;
        var pct = Math.round((ev.loaded / ev.total) * 100);
        fill.style.width = pct + "%";
        label.textContent = pct < 100 ? pct + "% sent" : "Saving to the archive…";
      });
      xhr.addEventListener("load", function () {
        var res = null;
        try { res = JSON.parse(xhr.responseText); } catch (err) {}
        if (res && res.ok) {
          fill.style.width = "100%";
          progress.classList.add("is-done");
          label.textContent = "Filed as FL-" + String(res.id).padStart(4, "0");
          try {
            if (form.dataset.mode !== "edit") {
              sessionStorage.setItem(NEW_KEY, JSON.stringify([res.id]));
              sessionStorage.setItem(FLASH_KEY, "Filed “" + title.value.trim() + "” as FL-" + String(res.id).padStart(4, "0") + ".");
              queueBanner("FL-" + String(res.id).padStart(4, "0"), title.value.trim().slice(0, 48));
            }
          } catch (err) {}
          setTimeout(function () { location.href = res.redirect; }, reduceMotion ? 0 : 450);
          return;
        }
        submit.disabled = false;
        progress.hidden = true;
        if (res && res.duplicate) {
          showDuplicate(res.duplicate);
          slamStamp(zoneFace, "On file", "ink");
        } else if (res && res.errors) {
          Object.keys(res.errors).forEach(function (field) { setError(field, res.errors[field].join(" ")); });
          if (res.errors.file) reject("Rejected");
        } else {
          setError("__all__", xhr.status === 413 ? "The file is larger than the server accepts." : "Something went wrong (" + xhr.status + "). Try again.");
        }
      });
      xhr.addEventListener("error", function () {
        submit.disabled = false;
        progress.hidden = true;
        setError("__all__", "Lost the connection to the server. Is the web container running?");
      });
      xhr.send(new FormData(form));
    });
  }

  /* ------------------------------------------------------------------- boot */
  function initIntro() {
    var root = document.documentElement;
    if (!root.classList.contains("intro-pending")) return;
    try { sessionStorage.setItem("filed-intro", "1"); } catch (e) {}
    setTimeout(function () { root.classList.remove("intro-pending"); }, 1200);
  }

  document.addEventListener("DOMContentLoaded", function () {
    initIntro();
    initBanner();
    initTheme();
    initToasts();
    initReveal();
    initHealth();
    initDialogs();
    initConfirmSubmit();
    initTabs();
    initLookCleanup();
    initRecords();
    initFilter();
    initKeyboard();
    initPalette();
    initFiling();
    initUploadForm();
  });
})();
