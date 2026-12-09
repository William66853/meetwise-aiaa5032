"use strict";
const $ = (id) => document.getElementById(id);
const context = { session: crypto.randomUUID(), busy: false };
const time = (s) =>
  new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Shanghai",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(s));
function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function line(author, message, cls = "") {
  const box = node("article", "", ("reply " + cls).trim());
  box.append(node("strong", author), node("p", message));
  $("thread").append(box);
  return box;
}
function showTrace(rows) {
  if (!rows || !rows.length) return;
  if (!$("trace").querySelector(".traceRow")) $("trace").replaceChildren();
  for (const row of rows) {
    const item = node("div", "", "traceRow");
    item.append(
      node("b", row.agent),
      document.createTextNode(row.action.replaceAll("_", " ")),
    );
    const details = [
      row.backend,
      row.operation,
      row.outcome,
      row.status,
      row.elapsed_ms != null ? Math.round(row.elapsed_ms) + " ms" : null,
    ];
    item.append(node("small", details.filter(Boolean).join(" · ")));
    $("trace").append(item);
  }
}
function render(r, interactive = true) {
  showTrace(r.trace);
  let summary = (r.questions || []).join("\n");
  if (r.status === "feasible")
    summary = "These options fit the checked timetable.";
  if (r.status === "infeasible_proven")
    summary = "No room satisfies all requirements in that time window.";
  if (r.status === "declined")
    summary = "Adjustment declined. You can start a new request.";
  if (r.status === "interpreted_only")
    summary =
      "I understood your " +
      r.intent +
      " request. This demo searches new meeting requests.";
  if (!summary)
    summary = (r.error || r.status || "Request failed").replaceAll("_", " ");
  const box = line("Meetwise", summary);
  for (const c of r.scheduling?.candidates || [])
    box.append(node("p", c.room + " · " + time(c.start) + "–" + time(c.end)));
  if (r.unscored_preferences?.length)
    box.append(
      node(
        "small",
        "Unscored equipment preferences: " + r.unscored_preferences.join(", "),
      ),
    );
  if (r.explanation?.status === "available") {
    const reasons = r.explanation.evidence.map((e) =>
      [e.rule, e.resource || e.room].filter(Boolean).join(" · "),
    );
    if (reasons.length)
      box.append(node("p", "Checked evidence: " + reasons.join("; ")));
  } else if (r.explanation?.status === "unavailable")
    box.append(node("small", "Additional explanation unavailable."));
  for (const offer of (interactive ? r.offers : []) || []) {
    const actions = node("div", "", "choices");
    for (const accepted of [true, false]) {
      const b = node(
        "button",
        accepted
          ? "Allow removal of " + offer.change.remove_required_equipment
          : "Keep requirement",
      );
      b.addEventListener("click", () =>
        send({ offer_id: offer.offer_id, accepted }, b.textContent),
      );
      actions.append(b);
    }
    box.append(actions);
  }
  if (
    r.offers?.length ||
    [
      "feasible",
      "infeasible_proven",
      "interpreted_only",
      "declined",
      "timeout",
    ].includes(r.status)
  )
    $("composer").hidden = true;
}
async function send(payload, echo) {
  if (context.busy) return;
  context.busy = true;
  $("send").disabled = true;
  $("reset").disabled = true;
  const buttons = Array.from(document.querySelectorAll(".choices button"));
  buttons.forEach((b) => (b.disabled = true));
  line("You", echo, "user");
  const wait = line("Meetwise", "Checking…");
  const request = {
    ...payload,
    session_id: context.session,
    request_id: crypto.randomUUID(),
  };
  try {
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
    const data = await res.json();
    wait.remove();
    render(data);
    $("text").value = "";
  } catch (e) {
    wait.remove();
    line("Meetwise", "Connection failed. Check the local server.");
    buttons.forEach((b) => (b.disabled = false));
  } finally {
    context.busy = false;
    $("send").disabled = false;
    $("reset").disabled = false;
  }
}
$("composer").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (text) send({ text }, text);
});
$("example").addEventListener("click", () => {
  $("text").value =
    "I need a meeting for four with Prof. Li on December 1. Video is required.";
  $("text").focus();
});
$("reset").addEventListener("click", () => {
  context.session = crypto.randomUUID();
  $("composer").hidden = false;
  $("thread").replaceChildren();
  $("trace").replaceChildren();
  $("text").value = "";
  $("mode").textContent = context.label || "";
  $("text").focus();
});
$("replay").addEventListener("click", async () => {
  if (context.busy) return;
  const data = await fetch("/api/replay").then((r) => r.json());
  if (!Array.isArray(data.turns)) return;
  $("thread").replaceChildren();
  $("trace").replaceChildren();
  $("composer").hidden = true;
  $("mode").textContent = "Recorded Qwen3-14B run";
  const prompts = [
    "I need a meeting for four with Prof. Li on December 1. Video is required.",
    "From 2 to 3 pm for 60 minutes.",
    "Allow removal of video",
  ];
  data.turns.forEach((turn, i) => {
    line("You", prompts[i], "user");
    render(turn, false);
  });
});
fetch("/api/status")
  .then((r) => r.json())
  .then((r) => {
    context.label =
      ({mock: "Offline demo", deepseek: "DeepSeek Flash", local: "Qwen3-14B · self-hosted"})[r.mode];
    $("mode").textContent = context.label;
    $("replay").hidden = !r.recorded_demo;
  })
  .catch(() => {
    $("mode").textContent = "Disconnected";
  });
