"use strict";

const byId = (id) => document.getElementById(id);
const dateInput = byId("snapshot-date");
const zone = document.body.dataset.timezone;
const dateTime = new Intl.DateTimeFormat("en-US", {
  timeZone: zone, month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
});

function localToday() {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(new Date());
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return [values.year, values.month, values.day].join("-");
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function label(slot) {
  return `Rack ${slot.rack} · Slot ${slot.slot}`;
}

const severityLabels = { alert: "Alert", recovering: "Recovering", warning: "Warning" };

function badge(slot, text) {
  const severity = severityLabels[slot.severity] || slot.severity;
  return element("span", text ? `${severity} · ${text}` : severity, `badge ${slot.severity}`);
}

function summarizeStreak(events) {
  const symptoms = new Map();
  const cables = new Set();
  for (const event of events) {
    // Older API responses contain only streak failures.
    if (event.rack_related_failure === false) continue;
    const label = (event.symptom || "").trim();
    const key = label.toLowerCase();
    if (key) {
      const entry = symptoms.get(key) || { label, count: 0 };
      entry.count += 1;
      symptoms.set(key, entry);
    }
    if (key.startsWith("nic")) cables.add("QSFP");
    if (/\bPRBS\s+check\s+failed\b/i.test(`${label} ${event.message || ""}`)) {
      cables.add("CDFP");
    }
  }
  const top = [...symptoms.values()].sort((a, b) => b.count - a.count)[0];
  return {
    symptom: top ? `${top.label} (${top.count})` : "—",
    cable: ["QSFP", "CDFP"].filter((name) => cables.has(name)).join(", ") || "—",
  };
}

function recoveryEventLabel(event, previous) {
  if (previous?.slot_status === "recovering" && event.rack_related_failure) {
    return "Recovery reset · 0/3";
  }
  if (event.recovery_count > (previous?.recovery_count ?? 0)) {
    return `Product passed · ${event.recovery_count}/3`;
  }
  if (event.slot_status === "recovering" && previous?.slot_status === "alert") {
    return "First test passed · recovery started";
  }
  const previouslyAlerted = ["alert", "recovering"].includes(previous?.slot_status);
  if (event.number === 3 && !previouslyAlerted &&
      (event.slot_status === "alert" || event.slot_status == null)) {
    return "Alert triggered";
  }
  if (event.rack_related_failure) return "Rack-related failure";
  return event.status || "—";
}

function prepareDashboard() {
  if (!byId("recovering")) {
    const card = element("div");
    const count = element("strong", "—", "recovering-text");
    count.id = "recovering";
    card.append(count, "Recovering");
    byId("warnings").parentElement.before(card);
  }

  const header = byId("slots").closest("table").tHead.rows[0];
  header.replaceChildren(...[
    "Rack / Slot", "Status", "Recovery", "Last rack-related failure",
    "Most frequent symptom", "Malfunctioning cable",
  ].map((title) => element("th", title)));

  const style = element("style", `
    .metrics { grid-template-columns: repeat(4, minmax(0, 1fr)); }
    .panels { grid-template-columns: minmax(0, 3fr) minmax(0, 2fr); }
    .recovering-text { color: #174b8e; }
    .badge.recovering { color: #174b8e; background: #deecff; }
    @media (max-width: 800px) { .panels { grid-template-columns: minmax(0, 1fr); } }
    @media (max-width: 650px) { .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  `);
  document.head.append(style);
}

function testDetail(node, event) {
  node.replaceChildren(
    element("strong", `${dateTime.format(new Date(event.time))} · ${event.status || "Test details"}`),
    element("div", `Symptom: ${event.symptom || "Unlabeled"}`),
    element("div", `Test step: ${event.step || "—"}`),
    element("div", event.message || "No symptom message recorded."),
  );
}

function repairAction(slot) {
  const form = element("form", null, "repair-form");
  const note = element("input");
  note.type = "text";
  note.maxLength = 1000;
  note.placeholder = "Repair note (optional)";
  note.setAttribute("aria-label", "Repair note");
  const button = element("button", "Confirm Repaired", "repair-button");
  button.type = "submit";
  const feedback = element("p", null, "muted");
  feedback.setAttribute("role", "status");
  form.append(note, button, feedback);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!window.confirm(`Mark ${label(slot)} repaired and clear its alert?`)) return;
    const day = dateInput.value;
    button.disabled = true;
    feedback.textContent = "Saving repair…";
    try {
      const response = await fetch("/api/repairs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          date: day, rack: slot.rack, slot: slot.slot,
          episode_id: slot.episode_id, note: note.value,
        }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Could not save repair.");
      if (dateInput.value === day) {
        await loadSnapshot(`${label(slot)} marked repaired at ${dateTime.format(new Date(result.confirmed_at))}.`);
      }
    } catch (error) {
      feedback.textContent = error.message;
      button.disabled = false;
    }
  });
  return form;
}

function renderDetails(slot, isToday) {
  const panel = byId("details");
  const summary = element("p", null, "detail-summary");
  summary.append(badge(slot, slot.severity === "recovering"
    ? `${slot.recovery_count ?? "—"}/3 products passed`
    : slot.severity === "warning" ? `${slot.count} consecutive failures` : ""));
  const lastFailure = slot.last_failure_at
    ? dateTime.format(new Date(slot.last_failure_at))
    : "—";
  const began = slot.partial_history ? "First available failure" : "Started";
  const timing = element("p",
    `${began} ${dateTime.format(new Date(slot.started_at))} · Latest failure ${lastFailure}`,
    "muted");
  const table = element("table");
  const header = table.createTHead().insertRow();
  for (const title of ["Time", "Event", "Symptom", "Serial number"]) {
    header.append(element("th", title));
  }
  const body = table.createTBody();
  const message = element("div", null, "message");
  message.setAttribute("aria-live", "polite");
  for (const [index, event] of slot.events.entries()) {
    const row = body.insertRow();
    const timeCell = row.insertCell();
    const button = element("button", dateTime.format(new Date(event.time)));
    button.type = "button";
    timeCell.append(button);
    row.insertCell().textContent = recoveryEventLabel(event, slot.events[index - 1]);
    const label = event.symptom || "—";
    row.insertCell().textContent = label.length > 8 ? `${label.slice(0, 8)}...` : label;
    row.insertCell().textContent = event.serial || "—";
    row.addEventListener("click", () => testDetail(message, event));
  }
  if (slot.events.length) testDetail(message, slot.events.at(-1));
  panel.replaceChildren(element("h2", label(slot)), summary, timing);
  if (isToday && slot.episode_id) panel.append(repairAction(slot));
  panel.append(table, message);
}

function renderSlots(slots, isToday = false) {
  const body = byId("slots");
  body.replaceChildren();
  byId("details").replaceChildren(element("p", "No active slot selected.", "muted"));
  let selected;
  let selectedButton;
  for (const slot of slots) {
    const row = body.insertRow();
    const button = element("button", label(slot));
    button.type = "button";
    button.setAttribute("aria-pressed", "false");
    row.insertCell().append(button);
    row.insertCell().append(badge(slot, slot.severity === "warning" ? `${slot.count} failures` : ""));
    row.insertCell().textContent = slot.severity === "recovering" && slot.recovery_count != null
      ? `${slot.recovery_count}/3 SNs`
      : "—";
    row.insertCell().textContent = slot.last_failure_at
      ? dateTime.format(new Date(slot.last_failure_at))
      : "—";
    const summary = summarizeStreak(slot.events);
    row.insertCell().textContent = summary.symptom;
    row.insertCell().textContent = summary.cable;
    const select = () => {
      selected?.classList.remove("selected");
      selectedButton?.setAttribute("aria-pressed", "false");
      row.classList.add("selected");
      button.setAttribute("aria-pressed", "true");
      selected = row;
      selectedButton = button;
      renderDetails(slot, isToday);
    };
    row.addEventListener("click", select);
    if (!selected) select();
  }
}

let requestId = 0;
async function loadSnapshot(confirmation = "") {
  const currentRequest = ++requestId;
  const notice = byId("notice");
  notice.textContent = "Loading streaks…";
  byId("cutoff").textContent = "";
  for (const metric of ["ongoing", "alerts", "recovering", "warnings"]) byId(metric).textContent = "—";
  renderSlots([]);
  try {
    const response = await fetch(`/api/streaks?date=${encodeURIComponent(dateInput.value)}`);
    const data = await response.json();
    if (currentRequest !== requestId) return;
    if (!response.ok) throw new Error(data.error || "Could not load snapshot.");
    for (const metric of ["ongoing", "alerts", "warnings"]) {
      byId(metric).textContent = data.counts[metric];
    }
    byId("recovering").textContent = data.counts.recovering ??
      (data.slots.some((slot) => slot.severity === "recovering")
        ? data.slots.filter((slot) => slot.severity === "recovering").length
        : "—");
    byId("cutoff").textContent = data.latest_recorded_at
      ? `${data.is_today ? "As of latest recorded test" : "End-of-day snapshot"} · Last test ${dateTime.format(new Date(data.latest_recorded_at))}`
      : "No recorded tests by this date";
    renderSlots(data.slots, data.is_today);
    notice.textContent = confirmation ||
      (data.slots.length ? "" : "No active alerts, recovering slots, or warnings for this snapshot.");
  } catch (error) {
    if (currentRequest === requestId) notice.textContent = error.message;
  }
}

prepareDashboard();
dateInput.value = localToday();
dateInput.max = dateInput.value;
dateInput.addEventListener("change", () => loadSnapshot());
loadSnapshot();
