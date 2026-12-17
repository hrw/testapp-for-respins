/* Fedora QA tracker – theme toggle + grid cell interactions */

/* light/dark switch (all pages) */
(function () {
  "use strict";
  const btn = document.getElementById("theme-toggle");
  if (!btn) return;

  const setIcon = () => {
    btn.textContent = document.documentElement.dataset.theme === "light" ? "🌙" : "☀️";
  };
  setIcon();

  btn.addEventListener("click", () => {
    const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = next;
    try { localStorage.setItem("theme", next); } catch (e) { /* ignore */ }
    setIcon();
  });
})();

/* grid cell interactions (release page only) */
(function () {
  "use strict";

  const grid = document.getElementById("grid");
  const modal = document.getElementById("cell-modal");
  if (!grid || !modal) return; // only the release page has a grid

  let TESTERS = window.TESTERS || [];
  const RELEASE_ID = window.RELEASE_ID;
  let activeTd = null;

  const $ = (sel) => modal.querySelector(sel);

  const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));

  function openModal(td) {
    activeTd = td;
    let signers = [];
    try { signers = JSON.parse(td.dataset.signers || "[]"); } catch (e) { /* ignore */ }
    $("#modal-title").textContent = td.dataset.testName + " — " + td.dataset.targetName;
    $("#modal-testers").innerHTML = TESTERS.map((t) =>
      `<label class="tester-check"><input type="checkbox" value="${t.id}"` +
      `${signers.some((s) => s.id === t.id) ? " checked" : ""}>` +
      `<span>${escapeHtml(t.name)}</span></label>`
    ).join("");
    $("#modal-note").value = td.dataset.note || "";
    modal.classList.remove("hidden");
    modal.setAttribute("aria-hidden", "false");
  }

  function closeModal() {
    modal.classList.add("hidden");
    modal.setAttribute("aria-hidden", "true");
    activeTd = null;
  }

  grid.addEventListener("click", (e) => {
    const td = e.target.closest("td.cell");
    if (td) openModal(td);
  });

  $("#modal-close").addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.classList.contains("hidden")) closeModal();
  });

  async function saveCell(clear) {
    if (!activeTd) return;
    const testId = activeTd.dataset.test;
    const targetId = activeTd.dataset.target;
    const testers = clear
      ? []
      : [...modal.querySelectorAll("#modal-testers input:checked")].map((i) => parseInt(i.value, 10));
    const note = clear ? "" : $("#modal-note").value.trim();

    let data;
    try {
      const resp = await fetch("/api/cell", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ release: RELEASE_ID, test: testId, target: targetId, testers, note }),
      });
      data = await resp.json();
      if (!resp.ok) { alert(data.error || "Saving failed"); return; }
    } catch (err) {
      alert("Network error: " + err);
      return;
    }

    const tpl = document.createElement("template");
    tpl.innerHTML = data.html.trim();
    activeTd.replaceWith(tpl.content.firstElementChild);

    // refresh progress indicators
    const col = document.querySelector(`.colprogress[data-target="${targetId}"]`);
    if (col) {
      col.textContent = Math.round((100 * data.target_done) / Math.max(1, data.target_total)) + "%";
    }
    const relPct = Math.round((100 * data.release_done) / Math.max(1, data.release_total));
    const bar = document.getElementById("release-bar");
    const pct = document.getElementById("release-pct");
    if (bar) bar.style.width = relPct + "%";
    if (pct) pct.textContent = relPct + "%";

    closeModal();
  }

  $("#modal-save").addEventListener("click", () => saveCell(false));
  $("#modal-clear").addEventListener("click", () => saveCell(true));
  $("#modal-note").addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") saveCell(false);
  });

  async function addTester() {
    const input = $("#new-tester");
    const name = input.value.trim();
    if (!name) return;
    try {
      const resp = await fetch("/api/testers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      const t = await resp.json();
      if (!resp.ok) { alert(t.error || "Could not add tester"); return; }
      input.value = "";
      if (!TESTERS.some((x) => x.id === t.id)) {
        TESTERS.push(t);
        $("#modal-testers").insertAdjacentHTML(
          "beforeend",
          `<label class="tester-check"><input type="checkbox" value="${t.id}">` +
          `<span>${escapeHtml(t.name)}</span></label>`
        );
      }
    } catch (err) {
      alert("Network error: " + err);
    }
  }
  $("#add-tester-btn").addEventListener("click", addTester);
  $("#new-tester").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); addTester(); }
  });
})();
