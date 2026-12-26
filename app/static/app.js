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
  const row = e.target.closest("tr[data-href]");
  if (row && !e.target.closest("a")) location.href = row.dataset.href;
});

// Upload
function setUpUpload() {
  const form = $("#upload");
  if (!form) return;
  const drop = $("#drop"), input = $("input[type=file]", form), problem = $("#problem");
  const send = () => {
    const file = input.files[0];
    if (!file) return;
    const wrong = !/\.pdf$/i.test(file.name) && file.type !== "application/pdf" ? "That file isn't a PDF. Please upload the invoice as a PDF."
      : file.size > 5 * 1024 * 1024 ? "That file is larger than 5 MB. Please upload a smaller PDF." : "";
    problem.textContent = wrong;
    problem.hidden = !wrong;
    if (wrong) { input.value = ""; return; }
    drop.classList.add("sending");
    $(".busy", drop).hidden = false;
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
  setTimeout(() => $$("button", e.target).forEach(b => { b.disabled = true; }));  // no double submissions
});
document.addEventListener("input", e => e.target.setCustomValidity?.(""));
window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });

localTimes();
setUpUpload();
setUpRun();
