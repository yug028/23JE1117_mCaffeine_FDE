// Small progressive enhancements. The app works without JavaScript;
// every check here is only a hint, and the server re-checks everything.
(function () {
  "use strict";
  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2 });

  // Same rules as the server's parse_money: ₹1,24,500.00 · Rs. 124500 · INR 1,24,500 · 124,500
  function money(v) {
    if (v == null) return null;
    const s = String(v).trim().replace(/^(₹|rs\.?|inr)\s*/i, "").replace(/[,\s]/g, "").replace(/\/-$/, "");
    return /^-?\d+(\.\d+)?$/.test(s) ? Number(s) : null;
  }

  // --- dismissible alerts ---
  document.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-dismiss]");
    if (btn) btn.closest(".alert").remove();
  });

  // --- whole table row is a link ---
  document.addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-href]");
    if (row && !e.target.closest("a, button, input")) window.location = row.dataset.href;
  });

  // --- show / hide password ---
  $$("[data-peek]").forEach((b) => b.addEventListener("click", () => {
    const input = document.getElementById(b.dataset.peek);
    input.type = input.type === "password" ? "text" : "password";
  }));

  // --- confirm + loading state on forms (no double submits) ---
  $$("form[data-confirm], form[data-loading]").forEach((form) => {
    form.addEventListener("submit", (e) => {
      if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) { e.preventDefault(); return; }
      if (form.dataset.busy) { e.preventDefault(); return; }
      form.dataset.busy = "1";
      const btn = e.submitter || $("button:not([type=button])", form);
      if (btn) { btn.classList.add("loading"); btn.style.pointerEvents = "none"; }
    });
  });

  // --- upload: drag & drop, file preview, client-side size/type hint ---
  const drop = $("#drop");
  if (drop) {
    const input = $("#file"), chosen = $("#chosen"), err = $("#file-error"), btn = $("#upload-btn");
    const MAX = 5 * 1024 * 1024;
    const show = () => {
      const f = input.files[0];
      err.hidden = true;
      if (!f) { chosen.classList.remove("show"); btn.disabled = true; return; }
      $("#chosen-name").textContent = f.name;
      $("#chosen-size").textContent = (f.size / 1024).toFixed(0) + " KB";
      chosen.classList.add("show");
      let problem = "";
      if (!/\.pdf$/i.test(f.name) && f.type !== "application/pdf") problem = "That file isn't a PDF.";
      else if (f.size > MAX) problem = "That PDF is larger than 5 MB.";
      err.textContent = problem; err.hidden = !problem; btn.disabled = !!problem;
    };
    input.addEventListener("change", show);
    ["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.add("over"); }));
    ["dragleave", "drop"].forEach((t) => drop.addEventListener(t, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
    drop.addEventListener("drop", (e) => {
      if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; show(); }
    });
    $("#chosen-clear").addEventListener("click", () => { input.value = ""; show(); });
    $("#upload-form").addEventListener("submit", () => { $("[data-label]", btn).textContent = "Reading PDF…"; });
  }

  // --- line items: add / remove rows and live maths ---
  const table = $("#lines");
  if (table) {
    const body = $("tbody", table), tpl = $("#line-tpl"), noLines = $("#no-lines");
    const docTotal = $("#doc-total");

    const recalc = () => {
      let sum = 0, complete = true;
      $$("tr", body).forEach((tr, i) => {
        $(".idx", tr).textContent = i + 1;
        const q = money($("[name=li_quantity]", tr).value);
        const p = money($("[name=li_unit_price]", tr).value);
        const lt = money($("[name=li_line_total]", tr).value);
        const calc = $(".calc", tr);
        tr.classList.remove("row-warn");
        calc.textContent = "";
        if (q != null && p != null) {
          const expected = Math.round(q * p * 100) / 100;
          if (lt == null || Math.abs(expected - lt) > 1) {
            tr.classList.add("row-warn");
            calc.textContent = "qty × price = " + inr.format(expected);
          }
        }
        if (lt == null) complete = false; else sum += lt;
      });
      const rows = $$("tr", body).length;
      if (noLines) noLines.hidden = rows > 0;
      const doc = money(docTotal.value);
      $("#sum-lines").textContent = rows && complete ? inr.format(sum) : "—";
      $("#sum-doc").textContent = doc != null ? inr.format(doc) : "—";
      const diffRow = $("#sum-diff-row"), totals = $("#totals");
      totals.classList.remove("diff", "match");
      if (rows && complete && doc != null) {
        const d = Math.round((doc - sum) * 100) / 100;
        diffRow.hidden = false;
        $("#sum-diff").textContent = Math.abs(d) <= 1 ? "✓ matches" : inr.format(d);
        diffRow.className = Math.abs(d) <= 1 ? "match" : "diff";
      } else {
        diffRow.hidden = true;
      }
    };

    $("#add-line").addEventListener("click", () => {
      body.appendChild(tpl.content.cloneNode(true));
      recalc();
      $$("tr", body).pop().querySelector("input").focus();
    });
    body.addEventListener("click", (e) => {
      const rm = e.target.closest(".remove");
      if (rm) { rm.closest("tr").remove(); recalc(); }
    });
    body.addEventListener("input", recalc);
    docTotal.addEventListener("input", recalc);
    recalc();
  }
})();
