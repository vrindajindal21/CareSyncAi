// ==========================================================================
// CareSync AI — Frontend Application Logic
// ==========================================================================

const CareSync = {
  state: {
    token: localStorage.getItem("caresync_token") || null,
    user: null,
    patients: [],
    activePatientId: localStorage.getItem("caresync_active_patient_id") || null,
    allTasks: [],
    timelineTasks: [],
    activeFilter: "ALL", // ALL, UNVERIFIED, APPROVED, COMPLETED
    activeView: "dashboard", // dashboard, review, upload, settings, assistant, reports
    reviewDocId: null,
    reviewDocData: null,
    reviewRenders: [],
    activeReviewTask: null,
    currentPage: 1,
    zoomLevel: 1.0
  },

  api: {
    baseUrl: "/api/v1",

    async request(endpoint, options = {}) {
      const headers = options.headers || {};
      if (CareSync.state.token) {
        headers["Authorization"] = `Bearer ${CareSync.state.token}`;
      }

      if (!(options.body instanceof FormData)) {
        headers["Content-Type"] = "application/json";
      }

      try {
        const response = await fetch(`${CareSync.api.baseUrl}${endpoint}`, {
          ...options,
          headers
        });

        if (response.status === 401) {
          CareSync.auth.logout();
          throw new Error("Session expired. Please sign in again.");
        }

        if (response.status === 204) return null;

        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
          throw new Error(data.detail || `Request failed with status ${response.status}`);
        }
        return data;
      } catch (err) {
        CareSync.ui.showToast(err.message, "error");
        throw err;
      }
    }
  },

  auth: {
    async login(email, password) {
      const data = await CareSync.api.request("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password })
      });
      CareSync.state.token = data.access_token;
      CareSync.state.user = data.user;
      localStorage.setItem("caresync_token", data.access_token);
      CareSync.ui.closeModal("authModal");
      await CareSync.init();
      CareSync.ui.showToast(`Signed in as ${data.user.full_name}`, "success");
    },

    async register(email, password, full_name, role) {
      const data = await CareSync.api.request("/auth/register", {
        method: "POST",
        body: JSON.stringify({ email, password, full_name, role })
      });
      CareSync.state.token = data.access_token;
      CareSync.state.user = data.user;
      localStorage.setItem("caresync_token", data.access_token);
      CareSync.ui.closeModal("authModal");
      await CareSync.init();
      CareSync.ui.showToast("Registration successful!", "success");
    },

    logout() {
      CareSync.state.token = null;
      CareSync.state.user = null;
      localStorage.removeItem("caresync_token");
      CareSync.ui.renderAuthPrompt();
    }
  },

  async init() {
    if (!CareSync.state.token) {
      CareSync.ui.renderAuthPrompt();
      return;
    }

    try {
      // Fetch me
      CareSync.state.user = await CareSync.api.request("/auth/me");
      CareSync.ui.updateUserBadge();

      // Fetch patients
      CareSync.state.patients = await CareSync.api.request("/patients");
      
      if (CareSync.state.patients.length === 0) {
        // Create demo patient if none exists
        const newP = await CareSync.api.request("/patients", {
          method: "POST",
          body: JSON.stringify({
            full_name: "Satish Kumar Sharma",
            date_of_birth: "1958-08-15",
            primary_diagnosis: "Type 2 Diabetes, Heart Failure (Resolved)",
            emergency_contact_phone: "+91 98765 43210"
          })
        });
        CareSync.state.patients.push(newP);
      }

      if (!CareSync.state.activePatientId || !CareSync.state.patients.some(p => p.id === CareSync.state.activePatientId)) {
        CareSync.state.activePatientId = CareSync.state.patients[0].id;
        localStorage.setItem("caresync_active_patient_id", CareSync.state.activePatientId);
      }

      CareSync.ui.renderPatientDropdown();
      await CareSync.loadTimeline();
      await CareSync.loadDocuments();
      CareSync.ui.switchView("dashboard");
    } catch (e) {
      console.error("Init error:", e);
    }
  },

  async loadTimeline() {
    if (!CareSync.state.activePatientId) return;
    const allTasks = await CareSync.api.request(`/tasks/patient/${CareSync.state.activePatientId}?status_filter=ALL`);
    CareSync.state.allTasks = allTasks;

    if (CareSync.state.activeFilter === "ALL") {
      CareSync.state.timelineTasks = allTasks;
    } else if (CareSync.state.activeFilter === "UNVERIFIED") {
      CareSync.state.timelineTasks = allTasks.filter(
        t => t.verification_status === "UNVERIFIED" || t.verification_status === "FLAGGED_AMBIGUOUS"
      );
    } else {
      CareSync.state.timelineTasks = allTasks.filter(
        t => t.verification_status === CareSync.state.activeFilter
      );
    }

    CareSync.ui.renderTimeline();
    CareSync.ui.updateUnverifiedCounter();
    if (CareSync.reminders && CareSync.reminders.refresh) {
      CareSync.reminders.refresh();
    }
  },

  async loadDocuments() {
    if (!CareSync.state.activePatientId) return;
    const docs = await CareSync.api.request(`/documents/patient/${CareSync.state.activePatientId}`);
    CareSync.ui.renderDocumentsWidget(docs);
  },

  ui: {
    escapeHtml(str) {
      if (str === null || str === undefined) return "";
      return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
    },

    setAuthChromeVisible(visible) {
      const headerControls = document.getElementById("headerControls");
      const ticker = document.getElementById("liveReminderTicker");
      const fab = document.getElementById("floatingChatBtn");
      if (headerControls) headerControls.style.display = visible ? "flex" : "none";
      if (ticker) ticker.style.display = visible ? "flex" : "none";
      if (fab) fab.style.display = visible ? "flex" : "none";
    },

    renderAuthPrompt() {
      CareSync.ui.setAuthChromeVisible(false);
      const authPrompt = document.getElementById("authPromptView");
      if (!authPrompt) throw new Error("Authentication prompt container not found.");
      authPrompt.innerHTML = `
        <div style="max-width: 480px; margin: 40px auto; background: white; padding: 32px; border-radius: 12px; box-shadow: var(--shadow-md); border: 1px solid var(--border);">
          <div style="text-align: center; margin-bottom: 24px;">
            <div class="brand-logo" style="margin: 0 auto 12px auto; width: 48px; height: 48px; font-size: 24px;">CS</div>
            <h2 style="font-size: 22px; color: var(--primary);">Welcome to CareSync AI</h2>
            <p style="font-size: 14px; color: var(--text-secondary);">Personalized Care Timeline & Health Task Orchestrator</p>
          </div>

          <div class="tab-pills" style="justify-content: center;">
            <button class="tab-pill active" id="tabSignIn" onclick="CareSync.ui.toggleAuthTab('signin')">Sign In</button>
            <button class="tab-pill" id="tabRegister" onclick="CareSync.ui.toggleAuthTab('register')">Register</button>
          </div>

          <form id="authForm" onsubmit="CareSync.ui.handleAuthSubmit(event)">
            <div style="margin-bottom: 14px; display: none;" id="nameFieldGroup">
              <label class="label">Full Name</label>
              <input type="text" id="authName" class="input-field" placeholder="Rajesh Sharma (Caregiver)">
            </div>

            <div style="margin-bottom: 14px; display: none;" id="roleFieldGroup">
              <label class="label">I am a</label>
              <select id="authRole" class="input-field">
                <option value="CAREGIVER">Family Caregiver</option>
                <option value="PATIENT">Patient</option>
                <option value="CLINICIAN">Authorized Healthcare Reviewer</option>
              </select>
            </div>

            <div style="margin-bottom: 14px;">
              <label class="label">Email Address</label>
              <input type="email" id="authEmail" class="input-field" placeholder="caregiver.rajesh@example.com" required value="caregiver.rajesh@example.com">
            </div>

            <div style="margin-bottom: 20px;">
              <label class="label">Password</label>
              <input type="password" id="authPassword" class="input-field" placeholder="••••••••" required value="password123">
            </div>

            <button type="submit" class="btn btn-primary" style="width: 100%; font-size: 15px;" id="authSubmitBtn">
              Sign In to CareSync AI
            </button>
          </form>

          <div style="margin-top: 18px; font-size: 12px; color: var(--text-muted); text-align: center; border-top: 1px solid var(--border-light); padding-top: 14px;">
            Demo Mode: Default caregiver credentials prefilled for testing.
          </div>
        </div>
      `;
      authPrompt.style.display = "block";
      ["dashboardView", "reviewView", "uploadView", "settingsView", "assistantView", "reportsView"]
        .forEach(id => {
          const view = document.getElementById(id);
          if (view) view.style.display = "none";
        });
      CareSync.ui.toggleAuthTab('signin');
    },

    toggleAuthTab(tab) {
      const isRegister = tab === 'register';
      document.getElementById("tabSignIn").classList.toggle("active", !isRegister);
      document.getElementById("tabRegister").classList.toggle("active", isRegister);
      document.getElementById("nameFieldGroup").style.display = isRegister ? "block" : "none";
      document.getElementById("roleFieldGroup").style.display = isRegister ? "block" : "none";
      document.getElementById("authSubmitBtn").textContent = isRegister ? "Create CareSync Account" : "Sign In to CareSync AI";
    },

    async handleAuthSubmit(e) {
      e.preventDefault();
      const email = document.getElementById("authEmail").value.trim();
      const password = document.getElementById("authPassword").value.trim();
      const isRegister = document.getElementById("tabRegister").classList.contains("active");

      if (isRegister) {
        const name = document.getElementById("authName").value.trim() || "Caregiver";
        const role = document.getElementById("authRole").value;
        await CareSync.auth.register(email, password, name, role);
      } else {
        await CareSync.auth.login(email, password);
      }
    },

    updateUserBadge() {
      const u = CareSync.state.user;
      if (!u) return;
      const esc = CareSync.ui.escapeHtml;
      const el = document.getElementById("userProfileBtn");
      if (el) {
        el.innerHTML = `👤 ${esc(u.full_name)} <span style="font-size: 11px; opacity: 0.8; margin-left: 4px;">(${esc(u.role)})</span>`;
      }
    },

    renderPatientDropdown() {
      const select = document.getElementById("patientSelector");
      if (!select) return;
      const esc = CareSync.ui.escapeHtml;
      select.innerHTML = CareSync.state.patients.map(p => `
        <option value="${esc(p.id)}" ${p.id === CareSync.state.activePatientId ? "selected" : ""}>
          ${esc(p.full_name)}
        </option>
      `).join("");

      select.onchange = (e) => {
        CareSync.state.activePatientId = e.target.value;
        localStorage.setItem("caresync_active_patient_id", CareSync.state.activePatientId);
        CareSync.loadTimeline();
        CareSync.loadDocuments();
      };
    },

    updateUnverifiedCounter() {
      const source = CareSync.state.allTasks.length ? CareSync.state.allTasks : CareSync.state.timelineTasks;
      const unverifiedCount = source.filter(t => t.verification_status === "UNVERIFIED" || t.verification_status === "FLAGGED_AMBIGUOUS").length;
      const badge = document.getElementById("unverifiedPill");
      if (badge) {
        badge.textContent = `Needs Review (${unverifiedCount})`;
        if (unverifiedCount > 0) {
          badge.style.display = "inline-flex";
          badge.style.background = "var(--badge-unverified-bg)";
          badge.style.borderColor = "var(--badge-unverified-border)";
          badge.style.color = "var(--badge-unverified-text)";
        } else {
          badge.style.background = "";
          badge.style.borderColor = "";
          badge.style.color = "";
        }
      }
    },

    renderTimeline() {
      const container = document.getElementById("timelineContent");
      if (!container) return;

      const tasks = CareSync.state.timelineTasks;

      if (tasks.length === 0) {
        container.innerHTML = `
          <div style="background: white; border: 1px solid var(--border); border-radius: 12px; padding: 40px 20px; text-align: center;">
            <div style="font-size: 32px; margin-bottom: 12px;">📋</div>
            <h3 style="font-size: 18px; color: var(--primary); margin-bottom: 8px;">No Tasks Found</h3>
            <p style="font-size: 14px; color: var(--text-secondary); max-width: 440px; margin: 0 auto 20px auto;">
              Upload a hospital discharge summary or prescription slip to automatically generate your verified care timeline.
            </p>
            <button class="btn btn-primary" onclick="CareSync.ui.switchView('upload')">
              + Upload Medical Document
            </button>
          </div>
        `;
        return;
      }

      // Group tasks by category/date
      let html = "";

      // 1. Unverified / Pending Review Banner
      const pendingReview = tasks.filter(t => t.verification_status === "UNVERIFIED" || t.verification_status === "FLAGGED_AMBIGUOUS");
      if (pendingReview.length > 0 && CareSync.state.activeFilter !== "COMPLETED") {
        html += `
          <div style="background: #FFFBEB; border: 1px solid #FCD34D; border-radius: 8px; padding: 14px 18px; margin-bottom: 20px; display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;">
            <div>
              <strong style="color: #92400E; display: flex; align-items: center; gap: 6px;">
                ⚠️ ${pendingReview.length} Extracted Task(s) Require Human Verification
              </strong>
              <div style="font-size: 13px; color: #78350F; margin-top: 4px;">
                Tasks auto-extracted from medical records are drafts. Please verify each item against the original document.
              </div>
            </div>
            <button class="btn btn-sm" style="background: #D97706; color: white;" onclick="CareSync.ui.openFirstUnverifiedDocument()">
              Review & Verify Now →
            </button>
          </div>
        `;
      }

      // Render cards
      html += tasks.map(t => CareSync.ui.renderTaskCard(t)).join("");
      container.innerHTML = html;
    },

    renderTaskCard(t) {
      const isUnverified = t.verification_status === "UNVERIFIED";
      const isFlagged = t.verification_status === "FLAGGED_AMBIGUOUS";
      const isCompleted = t.verification_status === "COMPLETED";
      const isRejected = t.verification_status === "REJECTED";

      let statusBadge = "";
      if (isUnverified) {
        statusBadge = `<span class="badge badge-unverified">⚠️ UNVERIFIED</span>`;
      } else if (isFlagged) {
        statusBadge = `<span class="badge badge-flagged">❓ NEEDS CLARIFICATION</span>`;
      } else if (isCompleted) {
        statusBadge = `<span class="badge badge-completed">✓ COMPLETED</span>`;
      } else if (isRejected) {
        statusBadge = `<span class="badge badge-flagged">✕ REJECTED</span>`;
      } else {
        statusBadge = `<span class="badge badge-approved">✓ APPROVED</span>`;
      }

      const cardClass = (isCompleted || isRejected) ? "card-completed" : (isFlagged ? "card-flagged" : (isUnverified ? "card-unverified" : ""));

      const esc = CareSync.ui.escapeHtml;

      let dateDisplay = "";
      if (t.due_date) {
        dateDisplay = `📅 Due: <strong>${esc(t.due_date)}</strong>`;
      } else if (t.is_relative_date) {
        dateDisplay = `⏳ Relative Timeframe: <strong>${esc(t.relative_date_string) || "Pending Date Anchor"}</strong>`;
      } else {
        dateDisplay = `📅 Ongoing / As Directed`;
      }

      let conflictMarkup = "";
      if (t.conflict_flag) {
        conflictMarkup = `<div class="conflict-alert">⚠️ ${esc(t.conflict_flag)}</div>`;
      }

      let sourceLink = "";
      if (t.source_reference) {
        sourceLink = `
          <a class="task-source-link" onclick="CareSync.ui.openSideBySideReview('${esc(t.extracted_entity_id)}', '${esc(t.id)}')">
            📄 Source: Page ${esc(t.source_reference.page_number)} (Inspect snippet)
          </a>
        `;
      }

      let actionButtons = "";
      if (isUnverified || isFlagged) {
        actionButtons = `
          <div class="task-actions">
            <button class="btn btn-sm btn-success" onclick="CareSync.tasks.quickApprove('${esc(t.id)}')">
              ✓ Approve Task
            </button>
            <button class="btn btn-sm btn-secondary" onclick="CareSync.ui.openSideBySideReview('${esc(t.extracted_entity_id)}', '${esc(t.id)}')">
              🔍 Inspect Source
            </button>
            ${t.is_relative_date ? `
              <button class="btn btn-sm" style="background: #E0E7FF; color: #3730A3;" onclick="CareSync.ui.openDateAnchorModalById('${esc(t.id)}')">
                📅 Set Anchor Date
              </button>
            ` : ""}
            <button class="btn btn-sm btn-danger" onclick="CareSync.tasks.rejectTask('${esc(t.id)}')">
              Discard
            </button>
          </div>
        `;
      } else {
        actionButtons = `
          <div class="task-actions">
            <label style="display: flex; align-items: center; gap: 8px; cursor: pointer; font-size: 14px; font-weight: 500;">
              <input type="checkbox" ${isCompleted ? "checked" : ""} onchange="CareSync.tasks.toggleComplete('${esc(t.id)}', this.checked)" style="width: 18px; height: 18px; cursor: pointer;">
              ${isCompleted ? "Marked Complete" : "Mark as Completed"}
            </label>
            ${sourceLink ? `<span style="margin-left: auto;">${sourceLink}</span>` : ""}
          </div>
        `;
      }

      return `
        <div class="task-card ${cardClass}" id="task-${esc(t.id)}">
          <div class="task-header">
            <div class="task-title-group">
              <span style="font-size: 20px;">
                ${t.task_type === 'MEDICATION' ? '💊' : (t.task_type === 'LAB_ORDER' ? '🧪' : (t.task_type === 'APPOINTMENT' ? '🩺' : '📋'))}
              </span>
              <div>
                <div class="task-title">${esc(t.title)}</div>
                <div style="font-size: 12px; color: var(--text-muted);">${esc(t.task_type)}</div>
              </div>
            </div>
            <div>${statusBadge}</div>
          </div>

          ${conflictMarkup}

          ${(t.dosage || t.frequency || t.duration) ? `
            <div class="task-details">
              ${t.dosage ? `<strong>Dose:</strong> ${esc(t.dosage)} &nbsp;|&nbsp; ` : ""}
              ${t.frequency ? `<strong>Frequency:</strong> ${esc(t.frequency)} &nbsp;|&nbsp; ` : ""}
              ${t.duration ? `<strong>Duration:</strong> ${esc(t.duration)}` : ""}
            </div>
          ` : ""}

          <div class="task-meta">
            <span>${dateDisplay}</span>
            ${sourceLink && (isUnverified || isFlagged) ? sourceLink : ""}
          </div>

          ${actionButtons}
        </div>
      `;
    },

    renderDocumentsWidget(docs) {
      const widget = document.getElementById("recentDocsWidget");
      if (!widget) return;
      const esc = CareSync.ui.escapeHtml;

      if (docs.length === 0) {
        widget.innerHTML = `<div style="font-size: 13px; color: var(--text-muted);">No documents uploaded yet.</div>`;
        return;
      }

      widget.innerHTML = docs.map(d => `
        <div style="padding: 10px 0; border-bottom: 1px solid var(--border-light); font-size: 13.5px;">
          <div style="font-weight: 600; color: var(--text-primary); word-break: break-all;">
            📄 ${esc(d.original_filename)}
          </div>
          <div style="display: flex; justify-content: space-between; align-items: center; margin-top: 4px; font-size: 12px; color: var(--text-muted);">
            <span>${esc(d.processing_status)} (${d.entities_count} tasks)</span>
            <a onclick="CareSync.ui.openDocumentReview('${esc(d.id)}')" style="color: var(--primary); font-weight: 600; cursor: pointer;">
              Review →
            </a>
          </div>
        </div>
      `).join("");
    },

    setFilter(filterName) {
      CareSync.state.activeFilter = filterName;
      document.querySelectorAll(".tab-pill").forEach(el => el.classList.remove("active"));
      const btn = document.getElementById(`filter-${filterName}`);
      if (btn) btn.classList.add("active");
      CareSync.loadTimeline();
    },

    switchView(viewName) {
      CareSync.state.activeView = viewName;
      CareSync.ui.setAuthChromeVisible(!!CareSync.state.token);
      const authPrompt = document.getElementById("authPromptView");
      if (authPrompt) authPrompt.style.display = "none";
      document.getElementById("dashboardView").style.display = viewName === "dashboard" ? "block" : "none";
      document.getElementById("reviewView").style.display = viewName === "review" ? "block" : "none";
      document.getElementById("uploadView").style.display = viewName === "upload" ? "block" : "none";
      document.getElementById("settingsView").style.display = viewName === "settings" ? "block" : "none";
      const assistEl = document.getElementById("assistantView");
      if (assistEl) assistEl.style.display = viewName === "assistant" ? "block" : "none";
      const repEl = document.getElementById("reportsView");
      if (repEl) repEl.style.display = viewName === "reports" ? "block" : "none";

      if (viewName === "dashboard") {
        CareSync.loadTimeline();
        CareSync.loadDocuments();
      } else if (viewName === "settings") {
        CareSync.settings.load();
      } else if (viewName === "reports") {
        CareSync.reports.load();
      }
    },

    openModal(modalId) {
      const m = document.getElementById(modalId);
      if (m) m.style.display = "flex";
    },

    closeModal(modalId) {
      const m = document.getElementById(modalId);
      if (m) m.style.display = "none";
    },

    showToast(msg, type = "info") {
      const toast = document.createElement("div");
      toast.style.position = "fixed";
      toast.style.bottom = "24px";
      toast.style.right = "24px";
      toast.style.padding = "12px 20px";
      toast.style.background = type === "error" ? "#DC2626" : (type === "success" ? "#16A34A" : "#0D5C75");
      toast.style.color = "white";
      toast.style.borderRadius = "8px";
      toast.style.boxShadow = "var(--shadow-lg)";
      toast.style.fontSize = "14px";
      toast.style.fontWeight = "600";
      toast.style.zIndex = "999";
      toast.textContent = msg;
      document.body.appendChild(toast);
      setTimeout(() => toast.remove(), 4000);
    },

    async openDocumentReview(docId) {
      if (!docId) {
        const docs = await CareSync.api.request(`/documents/patient/${CareSync.state.activePatientId}`);
        if (docs.length === 0) {
          CareSync.ui.showToast("No uploaded document found to review.", "info");
          return;
        }
        docId = docs[0].id;
      }
      CareSync.state.reviewDocId = docId;
      CareSync.ui.switchView("review");
      
      const renders = await CareSync.api.request(`/documents/${docId}/renders`);
      CareSync.state.reviewRenders = renders.pages || [];
      CareSync.state.currentPage = 1;

      // Render document preview image
      CareSync.ui.renderCanvasPage();

      // Load all non-rejected tasks for review pane
      const tasks = CareSync.state.allTasks.length ? CareSync.state.allTasks : CareSync.state.timelineTasks;
      const reviewCardsContainer = document.getElementById("reviewCardsContainer");
      if (reviewCardsContainer) {
        reviewCardsContainer.innerHTML = tasks.map(t => CareSync.ui.renderReviewTaskCard(t)).join("");
      }
    },

    openFirstUnverifiedDocument() {
      const source = CareSync.state.allTasks.length ? CareSync.state.allTasks : CareSync.state.timelineTasks;
      const firstUnverified = source.find(t => t.verification_status === "UNVERIFIED" || t.verification_status === "FLAGGED_AMBIGUOUS");
      if (firstUnverified && firstUnverified.source_reference) {
        CareSync.ui.openSideBySideReview(firstUnverified.extracted_entity_id, firstUnverified.id);
      } else {
        CareSync.ui.switchView("upload");
      }
    },

    async openSideBySideReview(entityId, taskId) {
      CareSync.ui.switchView("review");
      const source = CareSync.state.allTasks.length ? CareSync.state.allTasks : CareSync.state.timelineTasks;
      const task = source.find(t => t.id === taskId);
      CareSync.state.activeReviewTask = task;

      if (task && task.source_reference) {
        // Load renders and remember docId so approve/reject refreshes cleanly
        const docs = await CareSync.api.request(`/documents/patient/${CareSync.state.activePatientId}`);
        if (docs.length > 0) {
          const docId = CareSync.state.reviewDocId && docs.some(d => d.id === CareSync.state.reviewDocId)
            ? CareSync.state.reviewDocId
            : docs[0].id;
          CareSync.state.reviewDocId = docId;
          const renders = await CareSync.api.request(`/documents/${docId}/renders`);
          CareSync.state.reviewRenders = renders.pages || [];
          CareSync.state.currentPage = task.source_reference.page_number || 1;
          CareSync.ui.renderCanvasPage();

          // Highlight bounding box if exists
          if (task.source_reference.bounding_box) {
            try {
              CareSync.ui.highlightBBox(JSON.parse(task.source_reference.bounding_box));
            } catch (e) {
              console.warn("Invalid bounding box JSON:", e);
            }
          }
        }
      }

      // Render tasks on left
      const reviewCardsContainer = document.getElementById("reviewCardsContainer");
      if (reviewCardsContainer) {
        reviewCardsContainer.innerHTML = source.map(t => CareSync.ui.renderReviewTaskCard(t)).join("");
        // Scroll card into view
        const cardEl = document.getElementById(`review-card-${taskId}`);
        if (cardEl) {
          cardEl.scrollIntoView({ behavior: "smooth", block: "center" });
          cardEl.style.boxShadow = "0 0 0 3px #0284C7";
          setTimeout(() => cardEl.style.boxShadow = "", 3000);
        }
      }
    },

    renderCanvasPage() {
      const img = document.getElementById("canvasPageImg");
      const pageIndicator = document.getElementById("canvasPageNum");
      const highlight = document.getElementById("canvasHighlightBox");

      if (highlight) highlight.style.display = "none";

      if (CareSync.state.reviewRenders.length > 0) {
        const pageIdx = CareSync.state.currentPage - 1;
        const pageUrl = CareSync.state.reviewRenders[pageIdx] || CareSync.state.reviewRenders[0];
        if (img) img.src = pageUrl;
        if (pageIndicator) pageIndicator.textContent = `Page ${CareSync.state.currentPage} of ${CareSync.state.reviewRenders.length}`;
      } else {
        if (img) img.src = "";
        if (pageIndicator) pageIndicator.textContent = "No preview available";
      }
    },

    highlightBBox(bbox) {
      const box = document.getElementById("canvasHighlightBox");
      const img = document.getElementById("canvasPageImg");
      if (!box || !img || !bbox || bbox.length < 4) return;

      // Coordinate mapping
      // bbox: [x0, y0, x1, y1] from PDF points (standard 612x792)
      // Map to percentage of image
      const leftPct = (bbox[0] / 612) * 100;
      const topPct = (bbox[1] / 792) * 100;
      const widthPct = ((bbox[2] - bbox[0]) / 612) * 100;
      const heightPct = ((bbox[3] - bbox[1]) / 792) * 100;

      box.style.left = `${Math.max(2, leftPct)}%`;
      box.style.top = `${Math.max(2, topPct)}%`;
      box.style.width = `${Math.min(96, widthPct + 4)}%`;
      box.style.height = `${Math.max(4, heightPct + 2)}%`;
      box.style.display = "block";
    },

    renderReviewTaskCard(t) {
      const isApproved = t.verification_status === "APPROVED";
      const isCompleted = t.verification_status === "COMPLETED";
      const isFlagged = t.verification_status === "FLAGGED_AMBIGUOUS";
      const isRejected = t.verification_status === "REJECTED";
      const badgeClass = isApproved ? "badge-approved" : (isCompleted ? "badge-completed" : (isFlagged || isRejected ? "badge-flagged" : "badge-unverified"));
      const esc = CareSync.ui.escapeHtml;
      return `
        <div class="task-card ${(isApproved || isCompleted) ? "" : (isFlagged ? "card-flagged" : "card-unverified")}" id="review-card-${esc(t.id)}" style="margin-bottom: 16px;">
          <div class="task-header">
            <span style="font-weight: 700; color: var(--primary);">${esc(t.title)}</span>
            <span class="badge ${badgeClass}">${esc(t.verification_status)}</span>
          </div>

          <div style="font-size: 13.5px; color: var(--text-secondary); margin: 6px 0;">
            ${esc(t.description) || ""}
          </div>

          ${t.source_reference ? `
            <div style="background: #F1F5F9; border-left: 3px solid var(--primary); padding: 6px 10px; font-size: 13px; font-style: italic; margin: 8px 0;">
              "${esc(t.source_reference.verbatim_source_text)}"
            </div>
          ` : ""}

          <div style="display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap;">
            ${(!isApproved && !isCompleted && !isRejected) ? `
              <button class="btn btn-sm btn-success" onclick="CareSync.tasks.quickApprove('${esc(t.id)}')">
                ✓ Confirm & Approve
              </button>
            ` : `<span style="font-size: 13px; color: ${isRejected ? "#DC2626" : "#16A34A"}; font-weight: 600;">${isRejected ? "✕ Rejected" : (isCompleted ? "✓ Completed" : "✓ Approved on Timeline")}</span>`}
            
            ${t.is_relative_date ? `
              <button class="btn btn-sm btn-secondary" onclick="CareSync.ui.openDateAnchorModalById('${esc(t.id)}')">
                📅 Set Anchor Date
              </button>
            ` : ""}
            
            ${!isRejected ? `
              <button class="btn btn-sm btn-danger" onclick="CareSync.tasks.rejectTask('${esc(t.id)}')">
                Reject
              </button>
            ` : ""}
          </div>
        </div>
      `;
    },

    openDateAnchorModalById(taskId) {
      const source = CareSync.state.allTasks.length ? CareSync.state.allTasks : CareSync.state.timelineTasks;
      const task = source.find(t => t.id === taskId);
      CareSync.ui.openDateAnchorModal(taskId, task ? task.relative_date_string : "in 2 weeks");
    },

    openDateAnchorModal(taskId, relString) {
      document.getElementById("anchorTaskId").value = taskId;
      document.getElementById("anchorRelativeText").textContent = relString || "in 2 weeks";
      CareSync.ui.openModal("dateAnchorModal");
    }
  },

  tasks: {
    refreshReviewCardsIfOpen() {
      if (CareSync.state.activeView === "review") {
        const reviewCardsContainer = document.getElementById("reviewCardsContainer");
        if (reviewCardsContainer) {
          reviewCardsContainer.innerHTML = CareSync.state.allTasks.map(t => CareSync.ui.renderReviewTaskCard(t)).join("");
        }
      }
    },

    async quickApprove(taskId) {
      await CareSync.api.request(`/tasks/${taskId}/verify`, {
        method: "PATCH",
        body: JSON.stringify({ action: "APPROVE", clarification_notes: "Approved via dashboard review" })
      });
      CareSync.ui.showToast("Task verified and added to timeline!", "success");
      await CareSync.loadTimeline();
      CareSync.tasks.refreshReviewCardsIfOpen();
    },

    async rejectTask(taskId) {
      if (!confirm("Are you sure you want to discard this task?")) return;
      await CareSync.api.request(`/tasks/${taskId}/verify`, {
        method: "PATCH",
        body: JSON.stringify({ action: "REJECT", clarification_notes: "Discarded by caregiver" })
      });
      CareSync.ui.showToast("Task discarded", "info");
      await CareSync.loadTimeline();
      CareSync.tasks.refreshReviewCardsIfOpen();
    },

    async toggleComplete(taskId, completed) {
      await CareSync.api.request(`/tasks/${taskId}/complete`, {
        method: "POST",
        body: JSON.stringify({ completed })
      });
      CareSync.ui.showToast(completed ? "Task marked as completed!" : "Task reopened", "success");
      await CareSync.loadTimeline();
    },

    async confirmDateAnchor(e) {
      e.preventDefault();
      const taskId = document.getElementById("anchorTaskId").value;
      const anchorDateStr = document.getElementById("anchorDateInput").value;
      const targetDays = parseInt(document.getElementById("anchorDaysInput").value) || 14;

      if (!anchorDateStr) {
        alert("Please select the discharge anchor date.");
        return;
      }

      const anchor = new Date(anchorDateStr);
      anchor.setDate(anchor.getDate() + targetDays);
      const calculatedDate = anchor.toISOString().split("T")[0];

      await CareSync.api.request(`/tasks/${taskId}/verify`, {
        method: "PATCH",
        body: JSON.stringify({
          action: "APPROVE",
          confirmed_date: calculatedDate,
          clarification_notes: `Calculated from anchor date (${anchorDateStr}) + ${targetDays} days`
        })
      });

      CareSync.ui.closeModal("dateAnchorModal");
      CareSync.ui.showToast(`Task scheduled for ${calculatedDate}`, "success");
      await CareSync.loadTimeline();
      CareSync.tasks.refreshReviewCardsIfOpen();
    }
  },

  documents: {
    async handleUpload(e) {
      e.preventDefault();
      const fileInput = document.getElementById("docFileInput");
      if (!fileInput.files || fileInput.files.length === 0) {
        alert("Please select a file to upload.");
        return;
      }

      const file = fileInput.files[0];
      const formData = new FormData();
      formData.append("patient_id", CareSync.state.activePatientId);
      formData.append("document_type", document.getElementById("docTypeSelect").value);
      formData.append("file", file);

      const statusEl = document.getElementById("uploadStatusMessage");
      statusEl.style.display = "block";
      statusEl.textContent = "Uploading and extracting medical entities...";

      try {
        const doc = await CareSync.api.request("/documents/upload", {
          method: "POST",
          body: formData
        });

        statusEl.textContent = "Extraction complete! Loading review hub...";
        CareSync.ui.showToast("Document processed successfully!", "success");
        setTimeout(async () => {
          statusEl.style.display = "none";
          fileInput.value = "";
          const nameEl = document.getElementById("selectedFileName");
          if (nameEl) nameEl.textContent = "";
          const consentEl = document.getElementById("consentCheck");
          if (consentEl) consentEl.checked = false;
          await CareSync.loadTimeline();
          await CareSync.loadDocuments();
          CareSync.ui.openDocumentReview(doc.id);
        }, 1200);
      } catch (err) {
        statusEl.textContent = `Upload failed: ${err.message}`;
      }
    }
  },

  settings: {
    async load() {
      if (!CareSync.state.activePatientId) return;
      const patient = await CareSync.api.request(`/patients/${CareSync.state.activePatientId}`);
      document.getElementById("settingsPatientName").value = patient.full_name || "";
      document.getElementById("settingsDOB").value = patient.date_of_birth || "";
      document.getElementById("settingsEmergency").value = patient.emergency_contact_phone || "";

      // Load caregivers
      const caregivers = await CareSync.api.request(`/patients/${CareSync.state.activePatientId}/caregivers`);
      const listEl = document.getElementById("caregiversList");
      if (listEl) {
        if (caregivers.length === 0) {
          listEl.innerHTML = `<tr><td colspan="4" style="text-align: center; color: var(--text-muted); padding: 16px;">No additional caregivers linked yet.</td></tr>`;
        } else {
          const esc = CareSync.ui.escapeHtml;
          listEl.innerHTML = caregivers.map(c => `
            <tr style="border-bottom: 1px solid var(--border-light);">
              <td style="padding: 10px;">${esc(c.caregiver_name || c.caregiver_email)}</td>
              <td style="padding: 10px;">${esc(c.permission_level)}</td>
              <td style="padding: 10px;"><span class="badge ${c.status === "ACTIVE" ? "badge-approved" : "badge-flagged"}">${esc(c.status)}</span></td>
              <td style="padding: 10px;">
                ${c.status === "ACTIVE" ? `<button class="btn btn-sm btn-danger" onclick="CareSync.settings.revoke('${esc(c.id)}')">Revoke</button>` : `<span style="font-size: 12px; color: var(--text-muted);">Revoked</span>`}
              </td>
            </tr>
          `).join("");
        }
      }
    },

    async inviteCaregiver(e) {
      e.preventDefault();
      const email = document.getElementById("inviteCaregiverEmail").value.trim();
      const permission = document.getElementById("invitePermissionSelect").value;

      try {
        await CareSync.api.request(`/patients/${CareSync.state.activePatientId}/caregivers`, {
          method: "POST",
          body: JSON.stringify({
            patient_id: CareSync.state.activePatientId,
            caregiver_email: email,
            permission_level: permission
          })
        });
        CareSync.ui.showToast(`Caregiver invitation sent to ${email}`, "success");
        document.getElementById("inviteCaregiverEmail").value = "";
        CareSync.settings.load();
      } catch (err) {
        // Error handled in request
      }
    },

    async revoke(relationshipId) {
      if (!confirm("Revoke this caregiver's access to this patient's records?")) return;
      await CareSync.api.request(`/patients/${CareSync.state.activePatientId}/caregivers/${relationshipId}`, {
        method: "DELETE"
      });
      CareSync.ui.showToast("Caregiver access revoked", "info");
      CareSync.settings.load();
    }
  },

  assistant: {
    askPreset(text) {
      const input = document.getElementById("chatInputField");
      if (input) {
        input.value = text;
        CareSync.assistant.handleSubmit(new Event("submit"));
      }
    },

    async handleSubmit(e) {
      if (e && e.preventDefault) e.preventDefault();
      const input = document.getElementById("chatInputField");
      const text = input ? input.value.trim() : "";
      if (!text || !CareSync.state.activePatientId) return;

      const container = document.getElementById("chatMessages");
      const esc = CareSync.ui.escapeHtml;

      // Add user message bubble
      container.innerHTML += `
        <div class="chat-bubble user">
          ${esc(text)}
        </div>
      `;
      input.value = "";
      container.scrollTop = container.scrollHeight;

      // Typing indicator
      const typingId = "typing-" + Date.now();
      container.innerHTML += `
        <div class="chat-bubble assistant" id="${typingId}">
          <em>CareSync AI is reviewing your records...</em>
        </div>
      `;
      container.scrollTop = container.scrollHeight;

      try {
        const res = await CareSync.api.request("/assistant/chat", {
          method: "POST",
          body: JSON.stringify({
            patient_id: CareSync.state.activePatientId,
            message: text
          })
        });

        const typingEl = document.getElementById(typingId);
        if (typingEl) typingEl.remove();

        // Convert basic markdown formatting to HTML
        let formatted = esc(res.reply)
          .replace(/### (.*?)\n/g, "<h4 style='color: var(--primary); margin: 6px 0;'>$1</h4>")
          .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>")
          .replace(/\*(.*?)\*/g, "<em>$1</em>")
          .replace(/\n/g, "<br/>");

        let actionChips = "";
        if (res.suggested_actions && res.suggested_actions.length > 0) {
          actionChips = `
            <div style="margin-top: 10px; border-top: 1px solid var(--border-light); padding-top: 8px;">
              ${res.suggested_actions.map(act => `<span class="chat-chip" data-prompt="${esc(act)}" onclick="CareSync.assistant.askPreset(this.dataset.prompt)">${esc(act)}</span>`).join("")}
            </div>
          `;
        }

        container.innerHTML += `
          <div class="chat-bubble assistant">
            ${formatted}
            ${actionChips}
          </div>
        `;
        container.scrollTop = container.scrollHeight;
      } catch (err) {
        const typingEl = document.getElementById(typingId);
        if (typingEl) {
          typingEl.textContent = `Sorry, I encountered an error checking your records: ${err.message}`;
        }
      }
    },

    async generatePlainEnglishSummary() {
      const box = document.getElementById("plainEnglishExplainer");
      const textEl = document.getElementById("plainEnglishText");
      if (box && textEl) {
        box.style.display = "block";
        textEl.innerHTML = "<em>Analyzing your hospital documents and simplifying medical terms...</em>";

        try {
          const res = await CareSync.api.request("/assistant/chat", {
            method: "POST",
            body: JSON.stringify({
              patient_id: CareSync.state.activePatientId,
              message: "Explain my medical report and condition in simple plain language."
            })
          });

          const esc = CareSync.ui.escapeHtml;
          textEl.innerHTML = esc(res.reply)
            .replace(/### (.*?)\n/g, "<h4 style='color: #14532D; margin: 6px 0;'>$1</h4>")
            .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>")
            .replace(/\*(.*?)\*/g, "<em>$1</em>")
            .replace(/\n/g, "<br/>");
        } catch (err) {
          textEl.textContent = "Could not generate summary at this time.";
        }
      }
    }
  },

  reminders: {
    refresh() {
      const tasks = CareSync.state.allTasks.length ? CareSync.state.allTasks : CareSync.state.timelineTasks;
      const meds = tasks.filter(t => t.task_type === "MEDICATION" && t.verification_status !== "REJECTED");

      let morningMeds = [];
      let afternoonMeds = [];
      let eveningMeds = [];
      let nightMeds = [];

      for (const m of meds) {
        const freq = (m.frequency || "").toLowerCase();
        const title = m.title;
        let matched = false;

        if (freq.includes("od") || freq.includes("morning") || freq.includes("breakfast") || freq.includes("once")) {
          morningMeds.push(title);
          matched = true;
        }
        if (freq.includes("bd") || freq.includes("lunch") || freq.includes("afternoon") || freq.includes("twice")) {
          morningMeds.push(title);
          afternoonMeds.push(title);
          matched = true;
        }
        if (freq.includes("tds") || freq.includes("thrice")) {
          morningMeds.push(title);
          afternoonMeds.push(title);
          eveningMeds.push(title);
          matched = true;
        }
        if (freq.includes("bedtime") || freq.includes("night") || freq.includes("hs")) {
          nightMeds.push(title);
          matched = true;
        }
        if (!matched) {
          morningMeds.push(title);
        }
      }

      // Update slot pill counts
      const mEl = document.getElementById("count-morning");
      if (mEl) mEl.textContent = `${morningMeds.length} Meds`;
      const aEl = document.getElementById("count-afternoon");
      if (aEl) aEl.textContent = `${afternoonMeds.length} Meds`;
      const eEl = document.getElementById("count-evening");
      if (eEl) eEl.textContent = `${eveningMeds.length} Meds`;
      const nEl = document.getElementById("count-night");
      if (nEl) nEl.textContent = `${nightMeds.length} Meds`;

      // Update ticker
      const nextMed = meds.find(m => m.verification_status !== "COMPLETED");
      const tickerText = document.getElementById("reminderTickerSubtext");
      if (tickerText) {
        if (nextMed) {
          tickerText.textContent = `${nextMed.title} ${nextMed.dosage || ""} - ${nextMed.frequency || "Take as directed"}`;
        } else if (meds.length > 0) {
          tickerText.textContent = "All scheduled medications for today have been taken! Great job.";
        } else {
          tickerText.textContent = "Upload a prescription or discharge note to activate time-to-time reminders.";
        }
      }
    },

    async quickMarkTaken() {
      const source = CareSync.state.allTasks.length ? CareSync.state.allTasks : CareSync.state.timelineTasks;
      const nextMed = source.find(t => t.task_type === "MEDICATION" && t.verification_status !== "COMPLETED" && t.verification_status !== "REJECTED");
      if (nextMed) {
        await CareSync.tasks.toggleComplete(nextMed.id, true);
        CareSync.ui.showToast(`Marked ${nextMed.title} as taken!`, "success");
        CareSync.reminders.refresh();
      } else {
        CareSync.ui.showToast("No pending medications right now.", "info");
      }
    },

    snooze() {
      CareSync.ui.showToast("Reminder snoozed for 15 minutes. We will remind you shortly!", "info");
      const ticker = document.getElementById("reminderTickerSubtext");
      if (ticker) {
        ticker.textContent = "⏳ Reminder snoozed for 15 minutes. Will alert again soon.";
      }
    }
  },

  reports: {
    async load() {
      if (!CareSync.state.activePatientId) return;
      const data = await CareSync.api.request(`/assistant/report-summary/${CareSync.state.activePatientId}`);
      const esc = CareSync.ui.escapeHtml;

      const pName = document.getElementById("reportPatientName");
      if (pName) pName.textContent = `${data.patient_name}'s Medical Health Report`;
      const pDiag = document.getElementById("reportDiagnosis");
      if (pDiag) pDiag.textContent = `Primary Diagnosis: ${data.primary_diagnosis}`;

      document.getElementById("repMedsCount").textContent = data.active_medications_count;
      document.getElementById("repLabsCount").textContent = data.pending_tests_count;
      document.getElementById("repApptsCount").textContent = data.upcoming_appointments_count;
      document.getElementById("repDocsCount").textContent = data.total_documents;

      // Render documents detail list
      const listEl = document.getElementById("reportDetailsList");
      if (listEl) {
        if (data.documents.length === 0) {
          listEl.innerHTML = `<div style="color: var(--text-muted); padding: 14px 0;">No documents uploaded for this patient yet.</div>`;
        } else {
          listEl.innerHTML = data.documents.map(d => `
            <div style="padding: 14px; border: 1px solid var(--border-light); border-radius: 8px; margin-bottom: 10px; background: #F8FAFC; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;">
              <div>
                <div style="font-weight: 700; color: var(--primary);">📄 ${esc(d.filename)}</div>
                <div style="font-size: 13px; color: var(--text-secondary); margin-top: 2px;">
                  Category: <strong>${esc(d.type)}</strong> &nbsp;|&nbsp; Date: ${esc(d.date)}
                </div>
              </div>
              <div style="display: flex; gap: 8px;">
                <span class="badge badge-approved">${esc(d.status)}</span>
                <button class="btn btn-sm btn-secondary" onclick="CareSync.ui.openDocumentReview('${esc(d.id)}')">
                  Inspect Source →
                </button>
              </div>
            </div>
          `).join("");
        }
      }
    }
  },

  async exportICS() {
    if (!CareSync.state.activePatientId || !CareSync.state.token) {
      CareSync.ui.showToast("Please sign in to export the care timeline.", "error");
      return;
    }
    try {
      const response = await fetch(`/api/v1/tasks/patient/${CareSync.state.activePatientId}/export.ics`, {
        headers: { "Authorization": `Bearer ${CareSync.state.token}` }
      });
      if (response.status === 401) {
        CareSync.auth.logout();
        throw new Error("Session expired. Please sign in again.");
      }
      if (!response.ok) {
        throw new Error(`Export failed with status ${response.status}`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `caresync_timeline_${CareSync.state.activePatientId.slice(0, 8)}.ics`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      CareSync.ui.showToast("Calendar file (.ics) downloaded!", "success");
    } catch (err) {
      CareSync.ui.showToast(err.message, "error");
    }
  }
};

// Initialize on DOM load
document.addEventListener("DOMContentLoaded", () => {
  // Wire drag-and-drop on upload dropzone
  const dropzone = document.getElementById("uploadDropzone");
  const fileInput = document.getElementById("docFileInput");
  if (dropzone && fileInput) {
    ["dragenter", "dragover"].forEach(evt => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropzone.style.borderColor = "var(--primary)";
        dropzone.style.background = "#E6F3F7";
      });
    });
    ["dragleave", "drop"].forEach(evt => {
      dropzone.addEventListener(evt, (e) => {
        e.preventDefault();
        dropzone.style.borderColor = "";
        dropzone.style.background = "";
      });
    });
    dropzone.addEventListener("drop", (e) => {
      const files = e.dataTransfer && e.dataTransfer.files;
      if (files && files.length > 0) {
        fileInput.files = files;
        const nameEl = document.getElementById("selectedFileName");
        if (nameEl) nameEl.textContent = files[0].name;
      }
    });
  }

  CareSync.init();
});
