const API = ""; // same-origin, FastAPI serves this file too

let courses = [];
let coursesById = {};
let chatHistory = [];

// ---------------- bootstrap ----------------

async function boot() {
  await Promise.all([loadHealth(), loadCourses()]);
  await loadAssignments();
  wireEvents();
}

async function loadHealth() {
  try {
    const r = await fetch(`${API}/api/health`);
    const data = await r.json();
    const methodNote = data.canvas_method === "feed" ? " (feed)" : data.canvas_method === "api" ? " (token)" : "";
    setPill("canvasStatus", "Canvas", data.canvas_configured, methodNote);
    setPill("aiStatus", "AI", data.anthropic_configured, "");
  } catch (e) {
    setPill("canvasStatus", "Canvas", false, "");
    setPill("aiStatus", "AI", false, "");
  }
}

function setPill(id, label, ok, note) {
  const el = document.getElementById(id);
  el.textContent = ok ? `${label} connected${note}` : `${label} not set up`;
  el.classList.toggle("ok", ok);
  el.classList.toggle("off", !ok);
}

async function loadCourses() {
  const r = await fetch(`${API}/api/courses`);
  courses = await r.json();
  coursesById = Object.fromEntries(courses.map((c) => [c.id, c]));
  renderCourseChips();
  renderUploadCourseOptions();
}

function renderCourseChips() {
  const row = document.getElementById("chipRow");
  if (courses.length === 0) {
    row.innerHTML = `<span class="rail-empty">No courses yet — sync Canvas to get started.</span>`;
    return;
  }
  row.innerHTML = courses
    .map(
      (c) => `
      <span class="course-chip" data-course-id="${c.id}" title="Double-click to rename">
        <span class="dot" style="background:${c.color}"></span>
        ${escapeHtml(c.code || c.name)}
      </span>`
    )
    .join("");

  row.querySelectorAll(".course-chip").forEach((chip) => {
    chip.addEventListener("dblclick", () => renameCourse(chip.dataset.courseId));
  });
}

async function renameCourse(courseId) {
  const course = coursesById[courseId];
  if (!course) return;
  const next = prompt("Rename this course (this is just a label in Docket, it doesn't touch Canvas):", course.code || course.name);
  if (!next || next.trim() === "") return;
  await fetch(`${API}/api/courses/${courseId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ code: next.trim(), name: next.trim() }),
  });
  await loadCourses();
  await loadAssignments();
}

function renderUploadCourseOptions() {
  const select = document.getElementById("uploadCourseSelect");
  select.innerHTML = courses
    .map((c) => `<option value="${c.id}">${escapeHtml(c.code ? `${c.code} — ${c.name}` : c.name)}</option>`)
    .join("");
}

// ---------------- agenda ----------------

async function loadAssignments() {
  const r = await fetch(`${API}/api/assignments`);
  const items = await r.json();
  renderAgenda(items);
}

function renderAgenda(items) {
  const withDates = items.filter((i) => i.due_at);
  const groups = { Overdue: [], Today: [], "This week": [], Later: [], "No date": [] };

  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const weekOut = new Date(startOfToday.getTime() + 7 * 86400000);

  for (const item of withDates) {
    const due = new Date(item.due_at);
    if (due < startOfToday) groups.Overdue.push(item);
    else if (due < new Date(startOfToday.getTime() + 86400000)) groups.Today.push(item);
    else if (due < weekOut) groups["This week"].push(item);
    else groups.Later.push(item);
  }
  for (const item of items.filter((i) => !i.due_at)) groups["No date"].push(item);

  const container = document.getElementById("agendaGroups");
  document.getElementById("itemCount").textContent = withDates.length ? `${withDates.length} dated items` : "";

  const sections = Object.entries(groups).filter(([, list]) => list.length > 0);

  if (sections.length === 0) {
    container.innerHTML = `<div class="empty-state">No assignments yet. Sync Canvas or upload a syllabus to populate your docket.</div>`;
    return;
  }

  container.innerHTML = sections
    .map(([label, list]) => {
      const cards = list
        .sort((a, b) => new Date(a.due_at || 0) - new Date(b.due_at || 0))
        .map((item) => renderItemCard(item, label))
        .join("");
      return `<div class="group-label">${label}</div>${cards}`;
    })
    .join("");
}

function renderItemCard(item, groupLabel) {
  const course = coursesById[item.course_id] || { color: "#666", code: "—" };
  const due = item.due_at ? new Date(item.due_at) : null;
  const stateClass = groupLabel === "Overdue" ? "state-overdue" : groupLabel === "Today" ? "state-today" : "";

  const stampHtml = due
    ? `<span class="month">${due.toLocaleString(undefined, { month: "short" })}</span>
       <span class="day">${due.getDate()}</span>
       <span class="weekday">${due.toLocaleString(undefined, { weekday: "short" })}</span>`
    : `<span class="month">TBD</span><span class="day">—</span>`;

  const isDateOnly = typeof item.due_at === "string" && !item.due_at.includes("T");
  const timeStr = due && !isDateOnly
    ? due.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })
    : null;

  return `
    <div class="item-card ${stateClass}">
      <div class="stamp">${stampHtml}</div>
      <div class="item-body">
        <div class="item-top-row">
          <span class="item-course-code" style="background:${course.color}">${escapeHtml(course.code || course.name || "")}</span>
          <span class="item-kind">${escapeHtml(item.kind || "assignment")}</span>
        </div>
        <p class="item-name">${escapeHtml(item.name)}</p>
        <div class="item-meta">
          ${timeStr ? `Due ${timeStr}` : ""}${item.points_possible ? ` · ${item.points_possible} pts` : ""}
        </div>
      </div>
    </div>`;
}

// ---------------- sync + upload ----------------

function wireEvents() {
  document.getElementById("syncBtn").addEventListener("click", handleSync);
  document.getElementById("uploadBtn").addEventListener("click", () => {
    if (courses.length === 0) {
      alert("Sync Canvas first (or add a course) so there's something to attach the syllabus to.");
      return;
    }
    document.getElementById("uploadDialog").showModal();
  });
  document.getElementById("cancelUpload").addEventListener("click", () => {
    document.getElementById("uploadDialog").close();
  });
  document.getElementById("uploadForm").addEventListener("submit", handleUpload);
  document.getElementById("chatForm").addEventListener("submit", handleChat);
}

async function handleSync() {
  const btn = document.getElementById("syncBtn");
  const original = btn.textContent;
  btn.textContent = "Syncing…";
  btn.disabled = true;
  try {
    const r = await fetch(`${API}/api/canvas/sync`, { method: "POST" });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "Sync failed");
    await loadCourses();
    await loadAssignments();
    await loadHealth();
  } catch (e) {
    alert(`Canvas sync failed: ${e.message}\n\nCheck your CANVAS_FEED_URL (or CANVAS_BASE_URL + CANVAS_TOKEN) in backend/.env.`);
  } finally {
    btn.textContent = original;
    btn.disabled = false;
  }
}

async function handleUpload(e) {
  e.preventDefault();
  const status = document.getElementById("uploadStatus");
  const courseId = document.getElementById("uploadCourseSelect").value;
  const file = document.getElementById("uploadFile").files[0];
  if (!file) return;

  const form = new FormData();
  form.append("course_id", courseId);
  form.append("file", file);

  status.textContent = "Reading and extracting dates… this can take a moment.";
  try {
    const r = await fetch(`${API}/api/syllabus/upload`, { method: "POST", body: form });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "Upload failed");
    status.textContent = `Added ${data.items_added} item(s).`;
    await loadAssignments();
    setTimeout(() => document.getElementById("uploadDialog").close(), 900);
  } catch (err) {
    status.textContent = err.message;
  }
}

// ---------------- chat ----------------

async function handleChat(e) {
  e.preventDefault();
  const input = document.getElementById("chatInput");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";

  appendChatBubble(message, "user");
  chatHistory.push({ role: "user", content: message });

  const thinkingEl = appendChatBubble("…", "ai");

  try {
    const r = await fetch(`${API}/api/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, history: chatHistory.slice(0, -1) }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || "Chat failed");
    thinkingEl.querySelector("p").textContent = data.reply;
    chatHistory.push({ role: "assistant", content: data.reply });
  } catch (err) {
    thinkingEl.remove();
    appendChatBubble(err.message, "error");
  }
}

function appendChatBubble(text, kind) {
  const log = document.getElementById("chatLog");
  const div = document.createElement("div");
  div.className = `chat-msg chat-msg--${kind}`;
  div.innerHTML = `<p>${escapeHtml(text)}</p>`;
  log.appendChild(div);
  log.scrollTop = log.scrollHeight;
  return div;
}

// ---------------- utils ----------------

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str ?? "";
  return div.innerHTML;
}

boot();
