const state = {
  token: sessionStorage.getItem("exam_token") || null,
  user: JSON.parse(sessionStorage.getItem("exam_user") || "null"),
  activeExamSession: null,
  currentQuestionIdx: 0,
  answers: {},
  examLockdownActive: false,
  timerInterval: null,
  autosaveInterval: null,
  selectedBuilderExamId: null,
  activeReviewSessionId: null,
  teacherExamsCache: [],
};

// ---------------- Utilities ---------------- //
function $(id) {
  return document.getElementById(id);
}

function escapeHtml(str) {
  if (str === null || str === undefined) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function toast(msg, type = "info") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  $("toast-container").appendChild(el);
  setTimeout(() => el.remove(), 4000);
}

async function apiFetch(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.body && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  if (state.token) {
    headers["Authorization"] = `Bearer ${state.token}`;
  }
  const resp = await fetch(path, { ...options, headers });
  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!resp.ok) {
    const detail = (data && data.detail) || `Request failed (${resp.status})`;
    throw new Error(detail);
  }
  return data;
}

function hideAllViews() {
  [
    "auth-view",
    "student-dashboard-view",
    "exam-lockdown-view",
    "scorecard-view",
    "teacher-view",
    "hod-view",
    "admin-view",
  ].forEach((id) => $(id).classList.add("hidden"));
}

function formatDateTime(iso) {
  if (!iso) return "-";
  return new Date(iso).toLocaleString();
}

function statusPill(status) {
  const map = {
    in_progress: "pill-warning",
    submitted: "pill-success",
    timed_out: "pill-neutral",
    auto_stopped_cheating: "pill-danger",
  };
  return `<span class="pill ${map[status] || "pill-neutral"}">${escapeHtml(status)}</span>`;
}

// ---------------- Auth & Navigation ---------------- //
function setSession(token, user) {
  state.token = token;
  state.user = user;
  sessionStorage.setItem("exam_token", token);
  sessionStorage.setItem("exam_user", JSON.stringify(user));
  renderApp();
}

function logout() {
  deactivateLockdown();
  state.token = null;
  state.user = null;
  sessionStorage.removeItem("exam_token");
  sessionStorage.removeItem("exam_user");
  renderApp();
}

function renderApp() {
  hideAllViews();
  if (!state.token || !state.user) {
    $("user-bar").classList.add("hidden");
    $("auth-view").classList.remove("hidden");
    return;
  }

  $("user-bar").classList.remove("hidden");
  $("user-role-pill").textContent = state.user.role;
  $("user-name-label").textContent =
    state.user.roll_number
      ? `${state.user.full_name} (Roll ${state.user.roll_number})`
      : state.user.full_name;

  if (state.user.role === "student") {
    $("student-dashboard-view").classList.remove("hidden");
    loadStudentExams();
  } else if (state.user.role === "teacher") {
    $("teacher-view").classList.remove("hidden");
    loadTeacherExams();
  } else if (state.user.role === "hod") {
    $("hod-view").classList.remove("hidden");
    loadHodDashboard();
  } else if (state.user.role === "admin") {
    $("admin-view").classList.remove("hidden");
    loadAdminUsers();
  }
}

// Auth tabs
document.querySelectorAll("[data-auth-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("[data-auth-tab]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const mode = btn.dataset.authTab;
    $("student-login-form").classList.toggle("hidden", mode !== "student");
    $("staff-login-form").classList.toggle("hidden", mode !== "staff");
  });
});

// Demo quick-fill chips
const DEMO_ACCOUNTS = {
  student1: { mode: "student", full_name: "Sanket Kapade", roll_number: "15" },
  student2: { mode: "student", full_name: "SaiDeepak Vardi", roll_number: "16" },
  student3: { mode: "student", full_name: "Shubham Zagade", roll_number: "17" },
  student4: { mode: "student", full_name: "Aryan Yadav", roll_number: "18" },
  student5: { mode: "student", full_name: "Priya Sharma", roll_number: "19" },
  teacher: { mode: "staff", username: "teacher_shraddha", password: "Teacher@123" },
  hod: { mode: "staff", username: "hod_comp", password: "Hod@1234" },
  admin: { mode: "staff", username: "admin", password: "Admin@123" },
};

document.querySelectorAll("[data-demo]").forEach((chip) => {
  chip.addEventListener("click", () => {
    const cfg = DEMO_ACCOUNTS[chip.dataset.demo];
    if (!cfg) return;
    document.querySelector(`[data-auth-tab="${cfg.mode}"]`).click();
    if (cfg.mode === "student") {
      $("student-fullname").value = cfg.full_name;
      $("student-roll").value = cfg.roll_number;
    } else {
      $("staff-username").value = cfg.username;
      $("staff-password").value = cfg.password;
    }
    toast("Demo credentials filled. Click Login!", "info");
  });
});

$("student-login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await apiFetch("/api/auth/student-login", {
      method: "POST",
      body: JSON.stringify({
        full_name: $("student-fullname").value.trim(),
        roll_number: $("student-roll").value.trim(),
      }),
    });
    setSession(res.access_token, res.user);
    toast(`Welcome, ${res.user.full_name}!`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
});

$("staff-login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const res = await apiFetch("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        username: $("staff-username").value.trim(),
        password: $("staff-password").value,
      }),
    });
    setSession(res.access_token, res.user);
    toast(`Signed in as ${res.user.full_name}`, "success");
  } catch (err) {
    toast(err.message, "error");
  }
});

$("logout-btn").addEventListener("click", logout);

// ---------------- Student Portal & Lockdown Engine ---------------- //
$("refresh-student-exams-btn").addEventListener("click", loadStudentExams);
$("back-to-student-exams-btn").addEventListener("click", () => {
  hideAllViews();
  $("student-dashboard-view").classList.remove("hidden");
  loadStudentExams();
});

async function loadStudentExams() {
  try {
    const exams = await apiFetch("/api/student/exams");
    const grid = $("student-exams-grid");
    if (!exams.length) {
      grid.innerHTML = `<div class="card"><p class="muted">No published exams available right now.</p></div>`;
      return;
    }
    grid.innerHTML = exams
      .map((ex) => {
        const st = ex.session_status;
        let actionBtn = `<button class="btn btn-primary" onclick="startExam(${ex.exam_id})">Start Exam</button>`;
        if (st === "in_progress") {
          actionBtn = `<button class="btn btn-primary" onclick="startExam(${ex.exam_id})">Resume Exam</button>`;
        } else if (st === "submitted" || st === "timed_out" || st === "auto_stopped_cheating") {
          actionBtn = ex.results_published
            ? `<button class="btn btn-success" onclick="viewScorecard(${ex.session_id})">View Scorecard</button>`
            : `<span class="pill pill-neutral">Submitted · Grading / Awaiting Publish</span>`;
        }
        return `
          <div class="card">
            <div class="section-header">
              <h3>${escapeHtml(ex.title)}</h3>
              ${st ? statusPill(st) : '<span class="pill pill-primary">Ready</span>'}
            </div>
            <p class="muted">${escapeHtml(ex.description || "Subjective examination")}</p>
            <p class="muted"><strong>${ex.question_count}</strong> Questions · <strong>${ex.total_marks}</strong> Marks · <strong>${ex.duration_minutes}</strong> mins</p>
            <div class="mt-lg">${actionBtn}</div>
          </div>
        `;
      })
      .join("");
  } catch (err) {
    toast(err.message, "error");
  }
}

window.startExam = async function (examId) {
  try {
    const session = await apiFetch(`/api/student/exams/${examId}/start`, { method: "POST" });
    state.activeExamSession = session;
    state.currentQuestionIdx = 0;
    state.answers = {};
    session.questions.forEach((q) => {
      state.answers[q.question_id] = session.saved_answers[q.question_id] || "";
    });

    hideAllViews();
    $("exam-lockdown-view").classList.remove("hidden");
    $("answer-textarea").disabled = false;
    $("active-exam-title").textContent = session.exam_title;
    updateWarningBadge(session.warning_count || 0, session.max_warnings || 3);
    renderCurrentQuestion();
    $("answer-textarea").focus();
    activateLockdown(session.remaining_seconds, session.autosave_interval_sec);
  } catch (err) {
    toast(err.message, "error");
  }
};

function renderCurrentQuestion() {
  const sess = state.activeExamSession;
  if (!sess || !sess.questions.length) return;
  const q = sess.questions[state.currentQuestionIdx];
  $("current-q-number").textContent = `Question ${state.currentQuestionIdx + 1} of ${sess.questions.length}`;
  $("current-q-marks").textContent = `${q.max_marks} Marks`;
  $("current-q-text").textContent = q.question_text;
  $("answer-textarea").value = state.answers[q.question_id] || "";
  updateWordCount();

  $("question-pills").innerHTML = sess.questions
    .map((item, idx) => {
      const answered = (state.answers[item.question_id] || "").trim().length > 0;
      const cls = `q-pill ${idx === state.currentQuestionIdx ? "active" : ""} ${answered ? "answered" : ""}`;
      return `<button type="button" class="${cls}" onclick="jumpToQuestion(${idx})">${idx + 1}</button>`;
    })
    .join("");
}

function updateWordCount() {
  const text = $("answer-textarea").value.trim();
  const words = text ? text.split(/\s+/).length : 0;
  $("word-count-label").textContent = `${words} words`;
}

$("answer-textarea").addEventListener("input", () => {
  const sess = state.activeExamSession;
  if (!sess) return;
  const q = sess.questions[state.currentQuestionIdx];
  state.answers[q.question_id] = $("answer-textarea").value;
  updateWordCount();
});

window.jumpToQuestion = async function (idx) {
  await autosaveCurrentQuestion(true);
  state.currentQuestionIdx = idx;
  renderCurrentQuestion();
};

$("prev-q-btn").addEventListener("click", async () => {
  if (state.currentQuestionIdx > 0) {
    await jumpToQuestion(state.currentQuestionIdx - 1);
  }
});

$("next-q-btn").addEventListener("click", async () => {
  const total = state.activeExamSession.questions.length;
  if (state.currentQuestionIdx < total - 1) {
    await jumpToQuestion(state.currentQuestionIdx + 1);
  }
});

$("manual-save-btn").addEventListener("click", () => autosaveCurrentQuestion(false));

async function autosaveCurrentQuestion(silent = true) {
  const sess = state.activeExamSession;
  if (!sess || !state.examLockdownActive) return;
  const q = sess.questions[state.currentQuestionIdx];
  const answerText = $("answer-textarea").value;
  state.answers[q.question_id] = answerText;

  try {
    const res = await apiFetch(`/api/student/sessions/${sess.session_id}/autosave`, {
      method: "PUT",
      body: JSON.stringify({ question_id: q.question_id, answer_text: answerText }),
    });
    const t = new Date(res.last_autosaved_at).toLocaleTimeString();
    $("autosave-status").textContent = `Autosaved at ${t}`;
    if (!silent) toast("Response saved!", "success");
  } catch (err) {
    if (!silent) toast(err.message, "error");
  }
}

async function submitFinalExam(autoReason = null) {
  const sess = state.activeExamSession;
  if (!sess) return;
  const q = sess.questions[state.currentQuestionIdx];
  if (q) state.answers[q.question_id] = $("answer-textarea").value;

  const answers = sess.questions.map((item) => ({
    question_id: item.question_id,
    answer_text: state.answers[item.question_id] || "",
  }));

  deactivateLockdown();
  try {
    await apiFetch(`/api/student/sessions/${sess.session_id}/submit`, {
      method: "POST",
      body: JSON.stringify({ answers }),
    });
    toast(autoReason || "Exam submitted successfully! NLP evaluation complete.", "success");
    state.activeExamSession = null;
    hideAllViews();
    $("student-dashboard-view").classList.remove("hidden");
    loadStudentExams();
  } catch (err) {
    toast(err.message, "error");
  }
}

$("submit-exam-btn").addEventListener("click", () => {
  $("submit-confirm-modal").classList.remove("hidden");
});

$("cancel-submit-modal-btn").addEventListener("click", () => {
  $("submit-confirm-modal").classList.add("hidden");
  if (state.examLockdownActive) $("answer-textarea").focus();
});

$("confirm-submit-modal-btn").addEventListener("click", () => {
  $("submit-confirm-modal").classList.add("hidden");
  submitFinalExam();
});

$("close-warning-modal-btn").addEventListener("click", () => {
  $("warning-modal").classList.add("hidden");
  if (state.examLockdownActive) {
    $("answer-textarea").focus();
  }
});

$("close-violation-modal-btn").addEventListener("click", () => {
  $("violation-modal").classList.add("hidden");
  hideAllViews();
  $("student-dashboard-view").classList.remove("hidden");
  loadStudentExams();
});

// Anti-cheating listeners (only active during live exam)
let blurArmTimeout = null;
let blurVerifyTimeout = null;
let violationCooldownUntil = 0;

function updateWarningBadge(count, maxWarnings) {
  const badge = $("warning-counter-badge");
  if (!badge) return;
  badge.textContent = `Warnings: ${count} / ${maxWarnings}`;
  badge.className = count >= maxWarnings ? "pill pill-danger" : "pill pill-warning";
}

function collectAllCurrentAnswers() {
  const sess = state.activeExamSession;
  if (!sess) return [];
  const currentQ = sess.questions[state.currentQuestionIdx];
  if (currentQ) {
    state.answers[currentQ.question_id] = $("answer-textarea").value;
  }
  return sess.questions.map((item) => ({
    question_id: item.question_id,
    answer_text: state.answers[item.question_id] || "",
  }));
}

async function handleCheatingViolation(eventType, details) {
  if (!state.examLockdownActive || !state.activeExamSession) return;
  const nowMs = Date.now();
  if (nowMs < violationCooldownUntil) return;
  violationCooldownUntil = nowMs + 600;

  const sessId = state.activeExamSession.session_id;
  const answers = collectAllCurrentAnswers();
  $("submit-confirm-modal").classList.add("hidden");

  try {
    const res = await apiFetch(`/api/student/sessions/${sessId}/cheating-event`, {
      method: "POST",
      body: JSON.stringify({ event_type: eventType, details, answers }),
    });
    updateWarningBadge(res.warning_count, res.max_warnings);

    if (res.auto_stopped) {
      $("answer-textarea").disabled = true;
      $("warning-modal").classList.add("hidden");
      deactivateLockdown();
      state.activeExamSession = null;
      $("violation-modal-message").textContent = `${res.message} (${details})`;
      $("violation-modal").classList.remove("hidden");
    } else {
      $("warning-modal-badge").textContent = `WARNING ${res.warning_count} / ${res.max_warnings}`;
      $("warning-modal-message").textContent = `${res.message} (${details})`;
      $("warning-modal").classList.remove("hidden");
    }
  } catch (err) {
    toast(err.message, "error");
  }
}

function onVisibilityChange() {
  if (document.hidden && state.examLockdownActive) {
    handleCheatingViolation("tab_switch", "Switched browser tab or minimized window");
  }
}

function onWindowBlur() {
  if (!state.examLockdownActive) return;
  if (blurVerifyTimeout) clearTimeout(blurVerifyTimeout);
  blurVerifyTimeout = setTimeout(() => {
    if (state.examLockdownActive && !document.hasFocus()) {
      handleCheatingViolation("window_blur", "Switched focus to another window or application");
    }
  }, 120);
}

function onCopyBlocked(e) {
  if (!state.examLockdownActive) return;
  e.preventDefault();
  e.stopPropagation();
  handleCheatingViolation("copy_attempt", "Copy action blocked and exam auto-submitted");
}

function onPasteBlocked(e) {
  if (!state.examLockdownActive) return;
  e.preventDefault();
  e.stopPropagation();
  handleCheatingViolation("paste_attempt", "Paste action blocked and exam auto-submitted");
}

function onCutBlocked(e) {
  if (!state.examLockdownActive) return;
  e.preventDefault();
  e.stopPropagation();
  handleCheatingViolation("cut_attempt", "Cut action blocked and exam auto-submitted");
}

function onBeforeInputBlocked(e) {
  if (!state.examLockdownActive) return;
  if (e.inputType === "insertFromPaste" || e.inputType === "insertFromDrop") {
    e.preventDefault();
    e.stopPropagation();
    handleCheatingViolation("paste_attempt", `Blocked ${e.inputType} input into exam editor`);
  } else if (e.inputType === "deleteByCut") {
    e.preventDefault();
    e.stopPropagation();
    handleCheatingViolation("cut_attempt", "Blocked cut input in exam editor");
  }
}

function onDropBlocked(e) {
  if (!state.examLockdownActive) return;
  e.preventDefault();
  e.stopPropagation();
  handleCheatingViolation("paste_attempt", "Blocked drag-and-drop into exam editor");
}

function onDragOverBlocked(e) {
  if (!state.examLockdownActive) return;
  e.preventDefault();
  e.stopPropagation();
}

function onKeyDownBlocked(e) {
  if (!state.examLockdownActive) return;
  const key = (e.key || "").toLowerCase();
  const isMod = e.ctrlKey || e.metaKey;
  if (isMod && key === "c") {
    e.preventDefault();
    e.stopPropagation();
    handleCheatingViolation("copy_attempt", "Blocked Ctrl/Cmd+C keyboard shortcut");
    return;
  }
  if (isMod && key === "v") {
    e.preventDefault();
    e.stopPropagation();
    handleCheatingViolation("paste_attempt", "Blocked Ctrl/Cmd+V keyboard shortcut");
    return;
  }
  if (isMod && key === "x") {
    e.preventDefault();
    e.stopPropagation();
    handleCheatingViolation("cut_attempt", "Blocked Ctrl/Cmd+X keyboard shortcut");
    return;
  }
  if (e.shiftKey && key === "insert") {
    e.preventDefault();
    e.stopPropagation();
    handleCheatingViolation("paste_attempt", "Blocked Shift+Insert paste shortcut");
    return;
  }
  if (isMod && key === "insert") {
    e.preventDefault();
    e.stopPropagation();
    handleCheatingViolation("copy_attempt", "Blocked Ctrl+Insert copy shortcut");
  }
}

function onContextMenuBlocked(e) {
  if (!state.examLockdownActive) return;
  e.preventDefault();
  e.stopPropagation();
  toast("Right-click is disabled during the examination.", "error");
}

function onBeforeUnload(e) {
  if (!state.examLockdownActive) return;
  e.preventDefault();
  e.returnValue = "";
}

function activateLockdown(initialRemainingSeconds, autosaveSec) {
  deactivateLockdown();
  state.examLockdownActive = true;
  let remaining = initialRemainingSeconds;

  const updateTimerUI = () => {
    const mins = Math.floor(remaining / 60);
    const secs = remaining % 60;
    $("exam-timer").textContent = `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  };
  updateTimerUI();

  state.timerInterval = setInterval(() => {
    remaining -= 1;
    updateTimerUI();
    if (remaining <= 0) {
      submitFinalExam("Time expired! Your exam was automatically submitted.");
    }
  }, 1000);

  state.autosaveInterval = setInterval(() => {
    autosaveCurrentQuestion(true);
  }, (autosaveSec || 20) * 1000);

  const editor = $("answer-textarea");
  document.addEventListener("visibilitychange", onVisibilityChange, true);
  window.addEventListener("copy", onCopyBlocked, true);
  window.addEventListener("paste", onPasteBlocked, true);
  window.addEventListener("cut", onCutBlocked, true);
  window.addEventListener("keydown", onKeyDownBlocked, true);
  document.addEventListener("contextmenu", onContextMenuBlocked, true);
  window.addEventListener("beforeunload", onBeforeUnload);

  editor.addEventListener("beforeinput", onBeforeInputBlocked, true);
  editor.addEventListener("drop", onDropBlocked, true);
  editor.addEventListener("dragover", onDragOverBlocked, true);

  // Arm window.blur shortly after focusing the editor to avoid click-transition false positives
  blurArmTimeout = setTimeout(() => {
    if (state.examLockdownActive) {
      window.addEventListener("blur", onWindowBlur);
    }
  }, 350);
}

function deactivateLockdown() {
  state.examLockdownActive = false;
  if (state.timerInterval) clearInterval(state.timerInterval);
  if (state.autosaveInterval) clearInterval(state.autosaveInterval);
  if (blurArmTimeout) clearTimeout(blurArmTimeout);
  if (blurVerifyTimeout) clearTimeout(blurVerifyTimeout);
  state.timerInterval = null;
  state.autosaveInterval = null;
  blurArmTimeout = null;
  blurVerifyTimeout = null;

  const editor = $("answer-textarea");
  document.removeEventListener("visibilitychange", onVisibilityChange, true);
  window.removeEventListener("blur", onWindowBlur);
  window.removeEventListener("copy", onCopyBlocked, true);
  window.removeEventListener("paste", onPasteBlocked, true);
  window.removeEventListener("cut", onCutBlocked, true);
  window.removeEventListener("keydown", onKeyDownBlocked, true);
  document.removeEventListener("contextmenu", onContextMenuBlocked, true);
  window.removeEventListener("beforeunload", onBeforeUnload);

  if (editor) {
    editor.removeEventListener("beforeinput", onBeforeInputBlocked, true);
    editor.removeEventListener("drop", onDropBlocked, true);
    editor.removeEventListener("dragover", onDragOverBlocked, true);
  }
}

window.viewScorecard = async function (sessionId) {
  try {
    const sc = await apiFetch(`/api/student/sessions/${sessionId}/scorecard`);
    hideAllViews();
    $("scorecard-view").classList.remove("hidden");
    $("scorecard-content").innerHTML = `
      <div class="section-header">
        <div>
          <h2>Digital Examination Scorecard</h2>
          <p class="muted">${escapeHtml(sc.exam_title)} · ${escapeHtml(sc.department)}</p>
        </div>
        <span class="pill pill-success">Grade: ${escapeHtml(sc.grade_letter)} (${sc.percentage}%)</span>
      </div>
      <p><strong>Student:</strong> ${escapeHtml(sc.student_name)} (Roll No: ${escapeHtml(sc.roll_number || "-")}) &nbsp;|&nbsp; <strong>Total Score:</strong> ${sc.total_final_score} / ${sc.total_max_marks}</p>
      <div class="stack-list mt-lg">
        ${sc.items
          .map(
            (item, idx) => `
          <div class="review-item">
            <div class="section-header">
              <strong>Q${idx + 1}. ${escapeHtml(item.question_text)}</strong>
              <span class="pill pill-primary">${item.final_score} / ${item.max_marks}</span>
            </div>
            <p class="muted"><strong>Your Answer:</strong> ${escapeHtml(item.student_answer || "(Blank)")}</p>
            <p class="muted"><strong>AI Score:</strong> ${item.ai_suggested_score} · <strong>Teacher Override:</strong> ${item.teacher_override ? "Yes" : "No"}${item.teacher_feedback ? ` · <strong>Feedback:</strong> ${escapeHtml(item.teacher_feedback)}` : ""}</p>
          </div>`
          )
          .join("")}
      </div>
    `;
  } catch (err) {
    toast(err.message, "error");
  }
};

// ---------------- Teacher Portal ---------------- //
document.querySelectorAll("[data-teacher-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("[data-teacher-tab]").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    const target = btn.dataset.teacherTab;
    document.querySelectorAll(".teacher-tab-panel").forEach((p) => p.classList.add("hidden"));
    $(`teacher-tab-${target}`).classList.remove("hidden");

    if (target === "submissions") loadExamSubmissions();
    if (target === "students") searchStudents();
    if (target === "cheating") loadTeacherCheatingLogs();
  });
});

$("create-exam-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const now = new Date();
  const end = new Date(now.getTime() + 12 * 60 * 60 * 1000);
  try {
    const exam = await apiFetch("/api/teacher/exams", {
      method: "POST",
      body: JSON.stringify({
        title: $("exam-title-input").value.trim(),
        description: $("exam-desc-input").value.trim() || null,
        duration_minutes: Number($("exam-duration-input").value),
        autosave_interval_sec: Number($("exam-autosave-input").value),
        shuffle_questions: $("exam-shuffle-input").checked,
        schedule_start: new Date(now.getTime() - 60000).toISOString(),
        schedule_end: end.toISOString(),
      }),
    });
    toast("Examination created! Add questions below.", "success");
    $("create-exam-form").reset();
    await loadTeacherExams();
    openQuestionBuilder(exam.exam_id);
  } catch (err) {
    toast(err.message, "error");
  }
});

async function loadTeacherExams() {
  try {
    const exams = await apiFetch("/api/teacher/exams");
    state.teacherExamsCache = exams;

    const list = $("teacher-exams-list");
    if (!exams.length) {
      list.innerHTML = `<p class="muted">No exams created yet.</p>`;
    } else {
      list.innerHTML = exams
        .map(
          (ex) => `
        <div class="list-item">
          <div>
            <strong>${escapeHtml(ex.title)}</strong>
            <div class="muted">${ex.question_count} Questions · ${ex.total_marks} Marks · ${ex.is_published ? "Published" : "Draft"}${ex.results_published ? " · Results Live" : ""}</div>
          </div>
          <button class="btn btn-outline btn-sm" onclick="openQuestionBuilder(${ex.exam_id})">Manage</button>
        </div>`
        )
        .join("");
    }

    const opts = exams.map((ex) => `<option value="${ex.exam_id}">${escapeHtml(ex.title)}</option>`).join("");
    $("review-exam-select").innerHTML = opts;
    $("cheating-exam-select").innerHTML = opts;
  } catch (err) {
    toast(err.message, "error");
  }
}

window.openQuestionBuilder = async function (examId) {
  state.selectedBuilderExamId = examId;
  const exam = state.teacherExamsCache.find((e) => e.exam_id === examId);
  $("builder-exam-title").textContent = exam ? exam.title : `#${examId}`;
  $("question-builder-card").classList.remove("hidden");
  await loadBuilderQuestions();
};

async function loadBuilderQuestions() {
  if (!state.selectedBuilderExamId) return;
  try {
    const qs = await apiFetch(`/api/teacher/exams/${state.selectedBuilderExamId}/questions`);
    $("builder-questions-list").innerHTML = qs.length
      ? qs
          .map(
            (q, i) => `
          <div class="list-item">
            <div>
              <strong>Q${i + 1} (${q.max_marks}m): ${escapeHtml(q.question_text)}</strong>
              <div class="muted">Keywords: ${escapeHtml((q.keywords || []).join(", ") || "None")}</div>
            </div>
          </div>`
          )
          .join("")
      : `<p class="muted">No questions added yet.</p>`;
  } catch (err) {
    toast(err.message, "error");
  }
}

$("add-question-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!state.selectedBuilderExamId) return;
  const keywords = $("q-keywords-input")
    .value.split(",")
    .map((k) => k.trim())
    .filter(Boolean);

  try {
    await apiFetch(`/api/teacher/exams/${state.selectedBuilderExamId}/questions`, {
      method: "POST",
      body: JSON.stringify({
        question_text: $("q-text-input").value.trim(),
        model_answer: $("q-model-input").value.trim(),
        max_marks: Number($("q-marks-input").value),
        keywords,
      }),
    });
    toast("Question & model rubric added!", "success");
    $("add-question-form").reset();
    await loadTeacherExams();
    await loadBuilderQuestions();
  } catch (err) {
    toast(err.message, "error");
  }
});

$("publish-exam-btn").addEventListener("click", async () => {
  if (!state.selectedBuilderExamId) return;
  try {
    await apiFetch(`/api/teacher/exams/${state.selectedBuilderExamId}/publish`, { method: "POST" });
    toast("Exam published to students!", "success");
    loadTeacherExams();
  } catch (err) {
    toast(err.message, "error");
  }
});

$("publish-results-btn").addEventListener("click", async () => {
  if (!state.selectedBuilderExamId) return;
  try {
    await apiFetch(`/api/teacher/exams/${state.selectedBuilderExamId}/publish-results`, { method: "POST" });
    toast("Results published! Students can now view scorecards.", "success");
    loadTeacherExams();
  } catch (err) {
    toast(err.message, "error");
  }
});

$("load-submissions-btn").addEventListener("click", loadExamSubmissions);

async function loadExamSubmissions() {
  const examId = $("review-exam-select").value;
  if (!examId) return;
  const filter = encodeURIComponent($("submission-search-input").value.trim());
  try {
    const subs = await apiFetch(`/api/teacher/exams/${examId}/submissions${filter ? `?student_name=${filter}` : ""}`);
    $("submissions-tbody").innerHTML = subs.length
      ? subs
          .map(
            (s) => `
          <tr>
            <td>${escapeHtml(s.student_name)}</td>
            <td>${escapeHtml(s.roll_number || "-")}</td>
            <td>${statusPill(s.status)}</td>
            <td>${s.total_ai_score} / ${s.total_max_marks}</td>
            <td><strong>${s.total_final_score} / ${s.total_max_marks}</strong></td>
            <td>${s.cheating_events_count}</td>
            <td><button class="btn btn-primary btn-sm" onclick="openSplitReview(${s.session_id})">Review &amp; Grade</button></td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="7" class="muted">No student submissions found for this exam.</td></tr>`;
  } catch (err) {
    toast(err.message, "error");
  }
}

function renderHighlightedAnswer(text, spans) {
  if (!text) return `<em class="muted">(No answer submitted)</em>`;
  if (!spans || !spans.length) return escapeHtml(text);

  const sorted = [...spans].sort((a, b) => a.start - b.start);
  let cursor = 0;
  let html = "";
  for (const sp of sorted) {
    if (sp.start < cursor || sp.end > text.length) continue;
    html += escapeHtml(text.slice(cursor, sp.start));
    const cls = sp.match_type === "exact" ? "hl-exact" : "hl-contextual";
    html += `<span class="${cls}" title="${escapeHtml(sp.match_type)} match: ${escapeHtml(sp.keyword)}">${escapeHtml(text.slice(sp.start, sp.end))}</span>`;
    cursor = sp.end;
  }
  html += escapeHtml(text.slice(cursor));
  return html;
}

window.openSplitReview = async function (sessionId) {
  state.activeReviewSessionId = sessionId;
  try {
    const rev = await apiFetch(`/api/teacher/sessions/${sessionId}/review`);
    $("split-review-container").classList.remove("hidden");
    $("review-student-banner").textContent = `${rev.student_name} (Roll ${rev.roll_number || "-"}) · Total AI: ${rev.total_ai_score}/${rev.total_max_marks} · Total Final: ${rev.total_final_score}/${rev.total_max_marks}`;

    $("split-review-items").innerHTML = rev.evaluations
      .map(
        (ev, idx) => `
      <div class="review-item">
        <div class="section-header">
          <strong>Q${idx + 1}. ${escapeHtml(ev.question_text)}</strong>
          <span class="pill pill-primary">Max ${ev.max_marks} Marks</span>
        </div>
        <div class="review-split">
          <div class="pane">
            <h4>Student Answer (NLP Highlighted)</h4>
            <div>${renderHighlightedAnswer(ev.student_answer, ev.highlighted_spans)}</div>
            <div class="kw-list">
              ${(ev.matched_keywords || []).map((k) => `<span class="pill pill-success">&check; ${escapeHtml(k)}</span>`).join("")}
              ${(ev.missing_keywords || []).map((k) => `<span class="pill pill-danger">&times; ${escapeHtml(k)}</span>`).join("")}
            </div>
          </div>
          <div class="pane">
            <h4>Model Answer &amp; AI Evaluation</h4>
            <p>${escapeHtml(ev.model_answer)}</p>
            <p class="muted">Semantic Similarity: <strong>${Math.round(ev.semantic_score * 100)}%</strong> · Keyword Match: <strong>${Math.round(ev.keyword_score * 100)}%</strong> · AI Suggested: <strong>${ev.ai_suggested_score}</strong></p>
            <div class="two-col-tight mt-lg">
              <div class="field">
                <label>Final Score (Override)</label>
                <input id="ov-score-${ev.eval_id}" type="number" step="0.5" min="0" max="${ev.max_marks}" value="${ev.final_score}" />
              </div>
              <div class="field">
                <label>Teacher Feedback</label>
                <input id="ov-fb-${ev.eval_id}" type="text" value="${escapeHtml(ev.teacher_feedback || "")}" placeholder="Optional feedback..." />
              </div>
            </div>
            <div class="mt-lg">
              <button class="btn btn-primary btn-sm" onclick="saveOverride(${ev.eval_id})">Save Final Score</button>
            </div>
          </div>
        </div>
      </div>`
      )
      .join("");
  } catch (err) {
    toast(err.message, "error");
  }
};

window.saveOverride = async function (evalId) {
  const score = Number($(`ov-score-${evalId}`).value);
  const feedback = $(`ov-fb-${evalId}`).value.trim() || null;
  try {
    const res = await apiFetch(`/api/teacher/evaluations/${evalId}/override`, {
      method: "PUT",
      body: JSON.stringify({
        final_score: score,
        teacher_feedback: feedback,
        reason: "Reviewed via teacher split-screen dashboard",
      }),
    });
    toast(`Score updated! New session total: ${res.session_total_final_score}`, "success");
    openSplitReview(state.activeReviewSessionId);
    loadExamSubmissions();
  } catch (err) {
    toast(err.message, "error");
  }
};

$("re-evaluate-btn").addEventListener("click", async () => {
  if (!state.activeReviewSessionId) return;
  try {
    await apiFetch(`/api/teacher/sessions/${state.activeReviewSessionId}/evaluate-now`, { method: "POST" });
    toast("AI evaluation refreshed!", "success");
    openSplitReview(state.activeReviewSessionId);
    loadExamSubmissions();
  } catch (err) {
    toast(err.message, "error");
  }
});

$("search-students-btn").addEventListener("click", searchStudents);
async function searchStudents() {
  const q = encodeURIComponent($("student-search-query").value.trim());
  try {
    const rows = await apiFetch(`/api/teacher/students/search?q=${q}`);
    $("students-search-tbody").innerHTML = rows.length
      ? rows
          .map(
            (u) => `
          <tr>
            <td>${u.user_id}</td>
            <td>${escapeHtml(u.full_name)}</td>
            <td>${escapeHtml(u.roll_number || "-")}</td>
            <td>${escapeHtml(u.username)}</td>
            <td>${escapeHtml(u.department)}</td>
            <td>${u.is_active ? '<span class="pill pill-success">Active</span>' : '<span class="pill pill-danger">Disabled</span>'}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="muted">No matching students.</td></tr>`;
  } catch (err) {
    toast(err.message, "error");
  }
}

$("load-cheating-logs-btn").addEventListener("click", loadTeacherCheatingLogs);
async function loadTeacherCheatingLogs() {
  const examId = $("cheating-exam-select").value;
  if (!examId) return;
  try {
    const logs = await apiFetch(`/api/teacher/exams/${examId}/cheating-logs`);
    $("teacher-cheating-tbody").innerHTML = logs.length
      ? logs
          .map(
            (l) => `
          <tr>
            <td>${escapeHtml(l.student_name)}</td>
            <td>${escapeHtml(l.roll_number || "-")}</td>
            <td><span class="pill pill-danger">${escapeHtml(l.event_type)}</span></td>
            <td>${escapeHtml(l.details || "-")}</td>
            <td>${l.auto_stopped ? "Yes" : "No"}</td>
            <td>${formatDateTime(l.detected_at)}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="muted">No cheating violations logged for this exam.</td></tr>`;
  } catch (err) {
    toast(err.message, "error");
  }
}

// ---------------- HOD Read-Only Dashboard ---------------- //
$("refresh-hod-btn").addEventListener("click", loadHodDashboard);
$("hod-filter-btn").addEventListener("click", loadHodResults);

async function loadHodDashboard() {
  try {
    const [ov, logs] = await Promise.all([
      apiFetch("/api/hod/overview"),
      apiFetch("/api/hod/cheating-logs"),
    ]);

    $("hod-kpis").innerHTML = `
      <div class="kpi-card"><div class="kpi-label">Students</div><div class="kpi-value">${ov.total_students}</div></div>
      <div class="kpi-card"><div class="kpi-label">Exams</div><div class="kpi-value">${ov.total_exams}</div></div>
      <div class="kpi-card"><div class="kpi-label">Submitted</div><div class="kpi-value">${ov.submitted_sessions}</div></div>
      <div class="kpi-card"><div class="kpi-label">Auto-Stopped (Cheat)</div><div class="kpi-value" style="color:var(--danger)">${ov.auto_stopped_cheating_sessions}</div></div>
      <div class="kpi-card"><div class="kpi-label">Avg Final Score</div><div class="kpi-value" style="color:var(--success)">${ov.average_final_score}</div></div>
    `;

    $("hod-cheating-tbody").innerHTML = logs.length
      ? logs
          .map(
            (l) => `
          <tr>
            <td>${escapeHtml(l.student_name)}</td>
            <td>${escapeHtml(l.exam_title)}</td>
            <td><span class="pill pill-danger">${escapeHtml(l.event_type)}</span></td>
            <td>${l.auto_stopped ? "Yes" : "No"}</td>
            <td>${formatDateTime(l.detected_at)}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="muted">No cheating incidents recorded.</td></tr>`;

    $("hod-missed-keywords").innerHTML = (ov.common_missed_concepts || []).length
      ? ov.common_missed_concepts
          .map((c) => `<div class="list-item"><span>${escapeHtml(c.keyword)}</span><span class="pill pill-warning">${c.miss_count} misses</span></div>`)
          .join("")
      : `<p class="muted">No missed concept data yet.</p>`;

    await loadHodResults();
  } catch (err) {
    toast(err.message, "error");
  }
}

async function loadHodResults() {
  const name = encodeURIComponent($("hod-student-filter").value.trim());
  try {
    const rows = await apiFetch(`/api/hod/results${name ? `?student_name=${name}` : ""}`);
    $("hod-results-tbody").innerHTML = rows.length
      ? rows
          .map(
            (r) => `
          <tr>
            <td>${escapeHtml(r.student_name)}</td>
            <td>${escapeHtml(r.roll_number || "-")}</td>
            <td>${escapeHtml(r.exam_title)}</td>
            <td>${statusPill(r.status)}</td>
            <td>${r.total_final_score} / ${r.total_max_marks}</td>
            <td>${r.percentage}%</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="muted">No examination sessions found.</td></tr>`;
  } catch (err) {
    toast(err.message, "error");
  }
}

// ---------------- Admin Console ---------------- //
$("refresh-admin-btn").addEventListener("click", loadAdminUsers);

async function loadAdminUsers() {
  try {
    const users = await apiFetch("/api/admin/users");
    $("admin-users-tbody").innerHTML = users
      .map(
        (u) => `
      <tr>
        <td>${u.user_id}</td>
        <td>${escapeHtml(u.full_name)}</td>
        <td>${escapeHtml(u.roll_number || "-")}</td>
        <td><span class="pill pill-primary">${escapeHtml(u.role)}</span></td>
        <td>${u.is_active ? "Yes" : "No"}</td>
      </tr>`
      )
      .join("");
  } catch (err) {
    toast(err.message, "error");
  }
}

$("admin-create-user-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await apiFetch("/api/admin/users", {
      method: "POST",
      body: JSON.stringify({
        username: $("adm-username").value.trim(),
        role: $("adm-role").value,
        full_name: $("adm-fullname").value.trim(),
        roll_number: $("adm-roll").value.trim() || null,
        password: $("adm-password").value,
      }),
    });
    toast("User account created!", "success");
    $("admin-create-user-form").reset();
    loadAdminUsers();
  } catch (err) {
    toast(err.message, "error");
  }
});

// Boot
renderApp();
