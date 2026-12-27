"use strict";
const $ = (q, el = document) => el.querySelector(q), $$ = (q, el = document) => [...el.querySelectorAll(q)];

// Times in the viewer's own time zone
function localTimes(root = document) {
  $$("time", root).forEach(t => {
    const d = new Date(t.dateTime), clock = d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
    const today = d.toDateString() === new Date().toDateString();
    t.textContent = (today ? "Today" : d.toLocaleDateString([], {day: "numeric", month: "short"})) + ", " + clock;
  });
}

// Full-size invoice
document.addEventListener("click", e => {
  const viewer = $(".viewer");
  if (e.target.closest("[data-open-viewer]")) viewer.showModal();
  if (e.target.closest("[data-close]") || e.target === viewer) viewer.close();
  const copy = e.target.closest("[data-copy]");
  if (copy) copyMessage(copy);
  const row = e.target.closest("tr[data-href]");
  if (row && !e.target.closest("a")) location.href = row.dataset.href;
});

async function copyMessage(button) {
  const text = $("textarea", button.parentElement);
  try { await navigator.clipboard.writeText(text.value); } catch { text.select(); document.execCommand("copy"); }
  button.textContent = "Copied";
  setTimeout(() => { button.textContent = "Copy message"; }, 2000);
}

// The free server sleeps after 15 idle minutes, and a sleeping server can lose a button press or an upload.
// So after a quiet spell, wake it first and send only once it answers.
const WAKING = "Waking the server. This can take a minute.", ASLEEP = "The server didn't answer, so nothing was sent. Please try again.";
let lastContact = Date.now();
const mayBeAsleep = () => Date.now() - lastContact > 10 * 60 * 1000;
async function wake() {
  const giveUp = Date.now() + 120000;
  while (Date.now() < giveUp) {
    try {
      const response = await fetch("/healthz", {cache: "no-store", signal: AbortSignal.timeout(20000)});
      if (response.ok && (await response.text()) === "ok") { lastContact = Date.now(); return true; }
    } catch { /* not awake yet */ }
    await new Promise(done => setTimeout(done, 2000));
  }
  return false;
}
async function sendOnceAwake(form, button) {
  if (form.dataset.waking) return;
  form.dataset.waking = "yes";
  let note = $(".waking", form);
  if (!note) {
    note = document.createElement("p");
    note.className = "waking";
    note.setAttribute("role", "status");
    form.append(note);
  }
  note.textContent = WAKING;
  const awake = await wake();
  delete form.dataset.waking;
  note.textContent = awake ? "" : ASLEEP;
  if (awake) form.requestSubmit(button);
}

// Upload
function setUpUpload() {
  const form = $("#upload");
  if (!form) return;
  const drop = $("#drop"), input = $("input[type=file]", form), problem = $("#problem");
  const send = async () => {
    const file = input.files[0];
    if (!file) return;
    const wrong = !/\.pdf$/i.test(file.name) && file.type !== "application/pdf" ? "That file isn't a PDF. Please upload the invoice as a PDF."
      : file.size > 5 * 1024 * 1024 ? "That file is larger than 5 MB. Please upload a smaller PDF." : "";
    problem.textContent = wrong;
    problem.hidden = !wrong;
    if (wrong) { input.value = ""; return; }
    drop.classList.add("sending");
    $(".busy", drop).hidden = false;
    if (mayBeAsleep()) {
      const label = $(".busy b", drop), before = label.textContent;
      label.textContent = WAKING;
      const awake = await wake();
      label.textContent = before;
      if (!awake) {
        drop.classList.remove("sending");
        $(".busy", drop).hidden = true;
        problem.textContent = ASLEEP;
        problem.hidden = false;
        input.value = "";
        return;
      }
    }
    form.submit();
  };
  input.addEventListener("change", send);
  ["dragover", "dragenter"].forEach(n => drop.addEventListener(n, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(n => drop.addEventListener(n, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => { if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; send(); } });
}

// Steps: selecting one shows its evidence and highlights its values on the invoice
function select(step, scroll = true) {
  $$(".step.selected").forEach(s => { if (s !== step) { s.classList.remove("selected"); $("details", s).open = false; } });
  step.classList.add("selected");
  $("details", step).open = true;
  $$(".sheet u").forEach(u => u.remove());
  const marks = JSON.parse(step.dataset.marks);
  marks.forEach(({page, box: [top, left, bottom, right], label}) => {
    const u = document.createElement("u"), pad = "5px";
    u.title = label;
    u.style.cssText = `top:calc(${top / 10}% - ${pad});left:calc(${left / 10}% - ${pad});height:calc(${(bottom - top) / 10}% + 10px);width:calc(${(right - left) / 10}% + 10px)`;
    $(`.sheet[data-page="${page}"]`)?.append(u);
  });
  $("#mark-note").textContent = marks.length ? "Values used in this step are highlighted" : "";
  const first = $(".sheet u"), pages = $(".pages");
  if (first && scroll) pages.scrollTo({top: first.offsetTop + first.parentElement.offsetTop - pages.clientHeight / 4, behavior: "smooth"});
}

// /orders#PO-1007 opens that order
if (location.pathname === "/orders" && location.hash) {
  const order = document.getElementById(location.hash.slice(1));
  if (order) { order.open = true; order.scrollIntoView({block: "center"}); }
}

function setUpRun() {
  const run = $("#run");
  if (!run) return;
  $("#steps").addEventListener("click", e => {
    const summary = e.target.closest("summary");
    if (!summary) return;
    e.preventDefault();
    const step = summary.closest(".step");
    if (!$(".evidence", step)) return;
    if (step.classList.contains("selected")) {
      step.classList.remove("selected"); $("details", step).open = false; $$(".sheet u").forEach(u => u.remove()); $("#mark-note").textContent = "";
    } else select(step);
  });
  if (run.dataset.state === "running") return follow(run.dataset.id);
  const start = $('.step[data-status="review"]') || $('.step[data-key="match"][data-status="passed"]');
  if (start) select(start);
}

function follow(id) {
  const source = new EventSource(`/runs/${id}/events`);
  source.onmessage = async e => {
    const {steps, finished} = JSON.parse(e.data);
    for (const [key, html] of Object.entries(steps)) {
      const old = document.getElementById("step-" + key), chosen = old.classList.contains("selected");
      old.outerHTML = html;
      if (chosen) select(document.getElementById("step-" + key));
    }
    if (finished) {
      source.close();
      // Same page, now with the recommendation on top
      const response = await fetch(location.href).catch(() => null);
      if (!response?.ok) return location.reload();
      const next = new DOMParser().parseFromString(await response.text(), "text/html");
      document.title = next.title;
      $("main").replaceWith(next.querySelector("main"));
      $("nav").replaceWith(next.querySelector("nav"));
      localTimes();
      setUpRun();
      window.scrollTo({top: 0, behavior: "smooth"});
    }
  };
}

document.addEventListener("submit", e => {
  const button = e.submitter;
  if (!button || e.defaultPrevented) return;
  // Reject needs a reason; approve doesn't
  const reason = $("textarea[name=reason]", e.target);
  if (reason) {
    reason.setCustomValidity(button.value === "rejected" && !reason.value.trim() ? "Please give a reason for rejecting this invoice." : "");
    const confirm = $("input[name=number_confirmed]", e.target);
    confirm?.setCustomValidity(button.value === "approved" && !confirm.checked ? "Please confirm the invoice number first." : "");
    if (!e.target.reportValidity()) { e.preventDefault(); return; }
  }
  if (mayBeAsleep()) {
    e.preventDefault();
    sendOnceAwake(e.target, button);
    return;
  }
  button.classList.add("sending");
  setTimeout(() => $$("button", e.target).forEach(b => { b.disabled = true; }));  // no double submissions
});
document.addEventListener("input", e => e.target.setCustomValidity?.(""));
window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });

// Remember the reviewer's name on this device, so it isn't typed for every form
function rememberName() {
  let saved = "";
  try { saved = localStorage.getItem("reviewer") || ""; } catch { /* storage is off */ }
  $$("input[name=name]").forEach(i => {
    if (!i.value) i.value = saved;
    i.addEventListener("change", () => { try { localStorage.setItem("reviewer", i.value.trim()); } catch { /* storage is off */ } });
  });
  const now = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  $$("input[type=datetime-local]").forEach(i => { i.max = now; if (!i.value) i.value = now; });
}

localTimes();
rememberName();
setUpUpload();
setUpRun();
