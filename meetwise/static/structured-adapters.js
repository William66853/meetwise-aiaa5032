// The original structured form keeps its scheduling and consent handlers.
let textSession = null;
window.callAdapter = async function (path, payload, target) {
  const a = path === "/api/module-a" || path === "/api/chat";
  if (a && textSession) payload.session_id = textSession;
  payload.request_id = crypto.randomUUID();
  target.textContent = "Checking…";
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await response.json();
    target.replaceChildren();
    const add = (tag, text) => {
      const el = document.createElement(tag);
      el.textContent = text;
      target.append(el);
      return el;
    };
    if (!response.ok || data.error) {
      add("p", data.error || "Request failed");
      return;
    }
    if (a) {
      textSession =
        data.status === "needs_information" || data.offers?.length
          ? data.session_id
          : null;
      add("strong", data.status.replaceAll("_", " "));
      (data.questions || []).forEach((q) => add("p", q));
      (data.scheduling?.candidates || []).forEach((c) =>
        add("p", c.room + " · " + localTime(c.start) + "–" + localTime(c.end)),
      );
      for (const offer of data.offers || [])
        for (const accepted of [true, false]) {
          const b = add(
            "button",
            accepted
              ? "Allow removal of " + offer.change.remove_required_equipment
              : "Keep requirement",
          );
          b.type = "button";
          b.className = "outline";
          b.onclick = () =>
            window.callAdapter(
              "/api/chat",
              { offer_id: offer.offer_id, accepted },
              target,
            );
        }
    } else {
      add("strong", "Model output");
      add("pre", JSON.stringify(data.value, null, 2));
    }
    const details = add("details", "");
    const summary = document.createElement("summary");
    summary.textContent = "Agent decisions";
    details.append(summary);
    const log = document.createElement("pre");
    log.textContent = JSON.stringify(data.trace, null, 2);
    details.append(log);
  } catch {
    target.textContent = "Could not reach the scheduling service.";
  }
};
