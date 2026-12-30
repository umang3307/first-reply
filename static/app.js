const $ = (id) => document.getElementById(id);
const live = document.body.dataset.live === "1",
  KEY = "first-reply";
const DOING = ["Reading", "Scoring", "Writing reply"];
const OPEN = ["working", "waiting", "held", "stuck", "sending"];
const openLead = (lead) => OPEN.includes(lead.status) || lead.crm === "stuck";
let homes = [];
const drafts = {}; // edits that haven't been sent, kept while you look at another enquiry
let token = "",
  state = { leads: [] },
  rev = "",
  picked = null,
  drawn = "",
  show = "open",
  sort = "created",
  search = "",
  skew = 0,
  seen = null;

// Text always goes in through textContent, so a message can never run as code.
function make(tag, className, ...children) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

// A request that gets no answer ends after 45 seconds, so nothing waits for ever.
const giveUp = () => AbortSignal.timeout?.(45000);

async function api(path, method = "GET", body) {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json", "X-Session": live ? encodeURIComponent(token) : token },
    body: body && JSON.stringify(body),
    signal: giveUp(),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok)
    throw Object.assign(new Error(data.error || "Something went wrong. Please try again."), {
      status: response.status,
    });
  return data;
}

function ago(at) {
  const s = Date.now() / 1000 - skew - at;
  return s < 60
    ? "Just now"
    : s < 3600
      ? `${Math.floor(s / 60)} min`
      : s < 86400
        ? `${Math.floor(s / 3600)} hr`
        : `${Math.floor(s / 86400)} day${s < 172800 ? "" : "s"}`;
}

// A hot enquiry shouldn't wait half an hour, and nobody's should wait a day.
const late = (lead) => {
  const waited = Date.now() / 1000 - skew - (lead.ready ?? lead.created);
  return lead.status === "waiting" && !lead.follow && waited > (lead.score?.level === "hot" ? 1800 : 86400);
};

function status(lead) {
  if (lead.status === "working") return [DOING[lead.step], "s-busy"];
  if (lead.urgent && lead.status === "held") return ["Call them", "s-bad"];
  if (lead.crm === "stuck") return ["Not in CRM", "s-bad"];
  return {
    waiting: late(lead) ? ["Overdue reply", "s-bad"] : [lead.follow ? "Follow up" : "Approve reply", "s-waiting"],
    held: ["Held for you", "s-held"],
    stuck: ["Needs a retry", "s-bad"],
    sending: ["Sending", "s-busy"],
    sent: ["Replied", ""],
    closed: ["Closed", ""],
  }[lead.status];
}

// Sorted by score, people who need a call come first, then sellers and other agents, and then the buyers.
const weight = (lead) =>
  lead.urgent && lead.status === "held"
    ? 300
    : lead.status === "held" && lead.crm !== "none" && lead.agent
      ? 200
      : (lead.score?.total ?? -1);
const fact = (lead, name) => lead.facts[name]?.label;
const wants = (lead) =>
  lead.kind ||
  [fact(lead, "bhk"), fact(lead, "area"), fact(lead, "home")?.replace("Asked about ", ""), lead.facts.purpose && "rent"]
    .filter(Boolean)
    .join(", ") ||
  lead.message;

function visible() {
  const words = search.toLowerCase();
  const rows = state.leads.filter(
    (l) =>
      (show === "all" || openLead(l) === (show === "open")) &&
      (!words || `${l.name} ${l.email} ${l.message}`.toLowerCase().includes(words)),
  );
  return sort === "score"
    ? rows.sort((a, b) => weight(b) - weight(a) || b.created - a.created)
    : rows.sort((a, b) => b.created - a.created);
}

function drawList() {
  const rows = visible(),
    focused = document.activeElement?.closest?.("#rows tr")?.dataset.id;
  $("rows").replaceChildren(
    ...rows.map((lead) => {
      const [text, tone] = status(lead),
        name = make("button", "", lead.name);
      name.type = "button";
      const row = make(
        "tr",
        `${openLead(lead) ? "" : "done"}${seen && !seen.has(lead.id) ? " fresh" : ""}`,
        make("td", lead.score?.level || "", lead.score ? String(lead.score.total) : ""),
        make("td", "", name),
        make("td", "", wants(lead)),
        make("td", "", fact(lead, "budget")?.replace("Up to ", "")),
        make("td", "", lead.agent),
        make("td", "", ago(lead.created)),
        make("td", tone, text),
      );
      row.dataset.id = lead.id;
      row.setAttribute("aria-selected", lead.id === picked);
      row.onclick = () => pick(lead.id);
      return row;
    }),
  );
  seen = new Set(state.leads.map((l) => l.id));
  $("none").hidden = rows.length > 0 && !state.hidden;
  $("none").textContent = rows.length
    ? `${state.hidden} older ones are waiting behind these.`
    : search
      ? `Nothing matches “${search}”.`
      : "Nothing here.";
  const open = state.leads.filter((l) => openLead(l)).length,
    counts = { open, done: state.leads.length - open, all: state.leads.length };
  document.querySelectorAll("[data-show]").forEach((b) => {
    b.querySelector("b").textContent = counts[b.dataset.show];
    b.setAttribute("aria-pressed", b.dataset.show === show);
  });
  document.querySelectorAll("[data-sort]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.sort === sort));
  if (focused) document.querySelector(`#rows tr[data-id="${focused}"] button`)?.focus({ preventScroll: true });
}

function pick(id, reading = true) {
  picked = id;
  document.querySelector("main").classList.toggle("reading", reading);
  document.querySelectorAll("#rows tr").forEach((r) => r.setAttribute("aria-selected", Number(r.dataset.id) === id));
  drawLead();
}

function highlighted(lead) {
  const spots = Object.values(lead.facts)
    .filter((f) => f.quote)
    .map((f) => [lead.message.toLowerCase().indexOf(f.quote.toLowerCase()), f.quote.length, f.label])
    .filter(([at]) => at >= 0)
    .sort((a, b) => a[0] - b[0]);
  const box = make("p", "said");
  let from = 0;
  for (const [at, length, label] of spots) {
    if (at < from) continue;
    const mark = make("mark", "", lead.message.slice(at, at + length));
    mark.title = label;
    box.append(lead.message.slice(from, at), mark);
    from = at + length;
  }
  box.append(lead.message.slice(from));
  return box;
}

function action(label, className, lead, name, body, doubt) {
  const node = make("button", className, label);
  node.type = "button";
  node.onclick = async () => {
    node.disabled = true;
    const problem = $("lead").querySelector(".act-error");
    try {
      const next = visible().map((l) => l.id),
        here = next.indexOf(lead.id);
      await api(`/api/leads/${lead.id}/${name}`, "POST", body?.() || {});
      await refresh();
      if (show === "open" && !["retry", "save", "rewrite"].includes(name) && innerWidth > 820)
        pick(next[here + 1] ?? next[here - 1] ?? lead.id);
    } catch (error) {
      node.disabled = false;
      if (problem) problem.textContent = error.message;
      if (error.status === 422 && doubt) doubt();
    }
  };
  return node;
}

// What the listing really says, for every home the reply names, next to the reply and kept up to date while it is edited.
function listings(words) {
  const named = homes.filter((h) => h.find.test(words()));
  return named.length
    ? make(
        "details",
        "listing",
        make("summary", "", `What the listing says: ${named.map((h) => h.name).join(", ")}`),
        ...named.map((h) =>
          make(
            "div",
            "",
            make("h4", "", h.name),
            make("p", "", `${h.head}. ${h.note}`),
            make("ul", "", ...h.details.map((d) => make("li", "", d.charAt(0).toUpperCase() + d.slice(1)))),
          ),
        ),
      )
    : make("div");
}

function letter(lead) {
  if (!lead.reply) return null;
  if (lead.status !== "waiting")
    return make(
      "div",
      "letter gone",
      make("div", "text", lead.reply),
      make(
        "div",
        "act",
        lead.status === "sent" ? (live ? "Sent" : "Approved. This demo doesn't send email.") : "Not sent",
      ),
    );
  const text = make("textarea");
  if (drafts[lead.id]?.from !== lead.reply) delete drafts[lead.id];
  text.value = drafts[lead.id]?.text ?? lead.reply;
  text.maxLength = 4000;
  text.setAttribute("aria-label", "Reply. You can edit it");
  let facts = listings(() => text.value),
    sure = false;
  const problem = make("p", "error act-error"),
    send = action(
      "Approve and send",
      "main",
      lead,
      "approve",
      () => ({ reply: text.value, sure }),
      () => {
        sure = true;
        send.textContent = "Send it anyway";
      },
    );
  text.oninput = () => {
    text.style.height = "auto";
    text.style.height = `${text.scrollHeight + 2}px`; // grows as you type
    if (text.value !== lead.reply) drafts[lead.id] = { from: lead.reply, text: text.value };
    else delete drafts[lead.id];
    if (sure) {
      sure = false;
      send.textContent = "Approve and send";
      problem.textContent = "";
    }
    const now = listings(() => text.value);
    if (now.textContent !== facts.textContent) {
      now.open = facts.open;
      facts.replaceWith(now);
      facts = now;
    }
  };
  requestAnimationFrame(text.oninput);
  return make(
    "div",
    "letter",
    text,
    facts,
    make(
      "div",
      "act",
      send,
      live || !lead.follow
        ? action("Close without replying", "link", lead, "close")
        : action("Don't follow up", "link", lead, "close"),
      state.ai && !lead.follow && action("New draft", "link", lead, "rewrite"),
      problem,
    ),
  );
}

function drawLead() {
  const box = $("lead"),
    lead = state.leads.find((l) => l.id === picked),
    key = JSON.stringify(lead || null);
  if (key === drawn) return; // unchanged, so an edit in progress is never wiped
  const top = box.dataset.id === String(picked) ? box.scrollTop : 0;
  drawn = key;
  box.dataset.id = picked;
  if (!lead) return box.replaceChildren(make("p", "empty", "Pick an enquiry to read it."));
  const back = make("button", "link back", "Back to the list");
  back.type = "button";
  back.onclick = () => document.querySelector("main").classList.remove("reading");
  const bar = (text, tip, ...buttons) => make("div", `bar${tip ? " tip" : ""}`, make("p", "", text), ...buttons);
  const parts = [back, make("h2", "", lead.name), make("p", "mail", lead.email)];
  if (lead.status === "held")
    parts.push(
      bar(
        lead.note,
        !lead.urgent,
        action(lead.urgent ? "I called them" : "Close it", "main", lead, "close"),
        make("p", "error act-error"),
      ),
    );
  else if (lead.status === "stuck")
    parts.push(bar(lead.problem, false, action("Try again", "main", lead, "retry"), make("p", "error act-error")));
  else if (lead.problem) parts.push(bar(lead.problem, false));
  if (lead.crm === "stuck")
    parts.push(
      bar(lead.crm_problem, false, action("Save it again", "main", lead, "save"), make("p", "error act-error")),
    );
  else if (lead.crm === "waiting" && lead.crm_problem) parts.push(bar(lead.crm_problem, true));
  parts.push(highlighted(lead));
  if (lead.status === "waiting" && lead.note) parts.push(bar(lead.note, true));
  if (lead.follow && lead.sent && lead.sent !== lead.reply)
    parts.push(make("details", "earlier", make("summary", "", "Your first reply"), make("p", "", lead.sent)));
  parts.push(letter(lead));
  if (lead.english && lead.status !== "closed")
    parts.push(make("h3", "", "The same reply in English"), make("p", "english", lead.english));
  if (lead.score)
    parts.push(
      make("h3", "", `Score, assigned to ${lead.agent}`),
      make(
        "div",
        "why",
        make("strong", lead.score.level, String(lead.score.total)),
        lead.score.reasons.length
          ? make(
              "ul",
              "",
              ...lead.score.reasons.map((r) =>
                make("li", "", make("b", "", r.points > 0 ? `+${r.points}` : `−${-r.points}`), r.why),
              ),
            )
          : "No details yet. The reply asks for them.",
      ),
    );
  if (lead.copies) parts.push(make("h3", "", `This enquiry arrived ${lead.copies + 1} times and was handled once`));
  parts.push(
    make("h3", "", "What happened"),
    make(
      "ul",
      "log",
      ...lead.log.map((line) =>
        make(
          "li",
          line.ok ? "" : "bad",
          make("time", "", new Date(line.at * 1000).toLocaleTimeString("en-GB")),
          line.text,
        ),
      ),
    ),
  );
  box.replaceChildren(...parts.filter(Boolean));
  box.scrollTop = top;
}

async function refresh() {
  const next = await api(`/api/leads?rev=${encodeURIComponent(rev)}`);
  if (next.same) return;
  state = next;
  rev = next.rev;
  skew = Date.now() / 1000 - next.now;
  $("crm").textContent =
    next.crm_waiting && next.crm_down
      ? `${next.crm_name} is off, ${next.crm_waiting} waiting to save`
      : next.crm_down
        ? `${next.crm_name} is off`
        : `${next.crm_name} connected, ${next.crm_records} saved`;
  $("crm").className = next.crm_down ? "off" : "";
  if ($("power")) {
    $("power").textContent = next.crm_down ? "Turn the CRM back on" : "Turn the CRM off";
    $("power").setAttribute("aria-pressed", next.crm_down);
  }
  if (picked === null && innerWidth > 820) picked = visible()[0]?.id ?? null;
  const todo = state.leads.filter(openLead).length;
  document.title = `${todo ? `(${todo}) ` : ""}Enquiries, ${$("company").textContent}`;
  drawList();
  drawLead();
}

// A visitor in India sees the Indian agency first. Everyone else sees the American one, and either can switch.
const home = () => (/Kolkata|Calcutta/.test(Intl.DateTimeFormat().resolvedOptions().timeZone) ? "in" : "us");

async function agency() {
  const { code, company, tests, choices, homes: known } = await api("/api/agency");
  homes = known.map((h) => ({ ...h, find: new RegExp(h.find, "i") }));
  drawn = "";
  $("company").textContent = company;
  document.title = `Enquiries, ${company}`;
  if (live) return;
  $("market").replaceChildren(
    ...choices.map((c) => {
      const option = make("option", "", c.label);
      option.value = c.code;
      option.selected = c.code === code;
      return option;
    }),
  );
  const form = $("new").querySelector("form"),
    fill = (t) => {
      for (const k of ["name", "email", "message"]) form.elements[k].value = t[k];
    };
  form.querySelector(".samples").replaceChildren(
    ...tests.map((t) => {
      const b = make("button", "", t.label);
      b.type = "button";
      b.onclick = () => fill(t);
      return b;
    }),
  );
  fill(tests[0]);
}

async function begin(fresh, market) {
  let known = "";
  try {
    known = localStorage.getItem(KEY) || "";
  } catch {
    /* storage is blocked */
  }
  if (!market && known && !(fresh && known === token)) {
    token = known;
    return;
  }
  const made = await fetch("/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ market: market || home() }),
    }),
    data = await made.json().catch(() => ({}));
  if (!made.ok) throw new Error(data.error || "Can't start the demo. Reload the page.");
  token = data.token;
  rev = "";
  picked = null;
  seen = null;
  try {
    localStorage.setItem(KEY, token);
  } catch {
    /* this tab keeps it */
  }
}

async function poll() {
  if (!document.hidden)
    await refresh().catch(async (error) => {
      if (error.status === 401 && !live)
        await begin(true)
          .then(agency)
          .catch(() => {});
      else if (!error.status) console.error(error);
    });
  const busy = state.leads.some((l) => l.status === "working");
  setTimeout(poll, busy ? 400 : 2500);
}

document.querySelectorAll("[data-show]").forEach(
  (b) =>
    (b.onclick = () => {
      show = b.dataset.show;
      drawList();
    }),
);
document.querySelectorAll("[data-sort]").forEach(
  (b) =>
    (b.onclick = () => {
      sort = b.dataset.sort;
      drawList();
    }),
);
$("find").oninput = (event) => {
  search = event.target.value.trim();
  if (search) show = "all";
  drawList();
};
$("rows").onkeydown = (event) => {
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (!step) return;
  event.preventDefault();
  const rows = visible(),
    next = rows[rows.findIndex((l) => l.id === picked) + step];
  if (next) {
    pick(next.id, false);
    document.querySelector(`#rows tr[data-id="${next.id}"] button`).focus();
  }
};
$("csv").onclick = async () => {
  const response = await fetch("/api/crm.csv", { headers: { "X-Session": live ? encodeURIComponent(token) : token } });
  if (!response.ok) return;
  const link = make("a");
  link.href = URL.createObjectURL(await response.blob());
  link.download = "enquiries.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
};

if (live) {
  $("desk").hidden = true;
  $("login").hidden = false;
  $("login").onsubmit = async (event) => {
    event.preventDefault();
    token = $("password").value;
    try {
      await refresh();
      await agency();
      $("login").hidden = true;
      $("desk").hidden = false;
      poll();
    } catch (error) {
      $("login").querySelector(".error").textContent = error.message;
    }
  };
} else {
  const box = $("new"),
    form = box.querySelector("form"),
    problem = form.querySelector(".error");
  $("market").onchange = () =>
    begin(true, $("market").value)
      .then(agency)
      .then(refresh)
      .catch((error) => {
        $("crm").textContent = error.message;
      });
  $("try").onclick = () => {
    problem.textContent = "";
    box.showModal();
  };
  $("shut").onclick = () => box.close();
  $("skip").onclick = async () => {
    const { due } = await api("/api/skip", "POST", {}).catch(() => ({}));
    $("skip").textContent = due ? "Two days later" : due === 0 ? "Approve a reply first" : "Wait a minute";
    setTimeout(() => {
      $("skip").textContent = "Skip two days ahead";
    }, 3000);
    show = "open";
    refresh().catch(() => {});
  };
  $("power").onclick = () =>
    api("/api/crm", "POST", { down: !state.crm_down })
      .then(refresh)
      .catch(() => {});
  form.onsubmit = async (event) => {
    event.preventDefault();
    problem.textContent = "";
    const send = form.querySelector(".main");
    if (send.disabled) return;
    send.disabled = true;
    const data = {
      ...Object.fromEntries(["name", "email", "message"].map((k) => [k, form.elements[k].value])),
      twice: form.elements.twice.checked,
    };
    const post = () => api("/api/leads", "POST", data);
    try {
      const made = await post().catch(async (error) => {
        // the demo was reset: start afresh and send it again
        if (error.status !== 401) throw error;
        await begin(true);
        await agency();
        return post();
      });
      box.close();
      show = "open";
      search = $("find").value = "";
      picked = made.lead;
      await refresh();
      if (innerWidth <= 820) pick(made.lead);
      setTimeout(refresh, 300);
    } catch (error) {
      problem.textContent = error.message;
    }
    send.disabled = false;
  };
  begin()
    .then(agency)
    .catch(async (error) => {
      if (error.status !== 401) throw error;
      await begin(true);
      await agency();
    })
    .then(poll, (error) => {
      $("lead").replaceChildren(make("p", "empty error", error.message));
    });
}
