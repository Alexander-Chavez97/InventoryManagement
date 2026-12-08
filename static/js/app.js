// Page behaviour that used to live in inline <script> tags and hx-on / onclick
// attributes. The server's Content-Security-Policy (nginx/nginx.conf) blocks
// inline scripts and eval, so all of it lives here instead.
(function () {
  "use strict";

  // "/" jumps to the page's search box (list pages), unless already typing.
  document.addEventListener("keydown", function (e) {
    if (e.key !== "/" || e.target.closest("input, textarea, select, [contenteditable]")) return;
    var search = document.querySelector('[role="search"] input[name="q"]');
    if (search) { e.preventDefault(); search.focus(); }
  });

  // ---------- Inventory rows -> detail panel ----------
  // Rows fire a custom "open-detail" event that their hx-trigger listens for,
  // so htmx never needs inline JS or trigger filters (both need eval).

  function openRow(row) {
    document.querySelectorAll(".inventory-table tr.selected").forEach(function (el) { el.classList.remove("selected"); });
    row.classList.add("selected");
    htmx.trigger(row, "open-detail");
  }

  document.addEventListener("click", function (e) {
    var row = e.target.closest("tr.row-clickable");
    // The model name link goes to the full item page instead.
    if (row && !e.target.closest("a, button, input, select")) openRow(row);
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && e.target.matches && e.target.matches("tr.row-clickable")) openRow(e.target);
  });

  // Slide-over (under 1440px): focus moves into the panel, Tab stays inside,
  // Escape closes, and focus returns to the row that opened it.
  var lastRow = null;

  function panel() { return document.getElementById("item-detail-panel"); }

  function overlayOpen() {
    var p = panel();
    return p && getComputedStyle(p).position === "fixed" && p.querySelector(".detail-title");
  }

  document.addEventListener("htmx:afterSwap", function (e) {
    if (e.detail.target.id !== "item-detail-content") return;
    var p = panel();
    if (p.querySelector(".detail-title")) {
      lastRow = e.detail.requestConfig.elt.closest("tr") || lastRow;
      if (overlayOpen()) p.querySelector(".detail-panel-close").focus();
    } else if (lastRow && document.contains(lastRow)) {
      lastRow.focus();
    }
  });

  document.addEventListener("keydown", function (e) {
    if (!overlayOpen()) return;
    var p = panel();
    if (e.key === "Escape") { p.querySelector(".detail-panel-close").click(); return; }
    if (e.key !== "Tab") return;
    var f = p.querySelectorAll('a[href], button, input, select, textarea, [tabindex="0"]');
    var first = f[0], last = f[f.length - 1];
    if (!p.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });

  // ---------- New order: "2 of 5 total" stock hints ----------

  function updateHint(row) {
    var itemSelect = row.querySelector('select[name$="-item"]');
    var qtyInput = row.querySelector('input[name$="-quantity_shipped"]');
    var hint = row.querySelector("[data-stock-hint]");
    if (!itemSelect || !qtyInput || !hint) return;
    var option = itemSelect.options[itemSelect.selectedIndex];
    var onHand = option ? option.getAttribute("data-quantity") : null;
    if (!onHand) {
      hint.textContent = "";
      qtyInput.removeAttribute("max");
      return;
    }
    qtyInput.max = onHand;
    hint.textContent = (qtyInput.value || 0) + " of " + onHand + " total";
  }

  ["change", "input"].forEach(function (type) {
    document.addEventListener(type, function (e) {
      var row = e.target.closest && e.target.closest(".order-line");
      if (row) updateHint(row);
    });
  });

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".order-line").forEach(updateHint);
  });
})();
