// Shared form behaviour for every page (loaded from base.html).
//  1. Field checks: a field is checked when you leave it, and its message
//     clears as soon as you start fixing it. Submitting shows every problem
//     inline instead of the browser's one-at-a-time bubble.
//  2. Drafts: forms marked data-draft="<key>" keep what you've typed in this
//     browser until it's submitted, so leaving the page loses nothing.
//  3. Intake remembers the last location used.
(function () {
  "use strict";

  // ---------- 1. Field checks ----------

  function labelFor(el) {
    var label = el.id && document.querySelector('label[for="' + el.id + '"]');
    var text = label ? label.textContent.replace(/\(optional\)/i, "").trim() : "This field";
    return text.replace(/:$/, "");
  }

  function messageFor(el) {
    var v = el.validity;
    if (v.valueMissing) return el.tagName === "SELECT" ? "Choose a " + labelFor(el).toLowerCase() + "." : labelFor(el) + " is required.";
    if (v.typeMismatch && el.type === "email") return "Enter an email like name@company.com.";
    if (v.rangeUnderflow) return "Enter " + el.min + " or more.";
    if (v.rangeOverflow) return "Only " + el.max + " available.";
    return el.validationMessage;
  }

  function errorId(el) { return (el.id || el.name) + "-error"; }

  function showError(el) {
    var id = errorId(el);
    var msg = document.getElementById(id);
    if (!msg) {
      msg = document.createElement("p");
      msg.id = id;
      msg.className = "field-error";
      (el.closest(".qty-cell, .search-field") || el).insertAdjacentElement("afterend", msg);
    }
    msg.textContent = messageFor(el);
    el.setAttribute("aria-invalid", "true");
    var described = (el.getAttribute("aria-describedby") || "").split(" ");
    if (described.indexOf(id) === -1) el.setAttribute("aria-describedby", described.concat(id).join(" ").trim());
  }

  function clearError(el) {
    var msg = document.getElementById(errorId(el));
    if (msg) msg.remove();
    el.removeAttribute("aria-invalid");
    // Server-side messages for this field go too once the user engages with it.
    var group = el.closest(".field-group");
    if (group) group.querySelectorAll(".errorlist").forEach(function (list) { list.remove(); });
  }

  function isCheckable(el) {
    return el.willValidate && el.form && el.form.method === "post" && el.type !== "file" && el.type !== "hidden";
  }

  document.addEventListener("focusout", function (e) {
    var el = e.target;
    // validity is read-only here: checkValidity() would fire "invalid" and pull focus back.
    if (isCheckable(el) && !el.validity.valid) showError(el);
  });

  ["input", "change"].forEach(function (type) {
    document.addEventListener(type, function (e) {
      if (e.target.getAttribute && e.target.getAttribute("aria-invalid") === "true") clearError(e.target);
    });
  });

  var firstInvalid = null;
  document.addEventListener("invalid", function (e) {
    var el = e.target;
    if (!isCheckable(el)) return;
    e.preventDefault();
    showError(el);
    if (!firstInvalid) {
      firstInvalid = el;
      el.focus();
      setTimeout(function () { firstInvalid = null; }, 0);
    }
  }, true);

  // ---------- 2. Drafts ----------

  var PREFIX = "ims:draft:";

  function read(key) {
    try { return JSON.parse(localStorage.getItem(PREFIX + key) || "null"); } catch (err) { return null; }
  }
  function write(key, value) {
    try { localStorage.setItem(PREFIX + key, JSON.stringify(value)); } catch (err) { /* private mode: no drafts */ }
  }
  function forget(key) {
    try { localStorage.removeItem(PREFIX + key); } catch (err) { /* nothing to clear */ }
  }

  function draftFields(form) {
    return Array.prototype.filter.call(form.elements, function (el) {
      return el.name && el.type !== "file" && el.type !== "hidden" && el.type !== "submit" && el.type !== "button" && el.type !== "password";
    });
  }

  function save(form) {
    var data = {};
    draftFields(form).forEach(function (el) {
      data[el.name] = el.type === "checkbox" ? el.checked : el.value;
    });
    var hasContent = Object.keys(data).some(function (name) {
      var el = form.elements[name];
      return el && data[name] !== (el.type === "checkbox" ? el.defaultChecked : defaultValue(el));
    });
    if (hasContent) write(form.dataset.draft, data); else forget(form.dataset.draft);
  }

  function defaultValue(el) {
    if (el.tagName !== "SELECT") return el.defaultValue;
    var selected = Array.prototype.find.call(el.options, function (o) { return o.defaultSelected; });
    return selected ? selected.value : (el.options[0] ? el.options[0].value : "");
  }

  // The draft being restored. Intake's category chain swaps its selects in
  // over several requests, so values are re-applied after each swap until the
  // person changes something themselves.
  var restoring = null;

  function apply(form, data) {
    Object.keys(data).forEach(function (name) {
      var el = form.elements[name];
      if (!el || el.type === "file" || el.type === "hidden") return;
      if (el.type === "checkbox") { el.checked = !!data[name]; return; }
      if (el.tagName === "SELECT" && !Array.prototype.some.call(el.options, function (o) { return o.value === data[name]; })) return;
      if (el.value === data[name]) return;
      el.value = data[name];
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }

  function restore(form) {
    var data = read(form.dataset.draft);
    if (!data) return;
    restoring = data;
    apply(form, data);
    var note = document.createElement("div");
    note.className = "draft-note";
    note.setAttribute("role", "status");
    note.innerHTML = '<span>Restored what you typed last time.</span> <button type="button" class="link-button">Discard draft</button>';
    note.querySelector("button").addEventListener("click", function () {
      forget(form.dataset.draft);
      window.location.reload();
    });
    form.insertBefore(note, form.firstElementChild);
  }

  document.addEventListener("input", function (e) {
    if (e.isTrusted) restoring = null;
    var form = e.target.form;
    if (form && form.dataset.draft) save(form);
  });
  document.addEventListener("change", function (e) {
    if (e.isTrusted) restoring = null;
    var form = e.target.form;
    if (form && form.dataset.draft) save(form);
  });

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (form.dataset.draftClear) forget(form.dataset.draftClear);
    // Draft forms that go straight to saving clear on submit; the order form
    // keeps its draft until the review page's Confirm & send.
    if (form.dataset.draft && form.dataset.draftKeep === undefined) forget(form.dataset.draft);
    if (form.elements.location && form.elements.location.value) {
      try { localStorage.setItem("ims:last-location", form.elements.location.value); } catch (err) { /* ignore */ }
    }
  }, true);

  // ---------- 3. Last location (intake) ----------

  function rememberLocation(scope) {
    var select = scope.querySelector('form[data-draft="intake"] select[name="location"]');
    if (!select || select.value) return;
    var last;
    try { last = localStorage.getItem("ims:last-location"); } catch (err) { last = null; }
    if (last && Array.prototype.some.call(select.options, function (o) { return o.value === last; })) select.value = last;
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("form[data-draft]").forEach(function (form) {
      if (form.dataset.draftRestore === "1") restore(form);
    });
    rememberLocation(document);
  });

  // New selects from intake's category chain: re-apply the draft once htmx
  // has settled them (its settle delay), or their change event is ignored.
  document.addEventListener("htmx:load", function (e) {
    setTimeout(function () {
      var form = e.target.closest && e.target.closest("form[data-draft]");
      if (form && restoring) apply(form, restoring);
      rememberLocation(document);
    }, window.htmx ? htmx.config.defaultSettleDelay + 30 : 50);
  });
})();
