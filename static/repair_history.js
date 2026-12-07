"use strict";

(() => {
  const streaksButton = byId("show-streaks");
  const historyButton = byId("show-repairs");
  const status = byId("repair-history-status");
  const table = byId("repair-history-table");
  const body = byId("repair-history-records");
  const confirmedAt = new Intl.DateTimeFormat("en-US", {
    timeZone: document.body.dataset.timezone,
    year: "numeric", month: "short", day: "numeric",
    hour: "numeric", minute: "2-digit", timeZoneName: "short",
  });
  let requestId = 0;

  async function loadHistory() {
    const current = ++requestId;
    status.textContent = "Loading repair history…";
    table.hidden = true;
    body.replaceChildren();
    try {
      const response = await fetch("/api/repairs", { cache: "no-store" });
      const data = await response.json();
      if (current !== requestId) return;
      if (!response.ok) throw new Error(data.error || "Could not load repair history.");
      for (const record of data.records) {
        const row = body.insertRow();
        row.insertCell().textContent = confirmedAt.format(new Date(record.confirmed_at_utc));
        row.insertCell().textContent = label(record);
        const note = row.insertCell();
        note.className = "repair-note";
        note.textContent = record.note || "—";
      }
      table.hidden = data.records.length === 0;
      status.textContent = data.records.length ? "" : "No repairs have been confirmed yet.";
    } catch (error) {
      if (current === requestId) status.textContent = error.message;
    }
  }

  function showHistory(show) {
    byId("streak-view").hidden = show;
    byId("repair-view").hidden = !show;
    streaksButton.setAttribute("aria-pressed", String(!show));
    historyButton.setAttribute("aria-pressed", String(show));
    if (show) loadHistory();
  }

  streaksButton.addEventListener("click", () => showHistory(false));
  historyButton.addEventListener("click", () => showHistory(true));
})();
