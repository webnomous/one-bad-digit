"use strict";
const $ = id => document.getElementById(id);
const {mode, nonce} = document.documentElement.dataset;
const playback = mode === "replay";
const local = mode === "local";
const label = playback ? "Archil replay" : local ? "Local workers" : "Archil live";
const lines = ["Scan", "Reopen", "Correct", "Verify"];
const money = n => n == null ? "Withheld" : (n < 0 ? "−" : "") + "$" + (Math.abs(n)/100).toFixed(2);
const ticket = event => event.session + "." + event.proof;
const number = n => String(n).padStart(2, "0");
const text = (id, value) => { $(id).textContent = value; };
const names = ["Orchard Sample Studio", "North Sample Lab", "Lake Demo Print",
               "River Sample Works", "East Demo Supply"];
const printed = ["136.50", "80.00", "131.75", "135.00", "66.51"];
const files = ["page-01.png", "page-02.png", "page-03.png", "page-04.png", "page-05.png"];
let events = [], page = 3, busy = false, detail = true;

function node(tag, value, kind = "") {
  const el = document.createElement(tag);
  el.textContent = value;
  el.className = kind;
  return el;
}

function setPage(n) {
  if (busy) return;
  page = n;
  $("error").hidden = true;
  $("amount").value = "";
  render();
}

function showPaper(event) {
  const image = $("page");
  image.src = files[page-1];
  $("loupe").src = files[page-1];
  image.alt = names[page-1] + ", fictional invoice DEMO-" + number(page) +
    ". Printed total $" + printed[page-1] + ".";
  text("pageTitle", "Page " + page + " of 5");
  text("zoom", detail ? "Full page" : "Zoom to total");
  $("window").classList.toggle("detail", detail);
  $("window").classList.toggle("done", !event?.result.held.includes(page));
  $("pages").replaceChildren();
  for (let n = 1; n <= names.length; n++) {
    const issue = event?.result.held.includes(n);
    const state = event ? (issue ? "held" : "balanced") : "waiting";
    const button = node("button", number(n));
    button.type = "button";
    if (event) button.append(node("i", issue ? "!" : "✓", issue ? "problem" : ""));
    button.setAttribute("aria-label", "Page " + n + ", " + state);
    button.setAttribute("aria-pressed", String(n === page));
    button.onclick = () => {
      setPage(n);
      $("pages").children[n-1].focus({preventScroll:true});
    };
    $("pages").append(button);
  }
}

function showTrace(event) {
  $("more").hidden = !event;
  $("reset").hidden = !event;
  $("steps").replaceChildren();
  lines.forEach((title, i) => {
    const e = events[i];
    const step = node("div", "", e ? "passed" : i === events.length ? "current" : "");
    const statuses = ["Checkpoint saved", "Scratch file gone", "Decision saved", "Decision reloaded"];
    const waiting = ["Check OCR", "New worker", "Read the print", "New worker"];
    let status = waiting[i];
    if (e) status = (e.scratch_visible && i !== 0 ? "Scratch visible" : statuses[i]) +
      " · " + e.job.slice(0, 6);
    step.append(node("b", (i+1) + ". " + title), node("small", status));
    $("steps").append(step);
  });
  if (!event) return;
  text("receipt", "Inspect receipt · SHA-256 " + event.proof.slice(0, 12) + "…");
  text("ticket", ticket(event));
  text("system", event.system + " " + event.machine + " · Python " + event.python + " · " + event.utc);
  text("check", event.bytes.toLocaleString("en-US") + " bytes · worker " + event.job);
  text("history", event.decision ?
    "DEMO-03 originally read $" + event.decision.before + ". The separate correction records $" +
    event.decision.after + ". The scan file is unchanged." :
    "The receipt names the batch and carries its checksum. It does not contain the page data.");
}

function showNumbers(row) {
  $("guide").hidden = Boolean(row);
  $("analysis").hidden = !row;
  if (!row) return;
  $("items").replaceChildren();
  const add = (...cells) => {
    const tr = node("tr", "");
    for (const v of cells) tr.append(node("td", v));
    $("items").append(tr);
  };
  for (const line of row.lines) add(line.item, line.qty, "$"+line.unit, "$"+line.line);
  add("Discount", "", "", (row.discount === "0.00" ? "" : "−") + "$" + row.discount);
  text("ocr", "$" + row.read);
  text("calculated", money(row.due_cents));
  text("deltaLabel", row.reviewed ? "Reviewed" : "Difference");
  text("delta", row.reviewed ? "$" + row.value : money(row.delta_cents));
  $("delta").classList.toggle("warn", Boolean(row.reason));
}

function render() {
  const stage = events.length, event = events[stage-1];
  const result = event?.result;
  const row = result?.pages[page-1];
  const held = row?.reason;
  const hasTotal = result?.total_cents != null;
  text("batch", event ? "Batch " + event.session.slice(0, 6).toUpperCase() + " / Five fictional invoices"
                      : "Five fictional invoices");
  text("headline", ["Which digit changed?", "One total looks wrong.", "Check the printed total.",
                    "Correction saved.", "All five pages balance."][stage]);
  text("subtotal", event ? money(result.checked_cents) : "Pending");
  text("total", money(result?.total_cents));
  $("total").classList.toggle("warn", !hasTotal);
  text("ref", "DEMO-" + number(page));
  text("supplier", names[page-1]);
  text("state", !event ? "Waiting" : held ? "On hold" : row.reviewed ? "Reviewed" : "Balanced");
  $("state").classList.toggle("hold", Boolean(held));
  showPaper(event);
  showTrace(event);
  showNumbers(row);
  const jump = event && !hasTotal && !held;
  const edit = stage === 2 && Boolean(held);
  $("entry").hidden = !edit;
  $("amount").disabled = !edit || busy;
  $("reset").disabled = busy;
  $("next").disabled = busy;
  const place = local ? "in the review folder" : "on the Archil disk";
  const intro = "Compare five saved Tesseract readings with the invoice lines. " +
    (local ? "Each action runs in a new local process." : "Each action uses one Archil tool call.");
  const messages = [
    intro,
    "The first worker saved its review " + place + " and stopped. A new worker gets only the receipt.",
    "The checkpoint survived. The scratch file " + (event?.scratch_visible ? "is still here." : "is gone.") +
      " Read the printed total on page 3, then type it below.",
    "We kept the original $431.75 and saved a separate correction. Reopen the disk to check both records.",
    "A fresh worker found both records and recomputed $549.76. The original scan still reads $431.75."
  ];
  if (local) messages[3] = messages[3].replace("the disk", "the folder");
  const commands = ["Check five pages", "Reopen in a new worker", "Check amount",
                    "Verify in a new worker", playback ? "Replay again" : "Back to start"];
  text("explain", jump ? "This page balances. Page 3 is holding up the batch." : messages[stage]);
  text("next", busy ? "Working…" : jump ? "Show the held page" : commands[stage]);
  $("next").hidden = stage === 4 && !hasTotal;
}

function replay(req) {
  if (req.action === "scan") return recorded["1"];
  if (req.action === "resume") return events.length === 1 ? recorded["2"] : recorded["5"];
  if (req.amount !== recorded["4"].decision.after) {
    throw new Error("That number still disagrees with the lines. Check the first digit on the print.");
  }
  return recorded["4"];
}

async function advance(action) {
  if (busy) return;
  const prior = events[events.length-1];
  const req = {action};
  if (prior) req.ticket = ticket(prior);
  if (action === "correct") {
    req.amount = $("amount").value;
    req.page = page;
    if (!/^(0|[1-9][0-9]{0,6})\.[0-9]{2}$/.test(req.amount)) {
      text("error", "Use dollars and two digits after the decimal point.");
      $("error").hidden = false;
      return;
    }
  }
  $("error").hidden = true;
  busy = true;
  render();
  try {
    let e;
    if (playback) e = replay(req);
    else {
      const response = await fetch("/step", {
        method: "POST", headers: {"Content-Type": "application/json", "X-Review": nonce},
        body: JSON.stringify(req)
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || "The worker stopped. Try reopening.");
      e = data.event;
    }
    if (e.action !== action || (prior && ticket(e) !== ticket(prior)) ||
        (events.length < 2 ? e.result.held.join() !== "3" || e.result.total_cents !== null :
                             e.result.held.length !== 0 || e.result.total_cents !== 54976)) {
      throw new Error("This result differs from the fixture. Review stopped.");
    }
    events.push(e);
    page = 3;
    detail = true;
    $("amount").value = "";
  } catch (err) {
    text("error", err.message || "Review failed. The prior result is unchanged.");
    $("error").hidden = false;
  } finally {
    busy = false;
    render();
    if (events.length === 2) $("amount").focus({preventScroll:true});
    text("announce", $("headline").textContent + " Batch total " + $("total").textContent);
  }
}

function reset() {
  if (busy) return;
  events = playback ? [recorded["1"]] : [];
  detail = true;
  $("more").open = false;
  setPage(3);
  text("announce", $("headline").textContent);
}

$("zoom").onclick = () => {
  detail = !detail;
  showPaper(events[events.length-1]);
};
$("job").onsubmit = e => {
  e.preventDefault();
  if (busy) return;
  const prev = events[events.length-1];
  if (prev?.result.held.length && !prev.result.held.includes(page)) return setPage(3);
  if (events.length === 4) return reset();
  advance(["scan", "resume", "correct", "resume"][events.length]);
};
$("amount").oninput = () => { $("error").hidden = true; };
$("reset").onclick = reset;
$("about").onclick = () => $("info").showModal();
text("mode", label);
text("traceLabel", local ? "Local checkpoint" : "Archil disk · " + (playback ? "recorded run" : "live"));
text("scope", playback ? "This is an offline replay of a recorded Archil run. Your entry is checked in this tab. To run live, see the README." :
  local ? "Each step launches a separate Python process on this computer. No connection to Archil." :
    "Each action runs a fresh command on the selected Archil disk. This server allows up to 32 calls.");
text("foot", playback ? "Recorded Archil output. Runs offline. No payments." :
  local ? "Local process per step. No payments." : "One Archil call per step. No payments.");
reset();
