const LEVEL_CONFIG = {
  L1: {
    label: "L1 总纲",
    generate: "生成 L1 总纲",
    loading: "正在生成 L1 总纲，可能需要数十秒…",
    endpoint: "generate-l1",
  },
  L2: {
    label: "L2 卷纲",
    generate: "生成 L2 卷纲",
    loading: "正在基于已批准 L1 生成 L2 卷纲…",
    endpoint: "generate-l2",
  },
  CHAPTER_PLAN: {
    label: "章节规划",
    generate: "生成章节规划",
    loading: "正在拆分章节并同步到章节列表…",
    endpoint: "generate-chapter-plan",
  },
};

const state = {
  projects: [],
  currentProject: null,
  chapters: [],
  contentSearchResults: [],
  contentSearching: false,
  contentSearchMeta: null,
  contentSearchQuery: "",
  contentSearchSemantic: false,
  contentSearchSeq: 0,
  currentChapter: null,
  chapterDirty: false,
  recapDirty: false,
  recapSaving: false,
  recapGenerating: false,
  batchRecapRunning: false,
  batchRecapJobId: null,
  factBatchRunning: false,
  factBatchJobId: null,
  outlineLevel: "L1",
  outlines: [],
  currentOutline: null,
  outlineDirty: false,
  activeTab: "overview",
  projectOverview: null,
  overviewChapterFilter: "all",
  editingVolumeId: "",
  chapterSettingsMode: "edit",
  chapterSettingsChapterId: "",
  settingsLibrary: null,
  settingsFilter: "all",
  settingsSearch: "",
  editingSettingId: "",
  editingRelationshipId: "",
  characterStates: null,
  characterFilter: "all",
  characterSearch: "",
  characterStateNotice: "",
  editingCharacterStateId: "",
  characterStateDefaultEntryId: "",
  characterStateDefaultChapterId: "",
  foreshadows: null,
  foreshadowFilter: "all",
  foreshadowSearch: "",
  foreshadowModalMode: "plant",
  foreshadowTargetKey: "",
  foreshadowTargetTitle: "",
  foreshadowDefaultChapterId: "",
  foreshadowNotice: "",
  consistency: null,
  consistencyCategory: "all",
  consistencyFilter: "all",
  consistencySearch: "",
  consistencyNotice: "",
  consistencyDismissKey: "",
  writingStats: null,
  writingStatsDays: 30,
  writingStatsNotice: "",
  writingStatsNoticeType: "success",
  writingStatsRequestToken: 0,
  writingGoalSaving: false,
  inspiration: null,
  inspirationNotice: "",
  inspirationNoticeType: "success",
  inspirationRequestToken: 0,
  inspirationBusy: "",
  inspirationDirty: false,
  inspirationFormProjectId: "",
  inspirationSelectedRevisionId: "",
  editingInspirationGoalId: "",
  inspirationGoalVolumeId: "",
  inspirationGoalSaving: false,
  materials: null,
  materialsNotice: "",
  materialsNoticeType: "success",
  materialsRequestToken: 0,
  materialsBusy: "",
  materialsCategory: "all",
  materialsSearch: "",
  editingMaterialId: "",
  materialSaving: false,
  deleteMaterialId: "",
  deleteMaterialSaving: false,
  polishRunning: false,
  polishTargetChapterId: "",
  submission: null,
  submissionNotice: "",
  submissionNoticeType: "success",
  submissionRequestToken: 0,
  submissionBusy: "",
  submissionDirty: false,
  submissionFormProjectId: "",
  submissionAiMeta: null,
  blueprint: null,
  blueprintJobId: null,
  blueprintFailedJobId: null,
  blueprintEditing: false,
  blueprintNotice: "",
  jobHistoryOpen: false,
  blueprintFunctionSaving: false,
  promptManager: { data: null, selectedId: "", dirty: false, loading: false, saving: false, lastError: "", notice: "" },
  generationSettings: { data: null, overrides: [], loading: false, saving: false, notice: "", error: "" },
  projectKnowledge: null,
  ledgerGc: { preview: null, selected: [], loading: false, applying: false, notice: "", error: "" },
  jobs: [],
  expandedJobEventIds: [],
  draftStreaming: false,
  generationStopping: false,
  review: null,
  reviewLoading: false,
  reviewConfig: null,
  reviewConfigCategories: {},
  reviewSeverityLevels: {},
  reviewConfigTemplates: [],
  reviewConfigOpen: false,
  fixStreaming: false,
  facts: [],
  factLoading: false,
  continuityOverview: null,
  overviewOpen: false,
  storyTimeline: {
    data: null,
    loading: false,
    error: "",
    type: "all",
    query: "",
    from: "",
    to: "",
    includeProposed: false,
    offset: 0,
    limit: 100,
  },
  reverseAnalysisLoading: false,
  reverseAnalysisJobId: null,
  reverseAnalysisPage: 0,
  reverseAnalysisPageSize: 10,
  reverseAnalysisTotal: 0,
  reverseAnalysisQuery: "",
  reverseAnalysisCompareOpen: false,
  reverseAnalysisCompareData: null,
  reverseAnalysisMarkdown: "",
  reverseAnalysisReportId: "",
  reverseAnalysisTitle: "",
  reverseAnalysisReports: [],
  reviews: [],
  selectedReviewId: "",
  projectFacts: [],
  projectJobs: [],
  expandedProjectJobIds: [],
  modelTraces: [],
  modelTracesSummary: null,
  versionHistory: [],
  versionCompareLeftId: "",
  versionCompareRightId: "",
  versionCompareResult: null,
  versionCompareExpanded: [],
  versionCompareLoading: false,
  versionCompareMode: "unified",
};

let blueprintPollTimer = null;
let batchRecapEventSource = null;
let factBatchEventSource = null;
let reverseAnalysisEventSource = null;

const $ = (id) => document.getElementById(id);

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });

  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const data = await response.json();
      message = data.detail || data.message || message;
      if (Array.isArray(message)) {
        message = message.map((item) => item?.msg || item?.detail || JSON.stringify(item)).join("；");
      } else if (message && typeof message === "object") {
        message = message.msg || message.detail || message.message || `请求失败（${response.status}）`;
      }
    } catch (_) {}
    throw new Error(message);
  }

  if (response.status === 204) return null;
  return response.json();
}

function setStatus(elementId, text, type = "") {
  const el = $(elementId);
  if (!el) return;
  el.textContent = text;
  el.className = type ? `badge ${type}` : "badge";
}

function setInlineStatus(elementId, text, type = "") {
  const el = $(elementId);
  if (!el) return;
  el.textContent = text;
  el.className = type ? `save-status ${type}` : "save-status";
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

const EDITOR_RECOVERY_PREFIX = "doubao-writing:editor-recovery:";
let editorRecoveryTimer = null;
let activeRecoveryChapterId = null;
let pendingRecoveryRecord = null;

function editorRecoveryKey(chapterId) {
  return `${EDITOR_RECOVERY_PREFIX}${chapterId}`;
}

function readEditorRecovery(chapterId) {
  if (!chapterId) return null;
  try {
    const raw = window.localStorage.getItem(editorRecoveryKey(chapterId));
    if (!raw) return null;
    const record = JSON.parse(raw);
    if (!record || typeof record.content !== "string") return null;
    return record;
  } catch (_) {
    return null;
  }
}

function writeEditorRecovery(chapterId, content, source = "manual") {
  if (!chapterId) return;
  const text = content || "";
  try {
    if (!text.trim()) {
      window.localStorage.removeItem(editorRecoveryKey(chapterId));
      return;
    }
    const record = {
      content: text,
      source,
      updated_at: new Date().toISOString(),
    };
    window.localStorage.setItem(
      editorRecoveryKey(chapterId),
      JSON.stringify(record)
    );
  } catch (_) {
    // 浏览器存储满或隐私模式不可用时，不阻断写作主流程。
  }
}

function clearEditorRecovery(chapterId) {
  if (!chapterId) return;
  if (activeRecoveryChapterId === chapterId) {
    cancelEditorRecoveryTimer();
    hideEditorRecoveryBar();
  }
  try {
    window.localStorage.removeItem(editorRecoveryKey(chapterId));
  } catch (_) {}
  if (pendingRecoveryRecord?.chapter_id === chapterId) {
    pendingRecoveryRecord = null;
  }
}

function cancelEditorRecoveryTimer() {
  if (editorRecoveryTimer) {
    clearTimeout(editorRecoveryTimer);
    editorRecoveryTimer = null;
  }
}

function flushEditorRecovery(source = "manual") {
  cancelEditorRecoveryTimer();
  const chapterId = activeRecoveryChapterId;
  if (!chapterId || !state.currentChapter || state.currentChapter.id !== chapterId) {
    return;
  }
  const editor = $("chapterEditor");
  if (editor && !editor.disabled) {
    writeEditorRecovery(chapterId, editor.value, source);
  }
}

function scheduleEditorRecovery(source = "manual") {
  const chapterId = activeRecoveryChapterId;
  if (!chapterId) return;
  cancelEditorRecoveryTimer();
  editorRecoveryTimer = setTimeout(() => {
    editorRecoveryTimer = null;
    flushEditorRecovery(source);
  }, 800);
}

function hideEditorRecoveryBar() {
  const bar = $("editorRecoveryBar");
  if (bar) bar.classList.add("hidden");
}

function showEditorRecoveryBar(record) {
  const bar = $("editorRecoveryBar");
  const text = $("editorRecoveryText");
  if (!bar || !text) return;

  const sourceText =
    record.source === "ai-stream"
      ? "AI 生成中断前"
      : record.source === "interrupted"
        ? "生成或保存中断前"
        : "未保存";
  const timeText = record.updated_at ? formatDateTime(record.updated_at) : "此前";
  const lengthText = `${record.content.length.toLocaleString("zh-CN")} 字符`;
  text.textContent = `发现 ${timeText} 的${sourceText}本地内容（约 ${lengthText}），当前服务器版本尚未包含它。`;
  bar.classList.remove("hidden");
}

function offerEditorRecovery(chapterId, serverContent) {
  cancelEditorRecoveryTimer();
  activeRecoveryChapterId = chapterId;
  pendingRecoveryRecord = null;
  hideEditorRecoveryBar();

  const record = readEditorRecovery(chapterId);
  if (!record || !record.content.trim()) {
    if (record) clearEditorRecovery(chapterId);
    return;
  }
  if (record.content === (serverContent || "")) {
    clearEditorRecovery(chapterId);
    return;
  }

  pendingRecoveryRecord = { ...record, chapter_id: chapterId };
  showEditorRecoveryBar(pendingRecoveryRecord);
}

function restorePendingEditorRecovery() {
  if (!pendingRecoveryRecord || !activeRecoveryChapterId) return;
  if (activeRecoveryChapterId !== state.currentChapter?.id) return;

  const editor = $("chapterEditor");
  editor.value = pendingRecoveryRecord.content;
  editor.disabled = false;
  state.chapterDirty = true;
  setInlineStatus(
    "saveStatus",
    "已恢复本机未保存内容，请检查后点击“保存版本”。",
    "warning"
  );
  updateReviewButtons();
  hideEditorRecoveryBar();
  editor.focus();
  const length = editor.value.length;
  editor.setSelectionRange(length, length);
}

function discardPendingEditorRecovery() {
  if (!activeRecoveryChapterId) return;
  clearEditorRecovery(activeRecoveryChapterId);
  pendingRecoveryRecord = null;
  hideEditorRecoveryBar();
}

function resetEditorRecoverySession() {
  cancelEditorRecoveryTimer();
  activeRecoveryChapterId = null;
  pendingRecoveryRecord = null;
  hideEditorRecoveryBar();
}

function hasUnsavedChanges() {
  return state.chapterDirty || state.outlineDirty || state.submissionDirty;
}

async function checkHealth() {
  try {
    const health = await request("/api/health");
    setStatus("apiStatus", `${health.app}服务正常`, "");
  } catch (error) {
    setStatus("apiStatus", "后端未连接", "error");
  }

  try {
    const model = await request("/api/model/status");
    if (model.configured) {
      setStatus("modelStatus", `模型：${model.model}`, "");
    } else {
      setStatus("modelStatus", "未配置模型", "muted");
    }
  } catch (_) {
    setStatus("modelStatus", "模型状态未知", "error");
  }
}

async function testModel() {
  const button = $("testModelBtn");
  button.disabled = true;
  button.textContent = "测试中…";
  setStatus("modelStatus", "正在测试模型连接", "muted");

  try {
    const result = await request("/api/model/test", { method: "POST" });
    setStatus("modelStatus", `模型可用：${result.model}`, "");
    window.alert(`模型连接成功。\n回复：${result.reply || "pong"}`);
    return true;
  } catch (error) {
    setStatus("modelStatus", "模型不可用", "error");
    window.alert(error.message);
    return false;
  } finally {
    button.disabled = false;
    button.textContent = "测试模型";
  }
}

function setModelConfigHint(text, type = "") {
  const hint = $("modelConfigHint");
  hint.textContent = text;
  hint.style.color = type === "error" ? "#b91c1c" : "";
}

async function openModelSettings() {
  const modal = $("modelSettingsModal");
  modal.classList.remove("hidden");
  setModelConfigHint("正在读取本地配置…");
  $("modelApiKeyInput").value = "";

  try {
    const config = await request("/api/model/status");
    $("modelBaseUrlInput").value = config.base_url || "";
    $("modelNameInput").value = config.model || "";
    $("modelFastInput").value = config.fast_model || "";
    $("modelStrongInput").value = config.strong_model || "";
    $("modelEscalationInput").value = config.escalation_model || "";
    $("modelTimeoutInput").value = config.timeout || 120;
    $("modelReasoningEffortInput").value = config.reasoning_effort || "";
    $("modelApiKeyInput").placeholder = config.has_api_key
      ? `已保存 ${config.api_key_masked || ""}；留空表示不修改`
      : "请输入 API Key";

    const overrideNames = {
      api_key: "API Key",
      base_url: "Base URL",
      model: "模型名",
      fast_model: "快模型",
      strong_model: "强模型",
      escalation_model: "升级模型",
      timeout: "超时时间",
      reasoning_effort: "推理力度",
    };
    const overridden = Object.entries(config.env_overrides || {})
      .filter(([, active]) => active)
      .map(([key]) => overrideNames[key] || key);

    setModelConfigHint(
      overridden.length
        ? `检测到系统环境变量覆盖：${overridden.join("、")}。当前运行会使用刚保存的配置，但重启后环境变量仍可能覆盖 .env。`
        : `配置保存在本机：${config.env_path || ".env"}`
    );
  } catch (error) {
    setModelConfigHint(error.message || "读取模型配置失败。", "error");
  }
}

function closeModelSettings() {
  $("modelSettingsModal").classList.add("hidden");
}

async function saveModelConfig({ andTest = false } = {}) {
  const baseUrl = $("modelBaseUrlInput").value.trim();
  const model = $("modelNameInput").value.trim();
  const fastModel = $("modelFastInput").value.trim();
  const strongModel = $("modelStrongInput").value.trim();
  const escalationModel = $("modelEscalationInput").value.trim();
  const apiKey = $("modelApiKeyInput").value.trim();
  const timeout = Number($("modelTimeoutInput").value);
  const reasoningEffort = $("modelReasoningEffortInput").value || "";

  if (!baseUrl || !/^https?:\/\//.test(baseUrl)) {
    setModelConfigHint("Base URL 必须以 http:// 或 https:// 开头。", "error");
    return;
  }
  if (!model) {
    setModelConfigHint("请填写模型名称。", "error");
    return;
  }
  if (!Number.isInteger(timeout) || timeout < 5 || timeout > 600) {
    setModelConfigHint("超时时间需为 5–600 秒之间的整数。", "error");
    return;
  }

  const payload = {
    base_url: baseUrl,
    model,
    fast_model: fastModel,
    strong_model: strongModel,
    escalation_model: escalationModel,
    timeout,
    reasoning_effort: reasoningEffort,
  };
  if (apiKey) payload.api_key = apiKey;

  const saveButton = $("saveModelConfigBtn");
  const testButton = $("saveTestModelConfigBtn");
  saveButton.disabled = true;
  testButton.disabled = true;
  setModelConfigHint("正在保存配置…");

  try {
    const config = await request("/api/model/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    });

    $("modelApiKeyInput").value = "";
    $("modelApiKeyInput").placeholder = config.has_api_key
      ? `已保存 ${config.api_key_masked || ""}；留空表示不修改`
      : "请输入 API Key";
    setStatus(
      "modelStatus",
      config.configured ? `模型：${config.model}` : "未配置模型",
      config.configured ? "" : "muted"
    );
    setModelConfigHint("配置已保存并在当前运行中生效。");

    if (andTest) {
      const ok = await testModel();
      if (ok) closeModelSettings();
    } else {
      window.alert("模型配置已保存。");
      closeModelSettings();
    }
  } catch (error) {
    setModelConfigHint(error.message || "保存模型配置失败。", "error");
  } finally {
    saveButton.disabled = false;
    testButton.disabled = false;
  }
}

function renderProjects() {
  const list = $("projectList");
  if (!state.projects.length) {
    list.innerHTML = '<p class="empty">暂无项目，先创建第一本小说。</p>';
    return;
  }

  list.innerHTML = state.projects
    .map((project) => {
      const active = state.currentProject?.id === project.id ? "active" : "";
      const meta = [project.genre, project.sub_genre].filter(Boolean).join(" · ") || "未填写题材";
      const totalWords = Number(project.total_words || 0);
      const targetWords = Number(project.target_words || 0);
      const percent = targetWords > 0 ? Math.min(100, Math.round((totalWords / targetWords) * 100)) : 0;
      return `
        <button class="project-item project-card ${active}" data-project-id="${project.id}" type="button">
          <span class="project-card-top">
            <span class="item-title">${escapeHtml(project.title)}</span>
            <span class="project-card-tag">${escapeHtml(meta)}</span>
          </span>
          <span class="project-card-logline">${escapeHtml(project.logline || "还没有一句话故事")}</span>
          <span class="project-card-progress">
            <span class="project-card-track"><span style="width:${percent}%"></span></span>
            <span class="project-card-percent">${targetWords > 0 ? `${percent}%` : "未设目标"}</span>
          </span>
          <span class="project-card-stats">
            <span><strong>${(totalWords / 10000).toFixed(1)}</strong> 万字</span>
            <span><strong>${project.chapter_count || 0}</strong> 章</span>
            <span><strong>${project.volume_count || 0}</strong> 卷</span>
          </span>
        </button>
      `;
    })
    .join("");

  list.querySelectorAll("[data-project-id]").forEach((button) => {
    button.addEventListener("click", () => selectProject(button.dataset.projectId));
  });
}

async function loadProjects() {
  state.projects = await request("/api/projects");
  renderProjects();
}

function triggerBackupImport() {
  $("importBackupInput").click();
}

async function handleBackupImport(event) {
  const file = event.target.files?.[0];
  const messageEl = $("importBackupMessage");
  if (!file) return;

  if (!window.confirm(`将从“${file.name}”导入为一个新的项目副本，不会覆盖当前项目。确定继续吗？`)) {
    event.target.value = "";
    return;
  }

  messageEl.className = "hint";
  messageEl.textContent = "正在导入备份…";

  const formData = new FormData();
  formData.append("file", file);

  try {
    const response = await fetch("/api/projects/import", {
      method: "POST",
      body: formData,
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "导入失败");
    }

    const counts = data.counts || {};
    messageEl.textContent =
      `导入成功：${counts.chapters || 0} 章、${counts.chapter_versions || 0} 个版本、` +
      `${counts.fact_events || 0} 条事实记录。`;
    await loadProjects();
    if (data.project?.id) {
      await selectProject(data.project.id);
    }
  } catch (error) {
    messageEl.className = "hint error-text";
    messageEl.textContent = error.message;
    window.alert(error.message);
  } finally {
    event.target.value = "";
  }
}

let pendingManuscriptFile = null;

function resetManuscriptPreview() {
  pendingManuscriptFile = null;
  $("importManuscriptPreview").classList.add("hidden");
  $("manuscriptPreviewList").innerHTML = "";
  $("manuscriptPreviewSummary").textContent = "";
  $("confirmManuscriptImportBtn").disabled = false;
}

function triggerManuscriptImport() {
  if (!state.currentProject) {
    window.alert("请先选择或创建一个小说项目。");
    return;
  }
  resetManuscriptPreview();
  $("importManuscriptMessage").className = "hint";
  $("importManuscriptMessage").textContent = "";
  $("importManuscriptInput").click();
}

function renderManuscriptPreview(data, fileName) {
  const previewEl = $("importManuscriptPreview");
  const listEl = $("manuscriptPreviewList");
  const chapters = data.chapters || [];

  $("manuscriptPreviewSummary").textContent =
    `“${fileName}”识别到 ${data.detected_count || chapters.length} 章，` +
    `约 ${data.total_words || 0} 字；将从第 ${data.start_chapter_no || 1} 章开始追加。`;

  listEl.innerHTML = chapters
    .map((chapter) => `
      <div class="manuscript-preview-item">
        <div class="manuscript-preview-title">
          <span>${chapter.order}. ${escapeHtml(chapter.title || "未命名章节")}</span>
          <span class="manuscript-preview-words">${chapter.word_count || 0} 字</span>
        </div>
        <p>${escapeHtml(chapter.excerpt || "")}</p>
      </div>
    `)
    .join("");

  previewEl.classList.remove("hidden");
}

async function handleManuscriptSelected(event) {
  const file = event.target.files?.[0];
  const messageEl = $("importManuscriptMessage");
  if (!file) return;

  event.target.value = "";
  if (!state.currentProject) return;

  resetManuscriptPreview();
  messageEl.className = "hint";
  messageEl.textContent = "正在解析稿件章节…";

  const formData = new FormData();
  formData.append("file", file);

  try {
    const response = await fetch(
      `/api/projects/${state.currentProject.id}/manuscript/preview`,
      { method: "POST", body: formData }
    );
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "稿件解析失败");
    }

    pendingManuscriptFile = file;
    messageEl.textContent = "请确认下方切分结果，确认后才会写入章节。";
    renderManuscriptPreview(data, file.name);
  } catch (error) {
    messageEl.className = "hint error-text";
    messageEl.textContent = error.message;
    window.alert(error.message);
  }
}

async function confirmManuscriptImport() {
  const messageEl = $("importManuscriptMessage");
  const confirmBtn = $("confirmManuscriptImportBtn");
  const file = pendingManuscriptFile;
  if (!file || !state.currentProject) return;

  confirmBtn.disabled = true;
  messageEl.className = "hint";
  messageEl.textContent = "正在写入章节和初始版本…";

  const formData = new FormData();
  formData.append("file", file);

  try {
    const response = await fetch(
      `/api/projects/${state.currentProject.id}/manuscript/import`,
      { method: "POST", body: formData }
    );
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.detail || "稿件导入失败");
    }

    const totalWords = (data.chapters || []).reduce(
      (sum, chapter) => sum + (chapter.word_count || 0),
      0
    );
    resetManuscriptPreview();
    messageEl.textContent = `导入成功：${data.imported_count} 章，约 ${totalWords} 字。`;
    await loadChapters();
    if (data.chapters?.[0]?.chapter_id) {
      await selectChapter(data.chapters[0].chapter_id);
    }
  } catch (error) {
    confirmBtn.disabled = false;
    messageEl.className = "hint error-text";
    messageEl.textContent = error.message;
    window.alert(error.message);
  }
}

function cancelManuscriptImport() {
  resetManuscriptPreview();
  const messageEl = $("importManuscriptMessage");
  messageEl.className = "hint";
  messageEl.textContent = "已取消导入，未写入章节。";
}

function switchTab(tab) {
  state.activeTab = tab;
  $("tabOverview").classList.toggle("active", tab === "overview");
  $("tabInspiration").classList.toggle("active", tab === "inspiration");
  $("tabMaterials").classList.toggle("active", tab === "materials");
  $("tabSubmission").classList.toggle("active", tab === "submission");
  $("tabStructure").classList.toggle("active", tab === "structure");
  $("tabSettings").classList.toggle("active", tab === "settings");
  $("tabCharacters").classList.toggle("active", tab === "characters");
  $("tabStoryTimeline").classList.toggle("active", tab === "storyTimeline");
  $("tabForeshadows").classList.toggle("active", tab === "foreshadows");
  $("tabConsistency").classList.toggle("active", tab === "consistency");
  $("tabWritingStats").classList.toggle("active", tab === "writingStats");
  $("tabOutline").classList.toggle("active", tab === "outline");
  $("tabWriting").classList.toggle("active", tab === "writing");
  $("overviewPanel").classList.toggle("hidden", tab !== "overview");
  $("inspirationPanel").classList.toggle("hidden", tab !== "inspiration");
  $("materialsPanel").classList.toggle("hidden", tab !== "materials");
  $("submissionPanel").classList.toggle("hidden", tab !== "submission");
  $("structurePanel").classList.toggle("hidden", tab !== "structure");
  $("settingsPanel").classList.toggle("hidden", tab !== "settings");
  $("charactersPanel").classList.toggle("hidden", tab !== "characters");
  $("storyTimelinePanel").classList.toggle("hidden", tab !== "storyTimeline");
  $("foreshadowsPanel").classList.toggle("hidden", tab !== "foreshadows");
  $("consistencyPanel").classList.toggle("hidden", tab !== "consistency");
  $("writingStatsPanel").classList.toggle("hidden", tab !== "writingStats");
  $("outlinePanel").classList.toggle("hidden", tab !== "outline");
  $("writingPanel").classList.toggle("hidden", tab !== "writing");
}

async function switchProjectTab(tab) {
  switchTab(tab);
  if (!state.currentProject) return;
  if (tab === "overview") {
    await loadProjectOverview();
  } else if (tab === "inspiration") {
    await loadInspiration();
  } else if (tab === "materials") {
    await loadMaterials();
  } else if (tab === "submission") {
    await loadSubmission();
  } else if (tab === "structure") {
    if (!state.projectOverview) await loadProjectOverview();
    else renderStructure();
  } else if (tab === "settings") {
    if (!state.settingsLibrary) await loadSettingsLibrary();
    else renderSettingsLibrary();
  } else if (tab === "characters") {
    await loadCharacterStates();
  } else if (tab === "storyTimeline") {
    syncStoryTimelineFilterControls();
    await loadStoryTimeline();
  } else if (tab === "foreshadows") {
    await loadForeshadowTracker();
  } else if (tab === "consistency") {
    await loadConsistency();
  } else if (tab === "writingStats") {
    await loadWritingStats();
  }
}

function updateOutlineLevelUI() {
  const config = LEVEL_CONFIG[state.outlineLevel];
  document.querySelectorAll(".level-tab").forEach((button) => {
    button.classList.toggle("active", button.dataset.level === state.outlineLevel);
  });
  $("chapterCountWrap").classList.toggle("hidden", state.outlineLevel !== "CHAPTER_PLAN");
  $("generateOutlineBtn").textContent = config.generate;
}

async function switchOutlineLevel(level) {
  if (!LEVEL_CONFIG[level] || level === state.outlineLevel) return;

  if (state.outlineDirty && !window.confirm("当前大纲有未保存修改，切换层级后将丢失，确定继续吗？")) {
    updateOutlineLevelUI();
    return;
  }

  state.outlineLevel = level;
  state.outlines = [];
  state.currentOutline = null;
  state.outlineDirty = false;
  updateOutlineLevelUI();
  resetOutlinePanel();
  await loadOutlines();
}

function downloadProjectExport(format) {
  if (!state.currentProject) return;
  const url = `/api/projects/${state.currentProject.id}/export?format=${encodeURIComponent(format)}`;
  const link = document.createElement("a");
  link.href = url;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function downloadReverseAnalysisExport() {
  if (!state.currentProject) return;
  const link = document.createElement("a");
  link.href = `/api/projects/${state.currentProject.id}/reverse-analysis/export`;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

/* ---------- 统一故事时间线 ---------- */

const STORY_TYPE_LABELS = {
  character: "角色状态",
  foreshadow: "伏笔",
  relationship: "关系",
};

function renderStoryTimeline() {
  const st = state.storyTimeline;
  const data = st.data;
  const listEl = $("storyTimelineList");
  const noticeEl = $("storyTimelineNotice");
  if (!listEl || !noticeEl) return;
  noticeEl.textContent = st.error
    ? st.error
    : st.loading
      ? "正在加载统一故事时间线…"
      : data
        ? `共 ${data.total || 0} 条事件；当前显示第 ${(data.offset || 0) + (data.items?.length ? 1 : 0)}–${(data.offset || 0) + (data.items?.length || 0)} 条。`
        : "";
  noticeEl.classList.toggle("error-text", Boolean(st.error));

  const stats = data?.stats || {};
  $("storyTimelineStats").innerHTML = [
    ["事件总数", stats.total || 0],
    ["角色状态", stats.character || 0],
    ["伏笔事件", stats.foreshadow || 0],
    ["关系条目", stats.relationship || 0],
    ["涉及章节", stats.chapter_count || 0],
    ["提醒/异常", stats.warning_count || 0],
  ]
    .map(
      ([label, value]) => `
        <div class="story-timeline-stat">
          <strong>${escapeHtml(value)}</strong>
          <span>${escapeHtml(label)}</span>
        </div>`
    )
    .join("");

  const items = Array.isArray(data?.items) ? data.items : [];
  if (!items.length) {
    if (!st.loading) {
      listEl.innerHTML =
        '<div class="story-timeline-empty">当前筛选条件下没有事件。可先记录角色状态、新增伏笔，或在设定资料里维护关系与首次登场章节。</div>';
    }
    $("storyTimelinePageInfo").textContent = "";
    $("storyTimelinePrevBtn").disabled = true;
    $("storyTimelineNextBtn").disabled = true;
    return;
  }

  const groups = [];
  const groupMap = new Map();
  for (const item of items) {
    const key = item.chapter_no === null || item.chapter_no === undefined ? "unbound" : `chapter-${item.chapter_no}`;
    let group = groupMap.get(key);
    if (!group) {
      group = {
        key,
        chapter_no: item.chapter_no,
        chapter_title: item.chapter_title || "",
        items: [],
      };
      groupMap.set(key, group);
      groups.push(group);
    }
    group.items.push(item);
  }

  listEl.innerHTML = groups
    .map((group) => {
      const heading =
        group.chapter_no === null || group.chapter_no === undefined
          ? "未绑定章节"
          : `第 ${group.chapter_no} 章${group.chapter_title ? `《${escapeHtml(group.chapter_title)}》` : ""}`;
      const eventsHtml = group.items
        .map((item) => {
          const type = item.type || "character";
          const jumpButton = item.chapter_id
            ? `<button class="ghost story-jump-btn" type="button" data-story-jump-chapter="${escapeHtml(item.chapter_id)}">去写作页</button>`
            : "";
          const basisNote =
            item.chapter_basis === "setting_first_appearance"
              ? '<span class="story-event-label">按设定首次登场章节定位</span>'
              : item.chapter_basis === "unbound"
                ? '<span class="story-event-label">未绑定章节</span>'
                : "";
          return `
            <div class="story-event ${escapeHtml(type)}">
              <span class="story-event-dot"></span>
              <div class="story-event-body">
                <div class="story-event-head">
                  <span class="story-event-type">${escapeHtml(item.type_label || STORY_TYPE_LABELS[type] || type)}</span>
                  ${item.event_label ? `<span class="story-event-label">${escapeHtml(item.event_label)}</span>` : ""}
                  <span class="story-event-title">${escapeHtml(item.title || "")}</span>
                </div>
                ${item.content ? `<p class="story-event-content">${escapeHtml(item.content)}</p>` : ""}
                <div class="story-event-meta">
                  ${basisNote}
                  ${item.fact_status === "proposed" ? '<span class="story-event-label">待确认</span>' : ""}
                  ${item.created_at ? `<span>${escapeHtml(formatDateTime(item.created_at))}</span>` : ""}
                  ${jumpButton}
                </div>
              </div>
            </div>`;
        })
        .join("");
      return `
        <div class="story-chapter-group" data-story-group="${escapeHtml(group.key)}">
          <div class="story-chapter-head">
            <h4>${group.chapter_no === null || group.chapter_no === undefined ? heading : `第 ${group.chapter_no} 章${group.chapter_title ? `《${escapeHtml(group.chapter_title)}》` : ""}`}</h4>
            <span class="hint">${group.items.length} 条</span>
          </div>
          ${eventsHtml}
        </div>`;
    })
    .join("");

  const total = Number(data.total || 0);
  const offset = Number(data.offset || 0);
  const limit = Number(data.limit || st.limit || 100);
  const shown = items.length;
  $("storyTimelinePageInfo").textContent =
    total > 0 ? `第 ${offset + 1}–${offset + shown} 条 / 共 ${total} 条` : "";
  $("storyTimelinePrevBtn").disabled = st.loading || offset <= 0;
  $("storyTimelineNextBtn").disabled = st.loading || offset + limit >= total;
  $("storyTimelineSummary").textContent =
    `共 ${stats.total || 0} 条统一事件：角色状态 ${stats.character || 0}、伏笔 ${stats.foreshadow || 0}、关系 ${stats.relationship || 0}，涉及 ${stats.chapter_count || 0} 个章节。`;
}

async function loadStoryTimeline() {
  if (!state.currentProject) return;
  const st = state.storyTimeline;
  st.loading = true;
  st.error = "";
  renderStoryTimeline();
  const params = new URLSearchParams({
    type: st.type || "all",
    offset: String(st.offset || 0),
    limit: String(st.limit || 100),
  });
  if (st.query) params.set("q", st.query);
  if (st.from) params.set("chapter_from", String(st.from));
  if (st.to) params.set("chapter_to", String(st.to));
  if (st.includeProposed) params.set("include_proposed", "true");
  try {
    st.data = await request(
      `/api/projects/${state.currentProject.id}/story-timeline?${params.toString()}`,
    );
  } catch (error) {
    st.error = error.message || "加载统一故事时间线失败";
    st.data = null;
  } finally {
    st.loading = false;
    renderStoryTimeline();
  }
}

function syncStoryTimelineFilterControls() {
  const st = state.storyTimeline;
  document.querySelectorAll("[data-story-type]").forEach((button) => {
    button.classList.toggle("active", button.dataset.storyType === st.type);
  });
  if ($("storyTimelineSearchInput")) $("storyTimelineSearchInput").value = st.query;
  if ($("storyTimelineFrom")) $("storyTimelineFrom").value = st.from;
  if ($("storyTimelineTo")) $("storyTimelineTo").value = st.to;
  if ($("storyTimelineIncludeProposed")) $("storyTimelineIncludeProposed").checked = Boolean(st.includeProposed);
}

function reverseAnalysisStatsText(stats = {}) {
  return (
    `基于 ${stats.chapter_count || 0} 章、${stats.recap_count || 0} 条回顾、` +
    `${stats.summary_count || 0} 条规划摘要、${stats.foreshadow_count || 0} 条伏笔生成。`
  );
}

function closeReverseAnalysisEventSource() {
  if (reverseAnalysisEventSource) {
    reverseAnalysisEventSource.close();
    reverseAnalysisEventSource = null;
  }
}

function setReverseAnalysisJobStatus(text, type = "") {
  const el = $("reverseAnalysisJobStatus");
  if (!el) return;
  el.textContent = text || "";
  el.classList.toggle("error-hint", type === "error");
  el.classList.toggle("warning", type === "warning");
  el.classList.toggle("success", type === "success");
}

function renderReverseAnalysisPagination() {
  const size = state.reverseAnalysisPageSize || 10;
  const total = state.reverseAnalysisTotal || 0;
  const page = state.reverseAnalysisPage || 0;
  const totalPages = Math.max(1, Math.ceil(total / size));
  $("reverseAnalysisPageInfo").textContent = `第 ${total ? page + 1 : 0} / ${totalPages} 页`;
  $("reverseAnalysisTotalInfo").textContent = total ? `共 ${total} 份报告` : "暂无报告";
  $("reverseAnalysisPrevBtn").disabled = state.reverseAnalysisLoading || page <= 0;
  $("reverseAnalysisNextBtn").disabled =
    state.reverseAnalysisLoading || (page + 1) * size >= total;
  $("reverseAnalysisClearSearchBtn").classList.toggle(
    "hidden",
    !state.reverseAnalysisQuery,
  );
  const searchInput = $("reverseAnalysisSearchInput");
  if (document.activeElement !== searchInput) {
    searchInput.value = state.reverseAnalysisQuery || "";
  }
}

function populateReverseAnalysisCompareSelects() {
  const reports = state.reverseAnalysisReports || [];
  const leftSelect = $("reverseAnalysisCompareLeft");
  const rightSelect = $("reverseAnalysisCompareRight");
  const previousLeft = leftSelect.value;
  const previousRight = rightSelect.value;
  const optionsHtml = reports
    .map(
      (report) =>
        `<option value="${escapeHtml(report.id)}">${escapeHtml(
          `${report.title || "AI 拆书报告"} · ${formatDateTime(report.created_at)}`
        )}</option>`
    )
    .join("");
  leftSelect.innerHTML = optionsHtml;
  rightSelect.innerHTML = optionsHtml;
  if (reports.length) {
    leftSelect.value =
      reports.some((item) => item.id === previousLeft)
        ? previousLeft
        : (reports[1] || reports[0]).id;
    rightSelect.value =
      reports.some((item) => item.id === previousRight)
        ? previousRight
        : reports[0].id;
  }
  const disabled = reports.length < 2 || !state.currentProject;
  leftSelect.disabled = disabled;
  rightSelect.disabled = disabled;
  $("compareReverseAnalysisBtn").disabled = disabled || state.reverseAnalysisLoading;
}

function closeReverseAnalysisComparePanel() {
  state.reverseAnalysisCompareOpen = false;
  state.reverseAnalysisCompareData = null;
  $("reverseAnalysisComparePanel").classList.add("hidden");
  $("reverseAnalysisContent").classList.remove("hidden");
  $("closeReverseAnalysisCompareBtn").classList.add("hidden");
  $("reverseAnalysisCompareView").innerHTML = "";
  $("reverseAnalysisCompareSummary").textContent = "";
}

function renderReverseAnalysisCompareDiff(diff = {}) {
  const parts = [];
  for (const block of diff.blocks || []) {
    if (block.type === "equal") {
      for (const line of block.lines || []) {
        parts.push(`<span class="diff-line diff-equal">  ${escapeHtml(line || " ")}</span>`);
      }
    } else if (block.type === "delete") {
      for (const line of block.lines || []) {
        parts.push(`<span class="diff-line diff-del">- ${escapeHtml(line || " ")}</span>`);
      }
    } else if (block.type === "insert") {
      for (const line of block.lines || []) {
        parts.push(`<span class="diff-line diff-add">+ ${escapeHtml(line || " ")}</span>`);
      }
    } else if (block.type === "replace") {
      const oldHtml = (block.old_segments || [])
        .map((segment) =>
          segment.op === "delete"
            ? `<span class="diff-del-seg">${escapeHtml(segment.text)}</span>`
            : escapeHtml(segment.text)
        )
        .join("");
      const newHtml = (block.new_segments || [])
        .map((segment) =>
          segment.op === "insert"
            ? `<span class="diff-add-seg">${escapeHtml(segment.text)}</span>`
            : escapeHtml(segment.text)
        )
        .join("");
      parts.push(`<span class="diff-line diff-del">- ${oldHtml}</span>`);
      parts.push(`<span class="diff-line diff-add">+ ${newHtml}</span>`);
    }
  }
  return `<div class="reverse-analysis-diff">${
    parts.length ? parts.join("") : '<span class="diff-line diff-equal">两份报告内容一致</span>'
  }</div>`;
}

function renderReverseAnalysisCompare(data) {
  const summary = data?.summary || {};
  const stats = data?.diff?.stats || {};
  const headingBits = [];
  if ((summary.added_headings || []).length) {
    headingBits.push(`新增章节标题：${summary.added_headings.join("、")}`);
  }
  if ((summary.removed_headings || []).length) {
    headingBits.push(`移除章节标题：${summary.removed_headings.join("、")}`);
  }
  const statChanges = Object.entries(summary.stats_changes || {}).map(([key, value]) => {
    const delta = value.delta === null || value.delta === undefined
      ? `${value.left ?? "—"} → ${value.right ?? "—"}`
      : `${value.left} → ${value.right}（${value.delta > 0 ? "+" : ""}${value.delta}）`;
    return `${key} ${delta}`;
  });
  $("reverseAnalysisCompareSummary").textContent =
    `对比「${summary.left_title || "旧报告"}」→「${summary.right_title || "新报告"}」：` +
    `相似度 ${stats.similarity ?? "—"}%，新增 ${stats.added_chars ?? 0} 字，删除 ${stats.removed_chars ?? 0} 字，` +
    `变化块 ${stats.changed_blocks ?? 0} 个。` +
    (headingBits.length ? ` ${headingBits.join("；")}。` : "") +
    (statChanges.length ? ` 指标变化：${statChanges.join("；")}。` : "");
  $("reverseAnalysisCompareView").innerHTML = renderReverseAnalysisCompareDiff(data?.diff || {});
  $("reverseAnalysisComparePanel").classList.remove("hidden");
  $("reverseAnalysisContent").classList.add("hidden");
  $("closeReverseAnalysisCompareBtn").classList.remove("hidden");
  state.reverseAnalysisCompareOpen = true;
  state.reverseAnalysisCompareData = data;
}

async function compareReverseAnalysisReports() {
  if (!state.currentProject || state.reverseAnalysisLoading) return;
  const leftId = $("reverseAnalysisCompareLeft").value;
  const rightId = $("reverseAnalysisCompareRight").value;
  if (!leftId || !rightId) {
    window.alert("请先生成至少两份报告再对比。");
    return;
  }
  setReverseAnalysisLoading(true);
  try {
    const params = new URLSearchParams({ left_id: leftId, right_id: rightId });
    const data = await request(
      `/api/projects/${state.currentProject.id}/reverse-analysis/reports/compare?${params}`,
    );
    state.reverseAnalysisMarkdown = data?.right?.markdown || state.reverseAnalysisMarkdown;
    renderReverseAnalysisCompare(data);
    setReverseAnalysisJobStatus("报告对比已生成：绿色为新增内容，红色为删除内容。", "success");
  } catch (error) {
    setReverseAnalysisJobStatus(error.message || "对比报告失败", "error");
  } finally {
    setReverseAnalysisLoading(false);
  }
}

function closeReverseAnalysisCompare() {
  closeReverseAnalysisComparePanel();
  setReverseAnalysisJobStatus("");
}

function setReverseAnalysisJobActive(jobId) {
  state.reverseAnalysisJobId = jobId || null;
  $("cancelReverseAnalysisJobBtn").classList.toggle("hidden", !state.reverseAnalysisJobId);
  $("cancelReverseAnalysisJobBtn").disabled = false;
  $("cancelReverseAnalysisJobBtn").textContent = "取消生成";
}

async function finishReverseAnalysisJob(jobId, status, message = "") {
  closeReverseAnalysisEventSource();
  if (state.reverseAnalysisJobId !== jobId) return;
  const projectId = state.currentProject?.id;
  state.reverseAnalysisJobId = null;
  $("cancelReverseAnalysisJobBtn").classList.add("hidden");

  try {
    if (status === "succeeded") {
      const job = await request(`/api/jobs/${jobId}`);
      let result = {};
      try {
        result = JSON.parse(job.result_json || "{}");
      } catch {
        result = {};
      }
      const reportId = result.report_id;
      if (reportId && state.currentProject?.id === projectId) {
        state.reverseAnalysisPage = 0;
        state.reverseAnalysisQuery = "";
        await refreshReverseAnalysisHistory(reportId);
        await loadReverseAnalysisReport(reportId);
        setReverseAnalysisJobStatus("AI 拆书报告已在后台生成并保存。", "success");
      } else {
        setReverseAnalysisJobStatus("任务已完成，但未找到报告编号，请刷新历史报告。", "warning");
      }
    } else if (status === "cancelled") {
      setReverseAnalysisJobStatus(message || "拆书报告生成已取消，未保存新报告。", "warning");
      if (!state.reverseAnalysisReportId) {
        $("reverseAnalysisContent").textContent = "已取消生成。可重新点击“生成新报告”。";
      }
    } else {
      setReverseAnalysisJobStatus(message || "拆书报告生成失败。", "error");
      $("reverseAnalysisContent").textContent = message || "拆书报告生成失败。";
    }
  } catch (error) {
    setReverseAnalysisJobStatus(error.message || "读取拆书任务结果失败", "error");
  } finally {
    setReverseAnalysisLoading(false);
  }
}

function attachReverseAnalysisJob(jobId) {
  if (!jobId || !state.currentProject) return;
  if (state.reverseAnalysisJobId === jobId && reverseAnalysisEventSource) return;
  closeReverseAnalysisEventSource();
  setReverseAnalysisJobActive(jobId);
  setReverseAnalysisLoading(true);
  setReverseAnalysisJobStatus("拆书任务已提交，正在连接进度…");

  let receivedDone = false;
  const eventSource = new EventSource(`/api/jobs/${jobId}/events`);
  reverseAnalysisEventSource = eventSource;

  eventSource.addEventListener("start", () => {
    setReverseAnalysisJobStatus("任务已开始：正在整理章节资料…");
  });
  eventSource.addEventListener("progress", (event) => {
    try {
      const data = JSON.parse(event.data);
      const progress = data.progress ? `${data.progress}% · ` : "";
      setReverseAnalysisJobStatus(`${progress}${data.message || "正在生成拆书报告…"}`);
      $("reverseAnalysisMeta").textContent = `后台生成中：${progress}${data.message || "正在生成拆书报告…"}`;
    } catch {
      // 忽略不完整事件
    }
  });
  eventSource.addEventListener("done", (event) => {
    let data = {};
    try {
      data = JSON.parse(event.data);
    } catch {
      data = {};
    }
    receivedDone = true;
    if (data.cancelled) {
      void finishReverseAnalysisJob(jobId, "cancelled", data.message || "拆书报告生成已取消");
    } else {
      void finishReverseAnalysisJob(jobId, "succeeded");
    }
  });
  eventSource.addEventListener("error", (event) => {
    let data = {};
    try {
      data = JSON.parse(event.data);
    } catch {
      data = {};
    }
    if (data.message || data.code) {
      setReverseAnalysisJobStatus(data.message || data.code, "error");
    }
  });
  eventSource.addEventListener("end", (event) => {
    if (receivedDone) return;
    let data = {};
    try {
      data = JSON.parse(event.data);
    } catch {
      data = {};
    }
    const status = data.status || "failed";
    const message =
      data.status === "cancelled"
        ? data.stage_message || "拆书报告生成已取消。"
        : data.error_message || data.stage_message || "拆书任务已中断，请稍后重试。";
    void finishReverseAnalysisJob(jobId, status, message);
  });
  eventSource.onerror = () => {
    if (eventSource.readyState === EventSource.CLOSED) return;
    setReverseAnalysisJobStatus("进度连接中断，浏览器正在自动重连并回放进度…", "warning");
  };
}

async function resumeActiveReverseAnalysisJob() {
  if (!state.currentProject || state.reverseAnalysisJobId) return;
  try {
    for (const status of ["running", "queued"]) {
      const jobs = await request(
        `/api/jobs?project_id=${state.currentProject.id}` +
          `&job_type=reverse_analysis_generate&status=${status}&limit=1`,
      );
      if (jobs.length) {
        attachReverseAnalysisJob(jobs[0].id);
        return;
      }
    }
  } catch {
    // 恢复失败不阻塞历史报告加载
  }
}

async function cancelReverseAnalysisJob() {
  const jobId = state.reverseAnalysisJobId;
  if (!jobId) return;
  const button = $("cancelReverseAnalysisJobBtn");
  button.disabled = true;
  button.textContent = "正在停止…";
  try {
    await request(`/api/jobs/${jobId}/cancel`, { method: "POST" });
    setReverseAnalysisJobStatus("已请求取消：模型调用结束后会丢弃结果，不保存新报告。", "warning");
  } catch (error) {
    window.alert(error.message || "取消任务失败");
    button.disabled = false;
    button.textContent = "取消生成";
  }
}

async function changeReverseAnalysisPage(delta) {
  if (!state.currentProject || state.reverseAnalysisLoading) return;
  const nextPage = Math.max(0, (state.reverseAnalysisPage || 0) + delta);
  if (nextPage === state.reverseAnalysisPage) return;
  const previousPage = state.reverseAnalysisPage;
  const previousQuery = state.reverseAnalysisQuery;
  const previousReports = state.reverseAnalysisReports;
  const previousTotal = state.reverseAnalysisTotal;
  state.reverseAnalysisPage = nextPage;
  closeReverseAnalysisComparePanel();
  setReverseAnalysisLoading(true);
  try {
    await refreshReverseAnalysisHistory();
    const selectedId = $("reverseAnalysisHistorySelect").value;
    if (selectedId) {
      await loadReverseAnalysisReport(selectedId);
    } else {
      state.reverseAnalysisReportId = "";
      state.reverseAnalysisMarkdown = "";
      $("reverseAnalysisMeta").textContent = "";
      $("reverseAnalysisContent").textContent = state.reverseAnalysisQuery
        ? "当前搜索没有匹配的拆书报告。"
        : "当前页暂无拆书报告。";
      $("downloadReverseAnalysisReportBtn").disabled = true;
    }
  } catch (error) {
    state.reverseAnalysisPage = previousPage;
    state.reverseAnalysisQuery = previousQuery;
    state.reverseAnalysisReports = previousReports;
    state.reverseAnalysisTotal = previousTotal;
    window.alert(error.message || "翻页加载失败。");
  } finally {
    setReverseAnalysisLoading(false);
  }
}

async function searchReverseAnalysisReports(clear = false) {
  if (!state.currentProject || state.reverseAnalysisLoading) return;
  if (clear) {
    state.reverseAnalysisQuery = "";
    $("reverseAnalysisSearchInput").value = "";
  } else {
    state.reverseAnalysisQuery = $("reverseAnalysisSearchInput").value.trim();
  }
  state.reverseAnalysisPage = 0;
  closeReverseAnalysisComparePanel();
  setReverseAnalysisLoading(true);
  try {
    await refreshReverseAnalysisHistory();
    const selectedId = $("reverseAnalysisHistorySelect").value;
    if (selectedId) {
      await loadReverseAnalysisReport(selectedId);
    } else {
      state.reverseAnalysisReportId = "";
      state.reverseAnalysisMarkdown = "";
      $("reverseAnalysisMeta").textContent = "";
      $("reverseAnalysisContent").textContent = state.reverseAnalysisQuery
        ? `没有找到标题包含“${state.reverseAnalysisQuery}”的拆书报告。`
        : "暂无已保存报告。点击“生成新报告”后，将基于章节回顾、事实和伏笔资料生成分析。";
      $("downloadReverseAnalysisReportBtn").disabled = true;
    }
  } catch (error) {
    window.alert(error.message || "搜索报告失败。");
  } finally {
    setReverseAnalysisLoading(false);
  }
}

function renderReverseAnalysisHistory(selectedId = "") {
  const select = $("reverseAnalysisHistorySelect");
  const reports = state.reverseAnalysisReports || [];
  select.innerHTML = "";

  if (!reports.length) {
    const option = document.createElement("option");
    option.value = "";
    option.textContent = "暂无报告";
    select.appendChild(option);
    select.disabled = true;
  } else {
    for (const report of reports) {
      const option = document.createElement("option");
      option.value = report.id;
      const title = report.title || "AI 拆书报告";
      option.textContent = `${title} · ${formatDateTime(report.created_at)}`;
      select.appendChild(option);
    }
    select.value = selectedId || reports[0].id;
    select.disabled = state.reverseAnalysisLoading;
  }

  const hasReport = Boolean(state.reverseAnalysisReportId);
  $("renameReverseAnalysisReportBtn").disabled =
    state.reverseAnalysisLoading || !hasReport;
  $("deleteReverseAnalysisReportBtn").disabled =
    state.reverseAnalysisLoading || !hasReport;
  populateReverseAnalysisCompareSelects();
  renderReverseAnalysisPagination();
}

function resetReverseAnalysisView(message) {
  state.reverseAnalysisReportId = "";
  state.reverseAnalysisTitle = "";
  state.reverseAnalysisMarkdown = "";
  closeReverseAnalysisComparePanel();
  $("reverseAnalysisMeta").textContent = "";
  $("reverseAnalysisContent").textContent = message;
  $("downloadReverseAnalysisReportBtn").disabled = true;
  renderReverseAnalysisHistory();
}

function applyReverseAnalysisReport(report) {
  state.reverseAnalysisReportId = report.id;
  state.reverseAnalysisTitle = report.title || "AI 拆书报告";
  state.reverseAnalysisMarkdown = report.markdown || "";
  closeReverseAnalysisComparePanel();
  $("reverseAnalysisMeta").textContent =
    `${state.reverseAnalysisTitle} · ${formatDateTime(report.created_at)} · ${reverseAnalysisStatsText(report.stats)}`;
  $("reverseAnalysisContent").textContent = state.reverseAnalysisMarkdown;
  $("downloadReverseAnalysisReportBtn").disabled = !state.reverseAnalysisMarkdown;
  renderReverseAnalysisHistory(report.id);
}

function setReverseAnalysisLoading(loading) {
  state.reverseAnalysisLoading = loading;
  $("generateReverseAnalysisBtn").disabled = loading || !state.currentProject;
  $("regenerateReverseAnalysisBtn").disabled = loading || !state.currentProject;
  $("regenerateReverseAnalysisBtn").textContent = loading
    ? state.reverseAnalysisJobId
      ? "后台生成中…"
      : "处理中…"
    : "生成新报告";
  $("closeReverseAnalysisBtn").disabled = false;
  $("reverseAnalysisHistorySelect").disabled =
    loading || !(state.reverseAnalysisReports || []).length;
  $("renameReverseAnalysisReportBtn").disabled =
    loading || !state.reverseAnalysisReportId;
  $("deleteReverseAnalysisReportBtn").disabled =
    loading || !state.reverseAnalysisReportId;
  $("downloadReverseAnalysisReportBtn").disabled =
    loading || !state.reverseAnalysisMarkdown;
  $("reverseAnalysisPrevBtn").disabled =
    loading || (state.reverseAnalysisPage || 0) <= 0;
  $("reverseAnalysisNextBtn").disabled =
    loading ||
    (state.reverseAnalysisPage + 1) * state.reverseAnalysisPageSize >=
      (state.reverseAnalysisTotal || 0);
  $("reverseAnalysisSearchBtn").disabled = loading || !state.currentProject;
  $("compareReverseAnalysisBtn").disabled =
    loading || (state.reverseAnalysisReports || []).length < 2;
  $("cancelReverseAnalysisJobBtn").classList.toggle(
    "hidden",
    !state.reverseAnalysisJobId,
  );
  if (!loading) {
    populateReverseAnalysisCompareSelects();
    renderReverseAnalysisPagination();
  }
}

async function refreshReverseAnalysisHistory(selectedId = "") {
  if (!state.currentProject) return;
  const params = new URLSearchParams({
    offset: String((state.reverseAnalysisPage || 0) * state.reverseAnalysisPageSize),
    limit: String(state.reverseAnalysisPageSize),
  });
  if (state.reverseAnalysisQuery) params.set("q", state.reverseAnalysisQuery);
  const data = await request(
    `/api/projects/${state.currentProject.id}/reverse-analysis/reports/paged?${params}`,
  );
  const items = Array.isArray(data?.items) ? data.items : [];
  const total = Number(data?.total || 0);
  const totalPages = Math.max(1, Math.ceil(total / state.reverseAnalysisPageSize));
  if (!items.length && state.reverseAnalysisPage > 0 && total > 0) {
    state.reverseAnalysisPage = Math.min(state.reverseAnalysisPage - 1, totalPages - 1);
    return refreshReverseAnalysisHistory(selectedId);
  }
  state.reverseAnalysisReports = items;
  state.reverseAnalysisTotal = total;
  renderReverseAnalysisHistory(selectedId || state.reverseAnalysisReportId);
}

async function loadReverseAnalysisReport(reportId) {
  if (!state.currentProject || !reportId) return;
  const report = await request(
    `/api/projects/${state.currentProject.id}/reverse-analysis/reports/${reportId}`,
  );
  applyReverseAnalysisReport(report);
}

async function openReverseAnalysisModal() {
  if (!state.currentProject) return;
  $("reverseAnalysisModal").classList.remove("hidden");
  state.reverseAnalysisPage = 0;
  setReverseAnalysisLoading(true);
  if (!state.reverseAnalysisReportId) {
    $("reverseAnalysisContent").textContent = "正在加载历史拆书报告…";
  }
  setReverseAnalysisJobStatus("");

  try {
    await refreshReverseAnalysisHistory();
    const selectedId = $("reverseAnalysisHistorySelect").value;
    if (selectedId) {
      if (selectedId !== state.reverseAnalysisReportId || !state.reverseAnalysisMarkdown) {
        await loadReverseAnalysisReport(selectedId);
      }
    } else {
      resetReverseAnalysisView(
        "暂无已保存报告。点击“生成新报告”后，将基于章节回顾、事实和伏笔资料生成分析。",
      );
    }
    await resumeActiveReverseAnalysisJob();
  } catch (error) {
    resetReverseAnalysisView(error.message || "历史报告加载失败。");
  } finally {
    if (!state.reverseAnalysisJobId) setReverseAnalysisLoading(false);
  }
}

function closeReverseAnalysisModal() {
  // 后台任务可继续执行；关闭弹窗只隐藏界面，进度连接保留用于完成后刷新。
  $("reverseAnalysisModal").classList.add("hidden");
}

async function generateReverseAnalysis() {
  if (!state.currentProject || state.reverseAnalysisJobId) return;

  $("reverseAnalysisModal").classList.remove("hidden");
  closeReverseAnalysisComparePanel();
  state.reverseAnalysisMarkdown = "";
  state.reverseAnalysisReportId = "";
  $("reverseAnalysisMeta").textContent = "正在创建后台拆书任务…";
  $("reverseAnalysisContent").textContent =
    "任务将在后台整理章节摘要、回顾、事实、伏笔和时间线并调用模型；可随时取消，生成完成后自动载入报告。";
  setReverseAnalysisLoading(true);
  setReverseAnalysisJobStatus("正在提交后台任务…");

  try {
    const job = await request(
      `/api/projects/${state.currentProject.id}/reverse-analysis/jobs`,
      { method: "POST" },
    );
    attachReverseAnalysisJob(job.id);
  } catch (error) {
    setReverseAnalysisJobStatus(error.message || "创建拆书任务失败", "error");
    $("reverseAnalysisMeta").textContent = "生成失败";
    $("reverseAnalysisContent").textContent = error.message || "反向拆书分析失败。";
    $("downloadReverseAnalysisReportBtn").disabled = true;
    setReverseAnalysisLoading(false);
  }
}

async function renameCurrentReverseAnalysisReport() {
  if (
    !state.currentProject ||
    !state.reverseAnalysisReportId ||
    state.reverseAnalysisLoading
  ) {
    return;
  }

  const nextTitle = window.prompt("请输入报告名称：", state.reverseAnalysisTitle || "");
  if (nextTitle === null) return;
  const title = nextTitle.trim();
  if (!title) {
    window.alert("报告名称不能为空。");
    return;
  }

  setReverseAnalysisLoading(true);
  try {
    const report = await request(
      `/api/projects/${state.currentProject.id}/reverse-analysis/reports/${state.reverseAnalysisReportId}`,
      {
        method: "PATCH",
        body: JSON.stringify({ title }),
      },
    );
    state.reverseAnalysisTitle = report.title;
    const index = state.reverseAnalysisReports.findIndex(
      (item) => item.id === report.id,
    );
    if (index >= 0) {
      state.reverseAnalysisReports[index] = {
        ...state.reverseAnalysisReports[index],
        title: report.title,
      };
    }
    renderReverseAnalysisHistory(report.id);
    $("reverseAnalysisMeta").textContent =
      `${report.title} · ${formatDateTime(report.created_at)} · ${reverseAnalysisStatsText(report.stats)}`;
  } catch (error) {
    window.alert(error.message || "重命名失败。");
  } finally {
    setReverseAnalysisLoading(false);
  }
}

async function deleteCurrentReverseAnalysisReport() {
  if (
    !state.currentProject ||
    !state.reverseAnalysisReportId ||
    state.reverseAnalysisLoading
  ) {
    return;
  }
  if (!window.confirm("确定删除当前 AI 拆书报告吗？此操作不可恢复。")) return;

  const reportId = state.reverseAnalysisReportId;
  setReverseAnalysisLoading(true);
  try {
    await request(
      `/api/projects/${state.currentProject.id}/reverse-analysis/reports/${reportId}`,
      { method: "DELETE" },
    );
    state.reverseAnalysisMarkdown = "";
    state.reverseAnalysisReportId = "";
    await refreshReverseAnalysisHistory();
    const nextId = $("reverseAnalysisHistorySelect").value;
    if (nextId) {
      await loadReverseAnalysisReport(nextId);
    } else {
      resetReverseAnalysisView("报告已删除。点击“生成新报告”可重新分析。");
    }
  } catch (error) {
    window.alert(error.message || "删除失败。");
  } finally {
    setReverseAnalysisLoading(false);
  }
}

function downloadCurrentReverseAnalysisReport() {
  if (!state.reverseAnalysisMarkdown || !state.currentProject) return;
  const blob = new Blob([state.reverseAnalysisMarkdown], {
    type: "text/markdown;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  const dateText = new Date().toISOString().slice(0, 10).replaceAll("-", "");
  link.href = url;
  link.download = `${state.currentProject.title}_AI反向拆书报告_${dateText}.md`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function downloadCurrentChapterMarkdown() {
  if (!state.currentChapter) return;
  const link = document.createElement("a");
  link.href = `/api/chapters/${state.currentChapter.id}/export`;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function downloadFactLedger() {
  if (!state.currentProject) return;
  const link = document.createElement("a");
  link.href = `/api/projects/${state.currentProject.id}/facts/export`;
  link.rel = "noopener";
  document.body.appendChild(link);
  link.click();
  link.remove();
}

function hasActiveChapterGeneration() {
  return Boolean(state.draftStreaming || state.fixStreaming);
}

function warnIfChapterGenerationActive() {
  if (!hasActiveChapterGeneration()) return false;
  window.alert("当前章节正在生成，请等待完成或点击“停止生成”后再切换章节。");
  return true;
}

async function selectProject(projectId) {
  if (warnIfChapterGenerationActive()) return;

  if (hasUnsavedChanges() && !window.confirm("当前内容有未保存修改，切换项目后将丢失，确定继续吗？")) {
    return;
  }

  if (
    state.batchRecapRunning &&
    !window.confirm("批量回顾仍在后台执行。切换项目会关闭当前进度连接，任务不会停止；切回该项目可自动恢复进度。确定切换吗？")
  ) {
    return;
  }
  closeBatchRecapEventSource();
  closeReverseAnalysisEventSource();

  state.currentProject = state.projects.find((p) => p.id === projectId) || null;
  state.currentChapter = null;
  state.projectOverview = null;
  state.overviewChapterFilter = "all";
  state.editingVolumeId = "";
  state.chapterSettingsMode = "edit";
  state.chapterSettingsChapterId = "";
  state.settingsLibrary = null;
  state.settingsFilter = "all";
  state.settingsSearch = "";
  state.editingSettingId = "";
  state.editingRelationshipId = "";
  state.characterStates = null;
  state.storyTimeline = {
    data: null,
    loading: false,
    error: "",
    type: "all",
    query: "",
    from: "",
    to: "",
    includeProposed: false,
    offset: 0,
    limit: 100,
  };
  state.characterFilter = "all";
  state.characterSearch = "";
  state.characterStateNotice = "";
  state.editingCharacterStateId = "";
  state.characterStateDefaultEntryId = "";
  state.characterStateDefaultChapterId = "";
  state.foreshadows = null;
  state.foreshadowFilter = "all";
  state.foreshadowSearch = "";
  state.foreshadowTargetKey = "";
  state.foreshadowTargetTitle = "";
  state.foreshadowDefaultChapterId = "";
  state.foreshadowNotice = "";
  state.consistency = null;
  state.consistencyCategory = "all";
  state.consistencyFilter = "all";
  state.consistencySearch = "";
  state.consistencyNotice = "";
  state.consistencyDismissKey = "";
  state.writingStats = null;
  state.writingStatsDays = 30;
  state.writingStatsNotice = "";
  state.writingStatsNoticeType = "success";
  state.writingStatsRequestToken += 1;
  state.writingGoalSaving = false;
  state.inspiration = null;
  state.inspirationNotice = "";
  state.inspirationNoticeType = "success";
  state.inspirationRequestToken += 1;
  state.inspirationBusy = "";
  state.inspirationDirty = false;
  state.inspirationFormProjectId = "";
  state.inspirationSelectedRevisionId = "";
  state.editingInspirationGoalId = "";
  state.inspirationGoalVolumeId = "";
  state.inspirationGoalSaving = false;
  closeInspirationGoalModal();
  resetInspirationInputs();
  state.materials = null;
  state.materialsNotice = "";
  state.materialsNoticeType = "success";
  state.materialsRequestToken += 1;
  state.materialsBusy = "";
  state.materialsCategory = "all";
  state.materialsSearch = "";
  state.editingMaterialId = "";
  state.materialSaving = false;
  state.deleteMaterialId = "";
  state.deleteMaterialSaving = false;
  closeMaterialModal();
  closeMaterialDeleteModal();
  resetMaterialsInputs();
  state.polishRunning = false;
  state.polishTargetChapterId = "";
  closePolishModal(true);
  state.submission = null;
  state.submissionNotice = "";
  state.submissionNoticeType = "success";
  state.submissionRequestToken += 1;
  state.submissionBusy = "";
  state.submissionDirty = false;
  state.submissionFormProjectId = "";
  state.submissionAiMeta = null;
  closeSubmissionPreviewModal();
  resetSubmissionInputs();
  closeSettingEntryModal();
  closeRelationshipModal();
  closeSettingsContextModal();
  closeCharacterStateModal();
  closeForeshadowModal();
  closeConsistencyDismissModal();
  const settingsSearch = document.getElementById("settingsSearchInput");
  if (settingsSearch) settingsSearch.value = "";
  const characterSearch = document.getElementById("characterSearchInput");
  if (characterSearch) characterSearch.value = "";
  const foreshadowSearch = document.getElementById("foreshadowSearchInput");
  if (foreshadowSearch) foreshadowSearch.value = "";
  const consistencySearch = document.getElementById("consistencySearchInput");
  if (consistencySearch) consistencySearch.value = "";
  const writingGoalInput = document.getElementById("writingGoalInput");
  if (writingGoalInput) writingGoalInput.value = "";
  state.reverseAnalysisReportId = "";
  state.reverseAnalysisMarkdown = "";
  state.reverseAnalysisTitle = "";
  state.reverseAnalysisReports = [];
  state.reverseAnalysisJobId = null;
  state.reverseAnalysisPage = 0;
  state.reverseAnalysisTotal = 0;
  state.reverseAnalysisQuery = "";
  state.reverseAnalysisCompareOpen = false;
  state.reverseAnalysisCompareData = null;
  state.chapterDirty = false;
  state.outlineLevel = "L1";
  state.outlines = [];
  state.currentOutline = null;
  state.outlineDirty = false;
  state.blueprint = null;
  state.blueprintJobId = null;
  state.blueprintFailedJobId = null;
  state.blueprintEditing = false;
  state.blueprintNotice = "";
  state.draftStreaming = false;
  state.review = null;
  state.reviews = [];
  state.selectedReviewId = "";
  state.reviewLoading = false;
  state.fixStreaming = false;
  state.generationStopping = false;
  state.facts = [];
  state.factLoading = false;
  state.continuityOverview = null;
  state.overviewOpen = false;
  stopBlueprintPolling();
  flushEditorRecovery();
  resetEditorRecoverySession();
  resetManuscriptPreview();
  resetBatchRecapUI();
  resetFactBatchUI();

  if (!state.currentProject) return;

  $("emptyState").classList.add("hidden");
  $("chapterWorkspace").classList.remove("hidden");
  updateProjectHeader();

  switchTab("overview");
  updateOutlineLevelUI();
  resetOutlinePanel();
  resetChapterPanel();
  $("continuityPanel").classList.add("hidden");
  $("continuityOverviewBtn").textContent = "状态/伏笔总览";

  await Promise.all([loadOutlines(), loadChapters(), loadProjectOverview()]);
}

function resetChapterPanel() {
  resetEditorRecoverySession();
  state.contentSearchResults = [];
  state.contentSearching = false;
  state.contentSearchMeta = null;
  state.contentSearchQuery = "";
  state.contentSearchSemantic = false;
  state.contentSearchSeq += 1;
  $("contentSearchInput").value = "";
  $("contentSearchScope").value = "current";
  $("contentSearchSemantic").checked = false;
  $("contentSearchSubmit").disabled = false;
  $("contentSearchSubmit").textContent = "搜索";
  setContentSearchPanelActive(false);
  updateContentSearchModeUI();
  $("contentSearchResults").classList.add("hidden");
  $("contentSearchResults").innerHTML = "";
  $("chapterList").innerHTML = '<p class="empty">加载中…</p>';
  $("currentChapterTitle").textContent = "未选择章节";
  $("versionInfo").textContent = "";
  $("chapterEditor").value = "";
  $("chapterEditor").disabled = true;
  $("chapterEditor").readOnly = false;
  $("saveChapter").disabled = true;
  $("polishDraftBtn").disabled = true;
  $("toggleChapterLockBtn").disabled = true;
  $("toggleChapterLockBtn").textContent = "锁定章节";
  $("exportChapterBtn").disabled = true;
  $("saveStatus").textContent = "";
  resetVersionHistoryUI();
  resetRecapUI();
  resetBlueprintUI();
  resetReviewUI();
  resetFactUI();
}

async function loadChapters() {
  if (!state.currentProject) return;
  $("exportFactsBtn").disabled = false;
  state.chapters = await request(
    `/api/chapters/project/${state.currentProject.id}`
  );
  if (state.currentChapter) {
    const freshChapter = state.chapters.find(
      (chapter) => chapter.id === state.currentChapter.id
    );
    if (freshChapter) {
      state.currentChapter = freshChapter;
      if (!state.recapDirty) {
        $("chapterRecapInput").value = freshChapter.recap || "";
        $("toggleRecapBtn").textContent = freshChapter.recap
          ? "章节回顾 ✓"
          : "章节回顾";
      }
    }
  }
  renderChapters();
  if (state.currentChapter) renderChapterLock();
  if (!state.batchRecapRunning) {
    $("batchRecapBtn").disabled = false;
    $("batchRecapBtn").textContent = "批量生成回顾";
    $("batchRecapBtn").classList.remove("danger");
    $("batchRecapOverwrite").disabled = false;
    void resumeActiveBatchRecap();
  }
  if (!state.factBatchRunning) {
    $("batchExtractFactsBtn").disabled = false;
    $("batchExtractFactsBtn").textContent = "批量提取事实";
    $("batchExtractFactsBtn").classList.remove("danger");
    $("batchFactOverwrite").disabled = false;
    void resumeActiveFactBatch();
  }
}

function renderChapters() {
  const list = $("chapterList");
  if (!state.chapters.length) {
    list.innerHTML = '<p class="empty">还没有章节，可先生成章节规划，或手动新增。</p>';
    return;
  }

  list.innerHTML = state.chapters
    .map((chapter, index) => {
      const active = state.currentChapter?.id === chapter.id ? "active" : "";
      const previousChapter = index > 0 ? state.chapters[index - 1] : null;
      const mergeLocked = Boolean(chapter.locked || previousChapter?.locked);
      const mergeTitle = mergeLocked
        ? "源章节或目标章节已锁定，请先解锁后再合并"
        : "合并到上一章";
      const mergeAction = previousChapter
        ? `<span
             class="chapter-merge${mergeLocked ? " is-action-disabled" : ""}"
             role="button"
             tabindex="0"
             aria-disabled="${mergeLocked}"
             data-merge-source-id="${chapter.id}"
             data-merge-target-id="${previousChapter.id}"
             title="${mergeTitle}"
           >合并</span>`
        : "";
      const deleteTitle = chapter.locked ? "章节已锁定，请先解锁后再删除" : "删除章节";
      return `
        <button class="chapter-item ${active}" data-chapter-id="${chapter.id}">
          <span class="chapter-title-row">
            <span class="item-title">第 ${chapter.chapter_no} 章 · ${escapeHtml(chapter.title || "未命名")}</span>
            <span class="chapter-actions">
              <span
                class="chapter-rename"
                role="button"
                tabindex="0"
                data-rename-chapter-id="${chapter.id}"
                title="重命名章节"
              >改名</span>
              ${mergeAction}
              <span
                class="chapter-delete${chapter.locked ? " is-action-disabled" : ""}"
                role="button"
                tabindex="0"
                aria-disabled="${Boolean(chapter.locked)}"
                data-delete-chapter-id="${chapter.id}"
                title="${deleteTitle}"
              >删除</span>
            </span>
          </span>
          <span class="item-meta">${chapter.word_count || 0} 字 · ${escapeHtml(chapter.status)}${chapter.locked ? " · 已锁定" : ""}</span>
        </button>
      `;
    })
    .join("");

  list.querySelectorAll("[data-chapter-id]").forEach((button) => {
    button.addEventListener("click", (event) => {
      if (event.target.closest("[data-delete-chapter-id],[data-merge-source-id],[data-rename-chapter-id]")) return;
      selectChapter(button.dataset.chapterId);
    });
  });

  list.querySelectorAll("[data-delete-chapter-id]").forEach((deleteButton) => {
    const handleDelete = (event) => {
      event.preventDefault();
      event.stopPropagation();
      deleteChapter(deleteButton.dataset.deleteChapterId);
    };
    deleteButton.addEventListener("click", handleDelete);
    deleteButton.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") handleDelete(event);
    });
  });

  list.querySelectorAll("[data-merge-source-id]").forEach((mergeButton) => {
    const handleMerge = (event) => {
      event.preventDefault();
      event.stopPropagation();
      mergeChapterIntoPrevious(
        mergeButton.dataset.mergeSourceId,
        mergeButton.dataset.mergeTargetId
      );
    };
    mergeButton.addEventListener("click", handleMerge);
    mergeButton.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") handleMerge(event);
    });
  });

  list.querySelectorAll("[data-rename-chapter-id]").forEach((renameButton) => {
    const handleRename = (event) => {
      event.preventDefault();
      event.stopPropagation();
      renameChapter(renameButton.dataset.renameChapterId);
    };
    renameButton.addEventListener("click", handleRename);
    renameButton.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") handleRename(event);
    });
  });
}

function resetRecapUI() {
  state.recapDirty = false;
  state.recapSaving = false;
  state.recapGenerating = false;
  $("toggleRecapBtn").disabled = true;
  $("toggleRecapBtn").textContent = "章节回顾";
  $("chapterRecapPanel").classList.add("hidden");
  $("chapterRecapInput").value = "";
  $("chapterRecapInput").disabled = true;
  $("generateRecapBtn").disabled = true;
  $("generateRecapBtn").textContent = "AI 生成草稿";
  $("saveRecapBtn").disabled = true;
  setInlineStatus("recapSaveStatus", "");
}

function populateRecapUI(chapter) {
  state.recapDirty = false;
  state.recapSaving = false;
  state.recapGenerating = false;
  $("toggleRecapBtn").disabled = !chapter;
  $("toggleRecapBtn").textContent = chapter?.recap ? "章节回顾 ✓" : "章节回顾";
  $("chapterRecapPanel").classList.add("hidden");
  $("chapterRecapInput").value = chapter?.recap || "";
  $("chapterRecapInput").disabled = !chapter;
  $("generateRecapBtn").disabled = !chapter;
  $("generateRecapBtn").textContent = "AI 生成草稿";
  $("saveRecapBtn").disabled = !chapter;
  setInlineStatus("recapSaveStatus", "");
}

function toggleRecapPanel() {
  if (!state.currentChapter) return;
  const panel = $("chapterRecapPanel");
  const willOpen = panel.classList.contains("hidden");
  panel.classList.toggle("hidden", !willOpen);
  if (willOpen) $("chapterRecapInput").focus();
}

async function saveChapterRecap() {
  if (!state.currentChapter || state.recapSaving) return;
  const recap = $("chapterRecapInput").value;
  state.recapSaving = true;
  $("saveRecapBtn").disabled = true;
  $("generateRecapBtn").disabled = true;
  setInlineStatus("recapSaveStatus", "保存中…");

  try {
    const updated = await request(`/api/chapters/${state.currentChapter.id}`, {
      method: "PATCH",
      body: JSON.stringify({ recap }),
    });
    state.currentChapter.recap = updated.recap;
    const listChapter = state.chapters.find((item) => item.id === updated.id);
    if (listChapter) listChapter.recap = updated.recap;
    state.recapDirty = false;
    $("toggleRecapBtn").textContent = updated.recap ? "章节回顾 ✓" : "章节回顾";
    setInlineStatus("recapSaveStatus", "已保存，将用于后续章节上下文", "success");
  } catch (error) {
    setInlineStatus("recapSaveStatus", error.message, "error");
  } finally {
    state.recapSaving = false;
    $("saveRecapBtn").disabled = false;
    $("generateRecapBtn").disabled = false;
  }
}

async function generateChapterRecap() {
  if (!state.currentChapter || state.recapGenerating || state.recapSaving) return;

  const currentDraft = $("chapterRecapInput").value.trim();
  if (
    currentDraft &&
    !window.confirm("AI 草稿会替换当前输入框中的内容；生成后仍需手动保存。确定继续吗？")
  ) {
    return;
  }

  state.recapGenerating = true;
  $("generateRecapBtn").disabled = true;
  $("saveRecapBtn").disabled = true;
  $("generateRecapBtn").textContent = "生成中…";
  setInlineStatus("recapSaveStatus", "正在根据最新正文生成回顾草稿…");

  try {
    const data = await request(
      `/api/chapters/${state.currentChapter.id}/recap/generate`,
      { method: "POST" }
    );
    $("chapterRecapInput").value = data.recap || "";
    state.recapDirty = true;
    $("chapterRecapPanel").classList.remove("hidden");
    setInlineStatus("recapSaveStatus", "草稿已生成，可编辑后点击保存回顾", "success");
  } catch (error) {
    setInlineStatus("recapSaveStatus", error.message, "error");
  } finally {
    state.recapGenerating = false;
    $("generateRecapBtn").disabled = false;
    $("saveRecapBtn").disabled = false;
    $("generateRecapBtn").textContent = "AI 生成草稿";
  }
}

function setBatchRecapProgress(text, type = "", failures = []) {
  const panel = $("batchRecapProgress");
  panel.className = `batch-recap-progress${type ? ` ${type}` : ""}`;

  const recentFailures = failures.slice(-5);
  if (!recentFailures.length) {
    panel.textContent = text;
    return;
  }

  panel.textContent =
    `${text}\n失败明细（最近 ${recentFailures.length} 条）：\n` +
    recentFailures.map((item) => `- ${item}`).join("\n");
}

function closeBatchRecapEventSource() {
  if (batchRecapEventSource) {
    batchRecapEventSource.close();
    batchRecapEventSource = null;
  }
}

function resetBatchRecapUI() {
  closeBatchRecapEventSource();
  state.batchRecapRunning = false;
  state.batchRecapJobId = null;

  const button = $("batchRecapBtn");
  button.disabled = !state.currentProject;
  button.textContent = "批量生成回顾";
  button.classList.remove("danger");

  const overwrite = $("batchRecapOverwrite");
  overwrite.disabled = !state.currentProject;
  overwrite.checked = false;

  const panel = $("batchRecapProgress");
  panel.className = "batch-recap-progress hidden";
  panel.textContent = "";
  $("retryBatchRecapBtn").classList.add("hidden");
}

function setBatchRecapRunningUI(jobId) {
  state.batchRecapRunning = true;
  state.batchRecapJobId = jobId;

  const button = $("batchRecapBtn");
  button.disabled = false;
  button.textContent = "停止生成";
  button.classList.add("danger");
  $("batchRecapOverwrite").disabled = true;
  $("retryBatchRecapBtn").classList.add("hidden");
}

function setBatchRecapIdleUI() {
  state.batchRecapRunning = false;
  state.batchRecapJobId = null;

  const button = $("batchRecapBtn");
  button.disabled = !state.currentProject;
  button.textContent = "批量生成回顾";
  button.classList.remove("danger");
  $("batchRecapOverwrite").disabled = !state.currentProject;
}

function attachBatchRecapJob(jobId) {
  if (!jobId) return;
  if (state.batchRecapJobId === jobId && batchRecapEventSource) return;

  closeBatchRecapEventSource();
  setBatchRecapRunningUI(jobId);

  const projectId = state.currentProject?.id;
  const failureMessages = [];
  let total = 0;
  let processed = 0;
  let generated = 0;
  let failed = 0;
  let receivedDone = false;

  setBatchRecapProgress("正在连接批量回顾任务…");

  const eventSource = new EventSource(`/api/jobs/${jobId}/events`);
  batchRecapEventSource = eventSource;

  const handleEvent = (eventName, data) => {
    if (eventName === "start") {
      total = data.total || 0;
      const skipText = data.overwrite
        ? `空正文跳过 ${data.skipped_empty || 0} 章。`
        : `跳过已有回顾 ${data.skipped_existing || 0} 章、无正文 ${data.skipped_empty || 0} 章。`;
      setBatchRecapProgress(`开始处理 ${total} 章；${skipText}`);
      if (total === 0) {
        setBatchRecapProgress("没有需要生成回顾的章节。", "success");
      }
    }

    if (eventName === "progress") {
      const chapterLabel = `第 ${data.chapter_no} 章《${data.title || "未命名"}》`;
      if (data.status === "running") {
        setBatchRecapProgress(
          `正在生成 ${data.index}/${data.total}：${chapterLabel}`,
          "",
          failureMessages
        );
      } else if (data.status === "succeeded") {
        processed += 1;
        generated += 1;
        setBatchRecapProgress(
          `进度 ${processed}/${total} · 已生成 ${generated} 章，失败 ${failed} 章。最新完成：${chapterLabel}`,
          "",
          failureMessages
        );
      } else if (data.status === "failed") {
        processed += 1;
        failed += 1;
        failureMessages.push(`${chapterLabel}：${data.error || "未知错误"}`);
        setBatchRecapProgress(
          `进度 ${processed}/${total} · 已生成 ${generated} 章，失败 ${failed} 章。`,
          "error",
          failureMessages
        );
      }
    }

    if (eventName === "done") {
      receivedDone = true;
      const skipText = data.overwrite
        ? `空正文跳过 ${data.skipped_empty || 0} 章。`
        : `跳过已有回顾 ${data.skipped_existing || 0} 章、无正文 ${data.skipped_empty || 0} 章。`;
      const prefix = data.cancelled ? "任务已停止：" : "批量生成完成：";
      const text =
        `${prefix}成功 ${data.generated || 0} 章，失败 ${data.failed || 0} 章；${skipText}` +
        (data.fatal_error ? `\n致命错误：${data.fatal_error}` : "");
      const type = data.fatal_error || data.failed ? "error" : data.cancelled ? "warning" : "success";

      setBatchRecapProgress(text, type, failureMessages);
      const hasUnfinished =
        (data.failed || 0) > 0 ||
        (Boolean(data.cancelled) &&
          (data.generated || 0) + (data.failed || 0) < (data.total || 0));
      $("retryBatchRecapBtn").classList.toggle("hidden", !hasUnfinished);
      closeBatchRecapEventSource();
      setBatchRecapIdleUI();

      if (state.currentProject?.id === projectId) {
        loadChapters().catch(() => {});
      }
    }
  };

  for (const eventName of ["start", "progress", "done"]) {
    eventSource.addEventListener(eventName, (event) => {
      try {
        handleEvent(eventName, JSON.parse(event.data));
      } catch {
        // 忽略不完整事件
      }
    });
  }

  eventSource.addEventListener("end", (event) => {
    if (receivedDone) return;

    let data = {};
    try {
      data = JSON.parse(event.data);
    } catch {
      // 使用默认中断提示
    }

    const message =
      data.status === "cancelled"
        ? "批量回顾任务已停止。"
        : data.error_message || "批量回顾任务已中断，可重新发起未完成章节。";
    setBatchRecapProgress(message, data.status === "cancelled" ? "warning" : "error");
    $("retryBatchRecapBtn").classList.remove("hidden");
    closeBatchRecapEventSource();
    setBatchRecapIdleUI();
    if (state.currentProject?.id === projectId) {
      loadChapters().catch(() => {});
    }
  });

  eventSource.onerror = () => {
    if (eventSource.readyState === EventSource.CLOSED) return;
    setBatchRecapProgress("连接中断，浏览器正在自动重连并回放进度…", "warning", failureMessages);
  };
}

async function resumeActiveBatchRecap() {
  if (state.batchRecapRunning || !state.currentProject) return;

  try {
    for (const status of ["running", "queued"]) {
      const jobs = await request(
        `/api/jobs?project_id=${state.currentProject.id}` +
          `&job_type=chapter_recap_batch&status=${status}&limit=1`
      );
      if (jobs.length) {
        attachBatchRecapJob(jobs[0].id);
        return;
      }
    }
  } catch {
    // 恢复失败不阻塞章节列表
  }
}

async function cancelBatchRecap() {
  if (!state.batchRecapJobId) return;
  const button = $("batchRecapBtn");
  button.disabled = true;
  button.textContent = "正在停止…";

  try {
    await request(`/api/jobs/${state.batchRecapJobId}/cancel`, { method: "POST" });
  } catch (error) {
    window.alert(error.message || "停止任务失败");
    button.disabled = false;
    button.textContent = "停止生成";
  }
}

async function batchGenerateRecaps() {
  if (state.batchRecapRunning) {
    await cancelBatchRecap();
    return;
  }

  if (!state.currentProject) {
    window.alert("请先选择项目。");
    return;
  }

  const overwrite = $("batchRecapOverwrite").checked;
  const confirmed = overwrite
    ? window.confirm(
        "将按章节顺序重新生成最多 50 章回顾，并直接覆盖这些章节已保存的回顾。\n\n" +
          "任务会在后台执行，单章失败会跳过，空正文章节会跳过。确定开始吗？"
      )
    : window.confirm(
        "将按章节顺序，为有正文且尚无回顾的章节调用模型生成并自动保存回顾。\n\n" +
          "任务会在后台执行，最多处理 50 章；已有回顾默认不覆盖。确定开始吗？"
      );

  if (!confirmed) return;

  try {
    const params = new URLSearchParams({
      overwrite: String(overwrite),
      limit: "50",
    });
    const job = await request(
      `/api/chapters/project/${state.currentProject.id}/recaps/batch?${params}`,
      { method: "POST" }
    );
    attachBatchRecapJob(job.id);
  } catch (error) {
    if (String(error.message || "").includes("已有正在执行")) {
      await resumeActiveBatchRecap();
    } else {
      window.alert(error.message || "创建批量任务失败");
    }
  }
}

function setFactBatchProgress(text, type = "") {
  const panel = $("factBatchProgress");
  panel.className = `batch-recap-progress${type ? ` ${type}` : ""}`;
  panel.textContent = text;
}

function setFactBatchRetryVisible(visible) {
  $("retryFactBatchBtn").classList.toggle("hidden", !visible);
}

function closeFactBatchEventSource() {
  if (factBatchEventSource) {
    factBatchEventSource.close();
    factBatchEventSource = null;
  }
}

function resetFactBatchUI() {
  closeFactBatchEventSource();
  state.factBatchRunning = false;
  state.factBatchJobId = null;

  const button = $("batchExtractFactsBtn");
  button.disabled = !state.currentProject;
  button.textContent = "批量提取事实";
  button.classList.remove("danger");
  $("batchFactOverwrite").disabled = !state.currentProject;

  const panel = $("factBatchProgress");
  panel.className = "batch-recap-progress hidden";
  panel.textContent = "";
  setFactBatchRetryVisible(false);
}

function setFactBatchRunningUI(jobId) {
  state.factBatchRunning = true;
  state.factBatchJobId = jobId;
  const button = $("batchExtractFactsBtn");
  button.disabled = false;
  button.textContent = "停止提取";
  button.classList.add("danger");
  $("batchFactOverwrite").disabled = true;
  setFactBatchRetryVisible(false);
}

function setFactBatchIdleUI() {
  state.factBatchRunning = false;
  state.factBatchJobId = null;
  const button = $("batchExtractFactsBtn");
  button.disabled = !state.currentProject;
  button.textContent = "批量提取事实";
  button.classList.remove("danger");
  $("batchFactOverwrite").disabled = !state.currentProject;
}

function attachFactBatchJob(jobId) {
  if (!jobId) return;
  if (state.factBatchJobId === jobId && factBatchEventSource) return;

  closeFactBatchEventSource();
  setFactBatchRunningUI(jobId);

  const projectId = state.currentProject?.id;
  const failures = [];
  let total = 0;
  let processed = 0;
  let succeeded = 0;
  let failed = 0;
  let createdFacts = 0;
  let receivedDone = false;

  setFactBatchProgress("正在连接批量事实提取任务…");
  const eventSource = new EventSource(`/api/jobs/${jobId}/events`);
  factBatchEventSource = eventSource;

  const handleEvent = (eventName, data) => {
    if (eventName === "start") {
      setFactBatchRetryVisible(false);
      total = data.total || 0;
      const skipText = data.overwrite
        ? `空正文跳过 ${data.skipped_empty || 0} 章。`
        : `跳过已提取 ${data.skipped_existing || 0} 章、无正文 ${data.skipped_empty || 0} 章。`;
      setFactBatchProgress(`开始处理 ${total} 章；${skipText}`);
    }

    if (eventName === "progress") {
      const label = `第 ${data.chapter_no} 章《${data.title || "未命名"}》`;
      if (data.status === "running") {
        setFactBatchProgress(`正在提取 ${data.index}/${data.total}：${label}`);
      } else if (data.status === "succeeded") {
        processed += 1;
        succeeded += 1;
        createdFacts += data.facts_created || 0;
        setFactBatchProgress(
          `进度 ${processed}/${total} · 成功 ${succeeded} 章 · 新增 ${createdFacts} 条事实，失败 ${failed} 章。`
        );
      } else if (data.status === "failed") {
        processed += 1;
        failed += 1;
        failures.push(`${label}：${data.error || "未知错误"}`);
        setFactBatchProgress(
          `进度 ${processed}/${total} · 成功 ${succeeded} 章，失败 ${failed} 章。`,
          "error"
        );
      }
    }

    if (eventName === "done") {
      receivedDone = true;
      const prefix = data.cancelled ? "任务已停止：" : "批量事实提取完成：";
      const text =
        `${prefix}成功 ${data.succeeded || 0} 章，新增 ${data.created_facts || 0} 条，` +
        `失败 ${data.failed || 0} 章；跳过已提取 ${data.skipped_existing || 0} 章、` +
        `空正文 ${data.skipped_empty || 0} 章。` +
        (failures.length ? `\n最近失败：\n${failures.slice(-5).join("\n")}` : "");
      const type = data.fatal_error || data.failed ? "error" : data.cancelled ? "warning" : "success";
      const processedCount = (data.succeeded || 0) + (data.failed || 0);
      const hasUnfinished = Boolean(
        data.fatal_error ||
          (data.failed || 0) > 0 ||
          (data.cancelled && processedCount < (data.total || 0))
      );
      setFactBatchProgress(text, type);
      closeFactBatchEventSource();
      setFactBatchIdleUI();
      setFactBatchRetryVisible(hasUnfinished);

      if (state.currentChapter && state.currentProject?.id === projectId) {
        loadFacts(state.currentChapter.id).catch(() => {});
        refreshOverviewIfOpen();
      }
    }
  };

  for (const eventName of ["start", "progress", "done"]) {
    eventSource.addEventListener(eventName, (event) => {
      try {
        handleEvent(eventName, JSON.parse(event.data));
      } catch {
        // 忽略不完整事件
      }
    });
  }

  eventSource.addEventListener("end", (event) => {
    if (receivedDone) return;
    let data = {};
    try {
      data = JSON.parse(event.data);
    } catch {
      // 使用默认中断提示
    }
    setFactBatchProgress(
      data.error_message || "批量事实提取任务已中断，可点击重试未完成章节。",
      "error"
    );
    closeFactBatchEventSource();
    setFactBatchIdleUI();
    setFactBatchRetryVisible(true);
  });

  eventSource.onerror = () => {
    if (eventSource.readyState === EventSource.CLOSED) return;
    setFactBatchProgress("连接中断，浏览器正在自动重连并回放进度…", "warning");
  };
}

async function resumeActiveFactBatch() {
  if (state.factBatchRunning || !state.currentProject) return;
  try {
    const jobs = await request(
      `/api/jobs?project_id=${state.currentProject.id}` +
        "&job_type=chapter_fact_batch&limit=1"
    );
    if (!jobs.length) return;

    const latestJob = jobs[0];
    if (["running", "queued", "failed", "cancelled"].includes(latestJob.status)) {
      attachFactBatchJob(latestJob.id);
    }
  } catch {
    // 恢复失败不阻塞页面
  }
}

async function cancelFactBatch() {
  if (!state.factBatchJobId) return;
  const button = $("batchExtractFactsBtn");
  button.disabled = true;
  button.textContent = "正在停止…";
  try {
    await request(`/api/jobs/${state.factBatchJobId}/cancel`, { method: "POST" });
  } catch (error) {
    window.alert(error.message || "停止任务失败");
    button.disabled = false;
    button.textContent = "停止提取";
  }
}

async function startFactBatch(overwrite, confirmMessage) {
  if (state.factBatchRunning) {
    await cancelFactBatch();
    return;
  }
  if (!state.currentProject) {
    window.alert("请先选择项目。");
    return;
  }
  if (confirmMessage && !window.confirm(confirmMessage)) return;

  try {
    const params = new URLSearchParams({
      overwrite: String(overwrite),
      limit: "100",
    });
    const job = await request(
      `/api/projects/${state.currentProject.id}/facts/extract-batch?${params}`,
      { method: "POST" }
    );
    attachFactBatchJob(job.id);
  } catch (error) {
    if (String(error.message || "").includes("已有正在执行")) {
      await resumeActiveFactBatch();
    } else {
      window.alert(error.message || "创建批量事实提取任务失败");
    }
  }
}

async function batchExtractFacts() {
  if (state.factBatchRunning) {
    await cancelFactBatch();
    return;
  }

  const overwrite = $("batchFactOverwrite").checked;
  const message = overwrite
    ? "将重新扫描有正文的章节并调用模型提取事实。\n\n已确认、已忽略和人工事实不会被覆盖，重复内容会自动去重；最多处理 100 章。确定开始吗？"
    : "将按章节顺序为尚未提取过 AI 事实的正文章节批量提取事实，最多处理 100 章。确定开始吗？";

  await startFactBatch(overwrite, message);
}

async function retryFailedFactBatch() {
  const message =
    "将按默认规则跳过已成功提取 AI 事实的章节，重新处理失败、停止时未完成以及尚未提取的章节。\n\n已确认、已忽略和人工事实不会被覆盖。确定重试吗？";
  await startFactBatch(false, message);
}

async function renameChapter(chapterId) {
  const chapter = state.chapters.find((item) => item.id === chapterId);
  if (!chapter) return;

  const nextTitle = window.prompt("请输入新的章节标题：", chapter.title || "");
  if (nextTitle === null) return;
  const title = nextTitle.trim();
  if (!title) {
    window.alert("章节标题不能为空。");
    return;
  }
  if (title === (chapter.title || "")) return;

  try {
    const updated = await request(`/api/chapters/${chapterId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    await loadChapters();
    if (state.currentChapter?.id === chapterId) {
      state.currentChapter.title = updated.title;
      $("currentChapterTitle").textContent =
        `第 ${updated.chapter_no} 章 · ${updated.title || "未命名"}`;
    }
  } catch (error) {
    window.alert(error.message);
  }
}

async function deleteChapter(chapterId) {
  const chapter = state.chapters.find((item) => item.id === chapterId);
  if (!chapter) return;
  if (chapter.locked) {
    window.alert("章节已锁定，请先解锁后再删除。");
    return;
  }

  const isCurrent = state.currentChapter?.id === chapterId;
  if (isCurrent && warnIfChapterGenerationActive()) return;
  if (
    isCurrent &&
    state.chapterDirty &&
    !window.confirm("当前章节有未保存修改，删除后这些修改将丢失。确定删除吗？")
  ) {
    return;
  }

  const title = `第 ${chapter.chapter_no} 章 · ${chapter.title || "未命名"}`;
  if (!window.confirm(
    `确定删除“${title}”吗？\n\n` +
    "该章节的正文版本、审稿记录和章节事实会一并删除，且无法恢复；" +
    "任务历史与模型调用记录会保留，但不再关联该章节。"
  )) {
    return;
  }

  try {
    await request(`/api/chapters/${chapterId}`, { method: "DELETE" });
  } catch (error) {
    window.alert(error.message);
    return;
  }

  clearEditorRecovery(chapterId);
  if (isCurrent) {
    state.currentChapter = null;
    state.chapterDirty = false;
    resetChapterPanel();
  }
  await loadChapters();
}

async function mergeChapterIntoPrevious(sourceId, targetId) {
  const source = state.chapters.find((item) => item.id === sourceId);
  const target = state.chapters.find((item) => item.id === targetId);
  if (!source || !target) return;

  if (source.locked || target.locked) {
    window.alert("合并源章节或目标章节已锁定，请先解锁后再合并。");
    return;
  }

  const involvesCurrent = [sourceId, targetId].includes(state.currentChapter?.id);
  if (involvesCurrent && warnIfChapterGenerationActive()) return;
  if (involvesCurrent && state.chapterDirty) {
    window.alert("当前章节有未保存修改，请先保存或撤销修改后再合并。");
    return;
  }

  if (!window.confirm(
    `确定把“第 ${source.chapter_no} 章 · ${source.title || "未命名"}”合并到` +
    `“第 ${target.chapter_no} 章 · ${target.title || "未命名"}”吗？\n\n` +
    "合并后会生成新的目标章节版本，源章节及其审稿记录将被删除；" +
    "源章节事实会迁移到目标章节，任务历史保留但解除关联。"
  )) {
    return;
  }

  try {
    await request(`/api/chapters/${sourceId}/merge-into/${targetId}`, {
      method: "POST",
    });
  } catch (error) {
    window.alert(error.message);
    return;
  }

  clearEditorRecovery(sourceId);
  clearEditorRecovery(targetId);
  state.chapterDirty = false;
  await loadChapters();
  await selectChapter(targetId);
}

function highlightSearchKeywords(text, keywords) {
  const source = text || "";
  const words = [];
  for (const raw of keywords || []) {
    const word = String(raw || "").trim();
    if (word && !words.some((item) => item.toLowerCase() === word.toLowerCase())) {
      words.push(word);
    }
  }
  if (!words.length) return escapeHtml(source);
  words.sort((a, b) => b.length - a.length);

  const lowerSource = source.toLowerCase();
  let result = "";
  let cursor = 0;
  while (cursor < source.length) {
    let bestPos = -1;
    let bestWord = "";
    for (const word of words) {
      const pos = lowerSource.indexOf(word.toLowerCase(), cursor);
      if (pos < 0) continue;
      if (bestPos < 0 || pos < bestPos || (pos === bestPos && word.length > bestWord.length)) {
        bestPos = pos;
        bestWord = word;
      }
    }
    if (bestPos < 0) {
      result += escapeHtml(source.slice(cursor));
      break;
    }
    result += escapeHtml(source.slice(cursor, bestPos));
    result += `<mark>${escapeHtml(source.slice(bestPos, bestPos + bestWord.length))}</mark>`;
    cursor = bestPos + bestWord.length;
  }
  return result;
}

function highlightSearchText(text, query) {
  return highlightSearchKeywords(text, [query]);
}

function formatSearchDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleString("zh-CN", { hour12: false });
}

function setContentSearchPanelActive(active) {
  const panel = $("writingPanel");
  if (panel) {
    panel.classList.toggle("is-search-active", Boolean(active));
  }
}

function clearContentSearch() {
  state.contentSearchSeq += 1;
  state.contentSearchResults = [];
  state.contentSearching = false;
  state.contentSearchMeta = null;
  state.contentSearchQuery = "";
  state.contentSearchSemantic = $("contentSearchSemantic").checked;
  $("contentSearchInput").value = "";
  $("contentSearchSubmit").disabled = false;
  $("contentSearchSemantic").disabled = false;
  $("contentSearchResults").classList.add("hidden");
  $("contentSearchResults").innerHTML = "";
  setContentSearchPanelActive(false);
  updateContentSearchModeUI();
}

function updateContentSearchModeUI() {
  const checkbox = $("contentSearchSemantic");
  if (!checkbox) return;
  const semantic = checkbox.checked;
  $("contentSearchInput").placeholder = semantic
    ? "用一句话描述想找的内容，AI 会理解并重排"
    : "搜索全书正文关键词";
  if (!state.contentSearching) {
    $("contentSearchSubmit").textContent = semantic ? "AI 搜索" : "搜索";
  }
}

function renderContentSearchMeta() {
  const meta = state.contentSearchMeta;
  if (!meta) return "";
  const applied = Boolean(meta.applied && !meta.fallback);
  const keywords = (meta.keywords || []).filter(Boolean);
  const cachedChip = meta.cached
    ? '<span class="search-cache-chip" title="正文和查询未变化，直接复用上次 AI 分析结果">缓存结果</span>'
    : "";
  const parts = [
    `<div class="search-semantic-summary${applied ? "" : " is-fallback"}">`,
    '<div class="search-semantic-head">',
    `<span class="search-semantic-badge">${applied ? "AI 语义" : "本地回退"}</span>`,
    '<span class="search-semantic-head-right">',
    `<span class="search-semantic-count">${
      applied
        ? `AI 筛选 ${meta.ranked_count || 0} 条 · 扩展召回 ${meta.expanded_count || 0} 条`
        : `本地命中 ${meta.local_total || 0} 条`
    }</span>`,
    cachedChip,
    "</span>",
    "</div>",
  ];
  if (meta.interpretation) {
    parts.push(
      `<p class="search-semantic-intent"><span>理解为</span>${escapeHtml(meta.interpretation)}</p>`
    );
  }
  if (keywords.length) {
    parts.push(
      `<div class="search-keyword-row"><span class="search-keyword-label">扩展词</span>${keywords
        .map((keyword) => `<span class="search-keyword-chip">${escapeHtml(keyword)}</span>`)
        .join("")}</div>`
    );
  }
  if (meta.notice) {
    parts.push(`<p class="search-semantic-notice">${escapeHtml(meta.notice)}</p>`);
  }
  parts.push("</div>");
  return parts.join("");
}

function bindContentSearchClear(panel) {
  panel.querySelector(".search-clear-btn")?.addEventListener("click", clearContentSearch);
}

function renderContentSearchResults(query) {
  const panel = $("contentSearchResults");
  if (state.contentSearching) {
    panel.innerHTML = state.contentSearchSemantic
      ? '<p class="hint">AI 正在理解查询并重排片段，通常需要几秒…</p>'
      : '<p class="hint">搜索中…</p>';
    panel.classList.remove("hidden");
    setContentSearchPanelActive(true);
    return;
  }

  const meta = state.contentSearchMeta;
  const resultCount = state.contentSearchResults.length;
  const toolbar = `<div class="search-results-toolbar"><span class="search-results-title">搜索结果 · ${resultCount} 条</span><button type="button" class="ghost search-clear-btn">清除搜索</button></div>`;
  if (!resultCount) {
    if (meta) {
      panel.innerHTML = `${toolbar}${renderContentSearchMeta()}<p class="hint">${
        meta.applied
          ? "AI 没有筛出相关片段，可以换个说法再试一次。"
          : "没有找到匹配片段，可以换个关键词再试一次。"
      }</p>`;
    } else {
      panel.innerHTML = `${toolbar}<p class="hint">没有找到包含“${escapeHtml(query)}”的正文。可以换个关键词，或勾选“AI 语义”用一句话描述想找的内容。</p>`;
    }
    panel.classList.remove("hidden");
    setContentSearchPanelActive(true);
    bindContentSearchClear(panel);
    return;
  }

  const semanticKeywords = meta?.applied ? meta.keywords || [] : [];
  const queryTerms = query.split(/\s+/).map((term) => term.trim()).filter(Boolean);
  const highlightWords = [...semanticKeywords, query, ...queryTerms];
  panel.innerHTML =
    toolbar +
    renderContentSearchMeta() +
    state.contentSearchResults
      .map((item) => {
        const dateText = formatSearchDate(item.created_at);
        const metaParts = [`v${item.version_no}`, item.version_kind_label, dateText];
        if (item.semantic_matched === "ranked") {
          metaParts.push("AI 语义重排", `相关度 ${item.semantic_score}`);
        } else if (item.semantic_matched === "expanded") {
          metaParts.push("AI 扩展词召回");
        } else {
          metaParts.push(`${item.match_count} 处命中`);
        }
        const metaText = metaParts.filter(Boolean).join(" · ");
        const reason = item.semantic_reason
          ? `<span class="search-result-reason">AI：${escapeHtml(item.semantic_reason)}</span>`
          : "";
        const expandedKeywords = item.semantic_keywords?.length
          ? `<span class="search-result-reason">命中扩展词：${escapeHtml(item.semantic_keywords.join("、"))}</span>`
          : "";
        return `
          <button class="search-result-item" data-chapter-id="${item.chapter_id}" type="button">
            <span class="search-result-title">第 ${item.chapter_no} 章 · ${escapeHtml(item.chapter_title)}</span>
            <span class="search-result-meta">${escapeHtml(metaText)}</span>
            ${reason}
            ${expandedKeywords}
            <span class="search-result-snippet">${highlightSearchKeywords(item.snippet, highlightWords)}</span>
          </button>
        `;
      })
      .join("");
  panel.classList.remove("hidden");
  setContentSearchPanelActive(true);
  bindContentSearchClear(panel);

  panel.querySelectorAll("[data-chapter-id]").forEach((button) => {
    button.addEventListener("click", () => selectChapter(button.dataset.chapterId));
  });
}

async function searchProjectContent(event) {
  event.preventDefault();
  if (!state.currentProject || state.contentSearching) return;

  const query = $("contentSearchInput").value.trim();
  if (!query) {
    clearContentSearch();
    return;
  }

  const scope = $("contentSearchScope").value || "current";
  const semantic = $("contentSearchSemantic").checked;
  const seq = ++state.contentSearchSeq;
  state.contentSearching = true;
  state.contentSearchSemantic = semantic;
  state.contentSearchQuery = query;
  state.contentSearchMeta = null;
  $("contentSearchSubmit").disabled = true;
  $("contentSearchSemantic").disabled = true;
  $("contentSearchSubmit").textContent = semantic ? "AI 搜索中…" : "搜索中…";
  renderContentSearchResults(query);

  try {
    const params = new URLSearchParams({ q: query, scope, limit: "30" });
    if (semantic) params.set("mode", "semantic");
    const data = await request(
      `/api/projects/${state.currentProject.id}/search?${params.toString()}`
    );
    if (seq !== state.contentSearchSeq) return;
    state.contentSearchResults = data.items || [];
    state.contentSearchMeta = data.semantic || null;
    state.contentSearching = false;
    $("contentSearchSubmit").disabled = false;
    $("contentSearchSemantic").disabled = false;
    updateContentSearchModeUI();
    renderContentSearchResults(query);
  } catch (error) {
    if (seq !== state.contentSearchSeq) return;
    state.contentSearching = false;
    state.contentSearchResults = [];
    state.contentSearchMeta = null;
    $("contentSearchSubmit").disabled = false;
    $("contentSearchSemantic").disabled = false;
    updateContentSearchModeUI();
    $("contentSearchResults").innerHTML =
      `<p class="hint">搜索失败：${escapeHtml(error.message)}</p>`;
    $("contentSearchResults").classList.remove("hidden");
    setContentSearchPanelActive(true);
  }
}

async function selectChapter(chapterId) {
  if (
    chapterId !== state.currentChapter?.id &&
    warnIfChapterGenerationActive()
  ) {
    return;
  }

  if (
    (state.chapterDirty || state.recapDirty) &&
    !window.confirm("当前章节有未保存修改；正文会保留在本机恢复区，切换后可重新恢复。确定继续吗？")
  ) {
    return;
  }

  flushEditorRecovery("switch-chapter");
  resetEditorRecoverySession();
  state.currentChapter = state.chapters.find((c) => c.id === chapterId) || null;
  state.chapterDirty = false;
  state.blueprint = null;
  state.blueprintJobId = null;
  state.blueprintFailedJobId = null;
  state.blueprintEditing = false;
  state.blueprintNotice = "";
  state.draftStreaming = false;
  state.review = null;
  state.reviews = [];
  state.selectedReviewId = "";
  state.reviewLoading = false;
  state.fixStreaming = false;
  state.generationStopping = false;
  state.facts = [];
  state.factLoading = false;
  stopBlueprintPolling();
  if (!state.currentChapter) return;

  $("currentChapterTitle").textContent =
    `第 ${state.currentChapter.chapter_no} 章 · ${state.currentChapter.title || "未命名"}`;
  populateRecapUI(state.currentChapter);
  $("chapterEditor").disabled = true;
  $("chapterEditor").readOnly = false;
  $("chapterEditor").value = "加载中…";
  $("saveChapter").disabled = true;
  $("toggleChapterLockBtn").disabled = true;
  $("exportChapterBtn").disabled = true;
  $("saveStatus").textContent = "";
  resetVersionHistoryUI();
  resetBlueprintUI();
  resetReviewUI();
  resetFactUI();

  const [content] = await Promise.all([
    request(`/api/chapters/${chapterId}/content`),
    loadBlueprint(chapterId),
    loadReviews(chapterId),
    loadFacts(chapterId),
  ]);
  $("chapterEditor").value = content.content_md || "";
  $("chapterEditor").disabled = false;
  renderChapterLock();
  offerEditorRecovery(chapterId, content.content_md || "");
  $("versionInfo").textContent = content.version_no
    ? `正文版本 v${content.version_no} · ${content.word_count} 字`
    : "尚无正文版本";
  renderReview();
  refreshOverviewIfOpen();
  loadReviewConfig();
  void resumeActiveChapterGeneration(chapterId);
}

async function createChapter(event) {
  event.preventDefault();
  if (!state.currentProject) return;

  const title = $("chapterTitle").value.trim();
  const chapter = await request(
    `/api/chapters/project/${state.currentProject.id}`,
    {
      method: "POST",
      body: JSON.stringify({ title: title || null }),
    }
  );

  $("chapterTitle").value = "";
  await loadChapters();
  await selectChapter(chapter.id);
}

function renderChapterLock() {
  const button = $("toggleChapterLockBtn");
  const editor = $("chapterEditor");
  if (!state.currentChapter) {
    button.disabled = true;
    button.textContent = "锁定章节";
    editor.readOnly = false;
    return;
  }

  const locked = Boolean(state.currentChapter.locked);
  button.disabled = false;
  button.textContent = locked ? "解锁章节" : "锁定章节";
  editor.readOnly = locked;
  $("toggleVersionsBtn").disabled = false;
  $("exportChapterBtn").disabled = false;
  $("saveChapter").disabled =
    locked ||
    editor.disabled ||
    state.draftStreaming ||
    state.fixStreaming;
  if (typeof updatePolishButton === "function") updatePolishButton();
}

const VERSION_KIND_LABELS = {
  manual_save: "手动保存",
  ai_generated: "AI 正文",
  ai_fixed: "AI 修复",
  ai_polished: "AI 润色",
};

function resetVersionCompareUI() {
  state.versionHistory = [];
  state.versionCompareLeftId = "";
  state.versionCompareRightId = "";
  state.versionCompareResult = null;
  state.versionCompareExpanded = [];
  state.versionCompareLoading = false;
  state.versionCompareMode = "unified";
  syncVersionCompareModeButtons();
  const panel = $("versionComparePanel");
  const leftSelect = $("versionCompareLeft");
  const rightSelect = $("versionCompareRight");
  const summary = $("versionCompareSummary");
  const view = $("versionCompareView");
  if (panel) panel.classList.add("hidden");
  if (leftSelect) leftSelect.innerHTML = "";
  if (rightSelect) rightSelect.innerHTML = "";
  if (summary) {
    summary.className = "version-compare-summary hidden";
    summary.innerHTML = "";
  }
  if (view) {
    view.classList.add("hidden");
    view.innerHTML = "";
  }
}

function clearVersionCompareOutput() {
  state.versionCompareResult = null;
  state.versionCompareExpanded = [];
  const summary = $("versionCompareSummary");
  const view = $("versionCompareView");
  summary.className = "version-compare-summary hidden";
  summary.innerHTML = "";
  view.classList.add("hidden");
  view.innerHTML = "";
}

function resetVersionHistoryUI() {
  $("toggleVersionsBtn").disabled = true;
  $("toggleVersionsBtn").textContent = "历史版本";
  $("versionHistoryPanel").classList.add("hidden");
  $("versionHistoryList").innerHTML = "";
  resetVersionCompareUI();
}

async function toggleVersionHistoryPanel() {
  if (!state.currentChapter) return;
  const panel = $("versionHistoryPanel");
  const willOpen = panel.classList.contains("hidden");
  panel.classList.toggle("hidden", !willOpen);
  if (willOpen) await loadVersionHistory();
}

function setupVersionCompare(versions, chapter) {
  resetVersionCompareUI();
  state.versionHistory = versions;
  if (versions.length < 2) return;

  const panel = $("versionComparePanel");
  const leftSelect = $("versionCompareLeft");
  const rightSelect = $("versionCompareRight");
  const optionsHtml = versions
    .map((version) => {
      const kindLabel = VERSION_KIND_LABELS[version.kind] || version.kind;
      const current = version.id === chapter.current_version_id ? " · 当前" : "";
      const text = `v${version.version_no} · ${version.label || "未命名版本"} · ${kindLabel}${current}`;
      return `<option value="${escapeHtml(version.id)}">${escapeHtml(text)}</option>`;
    })
    .join("");
  leftSelect.innerHTML = optionsHtml;
  rightSelect.innerHTML = optionsHtml;

  const defaultRight =
    versions.find((version) => version.id === chapter.current_version_id) || versions[0];
  const defaultLeft =
    versions.find(
      (version) => version.id !== defaultRight.id && version.version_no < defaultRight.version_no
    ) || versions.find((version) => version.id !== defaultRight.id);
  if (!defaultLeft) return;

  state.versionCompareLeftId = defaultLeft.id;
  state.versionCompareRightId = defaultRight.id;
  leftSelect.value = defaultLeft.id;
  rightSelect.value = defaultRight.id;
  panel.classList.remove("hidden");
}

function handleVersionCompareSelectionChange() {
  state.versionCompareLeftId = $("versionCompareLeft").value;
  state.versionCompareRightId = $("versionCompareRight").value;
  clearVersionCompareOutput();
  const summary = $("versionCompareSummary");
  if (!state.versionCompareLeftId || !state.versionCompareRightId) return;
  if (state.versionCompareLeftId === state.versionCompareRightId) {
    summary.className = "version-compare-summary";
    summary.innerHTML =
      '<span class="version-compare-message">左右选到了同一个版本，请换成两个不同版本再对比。</span>';
    summary.classList.remove("hidden");
    return;
  }
  const left = state.versionHistory.find((version) => version.id === state.versionCompareLeftId);
  const right = state.versionHistory.find((version) => version.id === state.versionCompareRightId);
  if (left && right) {
    summary.className = "version-compare-summary";
    summary.innerHTML = `<span class="version-compare-message">已选择 v${left.version_no} → v${right.version_no}，点击“对比差异”查看改动。</span>`;
    summary.classList.remove("hidden");
  }
}

async function swapVersionCompare() {
  if (state.versionCompareLoading) return;
  const leftSelect = $("versionCompareLeft");
  const rightSelect = $("versionCompareRight");
  if (!leftSelect.value || !rightSelect.value) return;
  const hadResult = Boolean(state.versionCompareResult);
  const oldLeft = leftSelect.value;
  leftSelect.value = rightSelect.value;
  rightSelect.value = oldLeft;
  state.versionCompareLeftId = leftSelect.value;
  state.versionCompareRightId = rightSelect.value;
  if (hadResult) {
    await compareChapterVersions();
  } else {
    handleVersionCompareSelectionChange();
  }
}

async function compareChapterVersions() {
  const chapter = state.currentChapter;
  if (!chapter || state.versionCompareLoading) return;
  const chapterId = chapter.id;
  const leftId = $("versionCompareLeft").value;
  const rightId = $("versionCompareRight").value;
  state.versionCompareLeftId = leftId;
  state.versionCompareRightId = rightId;
  if (!leftId || !rightId) return;
  if (leftId === rightId) {
    handleVersionCompareSelectionChange();
    return;
  }

  const button = $("compareVersionsBtn");
  const summary = $("versionCompareSummary");
  const view = $("versionCompareView");
  state.versionCompareLoading = true;
  button.disabled = true;
  button.textContent = "对比中…";
  clearVersionCompareOutput();
  try {
    const params = new URLSearchParams({
      left_version_id: leftId,
      right_version_id: rightId,
    });
    const result = await request(
      `/api/chapters/${chapterId}/versions/compare?${params.toString()}`
    );
    if (state.currentChapter?.id !== chapterId) return;
    if ($("versionHistoryPanel").classList.contains("hidden")) return;
    if ($("versionCompareLeft").value !== leftId || $("versionCompareRight").value !== rightId) {
      return;
    }
    state.versionCompareResult = result;
    state.versionCompareExpanded = [];
    renderVersionCompareSummary(result);
    renderVersionCompareView(result);
  } catch (error) {
    if (state.currentChapter?.id !== chapterId) return;
    if ($("versionHistoryPanel").classList.contains("hidden")) return;
    if ($("versionCompareLeft").value !== leftId || $("versionCompareRight").value !== rightId) {
      return;
    }
    state.versionCompareResult = null;
    view.classList.add("hidden");
    view.innerHTML = "";
    summary.className = "version-compare-summary is-error";
    summary.innerHTML = `<span class="version-compare-message">${escapeHtml(error.message || "对比失败，请稍后再试。")}</span>`;
    summary.classList.remove("hidden");
  } finally {
    state.versionCompareLoading = false;
    button.disabled = false;
    button.textContent = "对比差异";
  }
}

function renderVersionCompareSummary(result) {
  const summary = $("versionCompareSummary");
  const stats = result.stats;
  const leftWords = Number(result.left.word_count || 0).toLocaleString("zh-CN");
  const rightWords = Number(result.right.word_count || 0).toLocaleString("zh-CN");
  summary.className = "version-compare-summary";
  if (!stats.has_changes) {
    summary.innerHTML = `
      <div class="version-compare-headline">
        <span class="version-compare-route">v${result.left.version_no} → v${result.right.version_no}</span>
        <span class="compare-chip compare-chip-same">两版正文一致</span>
      </div>
      <div class="version-compare-meta">字数没有变化：${leftWords} 字；可以继续核对其他版本。</div>
    `;
  } else {
    summary.innerHTML = `
      <div class="version-compare-headline">
        <span class="version-compare-route">v${result.left.version_no} → v${result.right.version_no}</span>
        <span class="compare-chip compare-chip-add">新增 ${Number(stats.added_chars || 0).toLocaleString("zh-CN")} 字</span>
        <span class="compare-chip compare-chip-del">删除 ${Number(stats.removed_chars || 0).toLocaleString("zh-CN")} 字</span>
        <span class="compare-chip compare-chip-same">相似度 ${Number(stats.similarity || 0).toFixed(1)}%</span>
      </div>
      <div class="version-compare-meta">
        左侧 v${result.left.version_no}：${escapeHtml(result.left.label || "未命名版本")} · ${leftWords} 字
        <span class="version-compare-arrow">→</span>
        右侧 v${result.right.version_no}：${escapeHtml(result.right.label || "未命名版本")} · ${rightWords} 字
      </div>
    `;
  }
  summary.classList.remove("hidden");
}

function renderDiffLine(prefix, text, cls) {
  const isEmpty = text === "";
  const content = isEmpty ? "&nbsp;" : escapeHtml(text);
  return `<div class="diff-line ${cls}"><span class="diff-prefix">${isEmpty ? "" : prefix}</span><span class="diff-text">${content}</span></div>`;
}

function renderEqualDiffLine(line) {
  const content = line === "" ? "&nbsp;" : escapeHtml(line);
  return `<div class="diff-line diff-context"><span class="diff-prefix"> </span><span class="diff-text">${content}</span></div>`;
}

function renderDiffSegmentsLine(prefix, segments, side) {
  const isOld = side === "old";
  const lineClass = isOld ? "diff-del" : "diff-add";
  const markOp = isOld ? "delete" : "insert";
  const markClass = isOld ? "diff-seg-del" : "diff-seg-add";
  let rendered = "";
  for (const segment of segments || []) {
    const text = segment.text || "";
    if (!text) continue;
    if (segment.op === markOp) {
      rendered += `<span class="${markClass}">${escapeHtml(text)}</span>`;
    } else {
      rendered += escapeHtml(text);
    }
  }
  const isEmpty = !rendered;
  if (isEmpty) rendered = "&nbsp;";
  return `<div class="diff-line ${lineClass}"><span class="diff-prefix">${isEmpty ? "" : prefix}</span><span class="diff-text">${rendered}</span></div>`;
}

function syncVersionCompareModeButtons() {
  const mode = state.versionCompareMode === "side" ? "side" : "unified";
  const unified = $("versionCompareModeUnified");
  const side = $("versionCompareModeSide");
  if (unified) unified.classList.toggle("is-active", mode === "unified");
  if (side) side.classList.toggle("is-active", mode === "side");
}

function setVersionCompareMode(mode) {
  const next = mode === "side" ? "side" : "unified";
  if (state.versionCompareMode === next) return;
  state.versionCompareMode = next;
  syncVersionCompareModeButtons();
  if (state.versionCompareResult) {
    const view = $("versionCompareView");
    const scrollTop = view.scrollTop;
    renderVersionCompareView(state.versionCompareResult);
    view.scrollTop = scrollTop;
  }
}

function renderVersionCompareView(result) {
  if (state.versionCompareMode === "side") {
    renderVersionCompareSideBySide(result);
    return;
  }
  const view = $("versionCompareView");
  const blocks = result.blocks || [];
  const hasVisibleChanges =
    result.stats.has_changes && blocks.some((block) => block.type !== "equal");
  if (!hasVisibleChanges) {
    view.innerHTML =
      '<div class="version-compare-empty">两个版本正文完全一致，没有需要核对的改动。</div>';
    view.classList.remove("hidden");
    return;
  }

  const expanded = new Set(state.versionCompareExpanded || []);
  const legend =
    '<div class="version-compare-legend"><span class="legend-del">红底为旧稿删改</span><span class="legend-add">绿底为新稿新增</span><span class="legend-context">灰字为未改动内容</span></div>';
  const html = blocks
    .map((block, index) => {
      if (block.type === "equal") {
        const lines = block.lines || [];
        if (!lines.length) return "";
        if (lines.length > 4) {
          if (expanded.has(index)) {
            return `<div class="diff-block diff-equal">${lines.map(renderEqualDiffLine).join("")}<button class="diff-expand-btn" type="button" data-diff-collapse="${index}">收起未修改内容</button></div>`;
          }
          const head = lines.slice(0, 2).map(renderEqualDiffLine).join("");
          const tail = lines.slice(-2).map(renderEqualDiffLine).join("");
          const hiddenCount = lines.length - 4;
          return `<div class="diff-block diff-equal">${head}<button class="diff-expand-btn" type="button" data-diff-expand="${index}">展开中间 ${hiddenCount} 行未修改内容</button>${tail}</div>`;
        }
        return `<div class="diff-block diff-equal">${lines.map(renderEqualDiffLine).join("")}</div>`;
      }
      if (block.type === "delete") {
        const lines = block.lines || [];
        if (!lines.length) return "";
        return `<div class="diff-block diff-delete">${lines.map((line) => renderDiffLine("−", line, "diff-del")).join("")}</div>`;
      }
      if (block.type === "insert") {
        const lines = block.lines || [];
        if (!lines.length) return "";
        return `<div class="diff-block diff-insert">${lines.map((line) => renderDiffLine("+", line, "diff-add")).join("")}</div>`;
      }
      if (block.type === "replace") {
        return `<div class="diff-block diff-replace">${renderDiffSegmentsLine("−", block.old_segments, "old")}${renderDiffSegmentsLine("+", block.new_segments, "new")}</div>`;
      }
      return "";
    })
    .join("");
  view.innerHTML = `${legend}${html}`;
  view.classList.remove("hidden");
}

function renderVersionCompareSideBySide(result) {
  const view = $("versionCompareView");
  const blocks = result.blocks || [];
  const rows = [];
  for (const block of blocks) {
    if (block.type === "equal") {
      for (const line of block.lines || []) {
        rows.push({ left: line, right: line, leftClass: "context", rightClass: "context" });
      }
    } else if (block.type === "delete") {
      for (const line of block.lines || []) {
        rows.push({ left: line, right: "", leftClass: "del", rightClass: "empty" });
      }
    } else if (block.type === "insert") {
      for (const line of block.lines || []) {
        rows.push({ left: "", right: line, leftClass: "empty", rightClass: "add" });
      }
    } else if (block.type === "replace") {
      const oldText = (block.old_segments || []).map((segment) => segment.text || "").join("");
      const newText = (block.new_segments || []).map((segment) => segment.text || "").join("");
      const oldLines = oldText.split("\n");
      const newLines = newText.split("\n");
      const count = Math.max(oldLines.length, newLines.length);
      for (let index = 0; index < count; index += 1) {
        const left = oldLines[index] ?? "";
        const right = newLines[index] ?? "";
        rows.push({
          left,
          right,
          leftClass: left ? "del" : "empty",
          rightClass: right ? "add" : "empty",
        });
      }
    }
  }
  if (!rows.length) {
    view.innerHTML =
      '<div class="version-compare-empty">两个版本正文完全一致，没有需要核对的改动。</div>';
    view.classList.remove("hidden");
    return;
  }
  const leftTitle = `v${result.left.version_no} · ${escapeHtml(result.left.label || "未命名版本")} · ${Number(result.left.word_count || 0).toLocaleString("zh-CN")} 字`;
  const rightTitle = `v${result.right.version_no} · ${escapeHtml(result.right.label || "未命名版本")} · ${Number(result.right.word_count || 0).toLocaleString("zh-CN")} 字`;
  const rowsHtml = rows
    .map((row, index) => `
      <div class="version-side-row">
        <div class="version-side-cell version-side-left is-${row.leftClass}">
          <span class="version-side-lineno">${index + 1}</span>
          <span class="version-side-text">${row.left === "" ? "&nbsp;" : escapeHtml(row.left)}</span>
        </div>
        <div class="version-side-cell version-side-right is-${row.rightClass}">
          <span class="version-side-lineno">${index + 1}</span>
          <span class="version-side-text">${row.right === "" ? "&nbsp;" : escapeHtml(row.right)}</span>
        </div>
      </div>`)
    .join("");
  view.innerHTML = `
    <div class="version-compare-legend">
      <span class="legend-del">左侧红底为旧稿删改</span>
      <span class="legend-add">右侧绿底为新稿新增</span>
      <span class="legend-context">灰底为未改动内容</span>
    </div>
    <div class="version-side-wrap">
      <div class="version-side-head">
        <div class="version-side-head-cell">${leftTitle}</div>
        <div class="version-side-head-cell">${rightTitle}</div>
      </div>
      <div class="version-side-grid">${rowsHtml}</div>
    </div>`;
  view.classList.remove("hidden");
}

function handleVersionCompareModeClick(event) {
  const button = event.target.closest("[data-version-compare-mode]");
  if (!button) return;
  setVersionCompareMode(button.dataset.versionCompareMode);
}

function handleVersionCompareViewClick(event) {
  const button = event.target.closest("[data-diff-expand], [data-diff-collapse]");
  if (!button || !state.versionCompareResult) return;
  const rawIndex = button.hasAttribute("data-diff-collapse")
    ? button.dataset.diffCollapse
    : button.dataset.diffExpand;
  const index = Number(rawIndex);
  if (!Number.isInteger(index)) return;
  const expanded = new Set(state.versionCompareExpanded || []);
  if (button.hasAttribute("data-diff-collapse")) {
    expanded.delete(index);
  } else {
    expanded.add(index);
  }
  state.versionCompareExpanded = Array.from(expanded);
  const view = $("versionCompareView");
  const scrollTop = view.scrollTop;
  renderVersionCompareView(state.versionCompareResult);
  view.scrollTop = scrollTop;
}

async function loadVersionHistory() {
  const chapter = state.currentChapter;
  if (!chapter) return;

  const chapterId = chapter.id;
  const list = $("versionHistoryList");
  list.innerHTML = '<p class="hint">加载中…</p>';
  resetVersionCompareUI();
  try {
    const versions = await request(`/api/chapters/${chapterId}/versions`);
    if (!state.currentChapter || state.currentChapter.id !== chapterId) return;
    const restorable = versions.filter(
      (version) =>
        ["manual_save", "ai_generated", "ai_fixed", "ai_polished"].includes(version.kind) &&
        (version.content_md || "").trim()
    );

    if (!restorable.length) {
      list.innerHTML = '<p class="hint">暂无可恢复的正文版本。</p>';
      return;
    }

    const busy = state.draftStreaming || state.fixStreaming;
    list.innerHTML = restorable
      .map((version) => {
        const isCurrent = version.id === chapter.current_version_id;
        const disabled = chapter.locked || busy || isCurrent;
        const detail = [
          VERSION_KIND_LABELS[version.kind] || version.kind,
          formatDateTime(version.created_at),
          `${(version.content_md || "").length.toLocaleString("zh-CN")} 字符`,
        ].join(" · ");
        const actionText = isCurrent
          ? "当前版本"
          : chapter.locked
            ? "已锁定"
            : "恢复为新版本";
        return `
          <div class="version-history-item">
            <div class="version-history-main">
              <div class="version-history-meta">
                <span class="version-history-title">v${version.version_no} · ${escapeHtml(version.label || "未命名版本")}</span>
                <span class="version-history-detail">${escapeHtml(detail)}</span>
              </div>
              <div class="version-history-actions">
                <button
                  class="ghost"
                  type="button"
                  data-preview-version-id="${version.id}"
                  data-preview-version-no="${version.version_no}"
                >预览</button>
                <button
                  class="secondary"
                  type="button"
                  data-restore-version-id="${version.id}"
                  data-restore-version-no="${version.version_no}"
                  ${disabled ? "disabled" : ""}
                >${actionText}</button>
              </div>
            </div>
            <pre class="version-preview hidden"></pre>
          </div>
        `;
      })
      .join("");
    setupVersionCompare(restorable, chapter);
  } catch (error) {
    if (!state.currentChapter || state.currentChapter.id !== chapterId) return;
    list.innerHTML = `<p class="hint">${escapeHtml(error.message)}</p>`;
  }
}

async function toggleVersionPreview(button) {
  const chapter = state.currentChapter;
  if (!chapter || !button.dataset.previewVersionId) return;

  const item = button.closest(".version-history-item");
  const preview = item?.querySelector(".version-preview");
  if (!preview) return;

  const willOpen = preview.classList.contains("hidden");
  if (!willOpen) {
    preview.classList.add("hidden");
    button.textContent = "预览";
    return;
  }

  if (!preview.dataset.loaded) {
    button.disabled = true;
    button.textContent = "加载中…";
    try {
      const version = await request(
        `/api/chapters/${chapter.id}/versions/${button.dataset.previewVersionId}`
      );
      preview.textContent = version.content_md || "该版本没有可预览的正文。";
      preview.dataset.loaded = "true";
    } catch (error) {
      preview.textContent = error.message;
    } finally {
      button.disabled = false;
      button.textContent = "收起";
    }
  } else {
    button.textContent = "收起";
  }

  preview.classList.remove("hidden");
}

async function restoreChapterVersion(versionId, versionNo) {
  const chapter = state.currentChapter;
  if (!chapter || !versionId) return;
  if (!ensureChapterWritable()) return;
  if (state.draftStreaming || state.fixStreaming) {
    window.alert("当前章节仍有生成任务，请等待结束或取消后再恢复版本。");
    return;
  }
  if (
    state.chapterDirty &&
    !window.confirm("当前编辑器有未保存修改，恢复旧版本会丢弃这些未保存内容。确定继续吗？")
  ) {
    return;
  }
  if (!window.confirm(`将把 v${versionNo} 的内容复制为一个新的手动保存版本，确定恢复吗？`)) {
    return;
  }

  try {
    const restored = await request(
      `/api/chapters/${chapter.id}/versions/${versionId}/restore`,
      { method: "POST" }
    );
    clearEditorRecovery(chapter.id);
    state.chapterDirty = false;
    await loadChapters();
    await selectChapter(chapter.id);
    $("versionHistoryPanel").classList.remove("hidden");
    await loadVersionHistory();
    setInlineStatus(
      "saveStatus",
      `已从 v${versionNo} 恢复并保存为 v${restored.version_no}`,
      "success"
    );
  } catch (error) {
    window.alert(error.message);
    await loadVersionHistory();
  }
}

function ensureChapterWritable() {
  if (state.currentChapter?.locked) {
    window.alert("章节已锁定，请先点击“解锁章节”后再修改或重新生成。");
    return false;
  }
  return true;
}

async function toggleChapterLock() {
  const chapter = state.currentChapter;
  if (!chapter) return;

  const nextLocked = !chapter.locked;
  if (
    nextLocked &&
    state.chapterDirty &&
    !window.confirm("当前有未保存修改。锁定后仍可查看和复制，但需解锁才能保存，确定锁定吗？")
  ) {
    return;
  }

  const button = $("toggleChapterLockBtn");
  button.disabled = true;
  try {
    const updated = await request(`/api/chapters/${chapter.id}/lock`, {
      method: "PUT",
      body: JSON.stringify({ locked: nextLocked }),
    });
    state.currentChapter = { ...chapter, ...updated };
    await loadChapters();
    renderChapterLock();
    renderBlueprint();
    updateReviewButtons();
    renderJobHistory();
    if (!$("versionHistoryPanel").classList.contains("hidden")) {
      await loadVersionHistory();
    }
    setInlineStatus(
      "saveStatus",
      nextLocked ? "章节已锁定，AI 生成和保存已禁用" : "章节已解锁",
      nextLocked ? "warning" : "success"
    );
  } catch (error) {
    window.alert(error.message);
    button.disabled = false;
  }
}

async function saveCurrentChapter() {
  if (!state.currentChapter || $("saveChapter").disabled) return;
  if (!ensureChapterWritable()) return;

  const content = $("chapterEditor").value;
  setInlineStatus("saveStatus", "保存中…");
  $("saveChapter").disabled = true;

  try {
    const version = await request(
      `/api/chapters/${state.currentChapter.id}/content`,
      {
        method: "PUT",
        body: JSON.stringify({ content_md: content, label: null }),
      }
    );

    state.chapterDirty = false;
    clearEditorRecovery(state.currentChapter.id);
    setInlineStatus("saveStatus", `已保存为 v${version.version_no}`, "success");
    $("versionInfo").textContent = `当前版本 v${version.version_no}`;
    await loadChapters();
  } catch (error) {
    setInlineStatus("saveStatus", error.message, "error");
  } finally {
    $("saveChapter").disabled = false;
  }
}

const BLUEPRINT_STATUS_TEXT = {
  empty: "未生成",
  generating: "生成中",
  draft: "待确认",
  approved: "已批准",
};

function stopBlueprintPolling() {
  if (blueprintPollTimer) {
    clearInterval(blueprintPollTimer);
    blueprintPollTimer = null;
  }
}

function resetBlueprintUI() {
  state.blueprint = null;
  state.blueprintJobId = null;
  state.blueprintFailedJobId = null;
  state.blueprintEditing = false;
  state.blueprintNotice = "";
  state.draftStreaming = false;
  state.review = null;
  state.reviews = [];
  state.selectedReviewId = "";
  state.reviewLoading = false;
  state.fixStreaming = false;
  state.generationStopping = false;
  state.facts = [];
  state.factLoading = false;
  stopBlueprintPolling();

  $("blueprintStatus").textContent = "未生成";
  $("blueprintJobMessage").textContent = "";
  $("generateBlueprintBtn").disabled = true;
  $("retryBlueprintJobBtn").classList.add("hidden");
  $("cancelBlueprintJobBtn").classList.add("hidden");
  $("editBlueprintBtn").disabled = true;
  $("approveBlueprintBtn").disabled = true;
  $("jobHistoryBtn").disabled = true;
  $("jobHistoryPanel").classList.add("hidden");
  $("jobHistoryPanel").innerHTML = "";
  state.expandedJobEventIds = [];
  $("generateDraftBtn").disabled = true;
  $("generateDraftBtn").textContent = "AI 写正文";
  $("blueprintPanel").classList.add("hidden");
  $("blueprintEditor").value = "";
}

function renderBlueprint() {
  if (!state.currentChapter) {
    resetBlueprintUI();
    return;
  }

  const data = state.blueprint;
  const status = data?.blueprint_status || "empty";
  const hasBlueprint = Boolean(data?.blueprint && Object.keys(data.blueprint).length);
  const activeJob = Boolean(state.blueprintJobId);
  const approved = status === "approved";

  $("blueprintStatus").textContent = BLUEPRINT_STATUS_TEXT[status] || status;
  $("blueprintJobMessage").textContent = state.blueprintNotice || "";
  $("generateBlueprintBtn").disabled = activeJob;
  $("retryBlueprintJobBtn").classList.toggle(
    "hidden",
    activeJob || !state.blueprintFailedJobId
  );
  $("retryBlueprintJobBtn").disabled = activeJob;
  $("cancelBlueprintJobBtn").classList.toggle("hidden", !activeJob);
  $("cancelBlueprintJobBtn").disabled = !activeJob;
  $("editBlueprintBtn").disabled = !hasBlueprint || approved || activeJob;
  $("approveBlueprintBtn").disabled = !hasBlueprint || approved || activeJob;
  $("approveBlueprintBtn").textContent = approved ? "蓝图已锁定" : "批准蓝图";
  $("jobHistoryBtn").disabled = false;
  $("jobHistoryBtn").textContent = state.jobHistoryOpen ? "收起任务历史" : "任务历史";

  const draftButton = $("generateDraftBtn");
  draftButton.disabled =
    !approved || activeJob || state.draftStreaming || Boolean(state.currentChapter?.locked);
  draftButton.textContent = state.draftStreaming ? "正文生成中…" : "AI 写正文";

  $("blueprintPanel").classList.toggle("hidden", !state.blueprintEditing);
  const functionWrap = $("blueprintFunctionTypeWrap");
  const functionSelect = $("blueprintFunctionTypeSelect");
  if (functionWrap && functionSelect) {
    functionWrap.classList.toggle("hidden", !hasBlueprint);
    const currentRaw = data?.blueprint?.function_type || data?.blueprint?.chapter_function || data?.blueprint?.function || data?.blueprint?.chapter_type || "";
    const normalized = normalizeBlueprintFunctionType(currentRaw);
    functionSelect.value = normalized;
    functionSelect.disabled = approved || activeJob || state.blueprintFunctionSaving || !hasBlueprint;
  }
  updateReviewButtons();
}

const BLUEPRINT_FUNCTION_LABELS = {
  advance: "推进章",
  breath: "呼吸章",
  turn: "转折章",
  climax: "高潮章",
  transition: "过渡章",
  setup: "布局章",
};

function normalizeBlueprintFunctionType(value) {
  const raw = String(value || "").trim().toLowerCase();
  if (!raw) return "";
  if (BLUEPRINT_FUNCTION_LABELS[raw]) return raw;
  const alias = {
    推进: "advance", 推进章: "advance", plot: "advance",
    呼吸: "breath", 呼吸章: "breath", breather: "breath",
    转折: "turn", 转折章: "turn", twist: "turn",
    高潮: "climax", 高潮章: "climax",
    过渡: "transition", 过渡章: "transition",
    布局: "setup", 布局章: "setup", 铺垫: "setup",
  };
  if (alias[raw]) return alias[raw];
  for (const token of raw.replace(/[（）()/：:，,。.;；]/g, " ").split(/\s+/)) {
    if (alias[token]) return alias[token];
  }
  return "";
}

async function handleBlueprintFunctionTypeChange() {
  if (!state.currentChapter || !state.blueprint?.blueprint || state.blueprintFunctionSaving) return;
  const status = state.blueprint.blueprint_status || "empty";
  if (status === "approved") return;
  const selected = $("blueprintFunctionTypeSelect").value;
  const blueprint = { ...state.blueprint.blueprint, function_type: selected };
  if (!selected) delete blueprint.function_type;
  state.blueprintFunctionSaving = true;
  renderBlueprint();
  try {
    state.blueprint = await request(
      `/api/chapters/${state.currentChapter.id}/blueprint`,
      { method: "PUT", body: JSON.stringify({ blueprint }) }
    );
    const label = BLUEPRINT_FUNCTION_LABELS[selected] || "未标注";
    state.blueprintNotice = selected ? `章节功能已保存：${label}` : "已清除章节功能标注";
    await loadChapters();
    refreshOverviewIfOpen();
  } catch (error) {
    window.alert(error.message || "保存章节功能失败");
  } finally {
    state.blueprintFunctionSaving = false;
    renderBlueprint();
  }
}

async function loadBlueprint(chapterId) {
  try {
    state.blueprint = await request(`/api/chapters/${chapterId}/blueprint`);
  } catch (error) {
    state.blueprint = { blueprint: {}, blueprint_status: "empty" };
    state.blueprintNotice = error.message;
  }
  renderBlueprint();
}

async function pollBlueprintJob(jobId, chapterId) {
  stopBlueprintPolling();

  const tick = async () => {
    try {
      const job = await request(`/api/jobs/${jobId}`);
      if (chapterId !== state.currentChapter?.id) {
        stopBlueprintPolling();
        return;
      }

      state.blueprintNotice = `${job.stage_message || "执行中"}（${job.progress || 0}%）`;
      renderBlueprint();

      if (job.status === "succeeded") {
        stopBlueprintPolling();
        state.blueprintJobId = null;
        state.blueprintFailedJobId = null;
        state.blueprintNotice = "蓝图已生成，可编辑或批准";
        await loadBlueprint(chapterId);
        await loadChapters();
        if (state.jobHistoryOpen) await loadJobHistory();
      } else if (job.status === "cancelled") {
        stopBlueprintPolling();
        state.blueprintJobId = null;
        state.blueprintFailedJobId = null;
        state.blueprintNotice = job.stage_message || "任务已取消";
        renderBlueprint();
        if (state.jobHistoryOpen) await loadJobHistory();
      } else if (job.status === "failed") {
        stopBlueprintPolling();
        state.blueprintJobId = null;
        state.blueprintFailedJobId = jobId;
        state.blueprintNotice = job.error_message || "蓝图生成失败";
        renderBlueprint();
        if (state.jobHistoryOpen) await loadJobHistory();
        window.alert(state.blueprintNotice);
      }
    } catch (error) {
      stopBlueprintPolling();
      state.blueprintJobId = null;
      state.blueprintNotice = error.message;
      renderBlueprint();
    }
  };

  await tick();
  if (blueprintPollTimer === null && state.blueprintJobId) {
    blueprintPollTimer = setInterval(tick, 1500);
  }
}

async function generateBlueprint() {
  if (!state.currentChapter || state.blueprintJobId) return;

  try {
    const job = await request(
      `/api/chapters/${state.currentChapter.id}/blueprint/generate`,
      { method: "POST" }
    );
    state.blueprintJobId = job.id;
    state.blueprintFailedJobId = null;
    state.blueprintNotice = job.stage_message || "任务已创建";
    renderBlueprint();
    pollBlueprintJob(job.id, state.currentChapter.id);
  } catch (error) {
    window.alert(error.message);
  }
}

async function retryBlueprintJob() {
  if (!state.currentChapter || !state.blueprintFailedJobId || state.blueprintJobId) return;

  const jobId = state.blueprintFailedJobId;
  try {
    const job = await request(`/api/jobs/${jobId}/retry`, { method: "POST" });
    state.blueprintJobId = job.id;
    state.blueprintFailedJobId = null;
    state.blueprintNotice = job.stage_message || "任务重新排队";
    renderBlueprint();
    pollBlueprintJob(job.id, state.currentChapter.id);
  } catch (error) {
    window.alert(error.message);
    await loadBlueprint(state.currentChapter.id);
  }
}

async function cancelBlueprintJob() {
  if (!state.blueprintJobId) return;

  const jobId = state.blueprintJobId;
  try {
    const job = await request(`/api/jobs/${jobId}/cancel`, { method: "POST" });
    stopBlueprintPolling();
    state.blueprintJobId = null;
    state.blueprintFailedJobId = null;
    state.blueprintNotice = job.stage_message || "任务已取消";
    renderBlueprint();
    await loadBlueprint(state.currentChapter.id);
    await loadChapters();
    if (state.jobHistoryOpen) await loadJobHistory();
  } catch (error) {
    window.alert(error.message);
  }
}

const JOB_TYPE_TEXT = {
  blueprint_generate: "蓝图生成",
  draft_generate: "正文生成",
  fix_generate: "审稿修复",
  auto_fix_generate: "自动审稿修复",
  chapter_recap_batch: "批量章节回顾",
  chapter_fact_batch: "批量事实提取",
};

const JOB_STATUS_TEXT = {
  queued: "排队中",
  running: "执行中",
  succeeded: "已成功",
  failed: "失败",
  cancelled: "已取消",
};

function formatDateTime(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString("zh-CN", { hour12: false });
}

const JOB_EVENT_TEXT = {
  start: "开始",
  progress: "进度",
  review_start: "开始审稿",
  review: "审稿完成",
  fix_start: "开始修复",
  fix_targeted_applied: "局部修复完成",
  fix_recheck: "修复后逐项复核",
  fix_fallback: "回退整章修复",
  digest_start: "开始沉淀前情",
  digest_done: "前情沉淀完成",
  length_compress_start: "开始压缩篇幅",
  length_compress_done: "篇幅压缩完成",
  fix_saved: "修复版本已保存",
  fix_skipped: "跳过修复",
  convergence: "收敛监测",
  done: "完成",
  cancelled: "已取消",
  error: "失败",
};

function summarizeJobEvent(event) {
  const data = event.data || {};
  const issueCount = Array.isArray(data.issues) ? data.issues.length : null;

  switch (event.event_type) {
    case "start":
      if (data.fix_scope) return `开始执行，修复范围：${data.fix_scope}`;
      if (data.max_fix_rounds) return `开始自动修复，最多 ${data.max_fix_rounds} 轮`;
      return "任务开始执行";
    case "progress":
      return data.message || `${data.processed ?? data.completed ?? ""}/${data.total ?? ""}`.trim();
    case "review_start":
      return data.fix_count > 0 ? `第 ${data.fix_count + 1} 轮复审开始` : "第 1 轮审稿开始";
    case "review": {
      const result = data.passed
        ? "审稿通过"
        : `审稿未通过${issueCount === null ? "" : `，${issueCount} 个问题`}`;
      return data.score ? `${result}（${data.score} 分）` : result;
    }
    case "fix_start":
      return `第 ${data.fix_round || ""} 轮修复开始（优先局部定向修复）`;
    case "fix_targeted_applied":
      return data.message || `已局部定向修复 ${data.patches_applied || 0} 处，其余段落保持原文`;
    case "fix_recheck":
      return data.message || (
        data.issue_closure
          ? `上一轮 ${data.issue_closure.previous_count || 0} 个阻断/重要问题：已解决 ${data.issue_closure.resolved_count || 0}，仍存在 ${data.issue_closure.persists_count || 0}，待确认 ${data.issue_closure.uncertain_count || 0}，新增 ${data.issue_closure.new_blocking_count || 0}`
          : "修复后逐项复核完成"
      );
    case "fix_fallback":
      return data.message || "局部定向修复不可用，已回退为整章修复";
    case "digest_start":
      return data.message || "章节通过，正在自动沉淀前情与候选事实";
    case "digest_done": {
      const digest = data.auto_digest || {};
      const recap = digest.recap?.status === "saved" ? "已生成章节回顾" : digest.recap?.status === "skipped" ? "回顾已存在" : "回顾生成失败";
      const facts = digest.facts?.status === "created" ? `新增 ${digest.facts?.created_count || 0} 条候选事实` : digest.facts?.status === "skipped" ? "已有事实记录" : "事实抽取失败";
      return `前情沉淀${digest.ok ? "完成" : "部分完成"}：${recap}，${facts}`;
    }
    case "length_compress_start":
      return `修复稿约 ${data.current_words || 0} 字，超出上限 ${data.overflow_words || 0} 字（上限 ${data.target_max_words || 0} 字），正在自动压缩`;
    case "length_compress_done":
      if (data.accepted) return `自动压缩完成：${data.before_words || 0}→${data.after_words || 0} 字`;
      return data.message || data.error || "压缩未生效，已保留原修复稿";
    case "fix_saved":
      return `已保存修复版本 v${data.version_no || ""} · ${data.word_count || 0} 字`;
    case "fix_skipped":
      return data.message || "当前问题不在自动修复范围内";
    case "convergence":
      return data.message || `修复收敛监测：${data.persistent_issue_count || 0} 个问题反复出现`;
    case "done": {
      let text = "";
      if (data.reason === "passed") text = "自动审稿修复闭环通过";
      else if (data.reason === "fix_policy_skip") text = "按修复范围跳过剩余问题";
      else if (data.reason === "max_fix_rounds_reached") text = "达到最大修复轮数";
      else if (data.reason === "stalled_issue") text = "修复收敛停滞，提前停止";
      else if (data.reason === "no_content_change") text = "修复稿与当前正文一致，已停止";
      else if (data.version_no) text = `已保存版本 v${data.version_no} · ${data.word_count || 0} 字`;
      else text = data.message || data.reason || "任务完成";
      if (data.needs_attention && data.unresolved_blocking_count) {
        text += ` · 仍有 ${data.unresolved_blocking_count} 个阻断/重要问题`;
      }
      return text;
    }
    case "cancelled":
      return data.message || "任务已取消";
    case "error":
      return data.message || data.code || "任务失败";
    default:
      return data.message || data.reason || data.status || "";
  }
}

function renderJobEventRecords(events) {
  if (!events.length) return `<p class="hint">暂无事件记录。</p>`;
  return events
    .map((event) => {
      const summary = summarizeJobEvent(event);
      const hasData = event.data && Object.keys(event.data).length > 0;
      const rawData = hasData
        ? escapeHtml(JSON.stringify(event.data, null, 2))
        : "";
      return `
        <div class="job-event-item">
          <div class="job-event-head">
            <span class="job-event-type">${escapeHtml(JOB_EVENT_TEXT[event.event_type] || event.event_type)}</span>
            <span class="job-event-time">#${event.sequence} · ${formatDateTime(event.created_at)}</span>
          </div>
          ${summary ? `<p class="job-event-message">${escapeHtml(summary)}</p>` : ""}
          ${hasData ? `
            <details class="job-event-details">
              <summary>原始数据</summary>
              <pre>${rawData}</pre>
            </details>
          ` : ""}
        </div>
      `;
    })
    .join("");
}

async function toggleJobEventRecords(jobId, button) {
  const item = button.closest(".job-history-item");
  const box = item?.querySelector(".job-event-list");
  if (!box) return;

  if (!box.classList.contains("hidden")) {
    box.classList.add("hidden");
    button.textContent = "事件记录";
    state.expandedJobEventIds = state.expandedJobEventIds.filter((id) => id !== jobId);
    return;
  }

  if (!state.expandedJobEventIds.includes(jobId)) {
    state.expandedJobEventIds.push(jobId);
  }
  box.classList.remove("hidden");
  button.textContent = "收起事件";
  if (box.dataset.loaded) return;

  box.innerHTML = `<p class="hint">事件记录加载中…</p>`;
  try {
    const events = await request(`/api/jobs/${jobId}/event-records`);
    box.dataset.loaded = "1";
    box.innerHTML = renderJobEventRecords(events);
  } catch (error) {
    box.innerHTML = `<p class="job-history-message error">${escapeHtml(error.message)}</p>`;
  }
}

function renderJobHistory() {
  const panel = $("jobHistoryPanel");
  if (!state.jobHistoryOpen) {
    panel.classList.add("hidden");
    panel.innerHTML = "";
    return;
  }

  panel.classList.remove("hidden");
  if (!state.jobs.length) {
    panel.innerHTML = `<p class="hint">当前章节暂无后台任务记录。</p>`;
    return;
  }

  panel.innerHTML = state.jobs.map((job) => {
    const message = job.error_message || job.stage_message || "";
    const timeText = job.finished_at
      ? `完成于 ${formatDateTime(job.finished_at)}`
      : `创建于 ${formatDateTime(job.created_at)}`;
    const generationActionMap = {
      draft_generate: "draft",
      fix_generate: "fix",
      auto_fix_generate: "auto_fix",
    };
    const generationAction = generationActionMap[job.job_type] || "";
    const generationTerminal = ["failed", "cancelled"].includes(job.status);
    const generationBusy = state.draftStreaming || state.fixStreaming;
    const chapterLocked = Boolean(state.currentChapter?.locked);
    const canRegenerate =
      generationAction &&
      generationTerminal &&
      !generationBusy &&
      !chapterLocked &&
      (generationAction !== "fix" || Boolean(state.review?.issues?.length));
    const checkpointContinueActions = ["draft", "fix", "auto_fix"];
    const canContinueCheckpoint =
      checkpointContinueActions.includes(generationAction) &&
      generationTerminal &&
      job.has_checkpoint &&
      !generationBusy &&
      !chapterLocked &&
      (generationAction === "draft" || Boolean(state.review?.issues?.length));
    const checkpointMeta = job.checkpoint_meta || null;
    const checkpointMetaText = job.has_checkpoint && checkpointMeta
      ? `（约 ${checkpointMeta.length || 0} 字${
          checkpointMeta.updated_at
            ? `，更新于 ${formatDateTime(checkpointMeta.updated_at)}`
            : ""
        }${checkpointMeta.truncated ? "，仅保留最后部分" : ""}）`
      : "";
    let recoveryHint = "";

    if (generationAction && chapterLocked) {
      recoveryHint = "章节已锁定，不能重新发起正文或修复生成；请先解锁章节。";
    } else if (generationAction && job.has_checkpoint) {
      let checkpointHint = "任务保留了最后生成片段，可恢复到编辑器检查并手动保存；检查点不会自动成为正式版本。";
      if (generationAction === "draft") {
        checkpointHint = "任务保留了最后生成片段，可直接续写，或恢复到编辑器检查后手动保存；检查点不会自动成为正式版本。";
      } else if (generationAction === "fix") {
        checkpointHint = "任务保留了最后修复片段，可直接续写并保存为修复版本，也可恢复到编辑器手动处理；检查点不会自动成为正式版本。";
      } else if (generationAction === "auto_fix") {
        checkpointHint = "自动修复最后一轮片段可按单次修复续写并保存，但不会自动续跑后续复审轮次；也可恢复到编辑器手动处理。";
      }
      recoveryHint = `${checkpointHint}${checkpointMetaText}`;
    } else if (generationAction && job.error_code === "SERVER_RESTARTED") {
      recoveryHint = "服务重启后不会自动续跑；若浏览器保留了中断片段，可先在编辑器恢复并手动保存，也可以重新发起生成。";
    } else if (generationAction && job.status === "cancelled") {
      recoveryHint = "已停止的生成不会保存未完成版本；当前片段可手动保存，或重新发起生成。";
    }

    const actions = [];
    if (job.status === "failed" && job.job_type === "blueprint_generate") {
      actions.push(
        `<button class="secondary" type="button" data-job-action="retry" data-job-id="${job.id}">重试</button>`
      );
    }
    if (job.status === "queued" && job.job_type === "blueprint_generate") {
      actions.push(
        `<button class="ghost" type="button" data-job-action="cancel" data-job-id="${job.id}">取消排队</button>`
      );
    }
    if (canRegenerate) {
      const buttonText = job.error_code === "SERVER_RESTARTED" ? "重新发起" : "重新生成";
      actions.push(
        `<button class="secondary" type="button" data-job-action="regenerate" data-generation-type="${generationAction}" data-job-id="${job.id}">${buttonText}</button>`
      );
    }
    if (canContinueCheckpoint) {
      actions.push(
        `<button class="secondary" type="button" data-job-action="continue-checkpoint" data-generation-type="${generationAction}" data-job-id="${job.id}">${generationAction === "draft" ? "续写正文" : "续写修复稿"}</button>`
      );
    }
    if (
      generationAction &&
      generationTerminal &&
      job.has_checkpoint &&
      !generationBusy &&
      !chapterLocked
    ) {
      actions.push(
        `<button class="ghost" type="button" data-job-action="restore-checkpoint" data-job-id="${job.id}">恢复到编辑器</button>`
      );
      actions.push(
        `<button class="ghost" type="button" data-job-action="discard-checkpoint" data-job-id="${job.id}">丢弃片段</button>`
      );
    }
    actions.push(
      `<button class="ghost" type="button" data-job-action="events" data-job-id="${job.id}">事件记录</button>`
    );

    return `
      <div class="job-history-item">
        <div class="job-history-head">
          <strong>${escapeHtml(JOB_TYPE_TEXT[job.job_type] || job.job_type)}</strong>
          <span class="job-history-meta">${escapeHtml(JOB_STATUS_TEXT[job.status] || job.status)} · ${job.progress || 0}%</span>
        </div>
        ${message ? `<p class="job-history-message ${job.error_message ? "error" : ""}">${escapeHtml(message)}</p>` : ""}
        ${recoveryHint ? `<p class="job-history-message job-recovery-hint">${escapeHtml(recoveryHint)}</p>` : ""}
        <div class="job-history-meta">
          ${escapeHtml(timeText)} · 尝试 ${job.attempts || 0}/${job.max_attempts || 3}
          ${job.error_code ? ` · <code class="job-error-code">${escapeHtml(job.error_code)}</code>` : ""}
        </div>
        ${actions.length ? `<div class="job-history-actions">${actions.join("")}</div>` : ""}
        <div class="job-event-list hidden"></div>
      </div>
    `;
  }).join("");

  state.expandedJobEventIds.forEach((jobId) => {
    const button = panel.querySelector(
      `button[data-job-action="events"][data-job-id="${jobId}"]`
    );
    if (button) void toggleJobEventRecords(jobId, button);
  });
}

async function loadJobHistory() {
  if (!state.currentChapter) return;
  state.jobHistoryOpen = true;
  $("jobHistoryPanel").classList.remove("hidden");
  $("jobHistoryPanel").innerHTML = `<p class="hint">任务记录加载中…</p>`;
  $("jobHistoryBtn").textContent = "收起任务历史";

  try {
    state.jobs = await request(
      `/api/jobs?chapter_id=${encodeURIComponent(state.currentChapter.id)}&limit=50`
    );
    renderJobHistory();
  } catch (error) {
    $("jobHistoryPanel").innerHTML =
      `<p class="job-history-message error">${escapeHtml(error.message)}</p>`;
  }
}

async function refreshOpenJobHistory() {
  if (!state.jobHistoryOpen || !state.currentChapter) return;
  try {
    state.jobs = await request(
      `/api/jobs?chapter_id=${encodeURIComponent(state.currentChapter.id)}&limit=50`
    );
    renderJobHistory();
  } catch {
    // 后台记录刷新失败不影响正文生成主流程。
  }
}

async function toggleJobHistory() {
  if (state.jobHistoryOpen) {
    state.jobHistoryOpen = false;
    state.jobs = [];
    state.expandedJobEventIds = [];
    renderBlueprint();
    renderJobHistory();
  } else {
    await loadJobHistory();
  }
}

async function restoreJobCheckpoint(jobId, button) {
  if (!state.currentChapter) return;
  if (state.currentChapter.locked) {
    window.alert("章节已锁定，请先解锁后再恢复生成片段。");
    return;
  }

  if (
    state.chapterDirty &&
    !window.confirm("当前编辑器有未保存修改，恢复检查点片段会覆盖这些内容，是否继续？")
  ) {
    return;
  }

  const originalText = button.textContent;
  button.disabled = true;
  button.textContent = "恢复中…";
  try {
    const checkpoint = await request(`/api/jobs/${jobId}/checkpoint`);
    const editor = $("chapterEditor");
    editor.value = checkpoint.content || "";
    editor.disabled = false;
    state.chapterDirty = true;
    editor.dispatchEvent(new Event("input", { bubbles: true }));
    setInlineStatus(
      "saveStatus",
      "已恢复服务端保留的最后生成片段，请检查后手动保存版本。",
      "warning"
    );
    updateReviewButtons();
    editor.focus();
    const length = editor.value.length;
    editor.setSelectionRange(length, length);
  } catch (error) {
    window.alert(error.message || "恢复生成片段失败");
  } finally {
    button.disabled = false;
    button.textContent = originalText;
  }
}

async function handleJobHistoryAction(event) {
  const button = event.target.closest("button[data-job-action]");
  if (!button) return;

  const { jobAction, jobId } = button.dataset;
  if (jobAction === "events") {
    await toggleJobEventRecords(jobId, button);
    return;
  }

  if (jobAction === "regenerate") {
    const generationType = button.dataset.generationType;
    if (generationType === "draft") void generateDraft();
    if (generationType === "fix") void fixDraft();
    if (generationType === "auto_fix") void runAutoFixLoop();
    return;
  }

  if (jobAction === "continue-checkpoint") {
    const generationType = button.dataset.generationType || "draft";
    if (generationType === "fix" || generationType === "auto_fix") {
      await fixDraft({ continueJobId: jobId });
    } else {
      await generateDraft({ continueJobId: jobId });
    }
    return;
  }

  if (jobAction === "restore-checkpoint") {
    await restoreJobCheckpoint(jobId, button);
    return;
  }

  if (jobAction === "discard-checkpoint") {
    if (!window.confirm("确定丢弃该任务保留的生成片段吗？此操作不会影响已保存版本，且丢弃后不能续写或恢复。")) {
      return;
    }
    const originalText = button.textContent;
    button.disabled = true;
    button.textContent = "丢弃中…";
    try {
      await request(`/api/jobs/${jobId}/checkpoint`, { method: "DELETE" });
      await loadJobHistory();
    } catch (error) {
      button.disabled = false;
      button.textContent = originalText;
      window.alert(error.message || "丢弃生成片段失败");
    }
    return;
  }

  button.disabled = true;
  try {
    if (jobAction === "retry") {
      const job = await request(`/api/jobs/${jobId}/retry`, { method: "POST" });
      if (job.job_type === "blueprint_generate" && state.currentChapter) {
        state.blueprintJobId = job.id;
        state.blueprintFailedJobId = null;
        state.blueprintNotice = job.stage_message || "任务重新排队";
        renderBlueprint();
        pollBlueprintJob(job.id, state.currentChapter.id);
      }
    } else if (jobAction === "cancel") {
      const job = await request(`/api/jobs/${jobId}/cancel`, { method: "POST" });
      if (state.blueprintJobId === job.id) {
        stopBlueprintPolling();
        state.blueprintJobId = null;
        state.blueprintFailedJobId = null;
        state.blueprintNotice = job.stage_message || "任务已取消";
        renderBlueprint();
        await loadBlueprint(state.currentChapter.id);
        await loadChapters();
      }
    }
    await loadJobHistory();
  } catch (error) {
    window.alert(error.message);
    button.disabled = false;
  }
}

function editBlueprint() {
  if (!state.blueprint?.blueprint) return;
  state.blueprintEditing = true;
  $("blueprintEditor").value = JSON.stringify(state.blueprint.blueprint, null, 2);
  renderBlueprint();
}

function cancelBlueprintEdit() {
  state.blueprintEditing = false;
  $("blueprintEditor").value = "";
  renderBlueprint();
}

async function saveBlueprint() {
  if (!state.currentChapter) return;

  let blueprint;
  try {
    blueprint = JSON.parse($("blueprintEditor").value);
  } catch (error) {
    window.alert(`JSON 格式错误：${error.message}`);
    return;
  }

  $("saveBlueprintBtn").disabled = true;
  try {
    state.blueprint = await request(
      `/api/chapters/${state.currentChapter.id}/blueprint`,
      {
        method: "PUT",
        body: JSON.stringify({ blueprint }),
      }
    );
    state.blueprintEditing = false;
    state.blueprintNotice = "蓝图修改已保存为新版本";
    $("blueprintEditor").value = "";
    renderBlueprint();
    await loadChapters();
  } catch (error) {
    window.alert(error.message);
  } finally {
    $("saveBlueprintBtn").disabled = false;
  }
}

async function approveBlueprint() {
  if (!state.currentChapter || !state.blueprint?.blueprint) return;
  if (!window.confirm("批准蓝图后将锁定当前蓝图，作为后续正文生成依据。确定批准吗？")) return;

  try {
    state.blueprint = await request(
      `/api/chapters/${state.currentChapter.id}/blueprint/approve`,
      { method: "POST" }
    );
    state.blueprintEditing = false;
    state.blueprintNotice = "蓝图已批准，可以进入正文生成";
    renderBlueprint();
    await loadChapters();
  } catch (error) {
    window.alert(error.message);
  }
}

async function consumeChapterStream(response, editor, onEvent = null) {
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const errorData = await response.json();
      message = errorData.detail || message;
    } catch (_) {}
    throw new Error(message);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let doneData = null;
  let cancelledData = null;

  const handleBlock = (block) => {
    const lines = block.split(/\r?\n/);
    let event = "message";
    const dataLines = [];

    lines.forEach((line) => {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
    });

    if (!dataLines.length) return;
    const data = JSON.parse(dataLines.join("\n"));

    if (event === "snapshot") {
      editor.value = data.text || "";
      editor.scrollTop = editor.scrollHeight;
      scheduleEditorRecovery("ai-stream");
    } else if (event === "delta" && data.text) {
      editor.value += data.text;
      editor.scrollTop = editor.scrollHeight;
      scheduleEditorRecovery("ai-stream");
    } else if (event === "done") {
      doneData = data;
    } else if (event === "cancelled") {
      cancelledData = data;
    } else if (event === "error") {
      throw new Error(data.message || "生成失败");
    }

    if (onEvent) onEvent(event, data);
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() || "";
    blocks.forEach(handleBlock);
  }

  if (buffer.trim()) handleBlock(buffer);
  if (cancelledData) {
    return { cancelled: true, ...cancelledData };
  }
  if (!doneData) throw new Error("正文流提前结束，未收到保存完成事件");
  return doneData;
}

async function stopActiveGeneration() {
  if (!state.currentChapter || state.generationStopping) return;
  if (!state.draftStreaming && !state.fixStreaming) return;

  state.generationStopping = true;
  updateReviewButtons();
  try {
    await request(
      `/api/chapters/${state.currentChapter.id}/generation/cancel`,
      { method: "POST" }
    );
  } catch (error) {
    state.generationStopping = false;
    updateReviewButtons();
    window.alert(error.message);
  }
}

async function generateDraft(options = {}) {
  if (!state.currentChapter || state.draftStreaming) return;
  if (!ensureChapterWritable()) return;

  const continueJobId =
    typeof options === "string" ? options : options.continueJobId || null;
  const editor = $("chapterEditor");
  const hasText = editor.value.trim().length > 0;
  if (
    !continueJobId &&
    (state.chapterDirty || hasText) &&
    !window.confirm("AI 正文会流式替换当前编辑器内容，并在完成后自动保存为新版本。未保存内容建议先保存，确定继续吗？")
  ) {
    return;
  }
  if (
    continueJobId &&
    state.chapterDirty &&
    !window.confirm("当前编辑器有未保存修改，续写会使用任务检查点片段并在完成后保存新版本，是否继续？")
  ) {
    return;
  }

  state.draftStreaming = true;
  state.chapterDirty = false;
  clearEditorRecovery(state.currentChapter.id);
  editor.value = "";
  editor.disabled = false;
  $("saveChapter").disabled = true;
  setInlineStatus(
    "saveStatus",
    continueJobId ? "正在基于中断片段续写正文…" : "正在根据批准蓝图生成正文…"
  );
  renderBlueprint();
  updateReviewButtons();

  try {
    const params = new URLSearchParams();
    if (continueJobId) params.set("checkpoint_job_id", continueJobId);
    const query = params.toString() ? `?${params.toString()}` : "";
    const response = await fetch(
      `/api/chapters/${state.currentChapter.id}/draft/stream${query}`,
      { method: "POST" }
    );
    const data = await consumeChapterStream(response, editor);

    if (data.cancelled) {
      state.chapterDirty = true;
      flushEditorRecovery("interrupted");
      setInlineStatus(
        "saveStatus",
        data.message || "已停止生成；当前片段未保存为新版本，可手动保存。",
        "warning"
      );
      return;
    }

    state.chapterDirty = false;
    clearEditorRecovery(state.currentChapter.id);
    setInlineStatus(
      "saveStatus",
      `AI 正文已自动保存为 v${data.version_no} · ${data.word_count} 字`,
      "success"
    );
    $("versionInfo").textContent = `正文版本 v${data.version_no} · ${data.word_count} 字`;
    await loadChapters();
    await loadReviews(state.currentChapter.id);
  } catch (error) {
    state.chapterDirty = true;
    flushEditorRecovery("interrupted");
    setInlineStatus("saveStatus", error.message, "error");
    window.alert(error.message);
  } finally {
    state.draftStreaming = false;
    state.generationStopping = false;
    $("saveChapter").disabled = false;
    renderBlueprint();
    updateReviewButtons();
    void refreshOpenJobHistory();
  }
}

function handleAutoFixStreamEvent(chapterId, editor) {
  return (event, data) => {
    if (event === "review_start") {
      setInlineStatus(
        "saveStatus",
        data.fix_count > 0
          ? `正在进行第 ${data.fix_count + 1} 轮复审…`
          : "正在进行第 1 轮审稿…"
      );
    } else if (event === "review") {
      syncReviewHistory(data);
    } else if (event === "fix_start") {
      clearEditorRecovery(chapterId);
      editor.value = "";
      setInlineStatus(
        "saveStatus",
        `第 ${data.round_no} 轮审稿发现 ${data.actionable_issue_count || 0} 个可自动修复问题，正在生成第 ${data.fix_round} 轮修复稿…`
      );
    } else if (event === "fix_targeted_applied") {
      setInlineStatus(
        "saveStatus",
        data.message || "已局部定向修复问题片段，未涉及段落保持原文。",
        "success"
      );
    } else if (event === "fix_recheck") {
      setInlineStatus(
        "saveStatus",
        data.message || "修复后正在逐项复核上一轮问题…",
        data.issue_closure && data.issue_closure.persists_count > 0 ? "warning" : "success"
      );
    } else if (event === "fix_fallback") {
      setInlineStatus(
        "saveStatus",
        data.message || "局部定向修复不可用，已回退为整章修复。",
        "warning"
      );
    } else if (event === "digest_start") {
      setInlineStatus(
        "saveStatus",
        data.message || "章节已通过，正在自动沉淀前情回顾与候选事实…"
      );
    } else if (event === "digest_done") {
      const digest = data.auto_digest || {};
      const recap = digest.recap?.status === "saved" ? "已生成回顾" : digest.recap?.status === "skipped" ? "回顾已存在" : "回顾生成失败";
      const facts = digest.facts?.status === "created" ? `新增 ${digest.facts?.created_count || 0} 条候选事实` : digest.facts?.status === "skipped" ? "已有事实记录" : "事实抽取失败";
      setInlineStatus(
        "saveStatus",
        `前情自动沉淀${digest.ok ? "完成" : "部分完成"}：${recap}，${facts}。`,
        digest.ok ? "success" : "warning"
      );
    } else if (event === "fix_skipped") {
      setInlineStatus(
        "saveStatus",
        data.message || "当前问题不在自动修复范围内，已保留给人工处理。"
      );
    } else if (event === "length_compress_start") {
      setInlineStatus(
        "saveStatus",
        data.message ||
          `修复稿约 ${data.current_words || 0} 字，超出上限 ${data.target_max_words || 0} 字，正在自动压缩篇幅…`,
        "warning"
      );
    } else if (event === "length_compress_done") {
      setInlineStatus(
        "saveStatus",
        data.message || (data.accepted ? "自动压缩完成。" : "压缩未生效，已保留原修复稿。"),
        data.accepted ? "success" : "warning"
      );
    } else if (event === "convergence") {
      setInlineStatus(
        "saveStatus",
        data.message || "检测到同一问题反复出现，正在评估是否提前停止自动修复。",
        "warning"
      );
    } else if (event === "fix_saved") {
      clearEditorRecovery(chapterId);
      setInlineStatus(
        "saveStatus",
        `第 ${data.fix_round} 轮${data.fix_mode === "targeted" ? "局部定向修复" : "整章修复"}稿已保存为 v${data.version_no}，准备复审…`,
        "success"
      );
      $("versionInfo").textContent =
        `正文版本 v${data.version_no} · ${data.word_count} 字`;
    }
  };
}

async function finalizeAutoFixStream(finalData, chapterId) {
  if (finalData?.cancelled) {
    state.chapterDirty = true;
    flushEditorRecovery("interrupted");
    setInlineStatus(
      "saveStatus",
      finalData.message || "已停止自动审稿修复；已完成并保存的修复版本会保留。",
      "warning"
    );
    await loadReviews(chapterId);
    return;
  }

  const reasonText = {
    passed: `自动闭环完成：第 ${finalData.round_no} 轮审稿通过，共修复 ${finalData.fix_count} 轮。`,
    no_actionable_issues: `自动闭环结束：第 ${finalData.round_no} 轮未发现需要修复的问题。`,
    fix_policy_skip:
      `自动闭环结束：剩余 ${finalData.skipped_issue_count || 0} 个问题不在所选修复范围内，已保留给人工处理。`,
    max_fix_rounds_reached:
      finalData.message || "已达到最大修复轮数，仍需人工查看剩余问题。",
    stalled_issue:
      finalData.message || "自动修复收敛停滞：同一问题连续多轮未解决，已提前停止。",
    no_content_change:
      finalData.message || "修复稿与当前正文一致，已跳过保存并停止自动修复。",
  };
  if (
    finalData?.needs_attention &&
    finalData.unresolved_blocking_count &&
    ["fix_policy_skip", "max_fix_rounds_reached", "stalled_issue", "no_content_change"].includes(finalData.reason)
  ) {
    reasonText[finalData.reason] = `${reasonText[finalData.reason]} 仍有 ${finalData.unresolved_blocking_count} 个阻断/重要问题待人工处理。`;
  }
  const warningReasons = ["fix_policy_skip", "stalled_issue", "no_content_change"];

  setInlineStatus(
    "saveStatus",
    reasonText[finalData.reason] || "自动审稿修复结束。",
    finalData.reason === "max_fix_rounds_reached"
      ? "error"
      : warningReasons.includes(finalData.reason)
        ? "warning"
        : "success"
  );
  if (finalData.review) {
    syncReviewHistory(finalData.review);
  }
  if (finalData.version_no) {
    clearEditorRecovery(chapterId);
    $("versionInfo").textContent = `正文版本 v${finalData.version_no}`;
  }

  await loadChapters();
  await loadReviews(chapterId);
}

async function resumeActiveChapterGeneration(chapterId) {
  if (!chapterId || state.draftStreaming || state.fixStreaming) return;

  let active;
  try {
    active = await request(`/api/chapters/${chapterId}/generation`);
  } catch (_) {
    return;
  }

  const operation = active?.operation;
  if (
    !active?.active ||
    !["draft", "fix", "auto_fix"].includes(operation) ||
    state.currentChapter?.id !== chapterId
  ) {
    return;
  }

  const isFix = operation === "fix";
  const isAutoFix = operation === "auto_fix";
  const editor = $("chapterEditor");
  if (isFix || isAutoFix) {
    state.fixStreaming = true;
  } else {
    state.draftStreaming = true;
  }
  state.chapterDirty = false;
  clearEditorRecovery(chapterId);
  editor.value = "";
  editor.disabled = false;
  $("saveChapter").disabled = true;
  setInlineStatus(
    "saveStatus",
    isAutoFix
      ? "已接回自动审稿修复闭环…"
      : isFix
        ? "已接回正在生成的修复流…"
        : "已接回正在生成的正文流…"
  );
  renderBlueprint();
  updateReviewButtons();

  try {
    const response = await fetch(
      `/api/chapters/${chapterId}/generation/stream`,
      { method: "GET" }
    );
    const data = await consumeChapterStream(
      response,
      editor,
      isAutoFix ? handleAutoFixStreamEvent(chapterId, editor) : null
    );
    if (state.currentChapter?.id !== chapterId) return;

    if (isAutoFix) {
      await finalizeAutoFixStream(data, chapterId);
      return;
    }

    if (data.cancelled) {
      state.chapterDirty = true;
      flushEditorRecovery("interrupted");
      setInlineStatus(
        "saveStatus",
        data.message ||
          (isFix
            ? "修复已停止；当前片段未保存为新版本，可手动保存。"
            : "生成已停止；当前片段未保存为新版本，可手动保存。"),
        "warning"
      );
      return;
    }

    state.chapterDirty = false;
    clearEditorRecovery(chapterId);
    const savedLabel = isFix ? "AI 修复稿已保存" : "AI 正文已自动保存";
    setInlineStatus(
      "saveStatus",
      `${savedLabel}为 v${data.version_no} · ${data.word_count} 字`,
      "success"
    );
    $("versionInfo").textContent = `正文版本 v${data.version_no} · ${data.word_count} 字`;
    await loadChapters();
    await loadReviews(chapterId);
  } catch (error) {
    if (state.currentChapter?.id !== chapterId) return;
    state.chapterDirty = true;
    flushEditorRecovery("interrupted");
    setInlineStatus("saveStatus", `接回生成流失败：${error.message}`, "error");
  } finally {
    if (state.currentChapter?.id === chapterId) {
      state.draftStreaming = false;
      state.fixStreaming = false;
      state.generationStopping = false;
      $("saveChapter").disabled = false;
      renderBlueprint();
      updateReviewButtons();
      void refreshOpenJobHistory();
    }
  }
}

const REVIEW_SEVERITY_TEXT = {
  blocker: "阻断",
  major: "重要",
  minor: "建议",
};

function resetReviewUI() {
  state.review = null;
  state.reviews = [];
  state.selectedReviewId = "";
  state.reviewLoading = false;
  state.fixStreaming = false;
  state.generationStopping = false;
  $("reviewSummary").textContent = "尚未审稿";
  $("reviewHistoryWrap").classList.add("hidden");
  $("reviewHistorySelect").innerHTML = "";
  $("reviewPanel").classList.add("hidden");
  $("reviewIssues").innerHTML = "";
  $("reviewConfigPanel").classList.add("hidden");
  $("reviewConfigStatus").textContent = "";
  $("reviewDraftBtn").disabled = true;
  $("fixDraftBtn").disabled = true;
  $("autoFixDraftBtn").disabled = true;
  $("reviewDraftBtn").textContent = "审稿当前正文";
  $("fixDraftBtn").textContent = "按意见修复";
  $("autoFixDraftBtn").textContent = "自动审稿修复（最多2轮）";
  $("polishDraftBtn").disabled = true;
  $("polishDraftBtn").textContent = "AI 润色";
}

function updateReviewButtons() {
  if (!state.currentChapter) return;

  const hasDraft = $("chapterEditor").value.trim().length > 0;
  const blueprintApproved = state.blueprint?.blueprint_status === "approved";
  const busy = state.reviewLoading || state.fixStreaming || state.draftStreaming;
  const hasFixableIssues = Boolean(
    state.review && !state.review.passed && state.review.issues?.length
  );
  const chapterLocked = Boolean(state.currentChapter.locked);

  $("reviewDraftBtn").disabled = !hasDraft || !blueprintApproved || busy;
  $("reviewDraftBtn").textContent = state.reviewLoading ? "审稿中…" : "审稿当前正文";
  $("fixDraftBtn").disabled = !hasFixableIssues || busy || chapterLocked;
  $("fixDraftBtn").textContent = state.fixStreaming ? "修复生成中…" : "按意见修复";
  $("autoFixDraftBtn").disabled =
    !hasDraft || !blueprintApproved || busy || chapterLocked;
  const fixRounds = $("autoFixRounds")?.value || "2";
  $("autoFixScope").disabled = busy;
  if ($("autoFixRounds")) $("autoFixRounds").disabled = busy;
  $("autoFixDraftBtn").textContent = state.fixStreaming
    ? "自动审稿修复中…"
    : `自动审稿修复（最多${fixRounds}轮）`;

  const generationActive = state.draftStreaming || state.fixStreaming;
  document.querySelectorAll(".stop-generation-btn").forEach((button) => {
    button.classList.toggle("hidden", !generationActive);
    button.disabled = state.generationStopping;
    button.textContent = state.generationStopping ? "正在停止…" : "停止生成";
  });

  updateFactButton();
  updatePolishButton();
}

function updatePolishButton() {
  const button = $("polishDraftBtn");
  if (!button) return;
  const hasDraft = Boolean($("chapterEditor")?.value.trim());
  const busy = state.reviewLoading || state.fixStreaming || state.draftStreaming || state.polishRunning;
  button.disabled =
    !state.currentChapter ||
    !hasDraft ||
    Boolean(state.currentChapter?.locked) ||
    busy ||
    $("chapterEditor").disabled;
  button.textContent = state.polishRunning ? "润色中…" : "AI 润色";
}

function renderReviewHistoryOptions() {
  const wrap = $("reviewHistoryWrap");
  const select = $("reviewHistorySelect");
  if (!wrap || !select) return;
  if (!state.reviews.length) {
    wrap.classList.add("hidden");
    select.innerHTML = "";
    return;
  }
  wrap.classList.remove("hidden");
  select.innerHTML = state.reviews
    .map((review, index) => {
      const passedText = review.passed ? "通过" : "建议修复";
      const score = review.score ?? "-";
      const timeText = formatDateTime(review.created_at);
      return `<option value="${review.id}">${index === 0 ? "最新 · " : ""}第 ${review.round_no} 轮 · ${score} 分 · ${passedText}${timeText ? ` · ${escapeHtml(timeText)}` : ""}</option>`;
    })
    .join("");
  if (state.review?.id) select.value = state.review.id;
}

function syncReviewHistory(review) {
  if (!review || !review.id) return;
  state.reviews = [review, ...state.reviews.filter((item) => item.id !== review.id)];
  state.selectedReviewId = review.id;
  state.review = review;
  renderReview();
}

function renderReview() {
  if (!state.currentChapter) {
    resetReviewUI();
    return;
  }

  updateReviewButtons();
  renderReviewHistoryOptions();

  if (state.reviewLoading) {
    $("reviewSummary").textContent = "正在检查蓝图符合度、连续性和文风…";
    $("reviewPanel").classList.remove("hidden");
    $("reviewIssues").innerHTML = '<p class="hint">审稿中，请稍候。</p>';
    return;
  }

  const review = state.review;
  if (!review) {
    $("reviewSummary").textContent = "尚未审稿";
    $("reviewPanel").classList.add("hidden");
    $("reviewIssues").innerHTML = "";
    return;
  }

  const resultClass = review.passed ? "pass" : "fail";
  const resultText = review.passed ? "通过" : "建议修复";
  const skippedModel = review.skipped_model_review === true || review.model_name === "local_precheck";
  const consensus = review.consensus_recheck;
  const consensusLabel = consensus?.outcome === "overturned_pass"
    ? " · 二次复判通过"
    : consensus?.outcome === "confirmed_fail"
      ? " · 二次复判维持未通过"
      : consensus?.triggered
        ? " · 已记录二次复判"
        : "";
  $("reviewSummary").textContent =
    `第 ${review.round_no} 轮 · ${review.score} 分 · ${resultText}${skippedModel ? " · 本地预检短路（未调用模型）" : ""}${consensusLabel}`;
  $("reviewPanel").classList.remove("hidden");
  const consensusHtml = consensus?.note
    ? `<p class="hint"><strong>二次复判：</strong>${escapeHtml(consensus.note)}</p>`
    : "";
  const closure = review.issue_closure;
  const closureHtml = closure
    ? `<p class="hint">修复后逐项复核：上一轮 ${closure.previous_count || 0} 个阻断/重要问题，已解决 ${closure.resolved_count || 0}，仍存在 ${closure.persists_count || 0}，待确认 ${closure.uncertain_count || 0}，新增 ${closure.new_blocking_count || 0}。</p>`
    : "";

  const issues = review.issues || [];
  const issueHtml = issues.length
    ? issues.map((issue) => `
        <div class="review-issue ${escapeHtml(issue.severity || "minor")}">
          <div class="review-issue-title">
            [${escapeHtml(REVIEW_SEVERITY_TEXT[issue.severity] || issue.severity)}]
            ${escapeHtml(issue.category || "other")}
            ${issue.source === "precheck" ? `<span class="precheck-badge" title="${escapeHtml(issue.code || "")}">本地前置检查</span>` : ""}
          </div>
          <p><strong>问题：</strong>${escapeHtml(issue.description)}</p>
          ${issue.evidence ? `<p><strong>依据：</strong>${escapeHtml(issue.evidence)}</p>` : ""}
          ${issue.suggestion ? `<p><strong>建议：</strong>${escapeHtml(issue.suggestion)}</p>` : ""}
        </div>
      `).join("")
    : '<p class="hint">未发现需要修复的问题。</p>';

  $("reviewIssues").innerHTML = `
    <div class="review-score ${resultClass}">
      <strong>${review.score} 分 · ${resultText}</strong>
      <span class="hint">第 ${review.round_no} 轮审稿</span>
    </div>
    <p>${escapeHtml(review.summary || "")}</p>
    ${consensusHtml}
    ${closureHtml}
    ${issueHtml}
  `;
}

async function loadReviews(chapterId) {
  try {
    const reviews = await request(`/api/chapters/${chapterId}/reviews`);
    state.reviews = Array.isArray(reviews) ? reviews : [];
    state.review =
      state.reviews.find((item) => item.id === state.selectedReviewId) ||
      state.reviews[0] ||
      null;
    if (state.review) state.selectedReviewId = state.review.id;
  } catch (error) {
    state.reviews = [];
    state.review = null;
    state.selectedReviewId = "";
  }
  renderReview();
}

function renderReviewConfigForm() {
  const config = state.reviewConfig || {};
  const categories = state.reviewConfigCategories || {};
  const templates = state.reviewConfigTemplates || [];
  const categoryOptions = Object.entries(categories)
    .map(([value, label]) => `<option value="${value}">${escapeHtml(label)}</option>`)
    .join("");

  const templateSelect = $("reviewTemplateSelect");
  const templateOptions = templates
    .map(
      (template) =>
        `<option value="${template.id}" title="${escapeHtml(template.description || "")}">${escapeHtml(template.name)}</option>`
    )
    .join("");
  const isBuiltInTemplate = templates.some(
    (template) => template.id === config.template_id
  );
  const customOption =
    config.template_id === "custom" || !isBuiltInTemplate
      ? '<option value="custom">自定义规则</option>'
      : "";
  templateSelect.innerHTML = customOption + templateOptions;
  templateSelect.value = isBuiltInTemplate ? config.template_id : "custom";

  for (const id of ["reviewFocusCategories", "reviewIgnoredCategories"]) {
    const select = $(id);
    const selectedKey = id === "reviewFocusCategories" ? "focus_categories" : "ignored_categories";
    const selected = new Set(config[selectedKey] || []);
    select.innerHTML = categoryOptions;
    Array.from(select.options).forEach((option) => {
      option.selected = selected.has(option.value);
    });
  }
  $("reviewExtraInstruction").value = config.extra_instruction || "";

  const severityGrid = $("reviewSeverityGrid");
  const severityLevels = state.reviewSeverityLevels || {
    blocker: "阻断",
    major: "重要",
    minor: "建议",
  };
  const severityOverrides = config.severity_overrides || {};
  severityGrid.innerHTML = Object.entries(categories)
    .map(([category, label]) => {
      const selected = severityOverrides[category] || "";
      const options = [
        `<option value="">默认</option>`,
        ...Object.entries(severityLevels).map(
          ([value, text]) =>
            `<option value="${value}"${value === selected ? " selected" : ""}>${escapeHtml(text)}</option>`
        ),
      ].join("");
      return `
        <label class="review-severity-item">
          <span>${escapeHtml(label)}</span>
          <select data-severity-category="${category}">${options}</select>
        </label>
      `;
    })
    .join("");
}

async function loadReviewConfig() {
  if (!state.currentProject) return;
  try {
    const data = await request(
      `/api/projects/${state.currentProject.id}/review-config`
    );
    state.reviewConfig = data.config;
    state.reviewConfigCategories = data.categories || {};
    state.reviewSeverityLevels = data.severity_levels || {};
    state.reviewConfigTemplates = data.templates || [];
    renderReviewConfigForm();
  } catch (error) {
    $("reviewConfigStatus").textContent = error.message;
  }
}

async function toggleReviewConfig() {
  const panel = $("reviewConfigPanel");
  state.reviewConfigOpen = !state.reviewConfigOpen;
  panel.classList.toggle("hidden", !state.reviewConfigOpen);
  if (state.reviewConfigOpen && !state.reviewConfig) {
    await loadReviewConfig();
  }
}

function markReviewConfigCustom() {
  const select = $("reviewTemplateSelect");
  if (!select) return;
  if (!Array.from(select.options).some((option) => option.value === "custom")) {
    const option = document.createElement("option");
    option.value = "custom";
    option.textContent = "自定义规则";
    select.prepend(option);
  }
  select.value = "custom";
}

function applyReviewTemplate() {
  const templateId = $("reviewTemplateSelect").value;
  const template = (state.reviewConfigTemplates || []).find(
    (item) => item.id === templateId
  );
  if (!template) return;

  const selected = (id, values) => {
    const set = new Set(values || []);
    Array.from($(id).options).forEach((option) => {
      option.selected = set.has(option.value);
    });
  };

  selected("reviewFocusCategories", template.focus_categories);
  selected("reviewIgnoredCategories", template.ignored_categories);
  $("reviewExtraInstruction").value = template.extra_instruction || "";
  const severityOverrides = template.severity_overrides || {};
  $("reviewSeverityGrid")
    .querySelectorAll("select[data-severity-category]")
    .forEach((select) => {
      select.value = severityOverrides[select.dataset.severityCategory] || "";
    });
  $("reviewTemplateSelect").value = template.id;
  $("reviewConfigStatus").textContent = `已填充“${template.name}”模板，保存后生效。`;
}

async function saveReviewConfig() {
  if (!state.currentProject) return;
  const payload = {
    template_id: $("reviewTemplateSelect").value,
    focus_categories: Array.from($("reviewFocusCategories").selectedOptions).map(
      (option) => option.value
    ),
    ignored_categories: Array.from($("reviewIgnoredCategories").selectedOptions).map(
      (option) => option.value
    ),
    severity_overrides: Object.fromEntries(
      Array.from(
        $("reviewSeverityGrid").querySelectorAll("select[data-severity-category]")
      )
        .filter((select) => select.value)
        .map((select) => [select.dataset.severityCategory, select.value])
    ),
    extra_instruction: $("reviewExtraInstruction").value.trim(),
  };

  $("reviewConfigStatus").textContent = "保存中…";
  try {
    const data = await request(
      `/api/projects/${state.currentProject.id}/review-config`,
      { method: "PUT", body: JSON.stringify(payload) }
    );
    state.reviewConfig = data.config;
    state.reviewConfigCategories = data.categories || {};
    state.reviewSeverityLevels = data.severity_levels || {};
    state.reviewConfigTemplates = data.templates || [];
    renderReviewConfigForm();
    $("reviewConfigStatus").textContent = "已保存，后续审稿和修复会使用该规则。";
  } catch (error) {
    $("reviewConfigStatus").textContent = error.message;
    window.alert(error.message);
  }
}

async function runReview() {
  if (!state.currentChapter || state.reviewLoading) return;

  state.reviewLoading = true;
  renderReview();

  try {
    const review = await request(
      `/api/chapters/${state.currentChapter.id}/review`,
      { method: "POST" }
    );
    state.reviewLoading = false;
    syncReviewHistory(review);
  } catch (error) {
    state.reviewLoading = false;
    renderReview();
    window.alert(error.message);
  }
}

async function fixDraft(options = {}) {
  if (!state.currentChapter || state.fixStreaming || !state.review?.issues?.length) return;
  if (!ensureChapterWritable()) return;

  const continueJobId =
    typeof options === "string" ? options : options.continueJobId || null;
  const editor = $("chapterEditor");
  if (
    !continueJobId &&
    !window.confirm("将根据最新审稿意见流式生成完整修复稿，并自动保存为新版本。确定继续吗？")
  ) {
    return;
  }
  if (
    continueJobId &&
    state.chapterDirty &&
    !window.confirm("当前编辑器有未保存修改，续写会使用修复任务检查点片段并在完成后保存新版本，是否继续？")
  ) {
    return;
  }
  if (
    continueJobId &&
    !state.chapterDirty &&
    !window.confirm("将基于中断的修复片段继续请求模型，并在完成后保存为新的修复版本。确定继续吗？")
  ) {
    return;
  }

  state.fixStreaming = true;
  state.chapterDirty = false;
  clearEditorRecovery(state.currentChapter.id);
  editor.value = "";
  $("saveChapter").disabled = true;
  setInlineStatus(
    "saveStatus",
    continueJobId ? "正在基于中断片段续写修复稿…" : "正在根据审稿意见修复正文…"
  );
  updateReviewButtons();

  try {
    const params = new URLSearchParams();
    if (continueJobId) params.set("checkpoint_job_id", continueJobId);
    const query = params.toString() ? `?${params.toString()}` : "";
    const response = await fetch(
      `/api/chapters/${state.currentChapter.id}/fix/stream${query}`,
      { method: "POST" }
    );
    const data = await consumeChapterStream(response, editor);

    if (data.cancelled) {
      state.chapterDirty = true;
      flushEditorRecovery("interrupted");
      setInlineStatus(
        "saveStatus",
        data.message || "已停止修复；当前片段未保存为新版本，可手动保存。",
        "warning"
      );
      return;
    }

    clearEditorRecovery(state.currentChapter.id);
    setInlineStatus(
      "saveStatus",
      `AI 修复稿已保存为 v${data.version_no} · ${data.word_count} 字`,
      "success"
    );
    $("versionInfo").textContent = `正文版本 v${data.version_no} · ${data.word_count} 字`;
    await loadChapters();
    await loadReviews(state.currentChapter.id);
  } catch (error) {
    state.chapterDirty = true;
    flushEditorRecovery("interrupted");
    setInlineStatus("saveStatus", error.message, "error");
    window.alert(error.message);
  } finally {
    state.fixStreaming = false;
    state.generationStopping = false;
    $("saveChapter").disabled = false;
    updateReviewButtons();
    void refreshOpenJobHistory();
  }
}

async function runAutoFixLoop() {
  if (!state.currentChapter || state.fixStreaming) return;
  if (!ensureChapterWritable()) return;
  const fixScope = $("autoFixScope").value || "blocker_major";
  const maxFixRounds = Math.max(1, Math.min(5, Number($("autoFixRounds").value || 2)));
  if (!window.confirm(`将自动执行“审稿 → 修复 → 复审”，最多修复 ${maxFixRounds} 轮；每轮都会保存独立版本。确定继续吗？`)) {
    return;
  }

  const editor = $("chapterEditor");
  state.fixStreaming = true;
  state.chapterDirty = false;
  $("saveChapter").disabled = true;
  setInlineStatus("saveStatus", "正在启动自动审稿修复闭环…");
  updateReviewButtons();

  let finalData = null;

  try {
    const response = await fetch(
      `/api/chapters/${state.currentChapter.id}/auto-fix/stream?max_fix_rounds=${maxFixRounds}&fix_scope=${encodeURIComponent(fixScope)}`,
      { method: "POST" }
    );

    finalData = await consumeChapterStream(
      response,
      editor,
      handleAutoFixStreamEvent(state.currentChapter.id, editor)
    );

    await finalizeAutoFixStream(finalData, state.currentChapter.id);
  } catch (error) {
    state.chapterDirty = true;
    flushEditorRecovery("interrupted");
    setInlineStatus("saveStatus", error.message, "error");
    window.alert(error.message);
  } finally {
    state.fixStreaming = false;
    state.generationStopping = false;
    $("saveChapter").disabled = false;
    updateReviewButtons();
    void refreshOpenJobHistory();
  }
}

const FACT_TYPE_TEXT = {
  fact: "事实",
  state_change: "状态变化",
  foreshadow_plant: "伏笔·埋",
  foreshadow_advance: "伏笔·推进",
  foreshadow_recover: "伏笔·回收",
  knowledge: "角色认知",
};

function resetFactUI() {
  state.facts = [];
  state.factLoading = false;
  $("factSummary").textContent = "确认后的事实会注入后续生成";
  $("factPanel").classList.add("hidden");
  $("factList").innerHTML = "";
  $("manualFactForm").classList.add("hidden");
  $("manualFactForm").reset();
  delete $("manualFactForm").dataset.editingId;
  $("addFactBtn").disabled = true;
  $("extractFactsBtn").disabled = true;
  $("extractFactsBtn").textContent = "提取本章事实";
  $("exportFactsBtn").disabled = !state.currentProject;
}

function updateFactButton() {
  if (!state.currentChapter) {
    $("addFactBtn").disabled = true;
    return;
  }
  const hasDraft = $("chapterEditor").value.trim().length > 0;
  const busy = state.factLoading || state.draftStreaming || state.fixStreaming;
  $("addFactBtn").disabled = busy;
  $("extractFactsBtn").disabled = !hasDraft || busy;
  $("extractFactsBtn").textContent = state.factLoading ? "抽取中…" : "提取本章事实";
}

function renderFacts() {
  updateFactButton();

  if (state.factLoading) {
    $("factSummary").textContent = "正在抽取事实、状态变化和伏笔…";
    $("factPanel").classList.remove("hidden");
    $("factList").innerHTML = '<p class="hint">抽取中，请稍候。</p>';
    return;
  }

  const facts = state.facts || [];
  const proposedCount = facts.filter((item) => item.status === "proposed").length;
  const confirmedCount = facts.filter((item) => item.status === "confirmed").length;
  $("factSummary").textContent = facts.length
    ? `共 ${facts.length} 条 · 待确认 ${proposedCount} · 已确认 ${confirmedCount}`
    : "确认后的事实会注入后续生成";

  $("factPanel").classList.remove("hidden");

  if (!facts.length) {
    $("factList").innerHTML = '<p class="hint">暂无事实，可点击“新增事实”人工补充。</p>';
    return;
  }

  $("factList").innerHTML = facts
    .map((fact) => {
      const meta = [
        FACT_TYPE_TEXT[fact.event_type] || fact.event_type,
        fact.entity_name,
        fact.status === "confirmed" ? "已确认" : fact.status === "rejected" ? "已忽略" : "待确认",
      ]
        .filter(Boolean)
        .join(" · ");

      const reviewActions = fact.status === "proposed"
        ? `
            <button class="secondary" data-fact-confirm="${fact.id}" type="button">确认</button>
            <button class="ghost" data-fact-reject="${fact.id}" type="button">忽略</button>`
        : "";

      return `
        <div class="fact-item ${escapeHtml(fact.status)}">
          <div class="fact-content">
            <span class="fact-meta">${escapeHtml(meta)}</span>
            ${escapeHtml(fact.content)}
          </div>
          <div class="fact-edit-actions">
            ${reviewActions}
            <button class="ghost" data-fact-edit="${fact.id}" type="button">编辑</button>
            <button class="ghost" data-fact-delete="${fact.id}" type="button">删除</button>
          </div>
        </div>
      `;
    })
    .join("");

  $("factList").querySelectorAll("[data-fact-confirm]").forEach((button) => {
    button.addEventListener("click", () => updateFactStatus(button.dataset.factConfirm, "confirm"));
  });
  $("factList").querySelectorAll("[data-fact-reject]").forEach((button) => {
    button.addEventListener("click", () => updateFactStatus(button.dataset.factReject, "reject"));
  });
  $("factList").querySelectorAll("[data-fact-edit]").forEach((button) => {
    button.addEventListener("click", () => openManualFactForm(button.dataset.factEdit));
  });
  $("factList").querySelectorAll("[data-fact-delete]").forEach((button) => {
    button.addEventListener("click", () => deleteFact(button.dataset.factDelete));
  });
}

async function loadFacts(chapterId) {
  try {
    state.facts = await request(`/api/chapters/${chapterId}/facts`);
  } catch (error) {
    state.facts = [];
  }
  renderFacts();
}

async function extractFacts() {
  if (!state.currentChapter || state.factLoading) return;
  state.factLoading = true;
  renderFacts();

  try {
    state.facts = await request(
      `/api/chapters/${state.currentChapter.id}/facts/extract`,
      { method: "POST" }
    );
  } catch (error) {
    window.alert(error.message);
  } finally {
    state.factLoading = false;
    renderFacts();
    refreshOverviewIfOpen();
  }
}

async function updateFactStatus(factId, action) {
  try {
    const updated = await request(`/api/facts/${factId}/${action}`, { method: "POST" });
    state.facts = state.facts.map((item) => (item.id === factId ? updated : item));
    renderFacts();
    refreshOverviewIfOpen();
  } catch (error) {
    window.alert(error.message);
  }
}

function openManualFactForm(factId = null) {
  if (!state.currentChapter) return;

  const form = $("manualFactForm");
  const fact = factId ? state.facts.find((item) => item.id === factId) : null;

  form.dataset.editingId = fact?.id || "";
  $("manualFactType").value = fact?.event_type || "fact";
  $("manualFactEntity").value = fact?.entity_name || "";
  $("manualFactContent").value = fact?.content || "";
  $("saveManualFactBtn").textContent = fact ? "保存修改" : "保存事实";

  $("factPanel").classList.remove("hidden");
  form.classList.remove("hidden");
  $("manualFactContent").focus();
}

function closeManualFactForm() {
  const form = $("manualFactForm");
  form.classList.add("hidden");
  form.reset();
  delete form.dataset.editingId;
  $("saveManualFactBtn").textContent = "保存事实";
}

async function submitManualFactForm(event) {
  event.preventDefault();
  if (!state.currentChapter) return;

  const form = $("manualFactForm");
  const editingId = form.dataset.editingId;
  const content = $("manualFactContent").value.trim();
  if (!content) {
    window.alert("请填写事实内容");
    return;
  }

  const payload = {
    event_type: $("manualFactType").value,
    entity_type: "other",
    entity_name: $("manualFactEntity").value.trim() || null,
    content,
  };

  try {
    if (editingId) {
      await request(`/api/facts/${editingId}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
    } else {
      await request(`/api/projects/${state.currentProject.id}/facts`, {
        method: "POST",
        body: JSON.stringify({
          ...payload,
          chapter_id: state.currentChapter.id,
        }),
      });
    }

    closeManualFactForm();
    await loadFacts(state.currentChapter.id);
    refreshOverviewIfOpen();
  } catch (error) {
    window.alert(error.message);
  }
}

async function deleteFact(factId) {
  if (!window.confirm("确定删除这条事实吗？删除后不会再注入后续上下文。")) return;

  try {
    await request(`/api/facts/${factId}`, { method: "DELETE" });
    state.facts = state.facts.filter((item) => item.id !== factId);
    renderFacts();
    refreshOverviewIfOpen();
  } catch (error) {
    window.alert(error.message);
  }
}

const FORESHADOW_STATUS_TEXT = {
  open: "待推进",
  advanced: "待回收",
  recovered: "已回收",
};

function renderContinuityOverview() {
  const panel = $("continuityPanel");
  if (!state.overviewOpen || !state.continuityOverview) {
    panel.classList.add("hidden");
    return;
  }

  const data = state.continuityOverview;
  panel.classList.remove("hidden");
  $("continuityOverviewBtn").textContent = "收起总览";

  const entities = data.entities || [];
  $("entityStateList").innerHTML = entities.length
    ? entities.map((entity) => {
        const detail = entity.current_state
          || entity.static_facts?.[0]?.content
          || "暂无状态描述";
        const chapterRange = entity.first_chapter_no
          ? `第 ${entity.first_chapter_no}${
              entity.last_chapter_no && entity.last_chapter_no !== entity.first_chapter_no
                ? `–${entity.last_chapter_no}`
                : ""
            } 章`
          : "章节未知";
        return `
          <div class="continuity-card">
            <div class="continuity-card-title">${escapeHtml(entity.entity_name)}</div>
            <div class="continuity-meta">
              ${escapeHtml(entity.entity_type)} · ${chapterRange} · ${entity.mention_count} 条记录
            </div>
            <div>${escapeHtml(detail)}</div>
          </div>
        `;
      }).join("")
    : '<p class="hint">确认事实后，这里会归约实体当前状态。</p>';

  const foreshadows = data.foreshadows || [];
  $("foreshadowList").innerHTML = foreshadows.length
    ? foreshadows.map((item) => {
        const classes = [
          "continuity-card",
          item.needs_reminder ? "warning" : "",
          item.status === "recovered" ? "recovered" : "",
        ].filter(Boolean).join(" ");
        const meta = [
          FORESHADOW_STATUS_TEXT[item.status] || item.status,
          item.planted_chapter_no ? `埋于第 ${item.planted_chapter_no} 章` : "",
          item.chapter_gap != null && item.status !== "recovered"
            ? `间隔 ${item.chapter_gap} 章`
            : "",
        ].filter(Boolean).join(" · ");

        return `
          <div class="${classes}">
            <div class="continuity-card-title">${escapeHtml(item.title)}</div>
            <div class="continuity-meta">${escapeHtml(meta)}</div>
            <div>${escapeHtml(item.latest_content || "")}</div>
            ${item.reminder_reason ? `<div class="continuity-meta">⚠ ${escapeHtml(item.reminder_reason)}</div>` : ""}
          </div>
        `;
      }).join("")
    : '<p class="hint">确认伏笔事件后，这里会显示埋设、推进、回收和长期未回收提醒。</p>';

  const timeline = data.timeline || [];
  $("factTimelineList").innerHTML = timeline.length
    ? timeline.map((item) => {
        const chapterText = item.chapter_no
          ? `第 ${item.chapter_no} 章${item.chapter_title ? ` · ${item.chapter_title}` : ""}`
          : "未绑定章节";
        const typeText = FACT_TYPE_TEXT[item.event_type] || item.event_type;
        const title = item.payload?.foreshadow_title || item.entity_name || "";
        const timeText = formatDateTime(item.created_at);
        return `
          <div class="continuity-card fact-timeline-item">
            <div class="continuity-card-title">
              ${escapeHtml(chapterText)} · ${escapeHtml(typeText)}
            </div>
            <div class="continuity-meta">
              ${title ? escapeHtml(title) : ""}${timeText ? ` · ${escapeHtml(timeText)}` : ""}
            </div>
            <div>${escapeHtml(item.content || "")}</div>
          </div>
        `;
      }).join("")
    : '<p class="hint">确认事实后，这里会按章节顺序显示最近的状态变化和伏笔操作。</p>';
}

async function loadContinuityOverview() {
  if (!state.currentProject) return;
  try {
    state.continuityOverview = await request(
      `/api/projects/${state.currentProject.id}/continuity/overview`
    );
    renderContinuityOverview();

    const budgetEl = $("contextBudgetInfo");
    if (state.currentChapter) {
      const context = await request(
        `/api/chapters/${state.currentChapter.id}/context`
      );
      const stats = context.context_stats || {};
      budgetEl.textContent =
        `本章注入约 ${stats.total_chars || 0}/${stats.max_chars || 6000} 字 · ` +
        `历史片段 ${stats.history_included || 0}/${stats.history_candidates || 0} · ` +
        `实体 ${stats.entity_included || 0}/${stats.entity_candidates || 0} · ` +
        `伏笔 ${stats.foreshadow_included || 0}/${stats.foreshadow_candidates || 0}` +
        `${stats.truncated ? " · 已按预算裁剪" : ""}`;
    } else {
      budgetEl.textContent = "选择章节后可查看本章实际注入上下文的预算和裁剪情况。";
    }
  } catch (error) {
    window.alert(error.message);
  }
}

function refreshOverviewIfOpen() {
  if (state.overviewOpen) loadContinuityOverview();
}

async function toggleContinuityOverview() {
  state.overviewOpen = !state.overviewOpen;
  if (state.overviewOpen) {
    $("continuityOverviewBtn").textContent = "加载中…";
    await loadContinuityOverview();
  } else {
    $("continuityOverviewBtn").textContent = "状态/伏笔总览";
    $("continuityPanel").classList.add("hidden");
  }
}

function resetOutlinePanel() {
  const config = LEVEL_CONFIG[state.outlineLevel];
  $("outlineVersionSelect").innerHTML = '<option value="">暂无版本</option>';
  $("outlineTitle").value = "";
  $("outlineEditor").value = "";
  $("outlineTitle").disabled = true;
  $("outlineEditor").disabled = true;
  $("saveOutlineBtn").disabled = true;
  $("approveOutlineBtn").disabled = true;
  $("generateOutlineBtn").disabled = false;
  $("generateOutlineBtn").textContent = config.generate;
  $("outlineEditor").placeholder =
    state.outlineLevel === "CHAPTER_PLAN"
      ? "章节规划由 AI 结构化结果生成，并自动同步到章节列表。"
      : `点击“${config.generate}”，生成后可编辑并保存。`;
  setInlineStatus("outlineStatus", "");
}

async function loadOutlines() {
  if (!state.currentProject) return;
  state.outlines = await request(
    `/api/outlines/project/${state.currentProject.id}?level=${state.outlineLevel}`
  );
  const latest = state.outlines[0] || null;
  selectOutline(latest?.id || "");
}

function renderOutlineVersionOptions() {
  const select = $("outlineVersionSelect");
  if (!state.outlines.length) {
    select.innerHTML = '<option value="">暂无版本</option>';
    return;
  }

  select.innerHTML = state.outlines
    .map((outline) => {
      const source = outline.source === "ai" ? "AI" : "手动";
      const status = outline.locked ? "已锁定" : outline.status === "approved" ? "已批准" : "草稿";
      return `<option value="${outline.id}">v${outline.version_no} · ${source} · ${status}</option>`;
    })
    .join("");

  if (state.currentOutline) {
    select.value = state.currentOutline.id;
  }
}

function selectOutline(outlineId) {
  if (state.outlineDirty && !window.confirm("大纲有未保存修改，切换版本后将丢失，确定继续吗？")) {
    renderOutlineVersionOptions();
    return;
  }

  state.currentOutline = state.outlines.find((o) => o.id === outlineId) || null;
  state.outlineDirty = false;
  renderOutlineVersionOptions();

  const outline = state.currentOutline;
  if (!outline) {
    resetOutlinePanel();
    return;
  }

  const isChapterPlan = state.outlineLevel === "CHAPTER_PLAN";
  const editorLocked = outline.locked || isChapterPlan;

  $("outlineTitle").value = outline.title || "";
  $("outlineEditor").value = outline.content_md || "";
  $("outlineTitle").disabled = editorLocked;
  $("outlineEditor").disabled = editorLocked;
  $("saveOutlineBtn").disabled = editorLocked;
  $("approveOutlineBtn").disabled = outline.locked || outline.status === "approved";

  if (outline.locked) {
    setInlineStatus("outlineStatus", `v${outline.version_no} 已批准锁定`, "success");
  } else if (isChapterPlan) {
    setInlineStatus("outlineStatus", `v${outline.version_no} 已生成并同步章节；规划正文不支持直接回写。`);
  } else {
    setInlineStatus("outlineStatus", `v${outline.version_no} 草稿，可编辑保存`);
  }
}

async function generateOutline() {
  if (!state.currentProject) return;

  const config = LEVEL_CONFIG[state.outlineLevel];
  const instruction = $("outlineInstruction").value.trim();
  const button = $("generateOutlineBtn");
  button.disabled = true;
  button.textContent = "生成中，请稍候…";
  setInlineStatus("outlineStatus", config.loading);

  try {
    const body = { instruction: instruction || null };
    if (state.outlineLevel === "CHAPTER_PLAN") {
      body.chapter_count = Number($("chapterCount").value || 12);
    }

    const result = await request(
      `/api/outlines/project/${state.currentProject.id}/${config.endpoint}`,
      {
        method: "POST",
        body: JSON.stringify(body),
      }
    );

    let outline = result;
    if (state.outlineLevel === "CHAPTER_PLAN") {
      outline = result.outline;
      await loadChapters();
      window.alert(
        `章节规划已同步：新增 ${result.created} 章，更新 ${result.updated} 章，跳过已有正文 ${result.skipped} 章。`
      );
    }

    state.outlineDirty = false;
    await loadOutlines();
    selectOutline(outline.id);
    setInlineStatus("outlineStatus", `已生成 v${outline.version_no}，可检查后批准`, "success");
  } catch (error) {
    setInlineStatus("outlineStatus", error.message, "error");
    window.alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = config.generate;
  }
}

async function saveOutline() {
  if (!state.currentOutline) return;

  setInlineStatus("outlineStatus", "保存中…");
  $("saveOutlineBtn").disabled = true;

  try {
    const updated = await request(`/api/outlines/${state.currentOutline.id}`, {
      method: "PATCH",
      body: JSON.stringify({
        title: $("outlineTitle").value.trim() || null,
        content_md: $("outlineEditor").value,
      }),
    });

    const index = state.outlines.findIndex((o) => o.id === updated.id);
    if (index >= 0) state.outlines[index] = updated;
    state.currentOutline = updated;
    state.outlineDirty = false;
    renderOutlineVersionOptions();
    selectOutline(updated.id);
    setInlineStatus("outlineStatus", "修改已保存", "success");
  } catch (error) {
    setInlineStatus("outlineStatus", error.message, "error");
  } finally {
    $("saveOutlineBtn").disabled = false;
  }
}

async function approveOutline() {
  if (!state.currentOutline) return;
  if (!window.confirm("批准后该版本将锁定，并作为下一阶段生成依据。确定批准吗？")) return;

  try {
    const approved = await request(`/api/outlines/${state.currentOutline.id}/approve`, {
      method: "POST",
    });
    const index = state.outlines.findIndex((o) => o.id === approved.id);
    if (index >= 0) state.outlines[index] = approved;
    state.currentOutline = approved;
    state.outlineDirty = false;
    renderOutlineVersionOptions();
    selectOutline(approved.id);

    if (state.outlineLevel === "CHAPTER_PLAN") {
      setInlineStatus("outlineStatus", "章节规划已批准，可进入“章节写作”。", "success");
    }
  } catch (error) {
    window.alert(error.message);
  }
}


/* ---------- 项目信息、全书事实、任务记录、模型调用记录 ---------- */

function updateProjectHeader() {
  if (!state.currentProject) return;
  $("currentProjectName").textContent = state.currentProject.title;
  $("currentProjectMeta").textContent =
    [
      state.currentProject.genre,
      state.currentProject.sub_genre,
      state.currentProject.logline,
      state.currentProject.target_words
        ? `目标 ${state.currentProject.target_words} 字`
        : "",
    ]
      .filter(Boolean)
      .join(" · ") || "暂无题材和简介";
}

function openProjectEditModal() {
  if (!state.currentProject) return;
  const project = state.currentProject;
  $("editProjectTitle").value = project.title || "";
  $("editProjectGenre").value = project.genre || "";
  $("editProjectSubGenre").value = project.sub_genre || "";
  $("editProjectLogline").value = project.logline || "";
  $("editProjectStyleGuide").value = project.style_guide || "";
  $("editProjectTargetWords").value = project.target_words || "";
  $("projectEditHint").textContent = "修改后会立即用于后续大纲、蓝图、正文和审稿。";
  $("projectEditHint").style.color = "";
  $("projectEditModal").classList.remove("hidden");
  $("editProjectTitle").focus();
}

function closeProjectEditModal() {
  $("projectEditModal").classList.add("hidden");
}

async function saveProjectEdit() {
  if (!state.currentProject) return;
  const title = $("editProjectTitle").value.trim();
  if (!title) {
    $("projectEditHint").textContent = "书名不能为空。";
    $("projectEditHint").style.color = "#b91c1c";
    return;
  }
  const rawTargetWords = $("editProjectTargetWords").value.trim();
  let targetWords = null;
  if (rawTargetWords) {
    targetWords = Number(rawTargetWords);
    if (!Number.isInteger(targetWords) || targetWords < 1) {
      $("projectEditHint").textContent = "目标字数需为正整数，留空表示不设置。";
      $("projectEditHint").style.color = "#b91c1c";
      return;
    }
  }

  const button = $("saveProjectEditBtn");
  button.disabled = true;
  $("projectEditHint").textContent = "正在保存…";
  $("projectEditHint").style.color = "";
  try {
    const updated = await request(`/api/projects/${state.currentProject.id}`, {
      method: "PATCH",
      body: JSON.stringify({
        title,
        genre: $("editProjectGenre").value.trim() || null,
        sub_genre: $("editProjectSubGenre").value.trim() || null,
        logline: $("editProjectLogline").value.trim() || null,
        style_guide: $("editProjectStyleGuide").value.trim() || null,
        target_words: targetWords,
      }),
    });
    const previous = state.currentProject;
    state.currentProject = {
      ...previous,
      ...updated,
      chapter_count: previous.chapter_count,
      total_words: previous.total_words,
      volume_count: previous.volume_count,
    };
    state.projects = state.projects.map((item) =>
      item.id === updated.id ? { ...item, ...state.currentProject } : item
    );
    renderProjects();
    updateProjectHeader();
    closeProjectEditModal();
    if (state.projectOverview) await loadProjectOverview({ silent: true });
  } catch (error) {
    $("projectEditHint").textContent = error.message || "保存失败。";
    $("projectEditHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

function projectChapterText(chapterId) {
  if (!chapterId) return "未绑定章节";
  const chapter = (state.chapters || []).find((item) => item.id === chapterId);
  return chapter
    ? `第 ${chapter.chapter_no} 章 · ${chapter.title || "未命名"}`
    : "未知章节";
}

const FACT_STATUS_TEXT = {
  proposed: "待确认",
  confirmed: "已确认",
  rejected: "已忽略",
  archived: "已归档",
};

async function openProjectFactsModal() {
  if (!state.currentProject) return;
  $("projectFactsModal").classList.remove("hidden");
  await loadProjectFacts();
}

function closeProjectFactsModal() {
  $("projectFactsModal").classList.add("hidden");
  state.foreshadows = null;
  state.continuityOverview = null;
  if (state.currentProject && state.activeTab === "foreshadows") {
    void loadForeshadowTracker();
  } else if (state.currentProject && state.activeTab === "overview" && state.projectOverview) {
    void loadProjectOverview({ silent: true });
  }
}

async function loadProjectFacts() {
  if (!state.currentProject) return;
  const status = $("projectFactsStatusFilter").value;
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  $("projectFactsList").innerHTML = '<p class="hint">正在加载全书事实…</p>';
  try {
    state.projectFacts = await request(
      `/api/projects/${state.currentProject.id}/facts${query}`
    );
    renderProjectFacts();
  } catch (error) {
    $("projectFactsList").innerHTML =
      `<p class="job-history-message error">${escapeHtml(error.message)}</p>`;
  }
}

function renderProjectFacts() {
  const facts = state.projectFacts || [];
  const typeFilter = $("projectFactsTypeFilter").value;
  const keyword = $("projectFactsSearchInput").value.trim().toLowerCase();
  const shown = facts.filter((fact) => {
    if (typeFilter && fact.event_type !== typeFilter) return false;
    if (keyword) {
      const haystack = `${fact.entity_name || ""} ${fact.content || ""}`.toLowerCase();
      if (!haystack.includes(keyword)) return false;
    }
    return true;
  });

  const proposed = facts.filter((fact) => fact.status === "proposed").length;
  const confirmed = facts.filter((fact) => fact.status === "confirmed").length;
  const rejected = facts.filter((fact) => fact.status === "rejected").length;
  const archived = facts.filter((fact) => fact.status === "archived").length;
  $("projectFactsSummary").textContent =
    `当前读取 ${facts.length} 条（待确认 ${proposed} · 已确认 ${confirmed} · 已忽略 ${rejected} · 已归档 ${archived}），筛选后显示 ${shown.length} 条。` +
    (facts.length >= 300 ? " 单次最多显示最近 300 条。" : "");

  if (!shown.length) {
    $("projectFactsList").innerHTML =
      '<p class="hint">没有符合条件的事实。可以调整筛选条件，或在章节写作中点击“提取本章事实”“新增事实”。</p>';
    return;
  }

  $("projectFactsList").innerHTML = shown
    .map((fact) => {
      const meta = [
        projectChapterText(fact.chapter_id),
        FACT_TYPE_TEXT[fact.event_type] || fact.event_type,
        FACT_STATUS_TEXT[fact.status] || fact.status,
        fact.entity_name,
      ]
        .filter(Boolean)
        .join(" · ");
      const reviewActions =
        fact.status === "proposed"
          ? `
            <button class="secondary" data-project-fact-action="confirm" data-fact-id="${fact.id}" type="button">确认</button>
            <button class="ghost" data-project-fact-action="reject" data-fact-id="${fact.id}" type="button">忽略</button>
            <button class="ghost" data-project-fact-action="archive" data-fact-id="${fact.id}" type="button">归档</button>`
          : fact.status === "archived"
            ? `<button class="secondary" data-project-fact-action="confirm" data-fact-id="${fact.id}" type="button">恢复确认</button>`
            : `
            <button class="ghost" data-project-fact-action="archive" data-fact-id="${fact.id}" type="button">归档</button>`;
      return `
        <div class="fact-item ${escapeHtml(fact.status)}">
          <div class="fact-content">
            <span class="fact-meta">${escapeHtml(meta)}</span>
            ${escapeHtml(fact.content || "")}
          </div>
          <div class="fact-edit-actions">
            ${reviewActions}
            <button class="ghost" data-project-fact-action="delete" data-fact-id="${fact.id}" type="button">删除</button>
          </div>
        </div>
      `;
    })
    .join("");
}

async function handleProjectFactsClick(event) {
  const button = event.target.closest("button[data-project-fact-action]");
  if (!button) return;
  const action = button.dataset.projectFactAction;
  const factId = button.dataset.factId;
  if (!factId) return;
  if (action === "delete" && !window.confirm("确定删除这条事实吗？删除后不会再注入后续上下文。")) {
    return;
  }
  if (action === "archive" && !window.confirm("归档后这条事实不再注入后续上下文，可在“已归档（GC）”筛选中查看并恢复确认。继续吗？")) {
    return;
  }

  button.disabled = true;
  try {
    if (action === "delete") {
      await request(`/api/facts/${factId}`, { method: "DELETE" });
    } else {
      await request(`/api/facts/${factId}/${action}`, { method: "POST" });
    }
    await loadProjectFacts();
    if (state.currentChapter) await loadFacts(state.currentChapter.id);
    refreshOverviewIfOpen();
  } catch (error) {
    window.alert(error.message);
    button.disabled = false;
  }
}

async function loadProjectKnowledge() {
  if (!state.currentProject) return;
  $("knowledgeHint").textContent = "正在读取角色认知边界…";
  renderKnowledgePanel();
  try {
    state.projectKnowledge = await request(
      `/api/projects/${state.currentProject.id}/knowledge`
    );
    $("knowledgeHint").textContent = "";
    renderKnowledgePanel();
  } catch (error) {
    $("knowledgeHint").textContent = error.message || "读取角色认知边界失败";
  }
}

function renderKnowledgePanel() {
  const data = state.projectKnowledge;
  const list = $("knowledgeList");
  const proposedList = $("knowledgeProposedList");
  if (!data) {
    $("knowledgeSummary").textContent = "";
    list.innerHTML = '<p class="hint">正在加载…</p>';
    proposedList.innerHTML = "";
    return;
  }
  const stats = data.stats || {};
  const labels = data.state_labels || {};
  $("knowledgeSummary").textContent =
    `已确认 ${stats.confirmed_count || 0} 条 · 涉及角色 ${stats.character_count || 0} 个 · 待确认 ${stats.proposed_count || 0} 条 · 全部记录 ${stats.total_events || 0} 条。同一角色同一信息以最新章节为准。`;
  const proposed = data.proposed || [];
  proposedList.innerHTML = proposed.length
    ? `<h4>待确认（AI 抽取，确认后才会注入后续章节与参与预检）</h4>` + proposed
        .map((item) => `
          <div class="fact-item proposed">
            <div class="fact-content">
              <span class="fact-meta">${escapeHtml(item.knower)} · ${escapeHtml(item.state_label || labels[item.state] || item.state)} · ${escapeHtml(projectChapterText(item.chapter_id) || "全书")}</span>
              ${escapeHtml(item.title || item.content || "")}
            </div>
            <div class="fact-edit-actions">
              <button class="secondary" data-knowledge-action="confirm" data-fact-id="${item.fact_id}" type="button">确认</button>
              <button class="ghost" data-knowledge-action="reject" data-fact-id="${item.fact_id}" type="button">忽略</button>
            </div>
          </div>
        `)
        .join("")
    : "";
  const characters = data.characters || [];
  list.innerHTML = characters.length
    ? `<h4>已确认认知边界</h4>` + characters
        .map((character) => `
          <div class="knowledge-character-block">
            <strong>${escapeHtml(character.name)}</strong>
            <span class="hint">知道 ${character.counts?.knows || 0} · 不知道 ${character.counts?.does_not_know || 0} · 怀疑 ${character.counts?.suspects || 0} · 误以为 ${character.counts?.mistaken || 0}</span>
            ${(character.entries || []).map((entry) => `
              <div class="fact-item confirmed">
                <div class="fact-content">
                  <span class="fact-meta">${escapeHtml(entry.state_label || labels[entry.state] || entry.state)} · ${escapeHtml(projectChapterText(entry.chapter_id) || "全书")}</span>
                  ${escapeHtml(entry.title || entry.content || "")}
                </div>
              </div>
            `).join("")}
          </div>
        `)
        .join("")
    : '<p class="hint">还没有已确认的角色认知边界。可以在上方新增，或在事实账本确认 AI 抽取的“角色认知”条目。</p>';
}

async function addProjectKnowledge() {
  if (!state.currentProject) return;
  const knower = $("knowledgeKnowerInput").value.trim();
  const title = $("knowledgeTitleInput").value.trim();
  const stateValue = $("knowledgeStateInput").value;
  const knowledgeKey = $("knowledgeKeyInput").value.trim();
  if (!knower || !title) {
    $("knowledgeHint").textContent = "请填写角色名和要记录的信息。";
    return;
  }
  const button = $("addKnowledgeBtn");
  button.disabled = true;
  $("knowledgeHint").textContent = "正在保存…";
  try {
    state.projectKnowledge = await request(
      `/api/projects/${state.currentProject.id}/knowledge`,
      {
        method: "POST",
        body: JSON.stringify({
          knower,
          state: stateValue,
          title,
          knowledge_key: knowledgeKey || null,
        }),
      }
    );
    $("knowledgeKnowerInput").value = "";
    $("knowledgeTitleInput").value = "";
    $("knowledgeKeyInput").value = "";
    $("knowledgeHint").textContent = "已新增并确认该角色认知边界，后续章节将自动注入。";
    renderKnowledgePanel();
  } catch (error) {
    $("knowledgeHint").textContent = error.message || "保存失败";
  } finally {
    button.disabled = false;
  }
}

async function handleKnowledgeClick(event) {
  const button = event.target.closest("button[data-knowledge-action]");
  if (!button) return;
  const action = button.dataset.knowledgeAction;
  const factId = button.dataset.factId;
  if (!factId) return;
  button.disabled = true;
  try {
    await request(`/api/facts/${factId}/${action}`, { method: "POST" });
    await loadProjectKnowledge();
    if (state.currentProject && $("projectFactsModal").classList.contains("hidden") === false) {
      await loadProjectFacts();
    }
  } catch (error) {
    window.alert(error.message);
    button.disabled = false;
  }
}

async function openProjectKnowledgeModal() {
  if (!state.currentProject) return;
  $("projectKnowledgeModal").classList.remove("hidden");
  $("knowledgeHint").textContent = "";
  await loadProjectKnowledge();
}

function closeProjectKnowledgeModal() {
  $("projectKnowledgeModal").classList.add("hidden");
}

async function openProjectJobsModal() {
  if (!state.currentProject) return;
  $("projectJobsModal").classList.remove("hidden");
  await loadProjectJobs();
}

function closeProjectJobsModal() {
  $("projectJobsModal").classList.add("hidden");
}

async function loadProjectJobs() {
  if (!state.currentProject) return;
  $("projectJobsList").innerHTML = '<p class="hint">正在加载任务记录…</p>';
  try {
    state.projectJobs = await request(
      `/api/jobs?project_id=${encodeURIComponent(state.currentProject.id)}&limit=100`
    );
    renderProjectJobs();
  } catch (error) {
    $("projectJobsList").innerHTML =
      `<p class="job-history-message error">${escapeHtml(error.message)}</p>`;
  }
}

function renderProjectJobs() {
  const statusFilter = $("projectJobsStatusFilter").value;
  const typeFilter = $("projectJobsTypeFilter").value;
  const jobs = (state.projectJobs || []).filter((job) => {
    if (statusFilter && job.status !== statusFilter) return false;
    if (typeFilter && job.job_type !== typeFilter) return false;
    return true;
  });

  const failedCount = jobs.filter((job) => job.status === "failed").length;
  const activeCount = jobs.filter((job) => ["queued", "running"].includes(job.status)).length;
  $("projectJobsSummary").textContent =
    `共 ${jobs.length} 个任务 · 失败 ${failedCount} · 排队/执行中 ${activeCount}`;

  if (!jobs.length) {
    $("projectJobsList").innerHTML = '<p class="hint">没有符合条件的任务记录。</p>';
    return;
  }

  $("projectJobsList").innerHTML = jobs
    .map((job) => {
      const message = job.error_message || job.stage_message || "";
      const timeText = job.finished_at
        ? `完成于 ${formatDateTime(job.finished_at)}`
        : `创建于 ${formatDateTime(job.created_at)}`;
      const actions = [];
      if (job.status === "failed") {
        actions.push(
          `<button class="secondary" data-project-job-action="retry" data-project-job-id="${job.id}" type="button">重试</button>`
        );
      }
      if (["queued", "running"].includes(job.status)) {
        actions.push(
          `<button class="ghost" data-project-job-action="cancel" data-project-job-id="${job.id}" type="button">取消</button>`
        );
      }
      actions.push(
        `<button class="ghost" data-project-job-action="events" data-project-job-id="${job.id}" type="button">事件记录</button>`
      );
      return `
        <div class="job-history-item" data-project-job-item="${job.id}">
          <div class="job-history-head">
            <strong>${escapeHtml(JOB_TYPE_TEXT[job.job_type] || job.job_type)} · ${escapeHtml(projectChapterText(job.chapter_id))}</strong>
            <span class="job-history-meta">${escapeHtml(JOB_STATUS_TEXT[job.status] || job.status)} · ${job.progress || 0}%</span>
          </div>
          ${message ? `<p class="job-history-message ${job.error_message ? "error" : ""}">${escapeHtml(message)}</p>` : ""}
          <div class="job-history-meta">
            ${escapeHtml(timeText)} · 尝试 ${job.attempts || 0}/${job.max_attempts || 3}
            ${job.error_code ? ` · <code class="job-error-code">${escapeHtml(job.error_code)}</code>` : ""}
          </div>
          <div class="job-history-actions">${actions.join("")}</div>
          <div class="job-event-list hidden"></div>
        </div>
      `;
    })
    .join("");
}

async function handleProjectJobsClick(event) {
  const button = event.target.closest("button[data-project-job-action]");
  if (!button) return;
  const action = button.dataset.projectJobAction;
  const jobId = button.dataset.projectJobId;
  if (!jobId) return;
  const item = button.closest('[data-project-job-item]');
  const box = item?.querySelector(".job-event-list");

  if (action === "events") {
    if (!box) return;
    if (!box.classList.contains("hidden")) {
      box.classList.add("hidden");
      button.textContent = "事件记录";
      return;
    }
    box.classList.remove("hidden");
    button.textContent = "收起事件";
    if (box.dataset.loaded) return;
    box.innerHTML = '<p class="hint">事件记录加载中…</p>';
    try {
      const events = await request(`/api/jobs/${jobId}/event-records`);
      box.dataset.loaded = "1";
      box.innerHTML = renderJobEventRecords(events);
    } catch (error) {
      box.innerHTML = `<p class="job-history-message error">${escapeHtml(error.message)}</p>`;
    }
    return;
  }

  if (action === "retry" && !window.confirm("确定重试这个失败任务吗？")) return;
  if (action === "cancel" && !window.confirm("确定取消这个任务吗？")) return;

  button.disabled = true;
  try {
    await request(
      `/api/jobs/${jobId}/${action === "retry" ? "retry" : "cancel"}`,
      { method: "POST" }
    );
    await loadProjectJobs();
    void refreshOpenJobHistory();
  } catch (error) {
    window.alert(error.message);
    button.disabled = false;
  }
}

const TRACE_STATUS_TEXT = {
  success: "成功",
  failed: "失败",
  parse_error: "解析失败",
};

async function openModelTracesModal() {
  if (!state.currentProject) return;
  $("modelTracesModal").classList.remove("hidden");
  await loadModelTraces();
}

function closeModelTracesModal() {
  $("modelTracesModal").classList.add("hidden");
}

async function loadModelTraces() {
  if (!state.currentProject) return;
  const status = $("modelTracesStatusFilter").value;
  const query = status ? `&status=${encodeURIComponent(status)}` : "";
  $("modelTracesList").innerHTML = '<p class="hint">正在加载模型调用记录…</p>';
  try {
    const data = await request(
      `/api/projects/${state.currentProject.id}/model-traces?limit=100${query}`
    );
    state.modelTraces = data.items || [];
    state.modelTracesSummary = data.summary || {};
    renderModelTraces();
  } catch (error) {
    $("modelTracesList").innerHTML =
      `<p class="job-history-message error">${escapeHtml(error.message)}</p>`;
  }
}

function renderModelTraces() {
  const summary = state.modelTracesSummary || {};
  const avg = summary.avg_latency_ms != null
    ? `${(summary.avg_latency_ms / 1000).toFixed(1)} 秒`
    : "—";
  $("modelTracesSummary").textContent =
    `最近 ${summary.total || 0} 次调用 · 成功 ${summary.success || 0} · 失败 ${summary.failed || 0}` +
    `${summary.other ? ` · 解析/其他异常 ${summary.other}` : ""}` +
    ` · 输入 ${summary.total_input_tokens || 0} token · 输出 ${summary.total_output_tokens || 0} token · 平均耗时 ${avg}`;

  const traces = state.modelTraces || [];
  if (!traces.length) {
    $("modelTracesList").innerHTML = '<p class="hint">暂无可显示的调用记录。</p>';
    return;
  }

  $("modelTracesList").innerHTML = traces
    .map((trace) => {
      const statusText = TRACE_STATUS_TEXT[trace.status] || trace.status;
      const latency = trace.latency_ms != null
        ? `${(trace.latency_ms / 1000).toFixed(2)} 秒`
        : "—";
      const tokens =
        trace.input_tokens != null || trace.output_tokens != null
          ? `输入 ${trace.input_tokens ?? "—"} / 输出 ${trace.output_tokens ?? "—"} token`
          : "token 未记录（流式调用）";
      const chapterText = trace.chapter_id ? projectChapterText(trace.chapter_id) : "";
      return `
        <div class="trace-item ${escapeHtml(trace.status)}">
          <div class="trace-head">
            <strong>${escapeHtml(trace.agent_label || trace.agent_name)}${chapterText ? ` · ${escapeHtml(chapterText)}` : ""}</strong>
            <span class="trace-status ${escapeHtml(trace.status)}">${escapeHtml(statusText)}</span>
          </div>
          <div class="trace-meta">
            ${escapeHtml(formatDateTime(trace.created_at))} · 耗时 ${latency} · ${tokens} · 输出约 ${trace.response_chars || 0} 字 · ${escapeHtml(trace.prompt_version || "")}
          </div>
          ${trace.error_message ? `<div class="job-history-message error">${escapeHtml(trace.error_message)}</div>` : ""}
        </div>
      `;
    })
    .join("");
}

function formatStatNumber(value) {
  const number = Number(value || 0);
  return Number.isFinite(number) ? number.toLocaleString("zh-CN") : "0";
}

function formatWordNumber(value) {
  const number = Number(value || 0);
  if (number >= 10000) {
    const wan = number / 10000;
    return `${Number.isInteger(wan) ? wan : wan.toFixed(1)} 万`;
  }
  return `${number}`;
}

function formatWordPair(current, target) {
  const currentText = formatWordNumber(current);
  if (!target) return `${currentText} 字`;
  return `${currentText} / ${formatWordNumber(target)} 字`;
}

function parseOptionalPositiveInt(raw, { min = 1, max = 100000000, label = "数值" } = {}) {
  const text = String(raw ?? "").trim();
  if (!text) return { value: null };
  const value = Number(text);
  if (!Number.isInteger(value) || value < min || value > max) {
    return { error: `${label}需为 ${min}–${max} 之间的整数，留空表示不设置。` };
  }
  return { value };
}

function refreshOverviewProjectStats(stats) {
  if (!state.currentProject || !stats) return;
  state.currentProject = {
    ...state.currentProject,
    target_words: stats.project_target_words,
    chapter_target_words: stats.chapter_target_words,
  };
  state.projects = state.projects.map((item) =>
    item.id === state.currentProject.id
      ? {
          ...item,
          target_words: stats.project_target_words,
          chapter_target_words: stats.chapter_target_words,
          total_words: stats.total_words,
          chapter_count: stats.chapter_count,
          volume_count: stats.volume_count,
        }
      : item
  );
  renderProjects();
  updateProjectHeader();
}

async function loadProjectOverview({ silent = false } = {}) {
  if (!state.currentProject) return;
  const projectId = state.currentProject.id;
  if (!silent) {
    $("overviewLoading").classList.remove("hidden");
    $("overviewContent").classList.add("hidden");
    $("overviewLoading").innerHTML =
      '<h2>正在打开项目总览…</h2><p class="hint">正在统计全书字数、分卷进度和待处理事项。</p>';
  }
  try {
    const data = await request(`/api/projects/${projectId}/overview`);
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    state.projectOverview = data;
    state.currentProject = {
      ...state.currentProject,
      ...data.project,
      chapter_count: state.currentProject.chapter_count,
      total_words: data.stats.total_words,
      volume_count: data.stats.volume_count,
    };
    refreshOverviewProjectStats(data.stats);
    renderProjectOverview();
    if (state.activeTab === "structure") renderStructure();
  } catch (error) {
    $("overviewLoading").classList.remove("hidden");
    $("overviewContent").classList.add("hidden");
    $("overviewLoading").innerHTML =
      `<h2>项目总览加载失败</h2><p class="hint">${escapeHtml(error.message || "请稍后重试")}</p>`;
  }
}

function overviewTargetLabel(chapter) {
  if (chapter.target_words) return `${chapter.word_count || 0} / ${chapter.target_words} 字`;
  return `${chapter.word_count || 0} 字`;
}

function renderProjectOverview() {
  const data = state.projectOverview;
  if (!data) return;
  $("overviewLoading").classList.add("hidden");
  $("overviewContent").classList.remove("hidden");
  const project = data.project || state.currentProject || {};
  const stats = data.stats || {};

  $("overviewBookTitle").textContent = project.title || "未命名小说";
  $("overviewBookMeta").textContent =
    [project.genre, project.sub_genre, project.logline].filter(Boolean).join(" · ") ||
    "还没有填写题材和一句话故事";
  const percent = Number(stats.progress_percent || 0);
  $("overviewProgressBar").style.width = `${Math.max(0, Math.min(100, percent))}%`;
  $("overviewProgressText").textContent = stats.target_words
    ? `${formatWordNumber(stats.total_words)} / ${formatWordNumber(stats.target_words)} 字 · 完成 ${percent}%`
    : `已写 ${formatWordNumber(stats.total_words)} 字 · 还没设置全书目标字数`;

  const next = data.next_chapter;
  $("overviewNextHint").textContent = next
    ? `下一步：第 ${next.chapter_no} 章 · ${next.title}（${data.next_reason || next.stage_label}）`
    : data.next_reason || "还没有章节，先到结构管理里新增章节。";
  $("overviewContinueBtn").disabled = !next;
  $("overviewContinueBtn").textContent = next && next.word_count > 0 ? "继续检查/写作" : "开始写这一章";

  const continuity = data.continuity || {};
  const rhythmOverview = data.rhythm || {};
  const rhythmStats = rhythmOverview.stats || {};
  const rhythmCounts = rhythmOverview.counts || {};
  const rhythmWarnings = rhythmOverview.warnings || [];
  const staleForeshadow = continuity.stale_foreshadow_count || 0;
  const writingOverview = data.writing || {};
  const writingGoal = Number(writingOverview.daily_word_goal || 2000);
  const writingTodayWords = Number(writingOverview.today_words || 0);
  const writingGoalMet = Boolean(writingOverview.goal_met_today);
  const inspirationOverview = data.inspiration || {};
  const inspirationHasPremise = Boolean(inspirationOverview.has_premise);
  const inspirationConfirmed = Number(inspirationOverview.confirmed_goal_count || 0);
  const inspirationGoalCount = Number(inspirationOverview.volume_goal_count || 0);
  const inspirationHasProposal = Boolean(inspirationOverview.has_proposal);
  const inspirationValue = inspirationConfirmed > 0
    ? `${inspirationConfirmed} 卷已确认`
    : inspirationGoalCount > 0
      ? `${inspirationGoalCount} 卷待确认`
      : inspirationHasPremise
        ? "总概要已写"
        : "待梳理";
  const inspirationHint = !inspirationHasPremise
    ? "先写总概要，再用 AI 审改和推演卷目标"
    : inspirationHasProposal
      ? "有 1 组 AI 卷目标提案待采用 · 点击查看"
      : inspirationConfirmed > 0
        ? `总概要 ${inspirationOverview.premise_chars || 0} 字 · 已确认目标会注入正文上下文`
        : inspirationGoalCount > 0
          ? `${inspirationGoalCount} 卷目标待确认 · 点击查看`
          : `总概要 ${inspirationOverview.premise_chars || 0} 字 · 可让 AI 推演各卷目标`;
  const materialsOverview = data.materials || {};
  const materialTotal = Number(materialsOverview.total_count || 0);
  const materialActive = Number(materialsOverview.active_count || 0);
  const materialActiveLabels = materialsOverview.active_stage_labels || [];
  const materialsValue = materialTotal > 0 ? `${materialTotal} 条素材` : "还没有素材";
  const materialsHint = materialActive > 0
    ? `已选用：${materialActiveLabels.join(" / ") || `${materialActive} 项`} · 点击管理`
    : materialTotal > 0
      ? "尚未选用模板 · 点开查看并选用"
      : "保存范文或风格模板，用到再选用";
  const submissionOverview = data.submission || {};
  const submissionHasOutline = Boolean(submissionOverview.has_outline);
  const submissionHasProfile = Boolean(submissionOverview.has_profile);
  const submissionFilled = Number(submissionOverview.filled_field_count || 0);
  const submissionValue = submissionHasOutline
    ? "投稿大纲已整理"
    : "待整理投稿资料";
  const submissionHint = submissionHasOutline
    ? `已填 ${submissionFilled} 项资料 · 复制/导出前请核对`
    : submissionHasProfile
      ? `已填 ${submissionFilled} 项资料 · 可用 AI 生成投稿大纲`
      : "写作品卖点与简介，生成可投稿大纲";
  const statCards = [
    {
      label: "全书目标字数",
      value: stats.target_words ? `${formatWordNumber(stats.target_words)} 字` : "未设置",
      hint: stats.chapter_target_words
        ? `默认单章 ${stats.chapter_target_words} 字`
        : "点击设置目标和单章字数",
      action: "wordSettings",
    },
    {
      label: "已写字数",
      value: `${formatWordNumber(stats.total_words)} 字`,
      hint: stats.target_words ? `完成 ${percent}%` : "暂无进度百分比",
      action: "structure",
    },
    {
      label: "今日码字",
      value: `${formatStatNumber(writingTodayWords)} 字`,
      hint: writingGoalMet
        ? `已达标 · 每日目标 ${formatStatNumber(writingGoal)} 字`
        : `目标 ${formatStatNumber(writingGoal)} 字 · 还差 ${formatStatNumber(writingOverview.remaining_today || 0)} 字`,
      action: "writingStats",
    },
    {
      label: "灵感策划",
      value: inspirationValue,
      hint: inspirationHint,
      action: "inspiration",
    },
    {
      label: "素材库",
      value: materialsValue,
      hint: materialsHint,
      action: "materials",
    },
    {
      label: "投稿资料",
      value: submissionValue,
      hint: submissionHint,
      action: "submission",
    },
    {
      label: "章节",
      value: `${stats.written_chapters || 0} / ${stats.chapter_count || 0}`,
      hint: `共 ${stats.chapter_count || 0} 章，已写正文 ${stats.written_chapters || 0} 章`,
      action: "structure",
    },
    {
      label: "分卷",
      value: `${stats.volume_count || 0} 卷`,
      hint:
        stats.unassigned_chapters > 0
          ? `还有 ${stats.unassigned_chapters} 章未分卷`
          : "全书分卷结构",
      action: "structure",
    },
    {
      label: "审稿",
      value: `${stats.passed_chapters || 0} / ${stats.reviewed_chapters || 0}`,
      hint: `已审 ${stats.reviewed_chapters || 0} 章，通过 ${stats.passed_chapters || 0} 章`,
      action: "writing",
    },
    {
      label: "伏笔",
      value: `${continuity.open_foreshadow_count || 0} 条未回收`,
      hint:
        staleForeshadow > 0
          ? `⚠ ${staleForeshadow} 条长期未推进 · 点击查看`
          : `已回收 ${Math.max(0, (continuity.foreshadow_count || 0) - (continuity.open_foreshadow_count || 0))} 条 · 共 ${continuity.foreshadow_count || 0} 条`,
      action: "foreshadows",
    },
    {
      label: "角色状态",
      value: `${data.character_states?.tracked_count || 0} / ${data.character_states?.character_count || 0} 人`,
      hint:
        (data.character_states?.warning_count || 0) > 0
          ? `⚠ ${data.character_states.warning_count} 名待核对 · 点击查看`
          : (data.character_states?.character_count || 0) > 0
            ? `在场 ${data.character_states.active_count || 0} · 死亡 ${data.character_states.dead_count || 0} · 失踪 ${data.character_states.missing_count || 0}`
            : "还没有人物设定",
      action: "characters",
    },
    {
      label: "设定资料",
      value: `${data.settings?.entry_count || 0} 条`,
      hint: `人物 ${data.settings?.by_category?.character || 0} · 关系 ${data.settings?.relationship_count || 0} · 世界观 ${data.settings?.by_category?.world || 0}`,
      action: "settings",
    },
    {
      label: "一致性",
      value:
        (data.consistency?.active_count || 0) > 0
          ? `${data.consistency.warning_count || 0} 条待核对`
          : "暂无冲突",
      hint:
        (data.consistency?.active_count || 0) > 0
          ? `一般提示 ${data.consistency.info_count || 0} 条 · 已忽略 ${data.consistency.dismissed_count || 0} 条 · 点击查看`
          : `已检查 ${data.consistency?.checks_run || 12} 项规则 · 已忽略 ${data.consistency?.dismissed_count || 0} 条`,
      action: "consistency",
    },
    {
      label: "章节节奏",
      value: rhythmWarnings.length
        ? `${rhythmWarnings.length} 条节奏提醒`
        : `${rhythmCounts.advance || 0} 推进 · ${rhythmCounts.breath || 0} 呼吸`,
      hint: rhythmWarnings.length
        ? rhythmWarnings[0].message.length > 34
          ? `${rhythmWarnings[0].message.slice(0, 34)}… · 点击查看`
          : `${rhythmWarnings[0].message} · 点击查看`
        : rhythmStats.total
          ? `已标注 ${rhythmStats.classified || 0} / ${rhythmStats.total} 章${rhythmStats.unclassified ? ` · 未标注 ${rhythmStats.unclassified} 章` : ""}`
          : "生成或编辑蓝图后标注章节功能",
      action: "structure",
    },
  ];
  $("overviewStatsGrid").innerHTML = statCards
    .map(
      (card) => `
      <button class="ov-stat-card" type="button" data-overview-action="${card.action}">
        <span class="ov-stat-label">${escapeHtml(card.label)}</span>
        <strong class="ov-stat-value">${escapeHtml(card.value)}</strong>
        <span class="ov-stat-hint">${escapeHtml(card.hint)}</span>
      </button>`
    )
    .join("");

  renderOverviewVolumes(data);
  renderOverviewTodos(data);
  renderOverviewChapters(data);
}

function renderOverviewVolumes(data) {
  const parts = [];
  const volumes = data.volumes || [];
  for (const volume of volumes) {
    parts.push(`
      <button class="ov-volume-row" type="button" data-overview-volume-id="${volume.id}">
        <span class="ov-volume-head">
          <strong>${escapeHtml(volume.title)}</strong>
          <span class="hint">${volume.chapter_count || 0} 章 · ${volume.written_chapters || 0} 章已写</span>
        </span>
        <span class="ov-progress-track small"><span style="width:${Math.max(0, Math.min(100, Number(volume.progress_percent || 0)))}%"></span></span>
        <span class="ov-volume-meta">
          ${escapeHtml(formatWordPair(volume.word_count || 0, volume.effective_target_words))}
          <span>${volume.effective_target_words ? `${volume.progress_percent || 0}%` : "未设目标"}</span>
        </span>
      </button>`);
  }
  const unassigned = data.unassigned;
  if (unassigned && unassigned.chapter_count > 0) {
    parts.push(`
      <div class="ov-volume-row unassigned">
        <span class="ov-volume-head">
          <strong>未分卷</strong>
          <span class="hint">${unassigned.chapter_count} 章尚未分配到分卷</span>
        </span>
        <span class="ov-progress-track small"><span style="width:${Math.max(0, Math.min(100, Number(unassigned.progress_percent || 0)))}%"></span></span>
        <span class="ov-volume-meta">
          ${escapeHtml(formatWordPair(unassigned.word_count || 0, unassigned.effective_target_words))}
          <span>旧章节会保留在这里</span>
        </span>
      </div>`);
  }
  if (!parts.length) {
    $("overviewVolumesList").innerHTML =
      '<p class="hint ov-empty-hint">还没有分卷和章节。点“新建分卷”或在结构管理里新增章节。</p>';
  } else {
    $("overviewVolumesList").innerHTML = parts.join("");
  }
}

function renderOverviewTodos(data) {
  const todos = (data.todos || []).filter((todo) => Number(todo.count || 0) > 0);
  if (!todos.length) {
    $("overviewTodosList").innerHTML =
      '<p class="hint ov-empty-hint">目前没有待处理事项，可以继续往下写。</p>';
    return;
  }
  const renderItems = (todo) => {
    if (!(todo.items || []).length) return "";
    return `
      <div class="ov-todo-items">
        ${todo.items
          .map((item) => {
            const chapterId = item.chapter_id;
            const clickable = Boolean(chapterId);
            const tag = clickable ? "button" : "div";
            const attrs = clickable
              ? `type="button" class="ov-todo-item" data-overview-chapter-id="${chapterId}"`
              : 'class="ov-todo-item"';
            const chapterNo = item.chapter_no ? `第 ${item.chapter_no} 章 · ` : "";
            return `<${tag} ${attrs}>
              <span class="ov-todo-item-title">${escapeHtml(chapterNo)}${escapeHtml(item.title || "")}</span>
              <span class="hint">${escapeHtml(item.detail || "")}</span>
            </${tag}>`;
          })
          .join("")}
        ${todo.count > (todo.items || []).length ? `<span class="hint">还有 ${todo.count - todo.items.length} 条，进入对应页面查看。</span>` : ""}
      </div>`;
  };
  $("overviewTodosList").innerHTML = todos
    .map((todo) => {
      const openAction =
        todo.key === "inspiration"
          ? `<button class="ghost ov-todo-open" type="button" data-overview-open="inspiration">去灵感策划</button>`
          : todo.key === "foreshadows"
          ? `<button class="ghost ov-todo-open" type="button" data-overview-open="foreshadows">打开伏笔追踪</button>`
          : todo.key === "facts"
          ? `<button class="ghost ov-todo-open" type="button" data-overview-open="facts">打开全书事实账本</button>`
          : todo.key === "failed_jobs"
            ? `<button class="ghost ov-todo-open" type="button" data-overview-open="jobs">打开任务记录</button>`
            : todo.key === "settings"
              ? `<button class="ghost ov-todo-open" type="button" data-overview-open="settings">去建立设定资料</button>`
              : todo.key === "character_states"
                ? `<button class="ghost ov-todo-open" type="button" data-overview-open="characters">打开角色状态</button>`
                : todo.key === "consistency"
                  ? `<button class="ghost ov-todo-open" type="button" data-overview-open="consistency">打开一致性检查</button>`
                  : todo.key === "daily_goal"
                    ? `<button class="ghost ov-todo-open" type="button" data-overview-open="writingStats">打开写作统计</button>`
                    : todo.key === "character_states_setup"
                    ? `<button class="ghost ov-todo-open" type="button" data-overview-open="characters">去记录角色状态</button>`
                    : todo.key === "materials"
                    ? `<button class="ghost ov-todo-open" type="button" data-overview-open="materials">去素材库</button>`
                    : todo.key === "submission"
                    ? `<button class="ghost ov-todo-open" type="button" data-overview-open="submission">去投稿资料</button>`
                    : todo.key === "rhythm"
                    ? `<button class="ghost ov-todo-open" type="button" data-overview-open="structure">打开结构管理</button>`
                    : "";
      return `
        <section class="ov-todo-group">
          <div class="ov-todo-head">
            <span class="ov-todo-title">${escapeHtml(todo.title)} <em>${todo.count}</em></span>
            ${openAction}
          </div>
          <p class="hint">${escapeHtml(todo.hint || "")}</p>
          ${renderItems(todo)}
        </section>`;
    })
    .join("");
}

function renderOverviewChapters(data) {
  const filter = state.overviewChapterFilter || "all";
  document.querySelectorAll("[data-overview-filter]").forEach((button) => {
    button.classList.toggle("active", button.dataset.overviewFilter === filter);
  });
  const chapters = (data.chapters || []).filter((chapter) => {
    if (filter === "unwritten") return chapter.word_count === 0;
    if (filter === "failed") return chapter.latest_review && !chapter.latest_review.passed;
    if (filter === "passed") return chapter.latest_review && chapter.latest_review.passed;
    return true;
  });
  if (!chapters.length) {
    $("overviewChapterList").innerHTML =
      '<p class="hint ov-empty-hint">这个筛选条件下没有章节。</p>';
    return;
  }
  const volumeTitle = new Map((data.volumes || []).map((volume) => [volume.id, volume.title]));
  $("overviewChapterList").innerHTML = chapters
    .map((chapter) => {
      const review = chapter.latest_review;
      const reviewText = review
        ? review.passed
          ? `审稿通过 · ${review.score ?? "—"} 分`
          : `审稿未过 · ${review.score ?? "—"} 分`
        : "";
      return `
        <button class="ov-chapter-row" type="button" data-overview-chapter-id="${chapter.id}">
          <span class="ov-chapter-main">
            <span class="ov-chapter-no">第 ${chapter.chapter_no} 章</span>
            <strong>${escapeHtml(chapter.title)}</strong>
            ${chapter.locked ? '<span class="ov-lock-badge">已锁定</span>' : ""}
          </span>
          <span class="ov-chapter-meta">
            <span class="stage-badge stage-${escapeHtml(chapter.stage)}">${escapeHtml(chapter.stage_label)}</span>
            ${volumeTitle.get(chapter.volume_id) ? `<span class="ov-chapter-volume">${escapeHtml(volumeTitle.get(chapter.volume_id))}</span>` : '<span class="ov-chapter-volume muted">未分卷</span>'}
            ${reviewText ? `<span class="ov-chapter-review ${review.passed ? "passed" : "failed"}">${escapeHtml(reviewText)}</span>` : ""}
          </span>
          <span class="ov-chapter-words">${escapeHtml(overviewTargetLabel(chapter))}</span>
        </button>`;
    })
    .join("");
}

async function openChapterFromOverview(chapterId) {
  if (!chapterId) return;
  let chapter = state.chapters.find((item) => item.id === chapterId);
  if (!chapter) {
    await loadChapters();
    chapter = state.chapters.find((item) => item.id === chapterId);
  }
  if (!chapter) {
    window.alert("章节不存在，请刷新项目后再试。");
    return;
  }
  switchTab("writing");
  await selectChapter(chapter.id);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function handleOverviewClick(event) {
  const openButton = event.target.closest("[data-overview-open]");
  if (openButton) {
    if (openButton.dataset.overviewOpen === "facts") {
      void openProjectFactsModal();
    } else if (openButton.dataset.overviewOpen === "inspiration") {
      void switchProjectTab("inspiration");
    } else if (openButton.dataset.overviewOpen === "foreshadows") {
      void switchProjectTab("foreshadows");
    } else if (openButton.dataset.overviewOpen === "jobs") {
      void openProjectJobsModal();
    } else if (openButton.dataset.overviewOpen === "settings") {
      void switchProjectTab("settings");
    } else if (openButton.dataset.overviewOpen === "characters") {
      void switchProjectTab("characters");
    } else if (openButton.dataset.overviewOpen === "consistency") {
      void switchProjectTab("consistency");
    } else if (openButton.dataset.overviewOpen === "writingStats") {
      void switchProjectTab("writingStats");
    } else if (openButton.dataset.overviewOpen === "materials") {
      void switchProjectTab("materials");
    } else if (openButton.dataset.overviewOpen === "submission") {
      void switchProjectTab("submission");
    } else if (openButton.dataset.overviewOpen === "structure") {
      void switchProjectTab("structure");
    }
    return;
  }
  const stat = event.target.closest("[data-overview-action]");
  if (stat) {
    const action = stat.dataset.overviewAction;
    if (action === "wordSettings") openWordSettingsModal();
    else if (action === "inspiration") void switchProjectTab("inspiration");
    else if (action === "structure") void switchProjectTab("structure");
    else if (action === "writing") void switchProjectTab("writing");
    else if (action === "settings") void switchProjectTab("settings");
    else if (action === "characters") void switchProjectTab("characters");
    else if (action === "foreshadows") void switchProjectTab("foreshadows");
    else if (action === "consistency") void switchProjectTab("consistency");
    else if (action === "writingStats") void switchProjectTab("writingStats");
    else if (action === "materials") void switchProjectTab("materials");
    else if (action === "submission") void switchProjectTab("submission");
    else if (action === "continuity") {
      const firstChapter = state.chapters[0];
      if (firstChapter) {
        void openChapterFromOverview(firstChapter.id).then(() => {
          $("continuityPanel").classList.remove("hidden");
          $("continuityOverviewBtn").textContent = "收起状态/伏笔总览";
          void loadContinuityOverview();
        });
      } else {
        window.alert("还没有章节。");
      }
    }
    return;
  }
  const volumeRow = event.target.closest("[data-overview-volume-id]");
  if (volumeRow) {
    void switchProjectTab("structure");
    return;
  }
  const chapterRow = event.target.closest("[data-overview-chapter-id]");
  if (chapterRow) {
    void openChapterFromOverview(chapterRow.dataset.overviewChapterId);
  }
}

function renderStructure() {
  const data = state.projectOverview;
  if (!data) {
    $("structureSummary").textContent = "正在加载结构…";
    $("structureTree").innerHTML = '<p class="hint">正在加载结构…</p>';
    return;
  }
  const stats = data.stats || {};
  $("structureSummary").textContent =
    `${stats.volume_count || 0} 卷 · ${stats.chapter_count || 0} 章 · 已写 ${formatWordNumber(stats.total_words || 0)} / ${stats.target_words ? formatWordNumber(stats.target_words) : "未设"} 字` +
    ` · 默认单章 ${stats.chapter_target_words ? `${stats.chapter_target_words} 字` : "未设置"}`;

  const chaptersByVolume = new Map();
  for (const chapter of data.chapters || []) {
    const key = chapter.volume_id || "__unassigned__";
    if (!chaptersByVolume.has(key)) chaptersByVolume.set(key, []);
    chaptersByVolume.get(key).push(chapter);
  }

  const renderChapterRows = (chapters) => {
    if (!chapters.length) {
      return '<p class="hint structure-volume-empty">这一卷还没有章节，点下方“在本卷新增章节”。</p>';
    }
    return chapters
      .map((chapter, index) => {
        const target = chapter.target_words;
        const review = chapter.latest_review;
        return `
          <div class="structure-chapter-row" data-structure-chapter-id="${chapter.id}">
            <div class="structure-chapter-main">
              <span class="structure-chapter-no">第 ${chapter.chapter_no} 章</span>
              <strong>${escapeHtml(chapter.title)}</strong>
              ${chapter.locked ? '<span class="ov-lock-badge">已锁定</span>' : ""}
            </div>
            <div class="structure-chapter-meta">
              <span class="stage-badge stage-${escapeHtml(chapter.stage)}">${escapeHtml(chapter.stage_label)}</span>
              <span class="structure-word-count">${escapeHtml(formatWordPair(chapter.word_count || 0, target))}</span>
              ${review ? `<span class="ov-chapter-review ${review.passed ? "passed" : "failed"}">${review.score ?? "—"} 分${review.passed ? " · 通过" : " · 未过"}</span>` : ""}
            </div>
            <div class="structure-chapter-actions">
              <button class="ghost" type="button" data-structure-action="write-chapter" data-chapter-id="${chapter.id}">写作</button>
              <button class="ghost" type="button" data-structure-action="edit-chapter" data-chapter-id="${chapter.id}">设置</button>
              <button class="ghost structure-move-btn" type="button" data-structure-action="move-chapter-up" data-chapter-id="${chapter.id}" ${index === 0 ? "disabled" : ""} title="在当前分卷内上移">↑</button>
              <button class="ghost structure-move-btn" type="button" data-structure-action="move-chapter-down" data-chapter-id="${chapter.id}" ${index === chapters.length - 1 ? "disabled" : ""} title="在当前分卷内下移">↓</button>
            </div>
          </div>`;
      })
      .join("");
  };

  const volumes = data.volumes || [];
  const parts = [];
  volumes.forEach((volume, index) => {
    const chapters = chaptersByVolume.get(volume.id) || [];
    parts.push(`
      <section class="structure-volume" data-volume-id="${volume.id}">
        <div class="structure-volume-head">
          <div class="structure-volume-title">
            <span class="structure-volume-index">第 ${index + 1} 卷</span>
            <h4>${escapeHtml(volume.title)}</h4>
            <span class="ov-volume-count">${volume.chapter_count || 0} 章</span>
          </div>
          <div class="structure-volume-actions">
            <button class="ghost" type="button" data-structure-action="move-volume-up" data-volume-id="${volume.id}" ${index === 0 ? "disabled" : ""}>上移</button>
            <button class="ghost" type="button" data-structure-action="move-volume-down" data-volume-id="${volume.id}" ${index === volumes.length - 1 ? "disabled" : ""}>下移</button>
            <button class="ghost" type="button" data-structure-action="edit-volume" data-volume-id="${volume.id}">编辑</button>
            <button class="ghost danger" type="button" data-structure-action="delete-volume" data-volume-id="${volume.id}">删除</button>
          </div>
        </div>
        ${volume.summary ? `<p class="hint structure-volume-summary">${escapeHtml(volume.summary)}</p>` : ""}
        <div class="structure-volume-progress">
          <div class="ov-progress-track small"><span style="width:${Math.max(0, Math.min(100, Number(volume.progress_percent || 0)))}%"></span></div>
          <span class="hint">${escapeHtml(formatWordPair(volume.word_count || 0, volume.effective_target_words))}${volume.effective_target_words ? ` · ${volume.progress_percent || 0}%` : " · 未设目标"}</span>
        </div>
        <div class="structure-chapters">${renderChapterRows(chapters)}</div>
        <button class="ghost structure-add-chapter-inline" type="button" data-structure-action="add-chapter-to-volume" data-volume-id="${volume.id}">＋ 在本卷新增章节</button>
      </section>`);
  });

  const unassignedChapters = chaptersByVolume.get("__unassigned__") || [];
  if (unassignedChapters.length) {
    parts.push(`
      <section class="structure-volume unassigned" data-volume-id="">
        <div class="structure-volume-head">
          <div class="structure-volume-title">
            <span class="structure-volume-index muted">未分卷</span>
            <h4>未分卷章节</h4>
            <span class="ov-volume-count">${unassignedChapters.length} 章</span>
          </div>
          <span class="hint">点章节“设置”可分配到某个分卷</span>
        </div>
        <div class="structure-chapters">${renderChapterRows(unassignedChapters)}</div>
      </section>`);
  }

  if (!parts.length) {
    $("structureTree").innerHTML = `
      <div class="structure-empty card">
        <h4>还没有分卷和章节</h4>
        <p class="hint">先创建第一卷，再往卷里新增章节；也可以直接新增未分卷章节，之后再分配。</p>
      </div>`;
    return;
  }
  $("structureTree").innerHTML = parts.join("");
}

async function refreshProjectStructureData() {
  if (!state.currentProject) return;
  const results = await Promise.allSettled([loadProjectOverview({ silent: true }), loadChapters()]);
  const failed = results.find((item) => item.status === "rejected");
  if (failed) {
    window.alert(failed.reason?.message || "刷新项目数据失败，请重试。");
  }
  if (state.activeTab === "structure") renderStructure();
}

function openWordSettingsModal() {
  if (!state.currentProject) return;
  const stats = state.projectOverview?.stats || {};
  const projectTarget = stats.project_target_words ?? state.currentProject.target_words ?? "";
  const chapterTarget = stats.chapter_target_words ?? state.currentProject.chapter_target_words ?? "";
  $("wordSettingsProjectTarget").value = projectTarget || "";
  $("wordSettingsChapterTarget").value = chapterTarget || "";
  $("wordSettingsHint").textContent = "";
  $("wordSettingsHint").style.color = "";
  $("wordSettingsModal").classList.remove("hidden");
  $("wordSettingsProjectTarget").focus();
}

function closeWordSettingsModal() {
  $("wordSettingsModal").classList.add("hidden");
}

async function saveWordSettings() {
  if (!state.currentProject) return;
  const projectResult = parseOptionalPositiveInt($("wordSettingsProjectTarget").value, {
    min: 1,
    label: "全书目标字数",
  });
  if (projectResult.error) {
    $("wordSettingsHint").textContent = projectResult.error;
    $("wordSettingsHint").style.color = "#b91c1c";
    return;
  }
  const chapterResult = parseOptionalPositiveInt($("wordSettingsChapterTarget").value, {
    min: 100,
    max: 20000,
    label: "默认单章目标字数",
  });
  if (chapterResult.error) {
    $("wordSettingsHint").textContent = chapterResult.error;
    $("wordSettingsHint").style.color = "#b91c1c";
    return;
  }
  const button = $("saveWordSettingsBtn");
  button.disabled = true;
  $("wordSettingsHint").textContent = "正在保存…";
  $("wordSettingsHint").style.color = "";
  try {
    const updated = await request(`/api/projects/${state.currentProject.id}`, {
      method: "PATCH",
      body: JSON.stringify({
        target_words: projectResult.value,
        chapter_target_words: chapterResult.value,
      }),
    });
    const previous = state.currentProject;
    state.currentProject = {
      ...previous,
      ...updated,
      chapter_count: previous.chapter_count,
      total_words: previous.total_words,
      volume_count: previous.volume_count,
    };
    state.projects = state.projects.map((item) =>
      item.id === updated.id ? { ...item, ...state.currentProject } : item
    );
    closeWordSettingsModal();
    await loadProjectOverview({ silent: true });
    if (!state.projectOverview) {
      renderProjects();
      updateProjectHeader();
    }
  } catch (error) {
    $("wordSettingsHint").textContent = error.message || "保存失败。";
    $("wordSettingsHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

function openVolumeModal(volumeId = "") {
  if (!state.currentProject) return;
  state.editingVolumeId = volumeId || "";
  const volume = (state.projectOverview?.volumes || []).find((item) => item.id === volumeId);
  $("volumeModalTitle").textContent = volume ? "编辑分卷" : "新建分卷";
  $("volumeTitleInput").value = volume?.title || "";
  $("volumeSummaryInput").value = volume?.summary || "";
  $("volumeTargetWordsInput").value = volume?.target_words || "";
  $("volumeModalHint").textContent = volume
    ? "删除分卷不会删除章节；章节会自动回到“未分卷”。"
    : "新建分卷后可把章节分配到该卷，也可以设定这一卷的目标字数。";
  $("volumeModalHint").style.color = "";
  $("volumeModal").classList.remove("hidden");
  $("volumeTitleInput").focus();
}

function closeVolumeModal() {
  $("volumeModal").classList.add("hidden");
  state.editingVolumeId = "";
}

async function saveVolume() {
  if (!state.currentProject) return;
  const title = $("volumeTitleInput").value.trim();
  if (!title) {
    $("volumeModalHint").textContent = "分卷名称不能为空。";
    $("volumeModalHint").style.color = "#b91c1c";
    return;
  }
  const targetResult = parseOptionalPositiveInt($("volumeTargetWordsInput").value, {
    min: 100,
    label: "本卷目标字数",
  });
  if (targetResult.error) {
    $("volumeModalHint").textContent = targetResult.error;
    $("volumeModalHint").style.color = "#b91c1c";
    return;
  }
  const button = $("saveVolumeBtn");
  button.disabled = true;
  $("volumeModalHint").textContent = "正在保存…";
  $("volumeModalHint").style.color = "";
  const body = {
    title,
    summary: $("volumeSummaryInput").value.trim() || null,
    target_words: targetResult.value,
  };
  try {
    if (state.editingVolumeId) {
      await request(`/api/volumes/${state.editingVolumeId}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
    } else {
      await request(`/api/projects/${state.currentProject.id}/volumes`, {
        method: "POST",
        body: JSON.stringify(body),
      });
    }
    closeVolumeModal();
    await refreshProjectStructureData();
  } catch (error) {
    $("volumeModalHint").textContent = error.message || "保存失败。";
    $("volumeModalHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

function openChapterSettingsModal(mode, chapterId = "", volumeId = "") {
  if (!state.currentProject) return;
  const chapters = state.projectOverview?.chapters || [];
  const chapter = mode === "edit" ? chapters.find((item) => item.id === chapterId) : null;
  if (mode === "edit" && !chapter) {
    window.alert("章节不存在，请刷新后重试。");
    return;
  }
  state.chapterSettingsMode = mode;
  state.chapterSettingsChapterId = chapterId || "";

  const volumeOptions = [
    '<option value="">未分卷</option>',
    ...(state.projectOverview?.volumes || []).map(
      (volume) => `<option value="${volume.id}">${escapeHtml(volume.title)}</option>`
    ),
  ];
  $("chapterSettingsVolumeSelect").innerHTML = volumeOptions.join("");
  $("chapterSettingsHint").textContent = "";
  $("chapterSettingsHint").style.color = "";
  const defaultTarget = state.projectOverview?.stats?.chapter_target_words || state.currentProject.chapter_target_words;

  if (mode === "edit" && chapter) {
    $("chapterSettingsHeading").textContent = "章节设置";
    $("chapterSettingsMeta").textContent =
      `第 ${chapter.chapter_no} 章 · ${chapter.stage_label} · 当前 ${formatWordNumber(chapter.word_count || 0)} 字`;
    $("chapterSettingsTitleInput").value = chapter.title || "";
    $("chapterSettingsVolumeSelect").value = chapter.volume_id || "";
    $("chapterSettingsTargetWordsInput").value = chapter.target_words || "";
    $("chapterSettingsTargetWordsInput").placeholder = defaultTarget
      ? `跟随项目默认（${defaultTarget} 字）`
      : "跟随项目默认";
    $("chapterSettingsDangerActions").style.display = "";
    $("toggleChapterLockFromSettingsBtn").textContent = chapter.locked ? "解锁章节" : "锁定章节";
    $("toggleChapterLockFromSettingsBtn").disabled = false;
    $("deleteChapterFromSettingsBtn").disabled = Boolean(chapter.locked);
    $("deleteChapterFromSettingsBtn").title = chapter.locked ? "请先解锁章节再删除" : "删除章节";
    $("saveChapterSettingsBtn").textContent = "保存章节设置";
  } else {
    $("chapterSettingsHeading").textContent = "新增章节";
    $("chapterSettingsMeta").textContent = "新章节会追加到全书章节列表末尾，可同时指定分卷和本章目标字数。";
    $("chapterSettingsTitleInput").value = "";
    $("chapterSettingsVolumeSelect").value = volumeId || "";
    $("chapterSettingsTargetWordsInput").value = "";
    $("chapterSettingsTargetWordsInput").placeholder = defaultTarget
      ? `留空跟随项目默认（${defaultTarget} 字）`
      : "留空跟随项目默认";
    $("chapterSettingsDangerActions").style.display = "none";
    $("saveChapterSettingsBtn").textContent = "新增章节";
  }
  $("chapterSettingsModal").classList.remove("hidden");
  $("chapterSettingsTitleInput").focus();
}

function closeChapterSettingsModal() {
  $("chapterSettingsModal").classList.add("hidden");
  state.chapterSettingsMode = "edit";
  state.chapterSettingsChapterId = "";
}

async function saveChapterSettings() {
  if (!state.currentProject) return;
  const title = $("chapterSettingsTitleInput").value.trim();
  if (state.chapterSettingsMode === "edit" && !title) {
    $("chapterSettingsHint").textContent = "章节标题不能为空。";
    $("chapterSettingsHint").style.color = "#b91c1c";
    return;
  }
  const targetResult = parseOptionalPositiveInt($("chapterSettingsTargetWordsInput").value, {
    min: 100,
    max: 20000,
    label: "本章目标字数",
  });
  if (targetResult.error) {
    $("chapterSettingsHint").textContent = targetResult.error;
    $("chapterSettingsHint").style.color = "#b91c1c";
    return;
  }
  const volumeId = $("chapterSettingsVolumeSelect").value || null;
  const button = $("saveChapterSettingsBtn");
  button.disabled = true;
  $("chapterSettingsHint").textContent = "正在保存…";
  $("chapterSettingsHint").style.color = "";
  try {
    if (state.chapterSettingsMode === "create") {
      await request(`/api/chapters/project/${state.currentProject.id}`, {
        method: "POST",
        body: JSON.stringify({
          title: title || null,
          volume_id: volumeId,
          target_words: targetResult.value,
        }),
      });
    } else {
      await request(`/api/chapters/${state.chapterSettingsChapterId}`, {
        method: "PATCH",
        body: JSON.stringify({
          title,
          volume_id: volumeId,
          target_words: targetResult.value,
        }),
      });
    }
    closeChapterSettingsModal();
    await refreshProjectStructureData();
  } catch (error) {
    $("chapterSettingsHint").textContent = error.message || "保存失败。";
    $("chapterSettingsHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

async function toggleChapterLockFromSettings() {
  if (!state.currentProject || state.chapterSettingsMode !== "edit") return;
  const chapter = (state.projectOverview?.chapters || []).find(
    (item) => item.id === state.chapterSettingsChapterId
  );
  if (!chapter) return;
  const button = $("toggleChapterLockFromSettingsBtn");
  button.disabled = true;
  try {
    await request(`/api/chapters/${chapter.id}/lock`, {
      method: "POST",
      body: JSON.stringify({ locked: !chapter.locked }),
    });
    await refreshProjectStructureData();
    const fresh = (state.projectOverview?.chapters || []).find((item) => item.id === chapter.id);
    if (fresh) {
      $("toggleChapterLockFromSettingsBtn").textContent = fresh.locked ? "解锁章节" : "锁定章节";
      $("deleteChapterFromSettingsBtn").disabled = Boolean(fresh.locked);
      $("chapterSettingsMeta").textContent =
        `第 ${fresh.chapter_no} 章 · ${fresh.stage_label} · 当前 ${formatWordNumber(fresh.word_count || 0)} 字`;
      $("chapterSettingsHint").textContent = fresh.locked ? "章节已锁定。" : "章节已解锁。";
      $("chapterSettingsHint").style.color = "";
    }
  } catch (error) {
    $("chapterSettingsHint").textContent = error.message || "操作失败。";
    $("chapterSettingsHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

async function deleteChapterFromSettings() {
  if (!state.currentProject || state.chapterSettingsMode !== "edit") return;
  const chapterId = state.chapterSettingsChapterId;
  const chapter = (state.projectOverview?.chapters || []).find((item) => item.id === chapterId);
  if (!chapter) return;
  if (chapter.locked) {
    window.alert("章节已锁定，请先解锁再删除。");
    return;
  }
  if (
    !window.confirm(
      `确定删除第 ${chapter.chapter_no} 章《${chapter.title}》吗？删除后该章正文版本、审稿和事实记录会一起删除，不可恢复。`
    )
  ) {
    return;
  }
  const button = $("deleteChapterFromSettingsBtn");
  button.disabled = true;
  try {
    await request(`/api/chapters/${chapterId}`, { method: "DELETE" });
    if (state.currentChapter?.id === chapterId) {
      state.currentChapter = null;
      resetChapterPanel();
    }
    closeChapterSettingsModal();
    await Promise.all([loadChapters(), loadProjectOverview({ silent: true })]);
    if (state.activeTab === "structure") renderStructure();
  } catch (error) {
    window.alert(error.message || "删除失败。");
    button.disabled = false;
  }
}

async function handleStructureClick(event) {
  const button = event.target.closest("[data-structure-action]");
  if (!button || button.disabled) return;
  const action = button.dataset.structureAction;
  const volumeId = button.dataset.volumeId || "";
  const chapterId = button.dataset.chapterId || "";
  if (action === "move-volume-up" || action === "move-volume-down") {
    try {
      await request(
        `/api/volumes/${volumeId}/move?direction=${action === "move-volume-up" ? "up" : "down"}`,
        { method: "POST" }
      );
      await refreshProjectStructureData();
    } catch (error) {
      window.alert(error.message || "移动分卷失败。");
    }
  } else if (action === "edit-volume") {
    openVolumeModal(volumeId);
  } else if (action === "delete-volume") {
    const volume = (state.projectOverview?.volumes || []).find((item) => item.id === volumeId);
    if (!volume) return;
    if (
      !window.confirm(
        `确定删除分卷《${volume.title}》吗？卷内 ${volume.chapter_count || 0} 个章节不会被删除，会回到“未分卷”。`
      )
    ) {
      return;
    }
    try {
      await fetch(`/api/volumes/${volumeId}`, { method: "DELETE" }).then(async (response) => {
        if (!response.ok) {
          let message = `删除失败（${response.status}）`;
          try {
            const data = await response.json();
            message = data.detail || message;
          } catch (_) {}
          throw new Error(message);
        }
      });
      await refreshProjectStructureData();
    } catch (error) {
      window.alert(error.message || "删除分卷失败。");
    }
  } else if (action === "add-chapter-to-volume") {
    openChapterSettingsModal("create", "", volumeId);
  } else if (action === "write-chapter") {
    void openChapterFromOverview(chapterId);
  } else if (action === "edit-chapter") {
    openChapterSettingsModal("edit", chapterId);
  } else if (action === "move-chapter-up" || action === "move-chapter-down") {
    try {
      await request(`/api/chapters/${chapterId}/move`, {
        method: "POST",
        body: JSON.stringify({ direction: action === "move-chapter-up" ? "up" : "down" }),
      });
      await refreshProjectStructureData();
    } catch (error) {
      window.alert(error.message || "移动章节失败。");
    }
  }
}

const FORESHADOW_STATUS_META = {
  open: { label: "待推进", className: "open" },
  advanced: { label: "待回收", className: "advanced" },
  recovered: { label: "已回收", className: "recovered" },
};

function foreshadowOperationLabel(operation) {
  return { plant: "埋设", advance: "推进", recover: "回收" }[operation] || operation || "记录";
}

function defaultForeshadowChapterId(item) {
  const events = item?.events || [];
  for (let index = events.length - 1; index >= 0; index -= 1) {
    if (events[index].chapter_id) return events[index].chapter_id;
  }
  return state.currentChapter?.id || state.projectOverview?.next_chapter?.id || state.chapters?.[0]?.id || "";
}

async function loadForeshadowTracker(options = {}) {
  if (!state.currentProject) return;
  const projectId = state.currentProject.id;
  state.foreshadowNotice = options.notice || "";
  if (!state.foreshadows) {
    $("foreshadowsSummary").textContent = "正在加载伏笔追踪…";
    $("foreshadowTrackerList").innerHTML = '<p class="hint foreshadow-loading">正在整理伏笔埋设、推进和回收记录…</p>';
    $("foreshadowStats").innerHTML = "";
    $("foreshadowReminder").classList.add("hidden");
    $("foreshadowProposedSection").classList.remove("hidden");
  }
  try {
    const data = await request(`/api/projects/${projectId}/foreshadows`);
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    state.foreshadows = data;
    renderForeshadowTracker();
  } catch (error) {
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    $("foreshadowsSummary").textContent = `伏笔追踪加载失败：${error.message || "请稍后重试"}`;
    $("foreshadowTrackerList").innerHTML = `<p class="hint foreshadow-loading">${escapeHtml(error.message || "加载失败")}</p>`;
  }
}

async function refreshForeshadowRelated(options = {}) {
  state.consistency = null;
  await loadForeshadowTracker(options);
  if (state.projectOverview) {
    try {
      await loadProjectOverview({ silent: true });
    } catch (_) {}
  }
}

function setForeshadowFilter(filter) {
  state.foreshadowFilter = filter || "all";
  renderForeshadowTracker();
}

function renderForeshadowTracker() {
  const data = state.foreshadows;
  if (!data) return;
  const stats = data.stats || {};
  const items = data.foreshadows || [];
  const proposed = data.proposed || [];
  const filter = state.foreshadowFilter || "all";

  $("foreshadowsSummary").textContent =
    `共 ${stats.total || 0} 条伏笔 · 待推进 ${stats.open || 0} · 待回收 ${stats.advanced || 0} · 已回收 ${stats.recovered || 0} · 回收率 ${stats.recovery_rate || 0}% · 当前已写到第 ${data.progress_chapter_no || 0} 章`;

  const statCards = [
    { key: "all", label: "全部伏笔", value: `${stats.total || 0} 条`, hint: "埋设 + 推进 + 回收" },
    { key: "open", label: "待推进", value: `${stats.open || 0} 条`, hint: "已埋下，还没推进" },
    { key: "advanced", label: "待回收", value: `${stats.advanced || 0} 条`, hint: "推进过，还没回收" },
    { key: "recovered", label: "已回收", value: `${stats.recovered || 0} 条`, hint: `回收率 ${stats.recovery_rate || 0}%` },
    {
      key: "reminder",
      label: "需要提醒",
      value: `${stats.needs_reminder || 0} 条`,
      hint: stats.needs_reminder ? `超过 ${data.stale_chapter_gap || 8} 章没动作` : "目前没有长期搁置的伏笔",
      warn: Number(stats.needs_reminder || 0) > 0,
    },
    { key: "proposed", label: "待确认线索", value: `${proposed.length} 条`, hint: "AI 从正文识别，等你确认" },
  ];
  $("foreshadowStats").innerHTML = statCards
    .map(
      (card) => `
      <button class="foreshadow-stat ${card.warn ? "warn" : ""} ${filter === card.key ? "active" : ""}" type="button" data-foreshadow-filter="${card.key}">
        <span class="foreshadow-stat-label">${escapeHtml(card.label)}</span>
        <strong class="foreshadow-stat-value">${escapeHtml(card.value)}</strong>
        <span class="foreshadow-stat-hint">${escapeHtml(card.hint)}</span>
      </button>`
    )
    .join("");

  const reminder = $("foreshadowReminder");
  if (Number(stats.needs_reminder || 0) > 0) {
    const reminderItems = items.filter((item) => item.needs_reminder);
    reminder.classList.remove("hidden");
    reminder.innerHTML = `
      <div class="foreshadow-reminder-title">⚠ 有 ${stats.needs_reminder} 条伏笔需要你处理</div>
      <p class="hint">要么后面的剧情先推进一下，要么这一章把它们回收掉；点击下方“需要提醒”只看这些。</p>
      <div class="foreshadow-reminder-list">
        ${reminderItems
          .slice(0, 6)
          .map((item) => `<span class="foreshadow-reminder-chip">${escapeHtml(item.title)} · ${escapeHtml(item.reminder_reason || "长期未推进")}</span>`)
          .join("")}
      </div>`;
  } else {
    reminder.classList.add("hidden");
    reminder.innerHTML = "";
  }

  const notice = $("foreshadowNotice");
  if (state.foreshadowNotice) {
    notice.classList.remove("hidden");
    notice.textContent = state.foreshadowNotice;
  } else {
    notice.classList.add("hidden");
    notice.textContent = "";
  }

  document.querySelectorAll("[data-foreshadow-filter]").forEach((button) => {
    button.classList.toggle("active", button.dataset.foreshadowFilter === filter);
  });

  const keyword = (state.foreshadowSearch || "").trim().toLowerCase();
  const filtered = items.filter((item) => {
    if (filter === "reminder") {
      if (!item.needs_reminder) return false;
    } else if (["open", "advanced", "recovered"].includes(filter)) {
      if (item.status !== filter) return false;
    } else if (filter === "proposed") {
      return false;
    }
    if (!keyword) return true;
    const haystack = [
      item.title,
      item.plant_content,
      item.latest_content,
      item.reminder_reason,
      ...(item.events || []).map((event) => `${event.content || ""} ${event.chapter_title || ""}`),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(keyword);
  });

  const listEl = $("foreshadowTrackerList");
  if (!items.length) {
    listEl.innerHTML = `
      <div class="foreshadow-empty">
        <p class="hint">还没有伏笔记录。先把你已经埋下的坑记进来，后续写正文和审稿时会自动提醒 AI 别忘了回收。</p>
        <div class="foreshadow-empty-actions">
          <button class="primary" type="button" data-foreshadow-add-empty="1">新增第一条伏笔</button>
          <button class="ghost" type="button" data-foreshadow-open-facts="1">去事实账本看 AI 线索</button>
        </div>
      </div>`;
  } else if (!filtered.length) {
    const filterLabel = filter === "proposed" ? "待确认线索" : filter === "all" ? "全部" : filter === "reminder" ? "需要提醒" : FORESHADOW_STATUS_META[filter]?.label || filter;
    listEl.innerHTML = `
      <div class="foreshadow-empty">
        <p class="hint">${keyword ? `没有找到包含“${escapeHtml(state.foreshadowSearch.trim())}”的${escapeHtml(filterLabel)}伏笔。` : `当前没有“${escapeHtml(filterLabel)}”的伏笔。`}</p>
        <button class="secondary" type="button" data-foreshadow-reset-filter="1">查看全部伏笔</button>
      </div>`;
  } else {
    listEl.innerHTML = filtered.map(renderForeshadowCard).join("");
  }

  $("foreshadowProposedCount").textContent = `${proposed.length} 条`;
  if (!proposed.length) {
    $("foreshadowProposedList").innerHTML =
      '<p class="hint foreshadow-proposed-empty">暂无待确认的伏笔线索。写完正文后点“提取事实”，AI 识别出的伏笔会出现在这里。</p>';
  } else {
    $("foreshadowProposedList").innerHTML = proposed
      .map((item) => {
        const chapterText = item.chapter_no
          ? `第 ${item.chapter_no} 章${item.chapter_title ? ` · ${item.chapter_title}` : ""}`
          : "未绑定章节";
        return `
          <div class="foreshadow-proposed-row">
            <div class="foreshadow-proposed-main">
              <span class="foreshadow-op-badge op-${escapeHtml(item.operation || "plant")}">${escapeHtml(item.operation_label || foreshadowOperationLabel(item.operation))}</span>
              <strong>${escapeHtml(item.title)}</strong>
              <span class="hint">${escapeHtml(chapterText)}</span>
            </div>
            <p class="foreshadow-proposed-content">${escapeHtml(item.content || "")}</p>
            <div class="foreshadow-proposed-actions">
              <button class="secondary" type="button" data-foreshadow-confirm="${item.id}">确认进入追踪</button>
              <button class="ghost" type="button" data-foreshadow-reject="${item.id}">忽略</button>
            </div>
          </div>`;
      })
      .join("");
  }
}

function renderForeshadowCard(item) {
  const meta = FORESHADOW_STATUS_META[item.status] || { label: item.status || "未知", className: "open" };
  const chapterText = (no, title) => (no ? `第 ${no} 章${title ? `《${title}》` : ""}` : "未绑定章节");
  const plantedText = item.planted_chapter_no
    ? `埋于 ${chapterText(item.planted_chapter_no, item.planted_chapter_title)}`
    : "未记录埋设章节";
  const latestText = item.latest_chapter_no
    ? `最近 ${chapterText(item.latest_chapter_no, item.latest_chapter_title)}`
    : "";
  const gapText =
    item.status !== "recovered" && item.chapter_gap != null
      ? `已过 ${item.chapter_gap} 章`
      : "";
  const metaLine = [plantedText, latestText, gapText].filter(Boolean).join(" · ");
  const events = item.events || [];
  const eventsHtml = events
    .map((event) => {
      const chapterLabel = event.chapter_no
        ? `第 ${event.chapter_no} 章${event.chapter_title ? ` · ${event.chapter_title}` : ""}`
        : "未绑定章节";
      return `
        <div class="foreshadow-event op-${escapeHtml(event.operation || "plant")}">
          <div class="foreshadow-event-head">
            <span class="foreshadow-op-badge op-${escapeHtml(event.operation || "plant")}">${escapeHtml(event.operation_label || foreshadowOperationLabel(event.operation))}</span>
            <span class="foreshadow-event-chapter">${escapeHtml(chapterLabel)}</span>
          </div>
          <p class="foreshadow-event-content">${escapeHtml(event.content || "")}</p>
        </div>`;
    })
    .join("");
  const chapterId = defaultForeshadowChapterId(item);
  const actions = [];
  if (item.status !== "recovered") {
    actions.push(
      `<button class="secondary" type="button" data-foreshadow-action="advance" data-foreshadow-key="${escapeHtml(item.key)}">记录推进</button>`,
      `<button class="primary" type="button" data-foreshadow-action="recover" data-foreshadow-key="${escapeHtml(item.key)}">标记回收</button>`
    );
  }
  if (chapterId) {
    actions.push(
      `<button class="ghost" type="button" data-foreshadow-chapter-id="${escapeHtml(chapterId)}">跳到对应章节</button>`
    );
  }
  return `
    <article class="foreshadow-card status-${escapeHtml(meta.className)} ${item.needs_reminder ? "needs-reminder" : ""}">
      <div class="foreshadow-card-head">
        <div class="foreshadow-card-badges">
          <span class="foreshadow-status-badge status-${escapeHtml(meta.className)}">${escapeHtml(meta.label)}</span>
          ${item.needs_reminder ? '<span class="foreshadow-reminder-badge">⚠ 需要关注</span>' : ""}
        </div>
        <span class="foreshadow-event-count">${events.length} 条记录</span>
      </div>
      <h4 class="foreshadow-card-title">${escapeHtml(item.title || "未命名伏笔")}</h4>
      <p class="foreshadow-card-meta">${escapeHtml(metaLine)}</p>
      ${item.reminder_reason ? `<p class="foreshadow-card-reminder">⚠ ${escapeHtml(item.reminder_reason)}</p>` : ""}
      <p class="foreshadow-card-latest">${escapeHtml(item.latest_content || item.plant_content || "暂无内容说明")}</p>
      <details class="foreshadow-events" ${item.needs_reminder ? "open" : ""}>
        <summary>进展记录（${events.length}）</summary>
        <div class="foreshadow-events-body">${eventsHtml || '<p class="hint">暂无事件记录</p>'}</div>
      </details>
      <div class="foreshadow-card-actions">${actions.join("")}</div>
    </article>`;
}

function populateForeshadowChapterSelect(selectedId = "") {
  const chapters = [...(state.chapters || [])].sort((a, b) => (a.chapter_no || 0) - (b.chapter_no || 0));
  const select = $("foreshadowChapterSelect");
  select.innerHTML =
    '<option value="">未绑定章节（只记录）</option>' +
    chapters
      .map((chapter) => `<option value="${escapeHtml(chapter.id)}">第 ${chapter.chapter_no} 章${chapter.title ? ` · ${escapeHtml(chapter.title)}` : ""}</option>`)
      .join("");
  const hasSelected = selectedId && chapters.some((chapter) => chapter.id === selectedId);
  select.value = hasSelected ? selectedId : "";
}

function updateForeshadowModalCopy() {
  const operation = $("foreshadowOperationSelect").value;
  const hasTarget = Boolean(state.foreshadowTargetKey);
  $("foreshadowModalTitle").textContent = hasTarget
    ? `${operation === "recover" ? "标记回收" : "记录推进"}`
    : "新增伏笔";
  const targetInfo = $("foreshadowTargetInfo");
  if (hasTarget) {
    targetInfo.classList.remove("hidden");
    targetInfo.textContent = `正在给已有伏笔「${state.foreshadowTargetTitle || state.foreshadowTargetKey}」追加记录，保存后会合并到同一条伏笔。`;
  } else {
    targetInfo.classList.add("hidden");
    targetInfo.textContent = "";
  }
  $("saveForeshadowBtn").textContent =
    operation === "recover" ? "确认已回收" : operation === "advance" ? "保存推进记录" : "保存伏笔";
  $("foreshadowContentInput").placeholder =
    operation === "recover"
      ? "写清楚这一章是怎么回收的，读者能看到什么结果。"
      : operation === "advance"
        ? "写清楚这一章对这条伏笔推进了什么。"
        : "写清楚埋下了什么线索、读者先看到什么。";
}

function openForeshadowModal(options = {}) {
  if (!state.currentProject) return;
  const operation = options.operation || "plant";
  const targetKey = options.targetKey || "";
  const title = options.title || "";
  state.foreshadowTargetKey = targetKey;
  state.foreshadowTargetTitle = title;
  state.foreshadowDefaultChapterId = options.defaultChapterId || "";

  const operationSelect = $("foreshadowOperationSelect");
  [...operationSelect.options].forEach((option) => {
    option.disabled = Boolean(targetKey) && option.value === "plant";
  });
  operationSelect.value = targetKey && operation === "plant" ? "advance" : operation;
  $("foreshadowTitleInput").value = title;
  $("foreshadowContentInput").value = "";
  $("foreshadowModalHint").textContent = "";
  $("foreshadowModalHint").style.color = "";

  let selectedChapterId = options.defaultChapterId || "";
  if (!selectedChapterId && !targetKey) {
    selectedChapterId = state.currentChapter?.id || state.projectOverview?.next_chapter?.id || "";
  }
  populateForeshadowChapterSelect(selectedChapterId);
  updateForeshadowModalCopy();
  $("foreshadowModal").classList.remove("hidden");
  if (targetKey) $("foreshadowContentInput").focus();
  else $("foreshadowTitleInput").focus();
}

function closeForeshadowModal() {
  $("foreshadowModal").classList.add("hidden");
  $("foreshadowModalHint").textContent = "";
  state.foreshadowTargetKey = "";
  state.foreshadowTargetTitle = "";
  state.foreshadowDefaultChapterId = "";
}

async function saveForeshadowFromModal() {
  if (!state.currentProject) return;
  const title = $("foreshadowTitleInput").value.trim();
  const operation = $("foreshadowOperationSelect").value;
  const content = $("foreshadowContentInput").value.trim();
  const chapterId = $("foreshadowChapterSelect").value || null;
  if (!state.foreshadowTargetKey && !title) {
    $("foreshadowModalHint").textContent = "请填写伏笔标题。";
    $("foreshadowModalHint").style.color = "#b91c1c";
    return;
  }
  if (!content) {
    $("foreshadowModalHint").textContent = "请填写这次伏笔的内容说明。";
    $("foreshadowModalHint").style.color = "#b91c1c";
    return;
  }
  const button = $("saveForeshadowBtn");
  button.disabled = true;
  $("foreshadowModalHint").textContent = "正在保存…";
  $("foreshadowModalHint").style.color = "";
  try {
    await request(`/api/projects/${state.currentProject.id}/foreshadows`, {
      method: "POST",
      body: JSON.stringify({
        title: title || null,
        operation,
        content,
        chapter_id: chapterId,
        target_key: state.foreshadowTargetKey || null,
      }),
    });
    const notice =
      operation === "recover"
        ? `已标记伏笔「${title || state.foreshadowTargetTitle}」为已回收`
        : operation === "advance"
          ? `已为伏笔「${title || state.foreshadowTargetTitle}」记录推进`
          : `已新增伏笔「${title}」`;
    closeForeshadowModal();
    await refreshForeshadowRelated({ notice });
  } catch (error) {
    $("foreshadowModalHint").textContent = error.message || "保存失败。";
    $("foreshadowModalHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

async function handleForeshadowProposed(factId, action, button) {
  if (!state.currentProject || !factId) return;
  if (button) button.disabled = true;
  try {
    await request(`/api/facts/${factId}/${action}`, { method: "POST" });
    await refreshForeshadowRelated({
      notice: action === "confirm" ? "已确认这条伏笔线索，已加入上方追踪。" : "已忽略这条伏笔线索，不再提示。",
    });
  } catch (error) {
    if (button) button.disabled = false;
    window.alert(error.message || "操作失败，请稍后重试。");
  }
}

async function handleForeshadowTrackerClick(event) {
  const addButton = event.target.closest("[data-foreshadow-add-empty]");
  if (addButton) {
    openForeshadowModal();
    return;
  }
  const factsButton = event.target.closest("[data-foreshadow-open-facts]");
  if (factsButton) {
    void openProjectFactsModal();
    return;
  }
  const resetButton = event.target.closest("[data-foreshadow-reset-filter]");
  if (resetButton) {
    state.foreshadowFilter = "all";
    state.foreshadowSearch = "";
    $("foreshadowSearchInput").value = "";
    renderForeshadowTracker();
    return;
  }
  const proposedConfirm = event.target.closest("[data-foreshadow-confirm]");
  if (proposedConfirm) {
    void handleForeshadowProposed(proposedConfirm.dataset.foreshadowConfirm, "confirm", proposedConfirm);
    return;
  }
  const proposedReject = event.target.closest("[data-foreshadow-reject]");
  if (proposedReject) {
    void handleForeshadowProposed(proposedReject.dataset.foreshadowReject, "reject", proposedReject);
    return;
  }
  const actionButton = event.target.closest("[data-foreshadow-action]");
  if (actionButton) {
    const key = actionButton.dataset.foreshadowKey;
    const item = (state.foreshadows?.foreshadows || []).find((entry) => entry.key === key);
    if (!item) return;
    openForeshadowModal({
      operation: actionButton.dataset.foreshadowAction,
      targetKey: item.key,
      title: item.title,
      defaultChapterId: defaultForeshadowChapterId(item),
    });
    return;
  }
  const chapterButton = event.target.closest("[data-foreshadow-chapter-id]");
  if (chapterButton) {
    void openChapterFromOverview(chapterButton.dataset.foreshadowChapterId);
  }
}

const CHARACTER_STATE_META = {
  active: { label: "在场", className: "active" },
  inactive: { label: "退场", className: "inactive" },
  dead: { label: "死亡", className: "dead" },
  missing: { label: "失踪", className: "missing" },
  unknown: { label: "未知", className: "unknown" },
  flashback: { label: "回忆/提及", className: "flashback" },
};
const CHARACTER_WARNING_TYPE_LABELS = {
  after_death: "死后复出",
  post_death_mention: "死后仍被提到",
  after_exit: "退场后回归",
};

function characterStateMeta(status) {
  return CHARACTER_STATE_META[status] || { label: status || "未知", className: "unknown" };
}

function defaultCharacterStateChapterId(character) {
  const chapters = [...(state.chapters || [])].sort((a, b) => a.chapter_no - b.chapter_no);
  if (!chapters.length) return "";
  if (!character?.latest_chapter_no) return chapters[0].id;
  const next = chapters.find((chapter) => chapter.chapter_no > character.latest_chapter_no);
  return (next || chapters[chapters.length - 1]).id;
}

async function loadCharacterStates(options = {}) {
  if (!state.currentProject) return;
  const projectId = state.currentProject.id;
  state.characterStateNotice = options.notice || "";
  if (!state.characterStates) {
    $("charactersSummary").textContent = "正在加载角色状态…";
    $("characterStateList").innerHTML = '<p class="hint character-loading">正在整理角色随章时间线…</p>';
    $("characterStats").innerHTML = "";
    $("characterReminder").classList.add("hidden");
  }
  try {
    const data = await request(`/api/projects/${projectId}/character-states`);
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    state.characterStates = data;
    renderCharacterStates();
  } catch (error) {
    $("charactersSummary").textContent = `角色状态加载失败：${error.message || "请稍后重试"}`;
    $("characterStateList").innerHTML = `<p class="hint character-loading">${escapeHtml(error.message || "加载失败")}</p>`;
  }
}

async function refreshCharacterStateRelated(options = {}) {
  state.settingsLibrary = null;
  state.projectOverview = null;
  state.consistency = null;
  await loadCharacterStates(options);
}

function renderCharacterStates() {
  const data = state.characterStates;
  if (!data) return;
  const stats = data.stats || {};
  const characters = data.characters || [];
  const filter = state.characterFilter || "all";
  const keyword = (state.characterSearch || "").trim().toLowerCase();
  const progress = data.progress_chapter_no || 0;

  $("charactersSummary").textContent = characters.length
    ? `共 ${stats.character_count || 0} 名角色 · 已记录 ${stats.tracked_count || 0} 名 · 在场 ${stats.active_count || 0} · 死亡 ${stats.dead_count || 0} · 失踪 ${stats.missing_count || 0} · 退场 ${stats.exited_count || 0}` +
      `${stats.untracked_count ? ` · ${stats.untracked_count} 名未记录` : ""}。` +
      (progress ? `当前已写到第 ${progress} 章。` : "还没有已写正文章节。")
    : "还没有人物设定。先到“设定资料”建立角色，再回来记录随章状态。";

  const statCards = [
    {
      key: "all",
      label: "全部角色",
      value: `${stats.character_count || 0} 名`,
      hint: `已记录 ${stats.tracked_count || 0} 名 · 未记录 ${stats.untracked_count || 0} 名`,
    },
    {
      key: "active",
      label: "在场",
      value: `${stats.active_count || 0} 名`,
      hint: "当前状态为在场",
    },
    {
      key: "dead",
      label: "死亡",
      value: `${stats.dead_count || 0} 名`,
      hint: "已标记死亡，写正文会提醒",
    },
    {
      key: "missing",
      label: "失踪",
      value: `${stats.missing_count || 0} 名`,
      hint: "下落不明，等待找回",
    },
    {
      key: "inactive",
      label: "退场",
      value: `${stats.exited_count || 0} 名`,
      hint: "离开主线但未死亡",
    },
    {
      key: "warning",
      label: "需要核对",
      value: `${stats.warning_count || 0} 名`,
      hint: stats.warning_count ? "发现状态疑点，点此只看" : "暂无生死/在场冲突",
      warn: true,
    },
  ];
  $("characterStats").innerHTML = statCards
    .map(
      (card) => `
      <button class="character-stat ${card.warn ? "warn" : ""} ${filter === card.key ? "active" : ""}" type="button" data-character-filter="${card.key}">
        <span class="character-stat-label">${escapeHtml(card.label)}</span>
        <strong class="character-stat-value">${escapeHtml(card.value)}</strong>
        <span class="character-stat-hint">${escapeHtml(card.hint)}</span>
      </button>`
    )
    .join("");

  document.querySelectorAll("[data-character-filter]").forEach((button) => {
    button.classList.toggle("active", button.dataset.characterFilter === filter);
  });

  const reminder = $("characterReminder");
  const criticalWarnings = (data.warnings || []).filter((item) => item.severity === "warning");
  if (criticalWarnings.length) {
    reminder.classList.remove("hidden");
    const chips = criticalWarnings
      .slice(0, 5)
      .map(
        (item) =>
          `<button class="character-reminder-chip" type="button" data-character-filter="warning">${escapeHtml(item.character_name)} · 第 ${item.chapter_no} 章 · ${escapeHtml(CHARACTER_WARNING_TYPE_LABELS[item.type] || "待核对")}</button>`
      )
      .join("");
    reminder.innerHTML = `
      <div class="character-reminder-title">⚠ 有 ${stats.warning_count || 0} 名角色需要核对状态</div>
      <p class="hint">发现死亡后复出或死亡后正文仍提到的情况。若只是回忆或他人转述，把那一章补记为“回忆/提及”即可；点击下方“需要核对”逐条检查。</p>
      <div class="character-reminder-list">${chips}</div>`;
  } else {
    reminder.classList.add("hidden");
    reminder.innerHTML = "";
  }

  const notice = $("characterNotice");
  if (state.characterStateNotice) {
    notice.textContent = state.characterStateNotice;
    notice.classList.remove("hidden");
  } else {
    notice.classList.add("hidden");
    notice.textContent = "";
  }

  const listEl = $("characterStateList");
  if (!characters.length) {
    listEl.innerHTML = `
      <div class="character-empty">
        <p class="hint">还没有人物设定。先在“设定资料”建立主角、配角，再回来记录他们在关键章节的生死、退场和地点变化。</p>
        <div class="character-empty-actions">
          <button class="primary" type="button" data-character-go-settings="1">去设定资料新增人物</button>
        </div>
      </div>`;
    return;
  }

  const filtered = characters.filter((item) => {
    if (filter === "warning" && !item.has_warning) return false;
    if (["active", "dead", "missing", "inactive"].includes(filter) && item.current_status !== filter) {
      return false;
    }
    if (!keyword) return true;
    const stateText = (item.states || [])
      .map((entry) =>
        [entry.chapter_title, entry.location, entry.summary, entry.status_label, entry.transition_label]
          .filter(Boolean)
          .join(" ")
      )
      .join(" ");
    const warningText = (item.warnings || []).map((entry) => entry.message).join(" ");
    const haystack = [
      item.name,
      item.role,
      (item.tags || []).join(" "),
      item.current_location,
      item.current_summary,
      item.base_status_label,
      stateText,
      warningText,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(keyword);
  });

  if (!filtered.length) {
    const filterLabels = {
      all: "全部角色",
      active: "在场",
      dead: "死亡",
      missing: "失踪",
      inactive: "退场",
      warning: "需要核对",
    };
    listEl.innerHTML = `
      <div class="character-empty">
        <p class="hint">${
          keyword
            ? `没有找到包含“${escapeHtml(state.characterSearch.trim())}”的${escapeHtml(filterLabels[filter] || "角色")}记录。`
            : `当前没有“${escapeHtml(filterLabels[filter] || filter)}”状态的角色。`
        }</p>
        <div class="character-empty-actions">
          <button class="secondary" type="button" data-character-reset-filter="1">查看全部角色</button>
        </div>
      </div>`;
    return;
  }

  listEl.innerHTML = filtered.map(renderCharacterStateCard).join("");
}

function renderCharacterStateCard(item) {
  const meta = characterStateMeta(item.current_status);
  const chapterParts = [
    item.first_chapter_no ? `设定登场 第 ${item.first_chapter_no} 章` : "设定未填登场章节",
  ];
  if (item.last_chapter_no) chapterParts.push(`设定退场 第 ${item.last_chapter_no} 章`);
  const latestText = item.latest_chapter_no
    ? `最近记录 第 ${item.latest_chapter_no} 章${item.latest_chapter_title ? `《${item.latest_chapter_title}》` : ""}`
    : "还没有随章记录";
  const currentChapterText = item.latest_effective_chapter_no
    ? `截至第 ${item.latest_effective_chapter_no} 章有效`
    : item.state_count > 0
      ? "仅有回忆/提及记录，生死沿用人物设定"
      : "来自人物设定，还没有随章记录";
  const currentSummary =
    item.current_summary || (item.state_count > 0 ? "还没有填写状态说明" : "记录第一章状态后，这里会显示当时的状态和地点。");

  const warningsHtml = (item.warnings || [])
    .map(
      (warning) => `
      <div class="character-warning-item ${warning.severity === "warning" ? "is-warning" : "is-info"}">
        <span class="character-warning-icon">${warning.severity === "warning" ? "⚠" : "ℹ"}</span>
        <span>${escapeHtml(warning.message)}</span>
      </div>`
    )
    .join("");

  const states = item.states || [];
  const statesHtml = states
    .map((entry) => {
      const statusMeta = characterStateMeta(entry.status);
      return `
        <div class="character-state-row ${entry.is_conflict ? "is-conflict" : ""}">
          <span class="character-state-dot status-${escapeHtml(entry.status)}"></span>
          <div class="character-state-body">
            <div class="character-state-head">
              <span class="character-state-chapter">第 ${entry.chapter_no} 章${entry.chapter_title ? ` · ${escapeHtml(entry.chapter_title)}` : ""}</span>
              <span class="character-state-badge status-${escapeHtml(entry.status)}">${escapeHtml(statusMeta.label)}</span>
              <span class="character-state-transition">${escapeHtml(entry.transition_label || "状态记录")}</span>
            </div>
            ${entry.location ? `<p class="character-state-loc">地点：${escapeHtml(entry.location)}</p>` : ""}
            <p class="character-state-summary">${escapeHtml(entry.summary || "")}</p>
            ${entry.is_conflict && entry.conflict_reason ? `<p class="character-state-conflict">⚠ ${escapeHtml(entry.conflict_reason)}</p>` : ""}
            <div class="character-state-row-actions">
              <button class="ghost" type="button" data-character-edit-id="${escapeHtml(entry.id)}">编辑</button>
              ${entry.chapter_id ? `<button class="ghost" type="button" data-character-chapter-id="${escapeHtml(entry.chapter_id)}">跳到章节</button>` : ""}
            </div>
          </div>
        </div>`;
    })
    .join("");
  const lastChapterId = [...states].reverse().find((entry) => entry.chapter_id)?.chapter_id || "";

  return `
    <article class="character-card status-${escapeHtml(item.current_status)} ${item.has_warning ? "needs-review" : ""}">
      <div class="character-card-head">
        <div class="character-card-badges">
          <span class="character-status-badge status-${escapeHtml(meta.className)}">${escapeHtml(meta.label)}</span>
          ${item.has_warning ? `<span class="character-warning-badge">⚠ ${item.warning_count} 项待核对</span>` : ""}
          ${item.info_count ? `<span class="character-info-badge">ℹ ${item.info_count} 条提示</span>` : ""}
        </div>
        <span class="character-event-count">${item.state_count || 0} 条记录</span>
      </div>
      <div class="character-card-title-row">
        <h4 class="character-card-title">${escapeHtml(item.name || "未命名角色")}</h4>
        ${item.role ? `<span class="character-card-role">${escapeHtml(item.role)}</span>` : ""}
      </div>
      <p class="character-card-meta">${escapeHtml(latestText)} · ${escapeHtml(chapterParts.join(" · "))}</p>
      <div class="character-current-block status-${escapeHtml(item.current_status)}">
        <strong class="character-current-title">当前：${escapeHtml(item.current_status_label)}${item.current_location ? ` · ${escapeHtml(item.current_location)}` : ""}</strong>
        <span class="character-current-meta">${escapeHtml(currentChapterText)}</span>
        <p class="character-current-summary">${escapeHtml(currentSummary)}</p>
      </div>
      ${warningsHtml ? `<div class="character-warning-list">${warningsHtml}</div>` : ""}
      <details class="character-events" ${item.has_warning || item.state_count <= 3 ? "open" : ""}>
        <summary>状态时间线（${item.state_count || 0} 条）</summary>
        <div class="character-events-body">
          ${statesHtml || '<div class="character-empty-timeline"><p class="hint">还没有随章状态记录。记录第一条后，生成蓝图、正文和审稿会按章节自动引用。</p></div>'}
        </div>
      </details>
      <div class="character-card-actions">
        <button class="secondary" type="button" data-character-add-entry="${escapeHtml(item.id)}">${item.state_count ? "记录下一章状态" : "记录第一条状态"}</button>
        ${lastChapterId ? `<button class="ghost" type="button" data-character-chapter-id="${escapeHtml(lastChapterId)}">跳到最近章节</button>` : ""}
      </div>
    </article>`;
}

function findCharacterStateById(stateId) {
  for (const character of state.characterStates?.characters || []) {
    const record = (character.states || []).find((entry) => entry.id === stateId);
    if (record) return { character, record };
  }
  return null;
}

function populateCharacterStateEntrySelect(selectedId = "") {
  const characters = state.characterStates?.characters || [];
  $("characterStateEntrySelect").innerHTML = characters
    .map(
      (character) =>
        `<option value="${escapeHtml(character.id)}">${escapeHtml(character.name)}${
          character.role ? `（${escapeHtml(character.role)}）` : ""
        } · ${escapeHtml(character.current_status_label)}</option>`
    )
    .join("");
  $("characterStateEntrySelect").value = selectedId || characters[0]?.id || "";
}

function populateCharacterStateChapterSelect(selectedId = "") {
  const chapters = [...(state.chapters || [])].sort((a, b) => a.chapter_no - b.chapter_no);
  $("characterStateChapterSelect").innerHTML = chapters
    .map(
      (chapter) =>
        `<option value="${escapeHtml(chapter.id)}">第 ${chapter.chapter_no} 章${chapter.title ? ` · ${escapeHtml(chapter.title)}` : ""}</option>`
    )
    .join("");
  $("characterStateChapterSelect").value = selectedId || chapters[0]?.id || "";
}

function updateCharacterStateModalCopy() {
  const editing = Boolean(state.editingCharacterStateId);
  const characters = state.characterStates?.characters || [];
  const entry = characters.find((item) => item.id === $("characterStateEntrySelect").value);
  const chapters = state.chapters || [];
  const chapter = chapters.find((item) => item.id === $("characterStateChapterSelect").value);
  const status = $("characterStateStatusSelect").value;
  $("characterStateModalTitle").textContent = editing ? "编辑状态记录" : "记录随章状态";
  const targetInfo = $("characterStateTargetInfo");
  if (editing) {
    targetInfo.textContent = "正在编辑已有记录，保存后会重新计算时间线并同步人物当前状态。";
    targetInfo.classList.remove("hidden");
  } else if (entry && chapter) {
    targetInfo.textContent = `正在为「${entry.name}」记录第 ${chapter.chapter_no} 章${chapter.title ? `《${chapter.title}》` : ""}的状态。`;
    targetInfo.classList.remove("hidden");
  } else {
    targetInfo.classList.add("hidden");
  }
  const placeholders = {
    active: "这一章角色在哪里、在做什么、和谁在一起。",
    missing: "角色为什么失踪、最后出现在哪里、谁知道线索。",
    dead: "角色怎么死的、死在哪里、有没有遗言或后续影响。",
    inactive: "角色为什么退场、去了哪里、后面还会不会回来。",
    unknown: "目前还不确定角色的生死或去向。",
    flashback: "这是谁的回忆或提及？为什么不算当前状态改变？",
  };
  $("characterStateSummaryInput").placeholder = placeholders[status] || "写清楚这一章的状态变化。";
  $("saveCharacterStateBtn").textContent = editing ? "保存修改" : "保存状态";
  $("deleteCharacterStateBtn").style.display = editing ? "" : "none";
}

async function openCharacterStateModal(options = {}) {
  if (!state.currentProject) return;
  if (!state.characterStates) await loadCharacterStates();
  const characters = state.characterStates?.characters || [];
  if (!characters.length) {
    window.alert("还没有人物设定，请先到“设定资料”新增人物。");
    return;
  }
  if (!(state.chapters || []).length) await loadChapters();
  if (!(state.chapters || []).length) {
    window.alert("还没有章节，请先到“结构管理”新增章节，再记录角色随章状态。");
    return;
  }
  state.editingCharacterStateId = options.stateId || "";
  let character = null;
  let record = null;
  if (state.editingCharacterStateId) {
    const found = findCharacterStateById(state.editingCharacterStateId);
    if (!found) return;
    character = found.character;
    record = found.record;
  }
  if (!character) {
    character =
      characters.find((item) => item.id === options.entryId) ||
      characters.find((item) => item.id === state.characterStateDefaultEntryId) ||
      characters[0];
  }
  populateCharacterStateEntrySelect(character.id);
  $("characterStateEntrySelect").disabled = Boolean(record);
  let chapterId = options.chapterId || "";
  if (record) {
    const matched = (state.chapters || []).find(
      (item) => item.id === record.chapter_id || item.chapter_no === record.chapter_no
    );
    chapterId = matched?.id || "";
  }
  if (!chapterId) chapterId = defaultCharacterStateChapterId(character);
  populateCharacterStateChapterSelect(chapterId);
  $("characterStateStatusSelect").value = record?.status || options.status || "active";
  $("characterStateLocationInput").value = record ? record.location || "" : character.current_location || "";
  $("characterStateSummaryInput").value = record?.summary || "";
  $("characterStateHint").textContent = "";
  $("characterStateHint").style.color = "";
  updateCharacterStateModalCopy();
  $("characterStateModal").classList.remove("hidden");
  $("characterStateSummaryInput").focus();
}

function closeCharacterStateModal() {
  const modal = $("characterStateModal");
  if (modal) modal.classList.add("hidden");
  if ($("characterStateHint")) {
    $("characterStateHint").textContent = "";
    $("characterStateHint").style.color = "";
  }
  if ($("characterStateEntrySelect")) $("characterStateEntrySelect").disabled = false;
  state.editingCharacterStateId = "";
  state.characterStateDefaultEntryId = "";
  state.characterStateDefaultChapterId = "";
}

async function saveCharacterStateFromModal() {
  if (!state.currentProject) return;
  const entryId = $("characterStateEntrySelect").value;
  const chapterId = $("characterStateChapterSelect").value;
  const status = $("characterStateStatusSelect").value;
  const summary = $("characterStateSummaryInput").value.trim();
  const location = $("characterStateLocationInput").value.trim() || null;
  const hint = $("characterStateHint");
  if (!entryId) {
    hint.textContent = "请选择角色。";
    hint.style.color = "#b91c1c";
    return;
  }
  if (!chapterId) {
    hint.textContent = "请选择发生在哪一章。";
    hint.style.color = "#b91c1c";
    return;
  }
  if (!summary) {
    hint.textContent = "请填写状态说明。";
    hint.style.color = "#b91c1c";
    return;
  }
  const button = $("saveCharacterStateBtn");
  button.disabled = true;
  hint.textContent = "正在保存…";
  hint.style.color = "";
  const editing = Boolean(state.editingCharacterStateId);
  const character = (state.characterStates?.characters || []).find((item) => item.id === entryId);
  const chapter = (state.chapters || []).find((item) => item.id === chapterId);
  const statusLabel = characterStateMeta(status).label;
  try {
    if (editing) {
      await request(`/api/character-states/${state.editingCharacterStateId}`, {
        method: "PATCH",
        body: JSON.stringify({ chapter_id: chapterId, status, location, summary }),
      });
    } else {
      await request(`/api/projects/${state.currentProject.id}/character-states`, {
        method: "POST",
        body: JSON.stringify({
          entry_id: entryId,
          chapter_id: chapterId,
          status,
          location,
          summary,
        }),
      });
    }
    const notice = `${editing ? "已更新" : "已记录"}「${character?.name || "角色"}」第 ${chapter?.chapter_no ?? "?"} 章状态：${statusLabel}`;
    closeCharacterStateModal();
    await refreshCharacterStateRelated({ notice });
  } catch (error) {
    hint.textContent = error.message || "保存失败。";
    hint.style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

async function deleteCharacterStateFromModal() {
  if (!state.currentProject || !state.editingCharacterStateId) return;
  const stateId = state.editingCharacterStateId;
  const found = findCharacterStateById(stateId);
  const label = found
    ? `「${found.character.name}」第 ${found.record.chapter_no} 章`
    : "这条";
  if (!window.confirm(`确定删除${label}的状态记录吗？删除后会重新计算角色当前状态。`)) return;
  const button = $("deleteCharacterStateBtn");
  button.disabled = true;
  $("characterStateHint").textContent = "正在删除…";
  $("characterStateHint").style.color = "";
  try {
    await request(`/api/character-states/${stateId}`, { method: "DELETE" });
    const notice = `已删除${label}的状态记录，角色当前状态已重新计算。`;
    closeCharacterStateModal();
    await refreshCharacterStateRelated({ notice });
  } catch (error) {
    $("characterStateHint").textContent = error.message || "删除失败。";
    $("characterStateHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

async function handleCharacterStateClick(event) {
  const goSettings = event.target.closest("[data-character-go-settings]");
  if (goSettings) {
    await switchProjectTab("settings");
    return;
  }
  const resetButton = event.target.closest("[data-character-reset-filter]");
  if (resetButton) {
    state.characterFilter = "all";
    state.characterSearch = "";
    $("characterSearchInput").value = "";
    renderCharacterStates();
    return;
  }
  const addButton = event.target.closest("[data-character-add-entry]");
  if (addButton) {
    await openCharacterStateModal({ entryId: addButton.dataset.characterAddEntry });
    return;
  }
  const editButton = event.target.closest("[data-character-edit-id]");
  if (editButton) {
    await openCharacterStateModal({ stateId: editButton.dataset.characterEditId });
    return;
  }
  const chapterButton = event.target.closest("[data-character-chapter-id]");
  if (chapterButton) {
    await openChapterFromOverview(chapterButton.dataset.characterChapterId);
  }
}

const CONSISTENCY_CATEGORY_META = {
  character: { label: "角色状态", actionLabel: "去角色状态" },
  foreshadow: { label: "伏笔追踪", actionLabel: "去伏笔追踪" },
  setting: { label: "设定资料", actionLabel: "去设定资料" },
  structure: { label: "章节结构", actionLabel: "去结构管理" },
  fact: { label: "事实账本", actionLabel: "打开事实账本" },
};
const CONSISTENCY_SEVERITY_META = {
  warning: { label: "冲突待核对", icon: "⚠", className: "warning" },
  info: { label: "一般提示", icon: "ℹ", className: "info" },
};

async function loadConsistency(options = {}) {
  if (!state.currentProject) return;
  const projectId = state.currentProject.id;
  state.consistencyNotice = options.notice || "";
  if (!state.consistency) {
    $("consistencySummary").textContent = "正在核对角色状态、伏笔、设定、章节结构和事实账本…";
    $("consistencyList").innerHTML = '<p class="hint consistency-loading">正在逐项检查，请稍等…</p>';
    $("consistencyStats").innerHTML = "";
    $("consistencyReminder").classList.add("hidden");
  }
  try {
    const data = await request(`/api/projects/${projectId}/consistency`);
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    state.consistency = data;
    renderConsistency();
  } catch (error) {
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    $("consistencySummary").textContent = `一致性检查失败：${error.message || "请稍后重试"}`;
    $("consistencyList").innerHTML = `<p class="hint consistency-loading">${escapeHtml(error.message || "加载失败")}</p>`;
  }
}

function consistencyIssueSearchText(issue) {
  return [
    issue.title,
    issue.message,
    issue.suggestion,
    issue.type_label,
    issue.category_label,
    issue.check_label,
    issue.chapter_no ? `第${issue.chapter_no}章 第 ${issue.chapter_no} 章` : "",
    (issue.chapters || []).join(" "),
    issue.dismissal_note || "",
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();
}

function renderConsistency() {
  const data = state.consistency;
  if (!data) return;
  const stats = data.stats || {};
  const issues = data.issues || [];
  const checks = data.checks || [];
  const categories = data.categories || [];
  const categoryFilter = state.consistencyCategory || "all";
  const severityFilter = state.consistencyFilter || "all";
  const keyword = (state.consistencySearch || "").trim().toLowerCase();
  const activeIssues = issues.filter((item) => !item.dismissed);
  const activeWarnings = activeIssues.filter((item) => item.severity === "warning");

  $("consistencySummary").textContent = issues.length
    ? `共核对 ${stats.checks_run || checks.length || 0} 项规则：${stats.warning_count || 0} 条待核对、${stats.info_count || 0} 条一般提示，已忽略 ${stats.dismissed_count || 0} 条。` +
      (data.checked_at ? `最近检查：${formatDateTime(data.checked_at)}。` : "")
    : `已核对 ${stats.checks_run || checks.length || 0} 项规则，暂未发现冲突或疑点。` +
      (data.checked_at ? `最近检查：${formatDateTime(data.checked_at)}。` : "");

  const statCards = [
    {
      key: "warning",
      label: "冲突待核对",
      value: `${stats.warning_count || 0} 条`,
      hint: (stats.warning_count || 0) > 0 ? "点此只看需要处理的提醒" : "暂无需要处理的冲突",
      warn: true,
    },
    {
      key: "info",
      label: "一般提示",
      value: `${stats.info_count || 0} 条`,
      hint: (stats.info_count || 0) > 0 ? "可能是有意设定，确认后可忽略" : "暂无一般提示",
    },
    {
      key: "dismissed",
      label: "已忽略",
      value: `${stats.dismissed_count || 0} 条`,
      hint: (stats.dismissed_count || 0) > 0 ? "已确认没问题，可随时恢复" : "还没有忽略过提醒",
    },
    {
      key: "all",
      label: "检查规则",
      value: `${stats.checks_run || checks.length || 0} 项`,
      hint:
        (stats.checks_with_issues || 0) > 0
          ? `${categories.length || 5} 个分类 · ${stats.checks_with_issues} 项有待处理`
          : `${categories.length || 5} 个分类 · 全部通过`,
    },
  ];
  $("consistencyStats").innerHTML = statCards
    .map(
      (card) => `
      <button class="consistency-stat ${card.warn && (stats.warning_count || 0) > 0 ? "warn" : ""} ${
        card.key === severityFilter ? "active" : ""
      }" type="button" data-consistency-stat="${card.key}">
        <span class="consistency-stat-label">${escapeHtml(card.label)}</span>
        <strong class="consistency-stat-value">${escapeHtml(card.value)}</strong>
        <span class="consistency-stat-hint">${escapeHtml(card.hint)}</span>
      </button>`
    )
    .join("");

  document.querySelectorAll("[data-consistency-category]").forEach((button) => {
    button.classList.toggle("active", button.dataset.consistencyCategory === categoryFilter);
  });
  document.querySelectorAll("[data-consistency-filter]").forEach((button) => {
    button.classList.toggle("active", button.dataset.consistencyFilter === severityFilter);
  });
  const activeChecks = checks.filter((item) => item.status === "issue").length;
  $("consistencyChecksSummary").textContent =
    `本页检查的规则（${checks.length || stats.checks_run || 0} 项` +
    `${activeChecks ? `，${activeChecks} 项有待处理` : "，全部通过"}）`;
  $("consistencyChecks").innerHTML = checks
    .map(
      (check) => `
      <div class="consistency-check-row ${check.status === "issue" ? "is-issue" : "is-ok"}">
        <span class="consistency-check-mark">${check.status === "issue" ? "⚠" : "✓"}</span>
        <span class="consistency-check-category">${escapeHtml(check.category_label || CONSISTENCY_CATEGORY_META[check.category]?.label || check.category)}</span>
        <span class="consistency-check-label">${escapeHtml(check.label || "")}</span>
        <span class="consistency-check-status">${check.status === "issue" ? "有提醒" : "通过"}</span>
      </div>`
    )
    .join("");

  const reminder = $("consistencyReminder");
  if (activeWarnings.length) {
    reminder.classList.remove("hidden");
    const categoryCounts = categories.filter((item) => (item.warning_count || 0) > 0);
    reminder.innerHTML = `
      <div class="consistency-reminder-title">⚠ 有 ${stats.warning_count || 0} 条冲突或数据失效需要核对</div>
      <p class="hint">逐条确认：如果是剧情有意安排，点“忽略提醒”并记一句备注；如果是数据问题，点“去处理”或“跳到章节”修好后会自动消失。</p>
      <div class="consistency-reminder-list">
        ${categoryCounts
          .map(
            (item) =>
              `<button class="consistency-reminder-chip" type="button" data-consistency-reminder-category="${escapeHtml(item.key)}">${escapeHtml(item.label)} · ${item.warning_count} 条待核对</button>`
          )
          .join("")}
      </div>`;
  } else {
    reminder.classList.add("hidden");
    reminder.innerHTML = "";
  }

  const notice = $("consistencyNotice");
  if (state.consistencyNotice) {
    notice.textContent = state.consistencyNotice;
    notice.classList.remove("hidden");
  } else {
    notice.classList.add("hidden");
    notice.textContent = "";
  }

  const filtered = issues.filter((item) => {
    if (severityFilter === "warning" && (item.dismissed || item.severity !== "warning")) return false;
    if (severityFilter === "info" && (item.dismissed || item.severity !== "info")) return false;
    if (severityFilter === "dismissed" && !item.dismissed) return false;
    if (categoryFilter !== "all" && item.category !== categoryFilter) return false;
    if (!keyword) return true;
    return consistencyIssueSearchText(item).includes(keyword);
  });

  const listEl = $("consistencyList");
  if (!issues.length) {
    listEl.innerHTML = `
      <div class="consistency-empty">
        <div class="consistency-empty-mark">✓</div>
        <h4>暂时没有发现冲突或疑点</h4>
        <p class="hint">已核对 ${stats.checks_run || checks.length || 0} 项规则：角色生死与随章状态、伏笔埋设与推进、设定重名与关系、章节编号与正文版本、事实账本章节绑定。</p>
        <div class="consistency-empty-actions">
          <button class="ghost" type="button" data-consistency-recheck="1">重新检查</button>
          <button class="ghost" type="button" data-consistency-go="settings">查看设定资料</button>
        </div>
      </div>`;
    return;
  }
  if (!filtered.length) {
    listEl.innerHTML = `
      <div class="consistency-empty">
        <h4>当前筛选条件下没有提醒</h4>
        <p class="hint">可以换个分类或状态筛选，或者清空搜索关键词。</p>
        <div class="consistency-empty-actions">
          <button class="primary" type="button" data-consistency-reset-filter="1">清空筛选</button>
        </div>
      </div>`;
    return;
  }
  listEl.innerHTML = `<div class="consistency-count-line">当前显示 ${filtered.length} / ${issues.length} 条提醒</div>` + filtered
    .map((issue) => renderConsistencyCard(issue))
    .join("");
}

function renderConsistencyCard(issue) {
  const severityMeta = CONSISTENCY_SEVERITY_META[issue.severity] || CONSISTENCY_SEVERITY_META.info;
  const categoryMeta = CONSISTENCY_CATEGORY_META[issue.category] || {
    label: issue.category_label || issue.category,
    actionLabel: "去处理",
  };
  const categoryLabel = issue.category_label || categoryMeta.label;
  const chapters = issue.chapters || [];
  const chapterListText = chapters.length > 1 ? chapters.join("、") : "";
  return `
    <article class="consistency-card severity-${escapeHtml(issue.severity)} category-${escapeHtml(issue.category)} ${
      issue.dismissed ? "is-dismissed" : ""
    }" data-consistency-card-key="${escapeHtml(issue.key)}">
      <div class="consistency-card-head">
        <div class="consistency-card-badges">
          <span class="consistency-severity-badge ${escapeHtml(severityMeta.className)}">${severityMeta.icon} ${escapeHtml(severityMeta.label)}</span>
          <span class="consistency-category-badge cat-${escapeHtml(issue.category)}">${escapeHtml(categoryLabel)}</span>
          <span class="consistency-type-badge">${escapeHtml(issue.type_label || "")}</span>
          ${issue.dismissed ? '<span class="consistency-dismissed-badge">已忽略</span>' : ""}
        </div>
        ${issue.chapter_no ? `<span class="consistency-chapter-pill">第 ${issue.chapter_no} 章</span>` : ""}
      </div>
      <h4 class="consistency-card-title">${escapeHtml(issue.title || "")}</h4>
      <p class="consistency-card-message">${escapeHtml(issue.message || "")}</p>
      ${chapterListText ? `<p class="consistency-card-chapters">涉及章节：第 ${escapeHtml(chapterListText)} 章</p>` : ""}
      <div class="consistency-suggestion">
        <span class="consistency-suggestion-label">怎么处理</span>
        <span>${escapeHtml(issue.suggestion || "")}</span>
      </div>
      ${issue.dismissed && issue.dismissal_note ? `<p class="consistency-dismiss-note">忽略备注：${escapeHtml(issue.dismissal_note)}</p>` : ""}
      ${
        issue.dismissed && issue.dismissed_at
          ? `<p class="consistency-dismiss-meta">忽略于 ${escapeHtml(formatDateTime(issue.dismissed_at))}</p>`
          : ""
      }
      <div class="consistency-card-actions">
        ${
          issue.chapter_id && !issue.dismissed
            ? `<button class="secondary" type="button" data-consistency-chapter-id="${escapeHtml(issue.chapter_id)}">跳到章节</button>`
            : ""
        }
        ${
          !issue.dismissed
            ? `<button class="ghost" type="button" data-consistency-go="${escapeHtml(issue.action || "settings")}">${escapeHtml(categoryMeta.actionLabel)}</button>`
            : ""
        }
        ${
          issue.dismissed
            ? `<button class="primary" type="button" data-consistency-restore="${escapeHtml(issue.key)}">恢复提醒</button>`
            : `<button class="ghost" type="button" data-consistency-dismiss="${escapeHtml(issue.key)}">忽略提醒</button>`
        }
      </div>
    </article>`;
}

function openConsistencyDismissModal(issueKey) {
  const issue = (state.consistency?.issues || []).find((item) => item.key === issueKey);
  if (!issue) {
    window.alert("这条提醒已不存在，请重新检查后再试。");
    void loadConsistency({ notice: "提醒列表已更新。" });
    return;
  }
  state.consistencyDismissKey = issueKey;
  $("consistencyDismissTarget").textContent = issue.title || "忽略这条提醒";
  $("consistencyDismissNoteInput").value = issue.dismissal_note || "";
  $("confirmConsistencyDismissBtn").disabled = false;
  $("consistencyDismissModal").classList.remove("hidden");
  $("consistencyDismissNoteInput").focus();
}

function closeConsistencyDismissModal() {
  const modal = $("consistencyDismissModal");
  if (modal) modal.classList.add("hidden");
  state.consistencyDismissKey = "";
}

async function confirmConsistencyDismiss() {
  if (!state.currentProject || !state.consistencyDismissKey) return;
  const projectId = state.currentProject.id;
  const key = state.consistencyDismissKey;
  const note = $("consistencyDismissNoteInput").value.trim();
  const button = $("confirmConsistencyDismissBtn");
  button.disabled = true;
  try {
    const data = await request(`/api/projects/${projectId}/consistency/dismiss`, {
      method: "POST",
      body: JSON.stringify({ issue_key: key, note: note || null }),
    });
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    state.consistency = data;
    state.consistencyNotice = note
      ? `已忽略这条提醒，备注：${note}。可在“已忽略”筛选里恢复。`
      : "已忽略这条提醒，可在“已忽略”筛选里恢复。";
    state.projectOverview = null;
    closeConsistencyDismissModal();
    renderConsistency();
  } catch (error) {
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    window.alert(error.message || "忽略提醒失败，请稍后重试。");
    if ((error.message || "").includes("已不存在")) {
      closeConsistencyDismissModal();
      state.consistency = null;
      await loadConsistency();
    }
  } finally {
    button.disabled = false;
  }
}

async function restoreConsistencyIssue(issueKey, button) {
  if (!state.currentProject || !issueKey) return;
  const projectId = state.currentProject.id;
  if (button) button.disabled = true;
  try {
    const data = await request(`/api/projects/${projectId}/consistency/restore`, {
      method: "POST",
      body: JSON.stringify({ issue_key: issueKey }),
    });
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    state.consistency = data;
    state.consistencyNotice = "已恢复这条提醒。";
    state.projectOverview = null;
    renderConsistency();
  } catch (error) {
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    window.alert(error.message || "恢复提醒失败，请稍后重试。");
    if (button) button.disabled = false;
  }
}

function setConsistencyCategory(category) {
  state.consistencyCategory = category || "all";
  renderConsistency();
}

function setConsistencyFilter(filter) {
  state.consistencyFilter = filter || "all";
  renderConsistency();
}

function resetConsistencyFilters() {
  state.consistencyCategory = "all";
  state.consistencyFilter = "all";
  state.consistencySearch = "";
  $("consistencySearchInput").value = "";
  renderConsistency();
}

async function handleConsistencyListClick(event) {
  const dismissButton = event.target.closest("[data-consistency-dismiss]");
  if (dismissButton) {
    openConsistencyDismissModal(dismissButton.dataset.consistencyDismiss);
    return;
  }
  const restoreButton = event.target.closest("[data-consistency-restore]");
  if (restoreButton) {
    await restoreConsistencyIssue(restoreButton.dataset.consistencyRestore, restoreButton);
    return;
  }
  const chapterButton = event.target.closest("[data-consistency-chapter-id]");
  if (chapterButton) {
    if (!(state.chapters || []).length) await loadChapters();
    await openChapterFromOverview(chapterButton.dataset.consistencyChapterId);
    return;
  }
  const goButton = event.target.closest("[data-consistency-go]");
  if (goButton) {
    const action = goButton.dataset.consistencyGo;
    if (action === "facts") await openProjectFactsModal();
    else if (["settings", "foreshadows", "characters", "structure"].includes(action)) {
      await switchProjectTab(action);
    }
    return;
  }
  const recheckButton = event.target.closest("[data-consistency-recheck]");
  if (recheckButton) {
    await loadConsistency({ notice: "已重新检查。" });
    return;
  }
  const resetButton = event.target.closest("[data-consistency-reset-filter]");
  if (resetButton) {
    resetConsistencyFilters();
  }
}

const SETTING_CATEGORY_META = {
  character: {
    label: "人物",
    rolePlaceholder: "主角 / 配角 / 反派 / 关键人物",
    statuses: { active: "在场", inactive: "退场", dead: "死亡", missing: "失踪", unknown: "未知" },
  },
  faction: {
    label: "势力",
    rolePlaceholder: "官方机构 / 敌方阵营 / 家族 / 组织",
    statuses: { active: "活跃", inactive: "蛰伏", destroyed: "覆灭", hidden: "隐秘", unknown: "未知" },
  },
  location: {
    label: "地点",
    rolePlaceholder: "核心地点 / 城市 / 建筑 / 秘境",
    statuses: { active: "正常", destroyed: "毁坏", sealed: "封闭", hidden: "隐秘", unknown: "未知" },
  },
  item: {
    label: "物品",
    rolePlaceholder: "关键道具 / 武器 / 信物 / 线索",
    statuses: { active: "完好/持有", lost: "遗失", destroyed: "毁坏", sealed: "封印", unknown: "未知" },
  },
  world: {
    label: "世界观",
    rolePlaceholder: "世界规则 / 力量体系 / 历史 / 地理",
    statuses: { active: "生效", hidden: "隐秘", broken: "失效", unknown: "未知" },
  },
};
const SETTING_CATEGORY_ORDER = ["character", "faction", "location", "item", "world"];
const RELATION_STATUS_TEXT = { active: "正常", secret: "隐藏", broken: "已破裂" };

function settingCategoryMeta(category) {
  return SETTING_CATEGORY_META[category] || { label: category || "设定", rolePlaceholder: "身份 / 定位", statuses: { active: "正常" } };
}

function settingStatusText(category, status) {
  const meta = settingCategoryMeta(category);
  return meta.statuses[status] || status || "未知";
}

function splitSettingTags(text) {
  const result = [];
  const seen = new Set();
  String(text || "")
    .split(/[,，、;；\n]+/)
    .map((item) => item.trim())
    .filter(Boolean)
    .forEach((item) => {
      if (!seen.has(item)) {
        seen.add(item);
        result.push(item.slice(0, 40));
      }
    });
  return result.slice(0, 20);
}

async function loadSettingsLibrary() {
  if (!state.currentProject) return;
  if (!state.settingsLibrary) {
    $("settingsEntryList").innerHTML = '<p class="hint ov-empty-hint">正在加载设定资料…</p>';
  }
  try {
    const data = await request(`/api/projects/${state.currentProject.id}/settings-library`);
    if (!state.currentProject) return;
    state.settingsLibrary = data;
    renderSettingsLibrary();
  } catch (error) {
    $("settingsSummary").textContent = `设定资料加载失败：${error.message || "请稍后重试"}`;
    $("settingsEntryList").innerHTML = `<p class="hint ov-empty-hint">${escapeHtml(error.message || "加载失败")}</p>`;
  }
}

function renderSettingsLibrary() {
  const data = state.settingsLibrary;
  if (!data) return;
  const counts = data.counts || {};
  const entries = data.entries || [];
  const relationships = data.relationships || [];
  $("settingsSummary").textContent =
    `共 ${counts.total || 0} 条设定 · 人物 ${counts.character || 0} · 势力 ${counts.faction || 0} · 地点 ${counts.location || 0} · 物品 ${counts.item || 0} · 世界观 ${counts.world || 0} · 关系 ${counts.relationship || 0} 条。生成蓝图、正文、审稿时自动引用。`;
  $("settingsStats").innerHTML = `
    <span class="settings-stat-pill">本地保存</span>
    <span class="settings-stat-pill">写蓝图/正文/审稿自动引用</span>
    <span class="settings-stat-pill">当前预览上限 2400 字</span>`;

  const filter = state.settingsFilter || "all";
  document.querySelectorAll("[data-setting-filter]").forEach((button) => {
    button.classList.toggle("active", button.dataset.settingFilter === filter);
  });

  const keyword = (state.settingsSearch || "").trim().toLowerCase();
  const entryList = $("settingsEntryList");
  const relationsSection = $("settingsRelationsSection");
  const showRelationsOnly = filter === "relations";
  entryList.classList.toggle("hidden", showRelationsOnly);
  relationsSection.classList.toggle("hidden", filter !== "all" && filter !== "relations");

  if (!showRelationsOnly) {
    const filtered = entries.filter((entry) => {
      if (filter !== "all" && entry.category !== filter) return false;
      if (!keyword) return true;
      const haystack = [
        entry.name,
        entry.role,
        entry.summary,
        entry.details,
        (entry.tags || []).join(" "),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(keyword);
    });
    if (!filtered.length) {
      const label = filter === "all" ? "设定资料" : settingCategoryMeta(filter).label;
      const emptyText = keyword
        ? `没有找到包含“${escapeHtml(state.settingsSearch.trim())}”的${escapeHtml(label)}。`
        : filter === "all"
          ? "还没有设定资料。先建主角和世界观，写蓝图、正文和审稿时就会自动引用。"
          : `还没有${escapeHtml(label)}设定，点右上角“新增设定”开始建立。`;
      entryList.innerHTML = `<div class="settings-empty"><p class="hint">${emptyText}</p><button class="secondary" type="button" data-setting-add-preset="${filter === "all" ? "character" : filter}">新增${filter === "all" ? "第一条设定" : escapeHtml(label)}</button></div>`;
    } else {
      entryList.innerHTML = filtered
        .map((entry) => {
          const meta = settingCategoryMeta(entry.category);
          const summary = entry.summary || entry.details || "还没有填写说明";
          const tagsHtml = (entry.tags || [])
            .map((tag) => `<span class="setting-tag">${escapeHtml(tag)}</span>`)
            .join("");
          let chapterText = "未填登场章节";
          if (entry.first_chapter_no && entry.last_chapter_no) {
            chapterText = entry.first_chapter_no === entry.last_chapter_no
              ? `第 ${entry.first_chapter_no} 章`
              : `第 ${entry.first_chapter_no}–${entry.last_chapter_no} 章`;
          } else if (entry.first_chapter_no) {
            chapterText = `第 ${entry.first_chapter_no} 章起`;
          }
          return `
            <button class="setting-card cat-border-${escapeHtml(entry.category)}" type="button" data-setting-open-id="${entry.id}">
              <span class="setting-card-top">
                <span class="setting-cat-badge cat-${escapeHtml(entry.category)}">${escapeHtml(meta.label)}</span>
                <span class="setting-status">${escapeHtml(settingStatusText(entry.category, entry.status))}</span>
              </span>
              <strong class="setting-card-name">${escapeHtml(entry.name)}</strong>
              ${entry.role ? `<span class="setting-card-role">${escapeHtml(entry.role)}</span>` : ""}
              <span class="setting-card-summary">${escapeHtml(summary)}</span>
              ${tagsHtml ? `<span class="setting-card-tags">${tagsHtml}</span>` : ""}
              <span class="setting-card-foot">
                <span>${escapeHtml(chapterText)}</span>
                <span>${entry.relation_count ? `关系 ${entry.relation_count}` : "暂无关系"}</span>
              </span>
            </button>`;
        })
        .join("");
    }
  }

  renderSettingsRelations(entries, relationships, keyword, filter === "relations");
}

function renderSettingsRelations(entries, relationships, keyword, relationsOnly) {
  const entryMap = new Map(entries.map((entry) => [entry.id, entry]));
  const filteredRelations = relationships.filter((rel) => {
    if (!keyword) return true;
    const haystack = [
      rel.source_name,
      rel.target_name,
      rel.relation_type,
      rel.description,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(keyword);
  });
  if (!relationships.length) {
    $("settingsGraph").innerHTML =
      '<div class="settings-graph-empty"><p class="hint">还没有关系。先建至少两个人物/势力，再点“新增关系”把他们连起来。</p></div>';
    $("settingsRelationList").innerHTML = "";
    return;
  }

  // 关系图：选取参与关系的节点，按连接数排序，最多展示 14 个。
  const degree = new Map();
  relationships.forEach((rel) => {
    degree.set(rel.source_id, (degree.get(rel.source_id) || 0) + 1);
    degree.set(rel.target_id, (degree.get(rel.target_id) || 0) + 1);
  });
  const allNodes = [...degree.keys()]
    .map((id) => entryMap.get(id))
    .filter(Boolean)
    .sort((a, b) => (degree.get(b.id) || 0) - (degree.get(a.id) || 0));
  const nodes = allNodes.slice(0, 14);
  const nodeIds = new Set(nodes.map((node) => node.id));
  const graphEdges = relationships.filter(
    (rel) => nodeIds.has(rel.source_id) && nodeIds.has(rel.target_id)
  );
  const width = 800;
  const height = 360;
  const cx = width / 2;
  const cy = height / 2;
  const positions = new Map();
  if (nodes.length === 1) {
    positions.set(nodes[0].id, { x: cx, y: cy });
  } else if (nodes.length === 2) {
    positions.set(nodes[0].id, { x: cx - 180, y: cy });
    positions.set(nodes[1].id, { x: cx + 180, y: cy });
  } else {
    const rx = Math.min(315, 190 + nodes.length * 8);
    const ry = 128;
    nodes.forEach((node, index) => {
      const angle = -Math.PI / 2 + (index * 2 * Math.PI) / nodes.length;
      positions.set(node.id, { x: cx + rx * Math.cos(angle), y: cy + ry * Math.sin(angle) });
    });
  }
  const colorVars = {
    character: "#9c3d26",
    faction: "#3c5578",
    location: "#2e7d52",
    item: "#92620f",
    world: "#6c5b9e",
  };
  const edgesSvg = graphEdges
    .map((rel) => {
      const a = positions.get(rel.source_id);
      const b = positions.get(rel.target_id);
      if (!a || !b) return "";
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2;
      const broken = rel.status === "broken";
      return `
        <line x1="${a.x.toFixed(1)}" y1="${a.y.toFixed(1)}" x2="${b.x.toFixed(1)}" y2="${b.y.toFixed(1)}"
          class="settings-graph-edge ${broken ? "broken" : ""}" marker-end="url(#relationArrow)" />
        <text x="${mx.toFixed(1)}" y="${my.toFixed(1)}" class="settings-graph-edge-label">${escapeHtml(rel.relation_type)}</text>`;
    })
    .join("");
  const nodesSvg = nodes
    .map((node) => {
      const pos = positions.get(node.id);
      if (!pos) return "";
      const shortName = node.name.length > 6 ? `${node.name.slice(0, 6)}…` : node.name;
      const fill = colorVars[node.category] || "#7d7666";
      return `
        <g class="settings-graph-node">
          <title>${escapeHtml(`[${settingCategoryMeta(node.category).label}] ${node.name} · ${settingStatusText(node.category, node.status)}`)}</title>
          <circle cx="${pos.x.toFixed(1)}" cy="${pos.y.toFixed(1)}" r="25" fill="${fill}" />
          <text x="${pos.x.toFixed(1)}" y="${(pos.y + 42).toFixed(1)}" class="settings-graph-node-label">${escapeHtml(shortName)}</text>
          <text x="${pos.x.toFixed(1)}" y="${(pos.y + 5).toFixed(1)}" class="settings-graph-node-initial">${escapeHtml(node.name.slice(0, 1))}</text>
        </g>`;
    })
    .join("");
  const truncatedNote =
    allNodes.length > nodes.length
      ? `<p class="hint settings-graph-note">关系图优先展示连接最多的 ${nodes.length} 个节点，共 ${allNodes.length} 个；下方列表包含全部关系。</p>`
      : "";
  $("settingsGraph").innerHTML = `
    <svg class="settings-graph-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="人物与势力关系图">
      <defs>
        <marker id="relationArrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 0 L 10 5 L 0 10 z" fill="#b8ae9c"></path>
        </marker>
      </defs>
      ${edgesSvg}
      ${nodesSvg}
    </svg>
    ${truncatedNote}`;

  if (!filteredRelations.length) {
    $("settingsRelationList").innerHTML = '<p class="hint ov-empty-hint">没有匹配当前搜索词的关系。</p>';
    return;
  }
  $("settingsRelationList").innerHTML = filteredRelations
    .map((rel) => {
      const sourceMeta = settingCategoryMeta(rel.source_category);
      const targetMeta = settingCategoryMeta(rel.target_category);
      return `
        <div class="setting-relation-row ${relationsOnly ? "" : ""}" data-relation-open-id="${rel.id}">
          <div class="setting-relation-main">
            <span class="setting-cat-badge cat-${escapeHtml(rel.source_category || "")}">${escapeHtml(sourceMeta.label)}</span>
            <strong>${escapeHtml(rel.source_name)}</strong>
            <span class="setting-relation-arrow">—[${escapeHtml(rel.relation_type)}]→</span>
            <span class="setting-cat-badge cat-${escapeHtml(rel.target_category || "")}">${escapeHtml(targetMeta.label)}</span>
            <strong>${escapeHtml(rel.target_name)}</strong>
            <span class="relation-status status-${escapeHtml(rel.status)}">${escapeHtml(RELATION_STATUS_TEXT[rel.status] || rel.status)}</span>
          </div>
          ${rel.description ? `<p class="hint">${escapeHtml(rel.description)}</p>` : ""}
          <button class="ghost setting-relation-edit" type="button" data-relation-open-id="${rel.id}">编辑关系</button>
        </div>`;
    })
    .join("");
}

function updateSettingCategoryUI(preserveStatus = false) {
  const category = $("settingCategorySelect").value;
  const meta = settingCategoryMeta(category);
  $("settingRoleInput").placeholder = meta.rolePlaceholder;
  const statusSelect = $("settingStatusSelect");
  const previousStatus = preserveStatus ? statusSelect.value : "active";
  statusSelect.innerHTML = Object.entries(meta.statuses)
    .map(([value, label]) => `<option value="${value}">${escapeHtml(label)}</option>`)
    .join("");
  statusSelect.value = meta.statuses[previousStatus] ? previousStatus : "active";
}

function openSettingEntryModal(entryId = "", presetCategory = "character") {
  if (!state.currentProject) return;
  const entries = state.settingsLibrary?.entries || [];
  const entry = entryId ? entries.find((item) => item.id === entryId) : null;
  state.editingSettingId = entry ? entry.id : "";
  const category = entry?.category || (SETTING_CATEGORY_META[presetCategory] ? presetCategory : "character");
  $("settingEntryModalTitle").textContent = entry ? `编辑设定 · ${entry.name}` : "新增设定";
  $("settingCategorySelect").value = category;
  updateSettingCategoryUI(true);
  $("settingStatusSelect").value = entry?.status && settingCategoryMeta(category).statuses[entry.status] ? entry.status : "active";
  $("settingNameInput").value = entry?.name || "";
  $("settingRoleInput").value = entry?.role || "";
  $("settingSummaryInput").value = entry?.summary || "";
  $("settingTagsInput").value = (entry?.tags || []).join(", ");
  $("settingFirstChapterInput").value = entry?.first_chapter_no || "";
  $("settingLastChapterInput").value = entry?.last_chapter_no || "";
  $("settingDetailsInput").value = entry?.details || "";
  $("deleteSettingBtn").style.display = entry ? "" : "none";
  $("saveSettingEntryBtn").textContent = entry ? "保存修改" : "保存设定";
  $("settingEntryHint").textContent = "";
  $("settingEntryHint").style.color = "";
  $("settingEntryModal").classList.remove("hidden");
  $("settingNameInput").focus();
}

function closeSettingEntryModal() {
  $("settingEntryModal").classList.add("hidden");
  $("settingEntryHint").textContent = "";
  state.editingSettingId = "";
}

async function refreshAfterSettingsChange() {
  state.characterStates = null;
  state.consistency = null;
  const tasks = [loadSettingsLibrary()];
  if (state.projectOverview) tasks.push(loadProjectOverview({ silent: true }));
  else if (state.currentProject) state.projectOverview = null;
  await Promise.allSettled(tasks);
}

async function saveSettingEntry() {
  if (!state.currentProject) return;
  const category = $("settingCategorySelect").value;
  const name = $("settingNameInput").value.trim();
  if (!name) {
    $("settingEntryHint").textContent = "设定名称不能为空。";
    $("settingEntryHint").style.color = "#b91c1c";
    return;
  }
  const firstResult = parseOptionalPositiveInt($("settingFirstChapterInput").value, { min: 1, max: 10000, label: "首次登场章节" });
  if (firstResult.error) {
    $("settingEntryHint").textContent = firstResult.error;
    $("settingEntryHint").style.color = "#b91c1c";
    return;
  }
  const lastResult = parseOptionalPositiveInt($("settingLastChapterInput").value, { min: 1, max: 10000, label: "退场章节" });
  if (lastResult.error) {
    $("settingEntryHint").textContent = lastResult.error;
    $("settingEntryHint").style.color = "#b91c1c";
    return;
  }
  if (firstResult.value && lastResult.value && firstResult.value > lastResult.value) {
    $("settingEntryHint").textContent = "首次登场章节不能晚于退场章节。";
    $("settingEntryHint").style.color = "#b91c1c";
    return;
  }
  const body = {
    category,
    name,
    role: $("settingRoleInput").value.trim() || null,
    status: $("settingStatusSelect").value || "active",
    summary: $("settingSummaryInput").value.trim() || null,
    details: $("settingDetailsInput").value.trim() || null,
    tags: splitSettingTags($("settingTagsInput").value),
    first_chapter_no: firstResult.value,
    last_chapter_no: lastResult.value,
  };
  const button = $("saveSettingEntryBtn");
  button.disabled = true;
  $("settingEntryHint").textContent = "正在保存…";
  $("settingEntryHint").style.color = "";
  try {
    if (state.editingSettingId) {
      await request(`/api/settings-library/entries/${state.editingSettingId}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
    } else {
      await request(`/api/projects/${state.currentProject.id}/settings-library/entries`, {
        method: "POST",
        body: JSON.stringify(body),
      });
    }
    closeSettingEntryModal();
    await refreshAfterSettingsChange();
  } catch (error) {
    $("settingEntryHint").textContent = error.message || "保存失败。";
    $("settingEntryHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

async function deleteSettingEntry() {
  if (!state.currentProject || !state.editingSettingId) return;
  const entry = (state.settingsLibrary?.entries || []).find((item) => item.id === state.editingSettingId);
  if (!entry) return;
  if (!window.confirm(`确定删除设定「${entry.name}」吗？和它相关的人物关系也会一起删除，不可恢复。`)) return;
  const button = $("deleteSettingBtn");
  button.disabled = true;
  try {
    await request(`/api/settings-library/entries/${entry.id}`, { method: "DELETE" });
    closeSettingEntryModal();
    await refreshAfterSettingsChange();
  } catch (error) {
    $("settingEntryHint").textContent = error.message || "删除失败。";
    $("settingEntryHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

function openRelationshipModal(relationshipId = "") {
  if (!state.currentProject) return;
  const entries = state.settingsLibrary?.entries || [];
  if (entries.length < 2) {
    window.alert("至少需要建立两个设定条目（例如两个人物），才能建立关系。");
    return;
  }
  state.editingRelationshipId = relationshipId || "";
  const relationship = relationshipId
    ? (state.settingsLibrary?.relationships || []).find((item) => item.id === relationshipId)
    : null;
  const ordered = [...entries].sort((a, b) => {
    const rank = { character: 0, faction: 1, location: 2, item: 3, world: 4 };
    return (rank[a.category] ?? 9) - (rank[b.category] ?? 9) || a.name.localeCompare(b.name, "zh");
  });
  const options = ordered
    .map((entry) => `<option value="${entry.id}">${escapeHtml(entry.name)}（${escapeHtml(settingCategoryMeta(entry.category).label)}）</option>`)
    .join("");
  $("relationshipSourceSelect").innerHTML = options;
  $("relationshipTargetSelect").innerHTML = options;
  if (relationship) {
    $("relationshipModalTitle").textContent = "编辑关系";
    $("relationshipSourceSelect").value = relationship.source_id;
    $("relationshipTargetSelect").value = relationship.target_id;
    const typeSelect = $("relationshipTypeSelect");
    if (![...typeSelect.options].some((option) => option.value === relationship.relation_type)) {
      const option = document.createElement("option");
      option.value = relationship.relation_type;
      option.textContent = relationship.relation_type;
      typeSelect.appendChild(option);
    }
    typeSelect.value = relationship.relation_type;
    $("relationshipStatusSelect").value = relationship.status || "active";
    $("relationshipDescriptionInput").value = relationship.description || "";
    $("deleteRelationshipBtn").style.display = "";
    $("saveRelationshipBtn").textContent = "保存修改";
  } else {
    $("relationshipModalTitle").textContent = "新增关系";
    $("relationshipSourceSelect").value = ordered[0]?.id || "";
    $("relationshipTargetSelect").value = ordered[1]?.id || "";
    $("relationshipTypeSelect").value = "亲属";
    $("relationshipStatusSelect").value = "active";
    $("relationshipDescriptionInput").value = "";
    $("deleteRelationshipBtn").style.display = "none";
    $("saveRelationshipBtn").textContent = "保存关系";
  }
  $("relationshipHint").textContent = "";
  $("relationshipHint").style.color = "";
  $("relationshipModal").classList.remove("hidden");
}

function closeRelationshipModal() {
  $("relationshipModal").classList.add("hidden");
  $("relationshipHint").textContent = "";
  state.editingRelationshipId = "";
}

async function saveRelationship() {
  if (!state.currentProject) return;
  const sourceId = $("relationshipSourceSelect").value;
  const targetId = $("relationshipTargetSelect").value;
  const relationType = $("relationshipTypeSelect").value;
  if (!relationType) {
    $("relationshipHint").textContent = "请选择关系类型（例如亲属、盟友、敌对、所属、关联）。";
    $("relationshipHint").style.color = "#b91c1c";
    return;
  }
  if (!sourceId || !targetId) {
    $("relationshipHint").textContent = "请选择关系两端的设定。";
    $("relationshipHint").style.color = "#b91c1c";
    return;
  }
  if (sourceId === targetId) {
    $("relationshipHint").textContent = "关系的两端不能是同一个设定。";
    $("relationshipHint").style.color = "#b91c1c";
    return;
  }
  const body = {
    source_id: sourceId,
    target_id: targetId,
    relation_type: relationType,
    status: $("relationshipStatusSelect").value || "active",
    description: $("relationshipDescriptionInput").value.trim() || null,
  };
  const button = $("saveRelationshipBtn");
  button.disabled = true;
  $("relationshipHint").textContent = "正在保存…";
  $("relationshipHint").style.color = "";
  try {
    if (state.editingRelationshipId) {
      await request(`/api/settings-library/relationships/${state.editingRelationshipId}`, {
        method: "PATCH",
        body: JSON.stringify(body),
      });
    } else {
      await request(`/api/projects/${state.currentProject.id}/settings-library/relationships`, {
        method: "POST",
        body: JSON.stringify(body),
      });
    }
    closeRelationshipModal();
    await refreshAfterSettingsChange();
  } catch (error) {
    $("relationshipHint").textContent = error.message || "保存失败。";
    $("relationshipHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

async function deleteRelationship() {
  if (!state.currentProject || !state.editingRelationshipId) return;
  if (!window.confirm("确定删除这条关系吗？删除后不可恢复。")) return;
  const button = $("deleteRelationshipBtn");
  button.disabled = true;
  try {
    await request(`/api/settings-library/relationships/${state.editingRelationshipId}`, { method: "DELETE" });
    closeRelationshipModal();
    await refreshAfterSettingsChange();
  } catch (error) {
    $("relationshipHint").textContent = error.message || "删除失败。";
    $("relationshipHint").style.color = "#b91c1c";
  } finally {
    button.disabled = false;
  }
}

async function openSettingsContextPreview() {
  if (!state.currentProject) return;
  $("settingsContextModal").classList.remove("hidden");
  $("settingsContextMeta").textContent = "正在生成预览…";
  $("settingsContextPreview").textContent = "";
  const chapter = state.currentChapter || state.projectOverview?.next_chapter || state.chapters?.[0] || null;
  const params = new URLSearchParams({ max_chars: "2400" });
  if (chapter?.id) params.set("chapter_id", chapter.id);
  try {
    const data = await request(
      `/api/projects/${state.currentProject.id}/settings-library/context-preview?${params.toString()}`
    );
    const chapterLabel = chapter
      ? `按「${chapter.chapter_no ? `第 ${chapter.chapter_no} 章 · ` : ""}${chapter.title || "当前章节"}」估算`
      : "未绑定章节，按全部设定估算";
    $("settingsContextMeta").textContent =
      `${chapterLabel} · 约 ${data.char_count} 字 · 命中 ${data.entry_count}/${data.library_entry_count} 条设定 · ${data.relationship_count} 条关系` +
      `${data.character_state_count ? ` · ${data.character_state_count} 条角色随章状态` : ""}` +
      `${data.truncated ? " · 已达上限截断" : ""}`;
    $("settingsContextPreview").textContent =
      data.text || "还没有可注入的设定资料。先在“设定资料”里建立人物、世界观或关键地点。";
  } catch (error) {
    $("settingsContextMeta").textContent = `预览失败：${error.message || "请稍后重试"}`;
    $("settingsContextPreview").textContent = "";
  }
}

function closeSettingsContextModal() {
  $("settingsContextModal").classList.add("hidden");
}

/* ---------- 灵感策划 / 概要审改 / 卷目标 ---------- */

function resetInspirationInputs() {
  const ids = [
    "inspirationPremise",
    "inspirationProtagonist",
    "inspirationCoreConflict",
    "inspirationDesiredDirection",
    "inspirationReviewInstruction",
    "inspirationVolumeInstruction",
  ];
  ids.forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.value = "";
  });
  const count = document.getElementById("inspirationVolumeCount");
  if (count) count.value = "3";
  const meta = document.getElementById("inspirationPremiseMeta");
  if (meta) meta.textContent = "总概要 0 字";
  const profileHint = document.getElementById("inspirationProfileHint");
  if (profileHint) profileHint.textContent = "";
  const reviewHint = document.getElementById("inspirationReviewHint");
  if (reviewHint) reviewHint.textContent = "";
  const reviewResult = document.getElementById("inspirationReviewResult");
  if (reviewResult) {
    reviewResult.classList.add("hidden");
    reviewResult.innerHTML = "";
  }
  const historyWrap = document.getElementById("inspirationRevisionHistoryWrap");
  if (historyWrap) historyWrap.classList.add("hidden");
  const history = document.getElementById("inspirationRevisionHistory");
  if (history) history.innerHTML = "";
  const proposal = document.getElementById("inspirationProposal");
  if (proposal) {
    proposal.classList.add("hidden");
    proposal.innerHTML = "";
  }
  const goals = document.getElementById("inspirationVolumeGoals");
  if (goals) goals.innerHTML = "";
  const goalsMeta = document.getElementById("inspirationGoalsMeta");
  if (goalsMeta) goalsMeta.textContent = "";
  const chips = document.getElementById("inspirationContextChips");
  if (chips) chips.innerHTML = "";
  const notice = document.getElementById("inspirationNotice");
  if (notice) {
    notice.textContent = "";
    notice.classList.add("hidden");
    notice.classList.remove("error");
  }
  const content = document.getElementById("inspirationContent");
  if (content) content.classList.add("hidden");
  const loading = document.getElementById("inspirationLoading");
  if (loading) loading.classList.add("hidden");
  const goalError = document.getElementById("inspirationGoalModalError");
  if (goalError) goalError.textContent = "";
}

function showInspirationNotice(message, type = "success") {
  const notice = $("inspirationNotice");
  if (!notice) return;
  if (!message) {
    notice.textContent = "";
    notice.classList.add("hidden");
    notice.classList.remove("error");
    return;
  }
  notice.textContent = message;
  notice.classList.remove("hidden");
  notice.classList.toggle("error", type === "error");
}

function updateInspirationProfileMeta() {
  const premise = $("inspirationPremise");
  const text = premise ? premise.value : "";
  const chars = text.replace(/\s+/g, "").length;
  $("inspirationPremiseMeta").textContent = `总概要 ${chars} 字`;
  const profile = state.inspiration?.profile;
  const hint = $("inspirationProfileHint");
  if (!hint) return;
  if (state.inspirationDirty) {
    hint.textContent = "有未保存修改，保存后才能用于 AI 审改和卷目标推演。";
    return;
  }
  if (!profile || !profile.updated_at) {
    hint.textContent = text.trim()
      ? "还没有保存，点右侧按钮保存总概要。"
      : "先写下总概要，再保存。";
    return;
  }
  hint.textContent = `已保存 · ${formatDateTime(profile.updated_at)}`;
}

function fillInspirationForm(profile) {
  const data = profile || {};
  $("inspirationPremise").value = data.premise || "";
  $("inspirationProtagonist").value = data.protagonist || "";
  $("inspirationCoreConflict").value = data.core_conflict || "";
  $("inspirationDesiredDirection").value = data.desired_direction || "";
  state.inspirationDirty = false;
  updateInspirationProfileMeta();
}

function updateInspirationButtons() {
  const busy = state.inspirationBusy || "";
  const saveBtn = $("saveInspirationProfileBtn");
  if (saveBtn) {
    saveBtn.disabled = Boolean(busy);
    saveBtn.textContent = busy === "save" ? "保存中…" : "保存总概要";
  }
  const reviewBtn = $("generatePremiseReviewBtn");
  if (reviewBtn) {
    reviewBtn.disabled = Boolean(busy);
    reviewBtn.textContent = busy === "review" ? "审改中…" : "AI 审改概要";
  }
  const volumeBtn = $("generateVolumeGoalsBtn");
  if (volumeBtn) {
    volumeBtn.disabled = Boolean(busy);
    volumeBtn.textContent = busy === "volume" ? "推演中…" : "AI 推演卷目标";
  }
  const refreshBtn = $("refreshInspirationBtn");
  if (refreshBtn) refreshBtn.disabled = Boolean(busy);
  document.querySelectorAll("[data-inspiration-adopt-revision]").forEach((button) => {
    button.disabled = Boolean(busy);
    button.textContent =
      busy === "adoptRevision"
        ? "正在采用…"
        : button.dataset.adopted === "1"
          ? "再次采用"
          : "采用这份修改稿";
  });
  document.querySelectorAll("[data-inspiration-adopt-proposal]").forEach((button) => {
    button.disabled = Boolean(busy);
    button.textContent = busy === "adoptProposal" ? "正在同步…" : "采用并同步为分卷";
  });
  document.querySelectorAll("[data-inspiration-dismiss-proposal]").forEach((button) => {
    button.disabled = Boolean(busy);
  });
  const goalSaveBtn = $("saveInspirationGoalBtn");
  if (goalSaveBtn) {
    goalSaveBtn.disabled = Boolean(state.inspirationGoalSaving);
    goalSaveBtn.textContent = state.inspirationGoalSaving ? "保存中…" : "保存卷目标";
  }
}

function setInspirationBusy(kind) {
  state.inspirationBusy = kind || "";
  updateInspirationButtons();
  renderInspirationReviewResult();
  renderInspirationProposal();
}

async function loadInspiration(options = {}) {
  if (!state.currentProject) return;
  const projectId = state.currentProject.id;
  state.inspirationRequestToken = (state.inspirationRequestToken || 0) + 1;
  const token = state.inspirationRequestToken;
  const hasData = Boolean(
    state.inspiration && state.inspiration.project_id === projectId
  );
  if (options.notice !== undefined) {
    state.inspirationNotice = options.notice || "";
    state.inspirationNoticeType = options.noticeType || "success";
  } else if (!options.keepNotice) {
    state.inspirationNotice = "";
    state.inspirationNoticeType = "success";
  }
  showInspirationNotice(
    state.inspirationNotice,
    state.inspirationNoticeType || "success"
  );
  if (!hasData) {
    $("inspirationLoading").classList.remove("hidden");
    $("inspirationContent").classList.add("hidden");
  }
  try {
    const data = await request(`/api/projects/${projectId}/inspiration`);
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    if (state.inspirationRequestToken !== token) return;
    state.inspiration = data;
    $("inspirationLoading").classList.add("hidden");
    const sameForm = state.inspirationFormProjectId === projectId;
    if (options.syncForm || !sameForm) {
      state.inspirationFormProjectId = projectId;
      fillInspirationForm(data.profile);
    }
    const revisions = data.revisions || [];
    if (
      !state.inspirationSelectedRevisionId ||
      !revisions.some((item) => item.id === state.inspirationSelectedRevisionId)
    ) {
      state.inspirationSelectedRevisionId = revisions[0]?.id || "";
    }
    renderInspiration();
  } catch (error) {
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    if (state.inspirationRequestToken !== token) return;
    $("inspirationLoading").classList.add("hidden");
    if (!state.inspiration) $("inspirationContent").classList.add("hidden");
    state.inspirationNotice = error.message || "灵感策划加载失败，请稍后重试。";
    state.inspirationNoticeType = "error";
    showInspirationNotice(state.inspirationNotice, "error");
  }
}

function renderInspiration() {
  const data = state.inspiration;
  if (!data) return;
  $("inspirationLoading").classList.add("hidden");
  $("inspirationContent").classList.remove("hidden");
  const stats = data.stats || {};
  const chips = [
    `<span class="inspiration-context-chip">设定 ${Number(stats.setting_count || 0)} 条</span>`,
    `<span class="inspiration-context-chip ${stats.l1_ready ? "ready" : ""}">L1 总纲${
      stats.l1_ready ? "已批准" : stats.l1_status ? "草稿" : "未生成"
    }</span>`,
    `<span class="inspiration-context-chip">现有分卷 ${Number(stats.existing_volume_count || 0)} 个</span>`,
  ];
  $("inspirationContextChips").innerHTML = chips.join("");

  updateInspirationProfileMeta();
  const reviewHint = $("inspirationReviewHint");
  if (reviewHint) {
    if (state.inspirationBusy === "review") {
      reviewHint.textContent = "正在对照总概要生成审改意见与修改稿…";
    } else if (!stats.has_premise) {
      reviewHint.textContent = "先填写并保存总概要，才能开始审改。";
    } else {
      reviewHint.textContent = "修改要求可选，不填会按默认标准审改。";
    }
  }
  renderInspirationReviewResult();
  renderInspirationRevisionHistory();
  renderInspirationProposal();
  renderInspirationVolumeGoals();
  updateInspirationButtons();
}

function renderInspirationReviewText(text) {
  const lines = String(text || "").split(/\r?\n/);
  return lines
    .map((line) => {
      const trimmed = line.trim();
      if (!trimmed) return "";
      if (trimmed.startsWith("## ")) {
        return `<div class="inspiration-review-heading">${escapeHtml(trimmed.slice(3))}</div>`;
      }
      if (trimmed.startsWith("# ")) {
        return `<div class="inspiration-review-heading">${escapeHtml(trimmed.slice(2))}</div>`;
      }
      if (/^[-*]\s+/.test(trimmed)) {
        return `<div class="inspiration-review-li">${escapeHtml(trimmed.replace(/^[-*]\s+/, ""))}</div>`;
      }
      return `<div class="inspiration-review-p">${escapeHtml(trimmed)}</div>`;
    })
    .join("");
}

function renderInspirationReviewResult() {
  const wrap = $("inspirationReviewResult");
  if (!wrap) return;
  const revisions = state.inspiration?.revisions || [];
  const revision =
    revisions.find((item) => item.id === state.inspirationSelectedRevisionId) ||
    revisions[0] ||
    null;
  if (!revision) {
    wrap.classList.add("hidden");
    wrap.innerHTML = "";
    return;
  }
  const adopted = Boolean(revision.adopted_at);
  const busy = state.inspirationBusy === "adoptRevision";
  wrap.classList.remove("hidden");
  wrap.innerHTML = `
    <div class="inspiration-review-result-head">
      <div>
        <span class="ov-eyebrow">审改结果</span>
        <h5>${escapeHtml(formatDateTime(revision.created_at))}</h5>
        <p class="hint">${
          adopted
            ? `已采用 · 当前总概要已更新（${escapeHtml(formatDateTime(revision.adopted_at))}）`
            : "尚未采用，你的总概要保持不变。"
        }</p>
        <p class="hint">修改要求：${escapeHtml(revision.instruction || "默认审改要求")}</p>
      </div>
      <button class="primary" type="button" data-inspiration-adopt-revision="${escapeHtml(
        revision.id
      )}" data-adopted="${adopted ? "1" : "0"}" ${busy ? "disabled" : ""}>${
        busy ? "正在采用…" : adopted ? "再次采用" : "采用这份修改稿"
      }</button>
    </div>
    <div class="inspiration-review-blocks">
      <div class="inspiration-review-block">
        <h6>审改意见</h6>
        <div class="inspiration-review-text">${renderInspirationReviewText(revision.review_md || "")}</div>
      </div>
      <div class="inspiration-review-block revised">
        <h6>修改后的总概要</h6>
        <div class="inspiration-revised-premise">${escapeHtml(revision.revised_premise || "")}</div>
      </div>
    </div>`;
}

function renderInspirationRevisionHistory() {
  const wrap = $("inspirationRevisionHistoryWrap");
  const list = $("inspirationRevisionHistory");
  if (!wrap || !list) return;
  const revisions = state.inspiration?.revisions || [];
  if (!revisions.length) {
    wrap.classList.add("hidden");
    list.innerHTML = "";
    return;
  }
  wrap.classList.remove("hidden");
  list.innerHTML = revisions
    .map((revision) => {
      const active = revision.id === state.inspirationSelectedRevisionId;
      const snippet = (revision.revised_premise || "").replace(/\s+/g, " ");
      const shortSnippet =
        snippet.length > 78 ? `${snippet.slice(0, 78)}…` : snippet;
      return `
        <button type="button" class="inspiration-revision-item ${active ? "active" : ""}" data-inspiration-revision-id="${escapeHtml(
          revision.id
        )}">
          <span class="inspiration-revision-top">
            <strong>${escapeHtml(formatDateTime(revision.created_at))}</strong>
            <span class="inspiration-badge ${revision.adopted_at ? "adopted" : "draft"}">${
              revision.adopted_at ? "已采用" : "待采用"
            }</span>
          </span>
          <span class="hint">${escapeHtml(revision.instruction || "默认审改要求")}</span>
          <span class="inspiration-revision-snippet">${escapeHtml(shortSnippet)}</span>
        </button>`;
    })
    .join("");
}

function renderInspirationPlanFields(item) {
  const field = (label, value) =>
    `<div class="inspiration-plan-field"><span>${label}</span><p>${
      value ? escapeHtml(value) : '<em class="inspiration-empty-value">待补充</em>'
    }</p></div>`;
  return `
    ${field("本卷目标", item.goal)}
    ${field("情节方向", item.plot_direction)}
    ${field("推进安排", item.progression)}
    ${field("卷末钩子", item.ending_hook)}`;
}

function renderInspirationProposal() {
  const wrap = $("inspirationProposal");
  if (!wrap) return;
  const proposal = state.inspiration?.proposal;
  if (!proposal || !(proposal.items || []).length) {
    wrap.classList.add("hidden");
    wrap.innerHTML = "";
    return;
  }
  const busy = state.inspirationBusy || "";
  const items = proposal.items || [];
  wrap.classList.remove("hidden");
  wrap.innerHTML = `
    <div class="inspiration-proposal-head">
      <div>
        <span class="ov-eyebrow">AI 提案 · 尚未采用</span>
        <h5>${items.length} 卷目标建议</h5>
        <p class="hint">生成于 ${escapeHtml(
          proposal.generated_at ? formatDateTime(proposal.generated_at) : "刚刚"
        )}${
          proposal.instruction
            ? ` · 推演要求：${escapeHtml(proposal.instruction)}`
            : ""
        }</p>
      </div>
      <div class="inspiration-proposal-actions">
        <button class="ghost" type="button" data-inspiration-dismiss-proposal ${
          busy ? "disabled" : ""
        }>放弃提案</button>
        <button class="primary" type="button" data-inspiration-adopt-proposal ${
          busy ? "disabled" : ""
        }>${busy === "adoptProposal" ? "正在同步…" : "采用并同步为分卷"}</button>
      </div>
    </div>
    <div class="inspiration-proposal-grid">
      ${items
        .map(
          (item, index) => `
          <article class="inspiration-plan-card">
            <header>
              <span class="inspiration-goal-index">第 ${index + 1} 卷</span>
              <h5>${escapeHtml(item.title)}</h5>
            </header>
            <div class="inspiration-plan-fields">${renderInspirationPlanFields(item)}</div>
          </article>`
        )
        .join("")}
    </div>`;
}

function renderInspirationGoalCard(goal, index) {
  const displayTitle = goal.volume_title || goal.title || `第 ${index + 1} 卷`;
  const linkedBadge = goal.volume_id
    ? '<span class="inspiration-badge linked">已关联分卷</span>'
    : '<span class="inspiration-badge unlinked">未关联分卷</span>';
  const statusBadge =
    goal.status === "confirmed"
      ? '<span class="inspiration-badge confirmed">已确认</span>'
      : '<span class="inspiration-badge draft">草稿</span>';
  const sourceBadge = `<span class="inspiration-badge source">${
    goal.source === "ai" ? "AI 提案" : "手动"
  }</span>`;
  const planNameNote =
    goal.volume_title && goal.title && goal.volume_title !== goal.title
      ? `<p class="hint inspiration-plan-name">规划卷名：${escapeHtml(goal.title)}</p>`
      : "";
  return `
    <article class="inspiration-goal-item ${escapeHtml(goal.status)}">
      <header>
        <span class="inspiration-goal-index">第 ${index + 1} 卷</span>
        <strong>${escapeHtml(displayTitle)}</strong>
        <div class="inspiration-goal-badges">
          ${statusBadge}${linkedBadge}${sourceBadge}
        </div>
      </header>
      ${planNameNote}
      <div class="inspiration-plan-fields">${renderInspirationPlanFields(goal)}</div>
      <footer>
        <button class="ghost" type="button" data-inspiration-goal-edit="${escapeHtml(
          goal.id
        )}">编辑</button>
        <button class="ghost" type="button" data-inspiration-goal-toggle="${escapeHtml(
          goal.id
        )}">${goal.status === "confirmed" ? "改为草稿" : "确认目标"}</button>
      </footer>
    </article>`;
}

function renderInspirationVolumeGoals() {
  const data = state.inspiration;
  if (!data) return;
  const list = $("inspirationVolumeGoals");
  const meta = $("inspirationGoalsMeta");
  if (!list || !meta) return;
  const goals = data.volume_goals || [];
  const volumes = data.volumes || [];
  const linkedIds = new Set(goals.map((goal) => goal.volume_id).filter(Boolean));
  const missingVolumes = volumes.filter((volume) => !linkedIds.has(volume.id));
  const confirmed = goals.filter((goal) => goal.status === "confirmed").length;
  const draft = goals.length - confirmed;
  meta.textContent = goals.length
    ? `已确认 ${confirmed} 卷 · 草稿 ${draft} 卷 · 结构管理现有分卷 ${volumes.length} 个${
        missingVolumes.length ? `，其中 ${missingVolumes.length} 个还没有卷目标` : ""
      }。已确认目标会注入所属分卷章节的正文与审稿上下文。`
    : volumes.length
      ? `结构管理已有 ${volumes.length} 个分卷，但还没有卷目标；可以逐个补充，或让 AI 推演后再确认。`
      : "还没有卷目标。可以先写总概要，再让 AI 推演卷目标，或者手动新增一卷。";

  if (!goals.length && !missingVolumes.length) {
    list.innerHTML = `
      <div class="inspiration-empty">
        <p class="hint">AI 推演结果只作为提案展示，确认前不会写入分卷，也不会影响正文上下文。</p>
        <div class="inspiration-empty-actions">
          <button class="ghost" type="button" data-inspiration-goal-new>手动新增第一卷</button>
          <button class="ghost" type="button" data-inspiration-go-start>去章节写作看看</button>
        </div>
      </div>`;
    return;
  }

  const goalHtml = goals
    .map((goal, index) => renderInspirationGoalCard(goal, index))
    .join("");
  const missingHtml = missingVolumes
    .map((volume, offset) => {
      const index = goals.length + offset;
      const summary = (volume.summary || "").trim();
      return `
        <article class="inspiration-goal-item placeholder">
          <header>
            <span class="inspiration-goal-index">第 ${index + 1} 卷</span>
            <strong>${escapeHtml(volume.title || "未命名分卷")}</strong>
            <div class="inspiration-goal-badges">
              <span class="inspiration-badge draft">待补充目标</span>
              <span class="inspiration-badge linked">结构管理分卷</span>
            </div>
          </header>
          <p class="hint">${
            summary
              ? escapeHtml(summary)
              : "结构管理里已有这个分卷，但还没有卷目标。补上目标、推进安排和卷末钩子，确认后即可作为正文参考。"
          }</p>
          <footer>
            <button class="ghost" type="button" data-inspiration-goal-add-volume="${escapeHtml(
              volume.id
            )}">添加卷目标</button>
          </footer>
        </article>`;
    })
    .join("");
  list.innerHTML = goalHtml + missingHtml;
}

async function saveInspirationProfile() {
  if (!state.currentProject || state.inspirationBusy) return;
  const payload = {
    premise: $("inspirationPremise").value.trim(),
    protagonist: $("inspirationProtagonist").value.trim(),
    core_conflict: $("inspirationCoreConflict").value.trim(),
    desired_direction: $("inspirationDesiredDirection").value.trim(),
  };
  setInspirationBusy("save");
  state.inspirationNotice = "";
  showInspirationNotice("");
  try {
    const profile = await request(
      `/api/projects/${state.currentProject.id}/inspiration/profile`,
      {
        method: "PUT",
        body: JSON.stringify(payload),
      }
    );
    if (!state.inspiration) return;
    state.inspiration.profile = profile;
    state.inspiration.stats.has_premise = Boolean((profile.premise || "").trim());
    state.inspiration.stats.premise_chars = Number(profile.premise_chars || 0);
    state.inspirationFormProjectId = state.currentProject.id;
    fillInspirationForm(profile);
    const message = payload.premise
      ? "总概要已保存。现在可以让 AI 审改概要，或推演各卷目标。"
      : "已保存其他设定。总概要为空时，AI 审改和卷目标推演会先提示填写总概要。";
    state.inspirationNotice = message;
    state.inspirationNoticeType = "success";
  } catch (error) {
    state.inspirationNotice = error.message || "保存总概要失败，请稍后重试。";
    state.inspirationNoticeType = "error";
  } finally {
    setInspirationBusy("");
    if (state.inspiration) renderInspiration();
    showInspirationNotice(state.inspirationNotice, state.inspirationNoticeType);
  }
}

async function generatePremiseReview() {
  if (!state.currentProject || state.inspirationBusy) return;
  const profile = state.inspiration?.profile;
  const savedPremise = (profile?.premise || "").trim();
  if (!savedPremise) {
    state.inspirationNotice = "请先填写并保存总概要，再进行概要审改。";
    state.inspirationNoticeType = "error";
    showInspirationNotice(state.inspirationNotice, "error");
    return;
  }
  const currentPremise = $("inspirationPremise").value.trim();
  if (state.inspirationDirty || currentPremise !== savedPremise) {
    state.inspirationNotice = "总概要已修改，请先点“保存总概要”，再让 AI 审改。";
    state.inspirationNoticeType = "error";
    showInspirationNotice(state.inspirationNotice, "error");
    return;
  }
  const instruction = $("inspirationReviewInstruction").value.trim();
  setInspirationBusy("review");
  state.inspirationNotice = "";
  showInspirationNotice("");
  try {
    const response = await request(
      `/api/projects/${state.currentProject.id}/inspiration/premise/review`,
      {
        method: "POST",
        body: JSON.stringify({ instruction: instruction || null }),
      }
    );
    if (!state.inspiration) return;
    state.inspiration.revisions = [
      response.revision,
      ...(state.inspiration.revisions || []).filter(
        (item) => item.id !== response.revision.id
      ),
    ].slice(0, 8);
    state.inspiration.stats.revision_count =
      Number(state.inspiration.stats.revision_count || 0) + 1;
    state.inspirationSelectedRevisionId = response.revision.id;
    state.inspirationNotice = "审改完成：已生成审改意见和修改稿，确认满意后再点“采用这份修改稿”。";
    state.inspirationNoticeType = "success";
  } catch (error) {
    state.inspirationNotice = error.message || "概要审改失败，请稍后重试。";
    state.inspirationNoticeType = "error";
  } finally {
    setInspirationBusy("");
    if (state.inspiration) renderInspiration();
    showInspirationNotice(state.inspirationNotice, state.inspirationNoticeType);
  }
}

async function adoptInspirationRevision(revisionId) {
  if (!state.currentProject || !revisionId || state.inspirationBusy) return;
  if (
    state.inspirationDirty &&
    !window.confirm("采用修改稿会覆盖当前总概要输入，确定继续吗？")
  ) {
    return;
  }
  setInspirationBusy("adoptRevision");
  state.inspirationNotice = "";
  showInspirationNotice("");
  try {
    const response = await request(
      `/api/projects/${state.currentProject.id}/inspiration/revisions/${revisionId}/adopt`,
      { method: "POST" }
    );
    if (!state.inspiration) return;
    state.inspiration.profile = response.profile;
    state.inspiration.stats.has_premise = true;
    state.inspiration.stats.premise_chars = Number(
      response.profile.premise_chars || 0
    );
    state.inspiration.revisions = (state.inspiration.revisions || []).map((item) =>
      item.id === response.revision.id ? response.revision : item
    );
    state.inspirationSelectedRevisionId = response.revision.id;
    state.inspirationFormProjectId = state.currentProject.id;
    fillInspirationForm(response.profile);
    state.inspirationNotice = "已采用修改稿，当前总概要已更新；可以继续调整或推演卷目标。";
    state.inspirationNoticeType = "success";
  } catch (error) {
    state.inspirationNotice = error.message || "采用修改稿失败，请稍后重试。";
    state.inspirationNoticeType = "error";
  } finally {
    setInspirationBusy("");
    if (state.inspiration) renderInspiration();
    showInspirationNotice(state.inspirationNotice, state.inspirationNoticeType);
  }
}

async function generateVolumeProposal() {
  if (!state.currentProject || state.inspirationBusy) return;
  const profile = state.inspiration?.profile;
  const savedPremise = (profile?.premise || "").trim();
  if (!savedPremise) {
    state.inspirationNotice = "请先填写并保存总概要，再让 AI 推演卷目标。";
    state.inspirationNoticeType = "error";
    showInspirationNotice(state.inspirationNotice, "error");
    return;
  }
  const currentPremise = $("inspirationPremise").value.trim();
  if (state.inspirationDirty || currentPremise !== savedPremise) {
    state.inspirationNotice = "总概要已修改，请先点“保存总概要”，再推演卷目标。";
    state.inspirationNoticeType = "error";
    showInspirationNotice(state.inspirationNotice, "error");
    return;
  }
  const count = Number($("inspirationVolumeCount").value || 3);
  if (!Number.isInteger(count) || count < 1 || count > 8) {
    state.inspirationNotice = "卷数请选择 1 到 8 卷之间的整数。";
    state.inspirationNoticeType = "error";
    showInspirationNotice(state.inspirationNotice, "error");
    return;
  }
  const instruction = $("inspirationVolumeInstruction").value.trim();
  setInspirationBusy("volume");
  state.inspirationNotice = "";
  showInspirationNotice("");
  try {
    const response = await request(
      `/api/projects/${state.currentProject.id}/inspiration/volume-goals/generate`,
      {
        method: "POST",
        body: JSON.stringify({
          instruction: instruction || null,
          volume_count: count,
        }),
      }
    );
    if (!state.inspiration) return;
    state.inspiration.proposal = response.proposal;
    state.inspiration.profile = response.profile;
    state.inspiration.stats.has_proposal = true;
    state.inspirationNotice = `已生成 ${response.proposal.items.length} 卷提案（尚未写入）；确认方向后点“采用并同步为分卷”。`;
    state.inspirationNoticeType = "success";
  } catch (error) {
    state.inspirationNotice = error.message || "推演卷目标失败，请稍后重试。";
    state.inspirationNoticeType = "error";
  } finally {
    setInspirationBusy("");
    if (state.inspiration) renderInspiration();
    showInspirationNotice(state.inspirationNotice, state.inspirationNoticeType);
  }
}

async function adoptVolumeProposal() {
  if (!state.currentProject || state.inspirationBusy) return;
  if (!state.inspiration?.proposal) return;
  setInspirationBusy("adoptProposal");
  state.inspirationNotice = "";
  showInspirationNotice("");
  try {
    const data = await request(
      `/api/projects/${state.currentProject.id}/inspiration/volume-goals/adopt`,
      { method: "POST" }
    );
    const selected = state.inspirationSelectedRevisionId;
    state.inspiration = data;
    const revisions = data.revisions || [];
    state.inspirationSelectedRevisionId = revisions.some(
      (item) => item.id === selected
    )
      ? selected
      : revisions[0]?.id || "";
    state.inspirationNotice = `已采用 ${data.volume_goals.length} 卷目标，并同步到结构管理；已确认目标会注入所属分卷章节的正文与审稿上下文。`;
    state.inspirationNoticeType = "success";
  } catch (error) {
    state.inspirationNotice = error.message || "采用卷目标提案失败，请稍后重试。";
    state.inspirationNoticeType = "error";
  } finally {
    setInspirationBusy("");
    if (state.inspiration) renderInspiration();
    showInspirationNotice(state.inspirationNotice, state.inspirationNoticeType);
  }
}

async function dismissVolumeProposal() {
  if (!state.currentProject || state.inspirationBusy) return;
  if (!state.inspiration?.proposal) return;
  setInspirationBusy("dismissProposal");
  state.inspirationNotice = "";
  showInspirationNotice("");
  try {
    const data = await request(
      `/api/projects/${state.currentProject.id}/inspiration/volume-goals/proposal`,
      { method: "DELETE" }
    );
    const selected = state.inspirationSelectedRevisionId;
    state.inspiration = data;
    const revisions = data.revisions || [];
    state.inspirationSelectedRevisionId = revisions.some(
      (item) => item.id === selected
    )
      ? selected
      : revisions[0]?.id || "";
    state.inspirationNotice = "已放弃这组卷目标提案，现有卷目标和分卷未改动。";
    state.inspirationNoticeType = "success";
  } catch (error) {
    state.inspirationNotice = error.message || "放弃提案失败，请稍后重试。";
    state.inspirationNoticeType = "error";
  } finally {
    setInspirationBusy("");
    if (state.inspiration) renderInspiration();
    showInspirationNotice(state.inspirationNotice, state.inspirationNoticeType);
  }
}

function openInspirationGoalModal(goalId = "", volumeId = "") {
  if (!state.currentProject) return;
  const data = state.inspiration;
  const goal = goalId
    ? (data?.volume_goals || []).find((item) => item.id === goalId)
    : null;
  const volume = volumeId
    ? (data?.volumes || []).find((item) => item.id === volumeId)
    : null;
  state.editingInspirationGoalId = goal ? goal.id : "";
  state.inspirationGoalVolumeId = volume ? volume.id : "";
  state.inspirationGoalSaving = false;
  $("inspirationGoalModalTitle").textContent = goal
    ? "编辑卷目标"
    : volume
      ? "为分卷添加卷目标"
      : "新增卷目标";
  const hint = $("inspirationGoalModalHint");
  if (goal) {
    hint.textContent = goal.volume_id
      ? `已关联结构管理中的分卷${goal.volume_title ? `《${goal.volume_title}》` : ""}。修改卷名只会更新规划卷名，不会改结构管理里的分卷名。`
      : "这是一个未关联分卷的独立卷目标，保存后可在卡片上继续修改。";
  } else if (volume) {
    hint.textContent = `将关联结构管理中的分卷《${volume.title}》。卷目标确认后，会注入这一卷章节的正文和审稿上下文。`;
  } else {
    hint.textContent = "新增的卷目标暂不关联分卷；需要关联时，可以到结构管理已有分卷的卡片上点“添加卷目标”。";
  }
  $("inspirationGoalTitleInput").value = goal ? goal.title || "" : volume ? volume.title || "" : "";
  $("inspirationGoalGoalInput").value = goal ? goal.goal || "" : "";
  $("inspirationGoalPlotInput").value = goal ? goal.plot_direction || "" : "";
  $("inspirationGoalProgressionInput").value = goal ? goal.progression || "" : "";
  $("inspirationGoalHookInput").value = goal ? goal.ending_hook || "" : "";
  $("inspirationGoalStatusSelect").value = goal ? goal.status || "draft" : "draft";
  $("inspirationGoalModalError").textContent = "";
  $("deleteInspirationGoalBtn").classList.toggle("hidden", !goal);
  $("inspirationGoalModal").classList.remove("hidden");
  updateInspirationButtons();
  setTimeout(() => $("inspirationGoalTitleInput")?.focus(), 0);
}

function closeInspirationGoalModal() {
  const modal = document.getElementById("inspirationGoalModal");
  if (modal) modal.classList.add("hidden");
  state.editingInspirationGoalId = "";
  state.inspirationGoalVolumeId = "";
  state.inspirationGoalSaving = false;
  const error = document.getElementById("inspirationGoalModalError");
  if (error) error.textContent = "";
}

async function saveInspirationGoal() {
  if (!state.currentProject || state.inspirationGoalSaving) return;
  const title = $("inspirationGoalTitleInput").value.trim();
  const errorEl = $("inspirationGoalModalError");
  if (!title) {
    errorEl.textContent = "请填写卷名。";
    return;
  }
  const payload = {
    title,
    goal: $("inspirationGoalGoalInput").value.trim(),
    plot_direction: $("inspirationGoalPlotInput").value.trim(),
    progression: $("inspirationGoalProgressionInput").value.trim(),
    ending_hook: $("inspirationGoalHookInput").value.trim(),
    status: $("inspirationGoalStatusSelect").value || "draft",
  };
  state.inspirationGoalSaving = true;
  errorEl.textContent = "";
  updateInspirationButtons();
  try {
    if (state.editingInspirationGoalId) {
      await request(
        `/api/projects/${state.currentProject.id}/inspiration/volume-goals/${state.editingInspirationGoalId}`,
        { method: "PATCH", body: JSON.stringify(payload) }
      );
    } else {
      await request(
        `/api/projects/${state.currentProject.id}/inspiration/volume-goals`,
        {
          method: "POST",
          body: JSON.stringify({
            ...payload,
            volume_id: state.inspirationGoalVolumeId || null,
          }),
        }
      );
    }
    const message =
      payload.status === "confirmed"
        ? "卷目标已保存并确认，会注入所属分卷章节的正文与审稿上下文。"
        : "卷目标已保存为草稿；改为“已确认”后才会注入正文上下文。";
    closeInspirationGoalModal();
    state.inspirationNotice = message;
    state.inspirationNoticeType = "success";
    await loadInspiration({ keepNotice: true });
  } catch (error) {
    errorEl.textContent = error.message || "保存卷目标失败，请稍后重试。";
  } finally {
    state.inspirationGoalSaving = false;
    updateInspirationButtons();
  }
}

async function deleteInspirationGoal() {
  if (!state.currentProject || !state.editingInspirationGoalId) return;
  if (!window.confirm("确定删除这个卷目标吗？结构管理里的分卷和章节不会被删除。")) {
    return;
  }
  const goalId = state.editingInspirationGoalId;
  state.inspirationGoalSaving = true;
  const errorEl = $("inspirationGoalModalError");
  errorEl.textContent = "";
  updateInspirationButtons();
  try {
    await request(
      `/api/projects/${state.currentProject.id}/inspiration/volume-goals/${goalId}`,
      { method: "DELETE" }
    );
    closeInspirationGoalModal();
    state.inspirationNotice = "卷目标已删除，结构管理里的分卷和章节保持不变。";
    state.inspirationNoticeType = "success";
    await loadInspiration({ keepNotice: true });
  } catch (error) {
    errorEl.textContent = error.message || "删除卷目标失败，请稍后重试。";
  } finally {
    state.inspirationGoalSaving = false;
    updateInspirationButtons();
  }
}

async function toggleInspirationGoalStatus(goalId) {
  if (!state.currentProject || state.inspirationBusy) return;
  const goal = (state.inspiration?.volume_goals || []).find(
    (item) => item.id === goalId
  );
  if (!goal) return;
  const nextStatus = goal.status === "confirmed" ? "draft" : "confirmed";
  setInspirationBusy("toggleGoal");
  state.inspirationNotice = "";
  showInspirationNotice("");
  try {
    await request(
      `/api/projects/${state.currentProject.id}/inspiration/volume-goals/${goalId}`,
      { method: "PATCH", body: JSON.stringify({ status: nextStatus }) }
    );
    state.inspirationNotice =
      nextStatus === "confirmed"
        ? "已确认卷目标，会注入所属分卷章节的正文与审稿上下文。"
        : "已改为草稿，暂不注入正文上下文。";
    state.inspirationNoticeType = "success";
    await loadInspiration({ keepNotice: true });
  } catch (error) {
    state.inspirationNotice = error.message || "更新卷目标状态失败，请稍后重试。";
    state.inspirationNoticeType = "error";
    showInspirationNotice(state.inspirationNotice, "error");
  } finally {
    setInspirationBusy("");
  }
}

function handleInspirationContentClick(event) {
  const adoptRevision = event.target.closest("[data-inspiration-adopt-revision]");
  if (adoptRevision) {
    void adoptInspirationRevision(adoptRevision.dataset.inspirationAdoptRevision);
    return;
  }
  const revisionItem = event.target.closest("[data-inspiration-revision-id]");
  if (revisionItem) {
    state.inspirationSelectedRevisionId =
      revisionItem.dataset.inspirationRevisionId || "";
    renderInspirationReviewResult();
    renderInspirationRevisionHistory();
    updateInspirationButtons();
    return;
  }
  const adoptProposal = event.target.closest("[data-inspiration-adopt-proposal]");
  if (adoptProposal) {
    void adoptVolumeProposal();
    return;
  }
  const dismissProposal = event.target.closest("[data-inspiration-dismiss-proposal]");
  if (dismissProposal) {
    void dismissVolumeProposal();
    return;
  }
  const editGoal = event.target.closest("[data-inspiration-goal-edit]");
  if (editGoal) {
    openInspirationGoalModal(editGoal.dataset.inspirationGoalEdit, "");
    return;
  }
  const toggleGoal = event.target.closest("[data-inspiration-goal-toggle]");
  if (toggleGoal) {
    void toggleInspirationGoalStatus(toggleGoal.dataset.inspirationGoalToggle);
    return;
  }
  const addVolumeGoal = event.target.closest("[data-inspiration-goal-add-volume]");
  if (addVolumeGoal) {
    openInspirationGoalModal("", addVolumeGoal.dataset.inspirationGoalAddVolume);
    return;
  }
  if (event.target.closest("[data-inspiration-goal-new]")) {
    openInspirationGoalModal();
    return;
  }
  if (event.target.closest("[data-inspiration-go-start]")) {
    void switchProjectTab("writing");
  }
}

/* ---------- 写作统计 / 每日字数目标 ---------- */

function showWritingStatsNotice(message, type = "success") {
  const notice = $("writingStatsNotice");
  if (!notice) return;
  if (!message) {
    notice.textContent = "";
    notice.classList.add("hidden");
    notice.classList.remove("error");
    return;
  }
  notice.textContent = message;
  notice.classList.remove("hidden");
  notice.classList.toggle("error", type === "error");
}

function updateWritingStatsRangeUI() {
  const current = Number(state.writingStatsDays) === 7 ? 7 : 30;
  document.querySelectorAll("[data-writing-range]").forEach((button) => {
    button.classList.toggle("active", Number(button.dataset.writingRange) === current);
  });
}

function updateWritingGoalPresetState() {
  const input = $("writingGoalInput");
  if (!input) return;
  const raw = input.value.trim();
  document.querySelectorAll("[data-writing-goal-preset]").forEach((button) => {
    button.classList.toggle(
      "active",
      raw !== "" && button.dataset.writingGoalPreset === String(Number(raw))
    );
  });
}

async function loadWritingStats(options = {}) {
  if (!state.currentProject) return;
  const projectId = state.currentProject.id;
  const days = Number(state.writingStatsDays) === 7 ? 7 : 30;
  state.writingStatsRequestToken = (state.writingStatsRequestToken || 0) + 1;
  const token = state.writingStatsRequestToken;
  const hasData = Boolean(state.writingStats && state.writingStats.project_id === projectId);

  if (options.notice !== undefined) {
    state.writingStatsNotice = options.notice || "";
    state.writingStatsNoticeType = options.noticeType || "success";
  } else if (!options.keepNotice) {
    state.writingStatsNotice = "";
    state.writingStatsNoticeType = "success";
  }
  showWritingStatsNotice(
    state.writingStatsNotice,
    state.writingStatsNoticeType || "success"
  );

  if (!hasData) {
    $("writingStatsLoading").classList.remove("hidden");
    $("writingStatsContent").classList.add("hidden");
    $("writingStatsCards").innerHTML = "";
  }
  try {
    const data = await request(`/api/projects/${projectId}/writing-stats?days=${days}`);
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    if (Number(state.writingStatsDays) !== days) return;
    if (state.writingStatsRequestToken !== token) return;
    state.writingStats = data;
    $("writingStatsLoading").classList.add("hidden");
    renderWritingStats();
  } catch (error) {
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    if (state.writingStatsRequestToken !== token) return;
    $("writingStatsLoading").classList.add("hidden");
    if (!state.writingStats) $("writingStatsContent").classList.add("hidden");
    state.writingStatsNotice = error.message || "写作统计加载失败，请稍后重试。";
    state.writingStatsNoticeType = "error";
    showWritingStatsNotice(state.writingStatsNotice, "error");
  }
}

function setWritingStatsRange(days) {
  const next = Number(days) === 7 ? 7 : 30;
  if (state.writingStatsDays === next) return;
  state.writingStatsDays = next;
  updateWritingStatsRangeUI();
  void loadWritingStats();
}

function renderWritingStats() {
  const data = state.writingStats;
  if (!data) return;
  const goal = Number(data.daily_word_goal || 2000);
  const todayWords = Number(data.today_words || 0);
  const goalMet = Boolean(data.goal_met_today);
  $("writingStatsSummaryText").textContent = goalMet
    ? `今天已写 ${formatStatNumber(todayWords)} 字 / 每日目标 ${formatStatNumber(goal)} 字，已达标。按每次保存/生成正文相对上一版的字数增量统计，删减不计负，稿件导入不计入。`
    : `今天已写 ${formatStatNumber(todayWords)} 字 / 每日目标 ${formatStatNumber(goal)} 字，还差 ${formatStatNumber(data.remaining_today || 0)} 字。按每次保存/生成正文相对上一版的字数增量统计，删减不计负，稿件导入不计入。`;
  updateWritingStatsRangeUI();
  renderWritingStatsCards(data);
  renderWritingGoal(data);
  renderWritingChart(data);
  renderWritingDays(data);
  $("writingStatsLoading").classList.add("hidden");
  $("writingStatsContent").classList.remove("hidden");
}

function renderWritingStatsCards(data) {
  const goal = Number(data.daily_word_goal || 2000);
  const todayWords = Number(data.today_words || 0);
  const remaining = Number(data.remaining_today || 0);
  const progress = Math.max(0, Math.min(100, Number(data.progress_percent || 0)));
  const goalMet = Boolean(data.goal_met_today);
  const excess = Math.max(0, todayWords - goal);
  const streakDays = Number(data.streak_days || 0);
  const rangeDays = Number(data.range_days || state.writingStatsDays || 30);
  let streakHint = `今天写满 ${formatStatNumber(goal)} 字就能开启连续达标`;
  if (goalMet) {
    streakHint = `今天已达标，连续第 ${streakDays} 天`;
  } else if (streakDays > 0) {
    streakHint = `昨天达标；今天还差 ${formatStatNumber(remaining)} 字就能续上`;
  }
  const cards = [
    {
      className: goalMet ? "met" : "",
      label: "今日码字",
      value: formatStatNumber(todayWords),
      unit: "字",
      hint: goalMet
        ? excess > 0
          ? `已达标 · 超过目标 ${formatStatNumber(excess)} 字`
          : "已达标 · 刚好完成今日目标"
        : `目标 ${formatStatNumber(goal)} 字 · 还差 ${formatStatNumber(remaining)} 字`,
      progress,
    },
    {
      className: streakDays > 0 ? "met" : "",
      label: "连续达标",
      value: formatStatNumber(streakDays),
      unit: "天",
      hint: streakHint,
    },
    {
      className: "",
      label: `近 ${rangeDays} 天累计`,
      value: formatStatNumber(data.range_total_words || 0),
      unit: "字",
      hint: `日均 ${formatStatNumber(data.range_average_words || 0)} 字 · 达标 ${data.range_met_days || 0} 天`,
    },
    {
      className: "",
      label: "写作天数",
      value: `${data.range_active_days || 0} / ${rangeDays}`,
      unit: "天",
      hint: `保存/生成 ${formatStatNumber(data.range_versions || 0)} 个版本 · 涉及 ${data.range_chapters || 0} 章 · 连续写作 ${data.writing_streak_days || 0} 天`,
    },
  ];
  $("writingStatsCards").innerHTML = cards
    .map(
      (card) => `
      <div class="writing-stat-card ${card.className}">
        <span class="writing-stat-label">${escapeHtml(card.label)}</span>
        <div class="writing-stat-value-row">
          <strong>${escapeHtml(card.value)}</strong><span>${escapeHtml(card.unit)}</span>
        </div>
        ${
          typeof card.progress === "number"
            ? `<div class="writing-progress-track"><span style="width:${card.progress}%"></span></div>`
            : ""
        }
        <span class="writing-stat-hint">${escapeHtml(card.hint)}</span>
      </div>`
    )
    .join("");
}

function renderWritingGoal(data) {
  const goal = Number(data.daily_word_goal || 2000);
  const input = $("writingGoalInput");
  if (input && (document.activeElement !== input || !input.value.trim())) {
    input.value = String(goal);
  }
  $("writingGoalHint").textContent = data.goal_customized
    ? `当前自定义目标：每天 ${formatStatNumber(goal)} 字。可以随时改成更轻或更有挑战的节奏。`
    : `当前使用默认目标：每天 ${formatStatNumber(goal)} 字。保存后按你的目标计算今日进度和连续达标天数。`;
  updateWritingGoalPresetState();
}

function renderWritingChart(data) {
  const days = data.days || [];
  const goal = Number(data.daily_word_goal || 2000);
  const rangeDays = Number(data.range_days || days.length || 30);
  const total = Number(data.range_total_words || 0);
  const activeDays = Number(data.range_active_days || 0);
  const maxDayWords = days.reduce((max, day) => Math.max(max, Number(day.words || 0)), 0);
  $("writingChartSubtitle").textContent =
    total > 0
      ? `近 ${rangeDays} 天累计 ${formatStatNumber(total)} 字，有 ${activeDays} 天动笔，最高一天 ${formatStatNumber(maxDayWords)} 字。`
      : `近 ${rangeDays} 天还没有码字记录。`;

  if (!days.some((day) => Number(day.words || 0) > 0)) {
    $("writingChart").innerHTML = `
      <div class="writing-chart-empty">
        <strong>还没有每日写作记录</strong>
        <p class="hint">写完并保存第一章，或者用 AI 生成一次正文，这里就会按天统计字数、达标情况和趋势。</p>
        <button class="ghost" type="button" data-writing-go-start>去章节写作</button>
      </div>`;
    return;
  }

  const maxWords = Math.max(goal, maxDayWords);
  const scaleMax = Math.max(100, goal * 1.2, maxWords * 1.1);
  const goalPercent = Math.max(0, Math.min(94, (goal / scaleMax) * 100));
  const dense = rangeDays > 14;
  const bars = days
    .map((day) => {
      const words = Number(day.words || 0);
      const height = words > 0 ? Math.max(2.5, Math.min(100, (words / scaleMax) * 100)) : 0;
      const barClass = words <= 0 ? "zero" : day.goal_met ? "met" : "partial";
      const tip =
        `${day.date} ${day.weekday || ""}${day.is_today ? "（今天）" : ""}：${formatStatNumber(words)} 字` +
        (words <= 0
          ? " · 没写"
          : day.goal_met
            ? " · 已达标"
            : ` · 未达标（差 ${formatStatNumber(Math.max(0, goal - words))} 字）`);
      return `<div class="writing-bar-col${day.is_today ? " today" : ""}" title="${escapeHtml(tip)}" data-writing-bar-date="${escapeHtml(day.date)}">
        <span class="writing-bar ${barClass}" style="height:${height.toFixed(2)}%"></span>
      </div>`;
    })
    .join("");

  const labelIndexes = new Set();
  const labelStep = dense ? 5 : 1;
  for (let index = 0; index < days.length; index += labelStep) labelIndexes.add(index);
  if (days.length) labelIndexes.add(days.length - 1);
  const axisLabels = days
    .map((day, index) => {
      if (!labelIndexes.has(index)) return "";
      const dateObj = new Date(`${day.date}T00:00:00`);
      const label = day.is_today
        ? "今天"
        : Number.isNaN(dateObj.getTime())
          ? day.date
          : `${dateObj.getMonth() + 1}/${dateObj.getDate()}`;
      const left = ((index + 0.5) / days.length) * 100;
      const edge =
        index === 0 ? "edge-start" : index === days.length - 1 ? "edge-end" : "";
      return `<span class="${edge}" style="left:${left.toFixed(2)}%">${escapeHtml(label)}</span>`;
    })
    .join("");

  $("writingChart").innerHTML = `
    <div class="writing-chart-plot">
      <div class="writing-chart-grid" aria-hidden="true">
        <span class="at-zero" style="bottom:0%"></span>
        <span style="bottom:25%"></span>
        <span style="bottom:50%"></span>
        <span style="bottom:75%"></span>
        <span style="bottom:100%"></span>
      </div>
      <div class="writing-chart-target" style="bottom:${goalPercent.toFixed(2)}%"><span>目标 ${escapeHtml(formatStatNumber(goal))}</span></div>
      <div class="writing-chart-bars${dense ? " dense" : ""}">${bars}</div>
    </div>
    <div class="writing-chart-axis">${axisLabels}</div>`;
}

function renderWritingDays(data) {
  const days = data.days || [];
  const goal = Number(data.daily_word_goal || 2000);
  const rangeDays = Number(data.range_days || 30);
  const activeDays = days.filter((day) => Number(day.words || 0) > 0).length;
  $("writingDaysSubtitle").textContent =
    activeDays > 0
      ? `近 ${rangeDays} 天有 ${activeDays} 天动笔；只列出今天和有记录的日子，完整趋势看上方柱状图。`
      : `近 ${rangeDays} 天还没有每日记录。`;
  const visibleDays = days
    .filter((day) => day.is_today || Number(day.words || 0) > 0)
    .slice()
    .reverse();
  if (!visibleDays.length) {
    $("writingDaysList").innerHTML =
      '<div class="writing-days-empty">今天还没有码字记录。写作并保存正文后，这里会列出每日字数、达标情况和保存版本数。</div>';
    return;
  }
  const maxRows = 14;
  const shown = visibleDays.slice(0, maxRows);
  const rows = shown
    .map((day) => {
      const words = Number(day.words || 0);
      const goalMet = Boolean(day.goal_met) && words > 0;
      const progress = Math.max(
        0,
        Math.min(100, goal > 0 ? Math.round((words / goal) * 100) : 0)
      );
      let statusText = day.is_today ? "今天还没动笔" : "没写";
      let statusClass = "";
      if (goalMet) {
        statusText = "已达标";
        statusClass = "met";
      } else if (words > 0) {
        statusText = `还差 ${formatStatNumber(Math.max(0, goal - words))} 字`;
        statusClass = "miss";
      }
      const dateObj = new Date(`${day.date}T00:00:00`);
      const dateLabel = Number.isNaN(dateObj.getTime())
        ? day.date
        : `${dateObj.getMonth() + 1}/${dateObj.getDate()}`;
      const meta =
        words > 0
          ? `${day.versions || 0} 次保存 · ${day.chapters || 0} 章`
          : "暂无版本";
      return `<div class="writing-day-row${day.is_today ? " today" : ""}" data-writing-day-row="${escapeHtml(day.date)}">
        <div class="writing-day-date"><strong>${escapeHtml(dateLabel)}</strong><span>${escapeHtml(day.weekday || "")}${day.is_today ? " · 今天" : ""}</span></div>
        <div class="writing-day-words"><strong>${escapeHtml(formatStatNumber(words))}</strong><span>字</span></div>
        <div class="writing-day-progress">
          <span class="writing-day-bar${goalMet ? " met" : ""}"><span style="width:${progress}%"></span></span>
          <span class="writing-day-status ${statusClass}">${escapeHtml(statusText)}</span>
        </div>
        <div class="writing-day-meta">${escapeHtml(meta)}</div>
      </div>`;
    })
    .join("");
  const extraHint =
    visibleDays.length > maxRows
      ? `<div class="writing-days-empty">还有 ${visibleDays.length - maxRows} 天有记录，完整趋势请看上方柱状图。</div>`
      : "";
  $("writingDaysList").innerHTML = rows + extraHint;
}

async function saveWritingGoal(event) {
  if (event) event.preventDefault();
  if (!state.currentProject || state.writingGoalSaving) return;
  const projectId = state.currentProject.id;
  const raw = $("writingGoalInput").value.trim();
  const goal = Number(raw);
  if (!raw || !Number.isInteger(goal) || goal < 100 || goal > 100000) {
    state.writingStatsNotice = "每日目标请输入 100 到 100000 之间的整数。";
    state.writingStatsNoticeType = "error";
    showWritingStatsNotice(state.writingStatsNotice, "error");
    $("writingGoalInput").focus();
    return;
  }
  state.writingGoalSaving = true;
  const button = $("saveWritingGoalBtn");
  button.disabled = true;
  button.textContent = "保存中…";
  try {
    await request(`/api/projects/${projectId}/writing-goal`, {
      method: "PUT",
      body: JSON.stringify({ daily_word_goal: goal }),
    });
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    await loadWritingStats({
      notice: `每日目标已保存为 ${formatStatNumber(goal)} 字。`,
      noticeType: "success",
    });
  } catch (error) {
    if (!state.currentProject || state.currentProject.id !== projectId) return;
    state.writingStatsNotice = error.message || "每日目标保存失败，请稍后重试。";
    state.writingStatsNoticeType = "error";
    showWritingStatsNotice(state.writingStatsNotice, "error");
  } finally {
    state.writingGoalSaving = false;
    button.disabled = false;
    button.textContent = "保存目标";
  }
}

$("projectForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const project = await request("/api/projects", {
      method: "POST",
      body: JSON.stringify({
        title: $("projectTitle").value.trim(),
        genre: $("projectGenre").value.trim() || null,
        logline: $("projectLogline").value.trim() || null,
      }),
    });
    $("projectForm").reset();
    await loadProjects();
    await selectProject(project.id);
  } catch (error) {
    window.alert(error.message);
  }
});

$("refreshProjects").addEventListener("click", loadProjects);
$("editProjectBtn").addEventListener("click", openProjectEditModal);
$("closeProjectEditBtn").addEventListener("click", closeProjectEditModal);
$("cancelProjectEditBtn").addEventListener("click", closeProjectEditModal);
$("saveProjectEditBtn").addEventListener("click", saveProjectEdit);
$("projectEditModal").addEventListener("click", (event) => {
  if (event.target === $("projectEditModal")) closeProjectEditModal();
});
$("projectFactsBtn").addEventListener("click", openProjectFactsModal);
$("closeProjectFactsBtn").addEventListener("click", closeProjectFactsModal);
$("refreshProjectFactsBtn").addEventListener("click", loadProjectFacts);
$("exportProjectFactsBtn").addEventListener("click", downloadFactLedger);
$("projectFactsStatusFilter").addEventListener("change", loadProjectFacts);
$("projectFactsTypeFilter").addEventListener("change", renderProjectFacts);
$("projectFactsSearchInput").addEventListener("input", renderProjectFacts);
$("projectFactsList").addEventListener("click", handleProjectFactsClick);
$("projectKnowledgeBtn").addEventListener("click", openProjectKnowledgeModal);
$("closeProjectKnowledgeBtn").addEventListener("click", closeProjectKnowledgeModal);
$("refreshKnowledgeBtn").addEventListener("click", loadProjectKnowledge);
$("addKnowledgeBtn").addEventListener("click", addProjectKnowledge);
$("knowledgeProposedList").addEventListener("click", handleKnowledgeClick);
$("projectKnowledgeModal").addEventListener("click", (event) => {
  if (event.target === $("projectKnowledgeModal")) closeProjectKnowledgeModal();
});
$("openLedgerGcFromFactsBtn").addEventListener("click", openLedgerGcModal);
$("projectFactsModal").addEventListener("click", (event) => {
  if (event.target === $("projectFactsModal")) closeProjectFactsModal();
});
$("promptManagerBtn").addEventListener("click", openPromptManagerModal);
$("closePromptManagerBtn").addEventListener("click", closePromptManagerModal);
$("promptManagerModal").addEventListener("click", (event) => {
  if (event.target === $("promptManagerModal")) closePromptManagerModal();
});
$("promptGroupFilter").addEventListener("change", () => renderPromptManager({ syncEditor: false }));
$("promptStatusFilter").addEventListener("change", () => renderPromptManager({ syncEditor: false }));
$("promptSearchInput").addEventListener("input", () => renderPromptManager({ syncEditor: false }));
$("promptList").addEventListener("click", (event) => {
  const button = event.target.closest("[data-prompt-id]");
  if (!button) return;
  state.promptManager.selectedId = button.dataset.promptId;
  state.promptManager.dirty = false;
  state.promptManager.lastError = "";
  state.promptManager.notice = "";
  renderPromptManager({ syncEditor: true });
});
$("promptEditorInput").addEventListener("input", () => {
  state.promptManager.dirty = true;
  state.promptManager.lastError = "";
  renderPromptManager({ syncEditor: false });
});
$("promptEnabledToggle").addEventListener("change", () => {
  // 先把开关草稿写入当前项，再重渲染，避免 renderPromptManager 用旧的 item.enabled 把开关拨回去。
  const item = currentPromptItem();
  if (item) item.enabled = $("promptEnabledToggle").checked;
  state.promptManager.dirty = true;
  renderPromptManager({ syncEditor: false });
});
$("promptSaveBtn").addEventListener("click", savePromptOverride);
$("promptResetOneBtn").addEventListener("click", () => resetPromptOverride(true));
$("promptResetAllBtn").addEventListener("click", () => resetPromptOverride(false));
$("generationSettingsBtn").addEventListener("click", openGenerationSettingsModal);
$("closeGenerationSettingsBtn").addEventListener("click", closeGenerationSettingsModal);
$("generationSettingsModal").addEventListener("click", (event) => {
  if (event.target === $("generationSettingsModal")) closeGenerationSettingsModal();
});
$("saveGenerationSettingsBtn").addEventListener("click", saveGenerationSettings);
$("resetGenerationSettingsBtn").addEventListener("click", resetGenerationSettings);
$("addOverrideBtn").addEventListener("click", () => {
  state.generationSettings.overrides.push({ scope: "provider", match: "", key: "max_output_tokens", value: "" });
  renderOverrideRows();
});
$("overrideList").addEventListener("input", (event) => {
  const row = event.target.closest("[data-override-index]");
  if (!row) return;
  const index = Number(row.dataset.overrideIndex);
  const field = event.target.dataset.overrideField;
  const target = state.generationSettings.overrides[index];
  if (!target || !field) return;
  target[field] = event.target.value;
  if (field === "scope") renderOverrideRows();
});
$("overrideList").addEventListener("change", (event) => {
  const row = event.target.closest("[data-override-index]");
  if (!row) return;
  const index = Number(row.dataset.overrideIndex);
  const field = event.target.dataset.overrideField;
  const target = state.generationSettings.overrides[index];
  if (!target || !field) return;
  target[field] = event.target.value;
  if (field === "scope" || field === "key") renderOverrideRows();
});
$("overrideList").addEventListener("click", (event) => {
  const button = event.target.closest("[data-remove-override]");
  if (!button) return;
  const index = Number(button.dataset.removeOverride);
  state.generationSettings.overrides.splice(index, 1);
  renderOverrideRows();
});
$("ledgerGcBtn").addEventListener("click", openLedgerGcModal);
$("closeLedgerGcBtn").addEventListener("click", closeLedgerGcModal);
$("ledgerGcModal").addEventListener("click", (event) => {
  if (event.target === $("ledgerGcModal")) closeLedgerGcModal();
});
$("previewLedgerGcBtn").addEventListener("click", loadLedgerGcPreview);
$("ledgerGcStaleGapInput").addEventListener("change", () => {
  state.ledgerGc.selected = [];
  void loadLedgerGcPreview();
});
$("selectAllLedgerGcBtn").addEventListener("click", () => {
  const preview = state.ledgerGc.preview;
  if (!preview) return;
  state.ledgerGc.selected = LEDGER_GC_DEFS
    .map((def) => def.action)
    .filter((action) => (preview.candidates?.[action]?.count || 0) > 0);
  renderLedgerGc();
});
$("ledgerGcCandidates").addEventListener("change", (event) => {
  const checkbox = event.target.closest("input[data-gc-action]");
  if (!checkbox) return;
  const action = checkbox.dataset.gcAction;
  const selected = new Set(state.ledgerGc.selected);
  if (checkbox.checked) selected.add(action);
  else selected.delete(action);
  state.ledgerGc.selected = LEDGER_GC_DEFS.map((def) => def.action).filter((item) => selected.has(item));
  renderLedgerGc();
});
$("applyLedgerGcBtn").addEventListener("click", applyLedgerGc);
$("blueprintFunctionTypeSelect").addEventListener("change", handleBlueprintFunctionTypeChange);
$("projectJobsBtn").addEventListener("click", openProjectJobsModal);
$("closeProjectJobsBtn").addEventListener("click", closeProjectJobsModal);
$("refreshProjectJobsBtn").addEventListener("click", loadProjectJobs);
$("projectJobsStatusFilter").addEventListener("change", renderProjectJobs);
$("projectJobsTypeFilter").addEventListener("change", renderProjectJobs);
$("projectJobsList").addEventListener("click", handleProjectJobsClick);
$("projectJobsModal").addEventListener("click", (event) => {
  if (event.target === $("projectJobsModal")) closeProjectJobsModal();
});
$("modelTracesBtn").addEventListener("click", openModelTracesModal);
$("closeModelTracesBtn").addEventListener("click", closeModelTracesModal);
$("refreshModelTracesBtn").addEventListener("click", loadModelTraces);
$("modelTracesStatusFilter").addEventListener("change", loadModelTraces);
$("modelTracesModal").addEventListener("click", (event) => {
  if (event.target === $("modelTracesModal")) closeModelTracesModal();
});
$("importBackupBtn").addEventListener("click", triggerBackupImport);
$("importBackupInput").addEventListener("change", handleBackupImport);
$("exportJsonBtn").addEventListener("click", () => downloadProjectExport("json"));
$("exportMarkdownBtn").addEventListener("click", () => downloadProjectExport("markdown"));
$("exportReverseAnalysisBtn").addEventListener("click", downloadReverseAnalysisExport);
$("generateReverseAnalysisBtn").addEventListener("click", openReverseAnalysisModal);
$("regenerateReverseAnalysisBtn").addEventListener("click", generateReverseAnalysis);
$("closeReverseAnalysisBtn").addEventListener("click", closeReverseAnalysisModal);
$("downloadReverseAnalysisReportBtn").addEventListener("click", downloadCurrentReverseAnalysisReport);
$("renameReverseAnalysisReportBtn").addEventListener("click", renameCurrentReverseAnalysisReport);
$("deleteReverseAnalysisReportBtn").addEventListener("click", deleteCurrentReverseAnalysisReport);
$("reverseAnalysisHistorySelect").addEventListener("change", async (event) => {
  if (!event.target.value) return;
  try {
    await loadReverseAnalysisReport(event.target.value);
  } catch (error) {
    window.alert(error.message || "报告加载失败。");
  }
});
$("reverseAnalysisPrevBtn").addEventListener("click", () => {
  void changeReverseAnalysisPage(-1);
});
$("reverseAnalysisNextBtn").addEventListener("click", () => {
  void changeReverseAnalysisPage(1);
});
$("reverseAnalysisSearchBtn").addEventListener("click", () => {
  void searchReverseAnalysisReports(false);
});
$("reverseAnalysisSearchInput").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    void searchReverseAnalysisReports(false);
  }
});
$("reverseAnalysisClearSearchBtn").addEventListener("click", () => {
  void searchReverseAnalysisReports(true);
});
$("compareReverseAnalysisBtn").addEventListener("click", () => {
  void compareReverseAnalysisReports();
});
$("closeReverseAnalysisCompareBtn").addEventListener("click", closeReverseAnalysisCompare);
$("cancelReverseAnalysisJobBtn").addEventListener("click", () => {
  void cancelReverseAnalysisJob();
});
$("reverseAnalysisModal").addEventListener("click", (event) => {
  if (event.target === $("reverseAnalysisModal")) closeReverseAnalysisModal();
});
$("chapterForm").addEventListener("submit", createChapter);
$("importManuscriptBtn").addEventListener("click", triggerManuscriptImport);
$("importManuscriptInput").addEventListener("change", handleManuscriptSelected);
$("confirmManuscriptImportBtn").addEventListener("click", confirmManuscriptImport);
$("cancelManuscriptImportBtn").addEventListener("click", cancelManuscriptImport);
$("contentSearchForm").addEventListener("submit", searchProjectContent);
$("contentSearchSemantic").addEventListener("change", updateContentSearchModeUI);
$("toggleRecapBtn").addEventListener("click", toggleRecapPanel);
$("saveRecapBtn").addEventListener("click", saveChapterRecap);
$("generateRecapBtn").addEventListener("click", generateChapterRecap);
$("batchRecapBtn").addEventListener("click", batchGenerateRecaps);
$("retryBatchRecapBtn").addEventListener("click", batchGenerateRecaps);
$("chapterRecapInput").addEventListener("input", () => {
  if (!state.recapSaving) state.recapDirty = true;
});
$("saveChapter").addEventListener("click", saveCurrentChapter);
$("toggleChapterLockBtn").addEventListener("click", toggleChapterLock);
$("toggleVersionsBtn").addEventListener("click", toggleVersionHistoryPanel);
$("exportChapterBtn").addEventListener("click", downloadCurrentChapterMarkdown);
$("versionHistoryList").addEventListener("click", (event) => {
  const previewButton = event.target.closest("[data-preview-version-id]");
  if (previewButton && !previewButton.disabled) {
    void toggleVersionPreview(previewButton);
    return;
  }

  const restoreButton = event.target.closest("[data-restore-version-id]");
  if (!restoreButton || restoreButton.disabled) return;
  void restoreChapterVersion(
    restoreButton.dataset.restoreVersionId,
    restoreButton.dataset.restoreVersionNo
  );
});
$("versionCompareLeft").addEventListener("change", handleVersionCompareSelectionChange);
$("versionCompareRight").addEventListener("change", handleVersionCompareSelectionChange);
$("swapVersionCompareBtn").addEventListener("click", () => {
  void swapVersionCompare();
});
$("compareVersionsBtn").addEventListener("click", () => {
  void compareChapterVersions();
});
$("versionCompareView").addEventListener("click", handleVersionCompareViewClick);
$("versionCompareModeUnified").addEventListener("click", (event) => handleVersionCompareModeClick(event));
$("versionCompareModeSide").addEventListener("click", (event) => handleVersionCompareModeClick(event));
$("chapterEditor").addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
    event.preventDefault();
    void saveCurrentChapter();
  }
});
$("generateDraftBtn").addEventListener("click", generateDraft);
document.querySelectorAll(".stop-generation-btn").forEach((button) => {
  button.addEventListener("click", stopActiveGeneration);
});
$("reviewDraftBtn").addEventListener("click", runReview);
$("reviewHistorySelect").addEventListener("change", (event) => {
  const review = state.reviews.find((item) => item.id === event.target.value);
  if (!review) return;
  state.selectedReviewId = review.id;
  state.review = review;
  renderReview();
});
$("autoFixRounds").addEventListener("change", updateReviewButtons);
$("reviewConfigBtn").addEventListener("click", toggleReviewConfig);
$("saveReviewConfigBtn").addEventListener("click", saveReviewConfig);
$("applyReviewTemplateBtn").addEventListener("click", applyReviewTemplate);
$("reviewFocusCategories").addEventListener("change", markReviewConfigCustom);
$("reviewIgnoredCategories").addEventListener("change", markReviewConfigCustom);
$("reviewExtraInstruction").addEventListener("input", markReviewConfigCustom);
$("reviewSeverityGrid").addEventListener("change", markReviewConfigCustom);
$("cancelReviewConfigBtn").addEventListener("click", toggleReviewConfig);
$("fixDraftBtn").addEventListener("click", fixDraft);
$("autoFixDraftBtn").addEventListener("click", runAutoFixLoop);
$("extractFactsBtn").addEventListener("click", extractFacts);
$("exportFactsBtn").addEventListener("click", downloadFactLedger);
$("batchExtractFactsBtn").addEventListener("click", batchExtractFacts);
$("retryFactBatchBtn").addEventListener("click", retryFailedFactBatch);
$("addFactBtn").addEventListener("click", () => openManualFactForm());
$("manualFactForm").addEventListener("submit", submitManualFactForm);
$("cancelManualFactBtn").addEventListener("click", closeManualFactForm);
$("continuityOverviewBtn").addEventListener("click", toggleContinuityOverview);
$("generateBlueprintBtn").addEventListener("click", generateBlueprint);
$("retryBlueprintJobBtn").addEventListener("click", retryBlueprintJob);
$("cancelBlueprintJobBtn").addEventListener("click", cancelBlueprintJob);
$("jobHistoryBtn").addEventListener("click", toggleJobHistory);
$("jobHistoryPanel").addEventListener("click", handleJobHistoryAction);
$("editBlueprintBtn").addEventListener("click", editBlueprint);
$("cancelBlueprintEditBtn").addEventListener("click", cancelBlueprintEdit);
$("saveBlueprintBtn").addEventListener("click", saveBlueprint);
$("approveBlueprintBtn").addEventListener("click", approveBlueprint);
$("chapterEditor").addEventListener("input", () => {
  state.chapterDirty = true;
  setInlineStatus("saveStatus", "有未保存修改");
  scheduleEditorRecovery("manual");
  updateReviewButtons();
});
$("restoreEditorRecoveryBtn").addEventListener("click", restorePendingEditorRecovery);
$("discardEditorRecoveryBtn").addEventListener("click", discardPendingEditorRecovery);
window.addEventListener("beforeunload", () => {
  flushEditorRecovery("page-exit");
});

/* ===== 素材库 ===== */
const MATERIAL_STAGE_ORDER = ["inspiration", "draft", "polish", "general", "sample"];
const MATERIAL_STAGE_FALLBACK_LABELS = {
  inspiration: "灵感风格模板",
  draft: "正文风格模板",
  polish: "正文润色模板",
  general: "通用风格模板",
  sample: "个人范文",
};

function resetMaterialsInputs() {
  if ($("materialsSearchInput")) $("materialsSearchInput").value = "";
  if ($("materialsCategories")) $("materialsCategories").innerHTML = "";
  if ($("materialsActiveList")) $("materialsActiveList").innerHTML = "";
  if ($("materialsActiveSummary")) $("materialsActiveSummary").textContent = "";
  if ($("materialsGrid")) $("materialsGrid").innerHTML = "";
  if ($("materialsNotice")) {
    $("materialsNotice").classList.add("hidden");
    $("materialsNotice").textContent = "";
  }
  if ($("materialsLoading")) $("materialsLoading").classList.add("hidden");
  if ($("materialsContent")) $("materialsContent").classList.add("hidden");
  if ($("materialsListTitle")) $("materialsListTitle").textContent = "全部素材";
  if ($("materialsListMeta")) $("materialsListMeta").textContent = "";
  if ($("materialModalError")) $("materialModalError").textContent = "";
  if ($("materialTitleInput")) $("materialTitleInput").value = "";
  if ($("materialContentInput")) $("materialContentInput").value = "";
  if ($("materialNoteInput")) $("materialNoteInput").value = "";
  if ($("materialTagsInput")) $("materialTagsInput").value = "";
  if ($("materialActiveCheck")) $("materialActiveCheck").checked = false;
}

function showMaterialsNotice(message, type = "success") {
  state.materialsNotice = message || "";
  state.materialsNoticeType = type;
  renderMaterialsNotice();
}

function renderMaterialsNotice() {
  const el = $("materialsNotice");
  if (!el) return;
  if (!state.materialsNotice) {
    el.classList.add("hidden");
    el.textContent = "";
    el.classList.remove("error");
    return;
  }
  el.textContent = state.materialsNotice;
  el.classList.remove("hidden");
  el.classList.toggle("error", state.materialsNoticeType === "error");
}

function materialsStages() {
  const data = state.materials;
  if (!data) return [];
  const infos = Array.isArray(data.stages) && data.stages.length
    ? data.stages
    : MATERIAL_STAGE_ORDER.map((key) => ({
        key,
        label: MATERIAL_STAGE_FALLBACK_LABELS[key],
        kind: key === "sample" ? "sample" : "template",
      }));
  return MATERIAL_STAGE_ORDER.map((key) => {
    const info = infos.find((stage) => stage.key === key);
    return {
      key,
      label: info?.label || MATERIAL_STAGE_FALLBACK_LABELS[key] || key,
      kind: key === "sample" ? "sample" : "template",
      description: info?.description || "",
    };
  });
}

async function loadMaterials(options = {}) {
  const { notice = "", quiet = false } = options;
  if (!state.currentProject) return;
  const pid = state.currentProject.id;
  const token = ++state.materialsRequestToken;
  const hasData = state.materials && state.materials.project_id === pid;
  if (!hasData) {
    $("materialsContent").classList.add("hidden");
    $("materialsLoading").classList.remove("hidden");
  }
  if (!quiet) state.materialsBusy = "load";
  try {
    const data = await request(`/api/projects/${pid}/materials`);
    if (token !== state.materialsRequestToken || !state.currentProject || state.currentProject.id !== pid) return;
    state.materials = data;
    const stageKeys = new Set(materialsStages().map((stage) => stage.key));
    if (state.materialsCategory !== "all" && !stageKeys.has(state.materialsCategory)) {
      state.materialsCategory = "all";
    }
    if (notice) showMaterialsNotice(notice, "success");
    else if (!quiet) {
      state.materialsNotice = "";
      state.materialsNoticeType = "success";
    }
    renderMaterials();
    refreshPolishTemplateSelectIfOpen();
  } catch (error) {
    if (token !== state.materialsRequestToken || !state.currentProject || state.currentProject.id !== pid) return;
    showMaterialsNotice(error.message || "素材库读取失败。", "error");
    if (hasData) renderMaterials();
  } finally {
    if (token === state.materialsRequestToken) {
      state.materialsBusy = "";
      $("materialsLoading").classList.add("hidden");
      renderMaterialsNotice();
    }
  }
}

function renderMaterials() {
  const data = state.materials;
  if (!data) return;
  const items = data.items || [];
  const stats = data.stats || {};
  const stages = materialsStages();
  const stageByKey = new Map(stages.map((stage) => [stage.key, stage]));
  const activeByStage = stats.active_by_stage || {};
  const category = state.materialsCategory || "all";
  const keyword = (state.materialsSearch || "").trim().toLowerCase();

  const categories = [
    { key: "all", label: "全部素材", count: Number(stats.total_count || items.length) },
    ...stages.filter((stage) => stage.kind === "template").map((stage) => ({
      key: stage.key,
      label: stage.label,
      count: Number(stats.by_stage?.[stage.key] || 0),
    })),
    {
      key: "sample",
      label: stageByKey.get("sample")?.label || "个人范文",
      count: Number(stats.by_stage?.sample || 0),
    },
  ];
  $("materialsCategories").innerHTML = categories
    .map(
      (cat) => `
      <button class="materials-category ${category === cat.key ? "active" : ""}" type="button" data-material-category="${cat.key}">
        <span>${escapeHtml(cat.label)}</span>
        <em>${cat.count}</em>
      </button>`
    )
    .join("");

  $("materialsActiveList").innerHTML = stages
    .map((stage) => {
      const activeItem = activeByStage[stage.key];
      return `
        <button class="materials-active-item ${activeItem ? "is-active" : ""}" type="button" data-material-category="${stage.key}">
          <span>${escapeHtml(stage.label)}</span>
          <strong>${activeItem ? escapeHtml(activeItem.title) : "未选用"}</strong>
        </button>`;
    })
    .join("");

  const activeCount = Number(stats.active_count || 0);
  const activeTitles = stages
    .map((stage) => activeByStage[stage.key])
    .filter(Boolean)
    .map((item) => item.title);
  $("materialsActiveSummary").textContent = activeCount > 0
    ? `已选用 ${activeCount} 项：${activeTitles.join("、")}`
    : "尚未选用任何模板或范文";

  const listTitle = category === "all"
    ? "全部素材"
    : stageByKey.get(category)?.label || "素材";
  $("materialsListTitle").textContent = listTitle;

  const filtered = items.filter((item) => {
    if (category !== "all" && item.stage !== category) return false;
    if (!keyword) return true;
    const haystack = [
      item.title,
      item.content,
      item.note,
      item.tags,
      item.stage_label,
      item.kind_label,
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return haystack.includes(keyword);
  });

  $("materialsListMeta").textContent = keyword
    ? `筛选出 ${filtered.length} 条 · 搜索“${state.materialsSearch.trim()}” · 当前已选用 ${activeCount} 项`
    : `共 ${filtered.length} 条 · 已选用 ${activeCount} 项 · 保存不等于启用`;

  if (!items.length) {
    $("materialsGrid").innerHTML = `
      <div class="materials-empty">
        <span class="ov-eyebrow">素材库为空</span>
        <p class="hint">把你满意的开头、对话、氛围段落存成“个人范文”，或把喜欢的文风写成“风格模板”。存入后先点“选用”，它才会在对应环节注入提示词。</p>
        <button class="primary" type="button" data-material-open-add="1">新增第一条素材</button>
      </div>`;
    renderMaterialsNotice();
    $("materialsLoading").classList.add("hidden");
    $("materialsContent").classList.remove("hidden");
    return;
  }

  if (!filtered.length) {
    $("materialsGrid").innerHTML = `
      <div class="materials-empty">
        <span class="ov-eyebrow">没有匹配的素材</span>
        <p class="hint">当前分类或搜索条件下没有素材；可以清空搜索、切换分类，或新增一条。</p>
        <div class="materials-empty-actions">
          <button class="ghost" type="button" data-material-reset-filter="1">清空筛选</button>
          <button class="secondary" type="button" data-material-open-add="1">新增素材</button>
        </div>
      </div>`;
    renderMaterialsNotice();
    $("materialsLoading").classList.add("hidden");
    $("materialsContent").classList.remove("hidden");
    return;
  }

  $("materialsGrid").innerHTML = filtered
    .map((item) => {
      const content = item.content || "";
      const preview = content.length > 220 ? `${content.slice(0, 220)}…` : content;
      const lines = content.split(/\r?\n/).filter((line) => line.trim()).length;
      const tags = (item.tags || "")
        .split(/[,，]/)
        .map((tag) => tag.trim())
        .filter(Boolean);
      const busy = state.materialsBusy === item.id;
      return `
        <article class="material-card ${item.is_active ? "is-active" : ""}" data-material-id="${item.id}">
          <div class="material-card-head">
            <div class="material-badges">
              <span class="material-kind-badge ${item.kind === "sample" ? "sample" : "template"}">${escapeHtml(item.kind_label || (item.kind === "sample" ? "个人范文" : "风格模板"))}</span>
              ${item.kind === "sample" && (item.stage_label || item.kind_label) === "个人范文" ? "" : `<span class="material-stage-badge">${escapeHtml(item.stage_label || stageByKey.get(item.stage)?.label || item.stage)}</span>`}
            </div>
            ${item.is_active ? '<span class="material-active-badge">已选用</span>' : '<span class="material-idle-badge">未选用</span>'}
          </div>
          <h5 class="material-card-title">${escapeHtml(item.title)}</h5>
          <p class="material-content-preview">${escapeHtml(preview)}</p>
          ${item.note ? `<p class="material-note"><strong>适用说明：</strong>${escapeHtml(item.note)}</p>` : ""}
          ${(item.variables_used || []).length ? `<p class="material-meta">模板变量：${item.variables_used.map((key) => `<code>{{${escapeHtml(key)}}}</code>`).join("、")}</p>` : ""}
          ${tags.length ? `<div class="material-tags">${tags.map((tag) => `<span class="material-tag">${escapeHtml(tag)}</span>`).join("")}</div>` : ""}
          <footer class="material-card-foot">
            <span class="material-meta">${item.char_count ?? content.length} 字 · 约 ${lines} 行</span>
            <div class="material-card-actions">
              <button class="ghost" type="button" data-material-edit="${item.id}">编辑</button>
              <button class="ghost material-delete-btn" type="button" data-material-delete="${item.id}">删除</button>
              <button class="${item.is_active ? "ghost" : "secondary"}" type="button" data-material-toggle-active="${item.id}" ${busy ? "disabled" : ""}>${busy ? "处理中…" : item.is_active ? "取消选用" : "选用"}</button>
            </div>
          </footer>
        </article>`;
    })
    .join("");

  renderMaterialsNotice();
  $("materialsLoading").classList.add("hidden");
  $("materialsContent").classList.remove("hidden");
}

async function toggleMaterialActive(itemId) {
  if (state.materialsBusy || !state.currentProject) return;
  const item = (state.materials?.items || []).find((row) => row.id === itemId);
  if (!item) return;
  const pid = state.currentProject.id;
  const wasActive = Boolean(item.is_active);
  const endpoint = wasActive ? "deactivate" : "activate";
  state.materialsBusy = itemId;
  renderMaterials();
  try {
    const data = await request(`/api/projects/${pid}/materials/${itemId}/${endpoint}`, { method: "POST" });
    if (!state.currentProject || state.currentProject.id !== pid) return;
    state.materials = data;
    state.materialsBusy = "";
    renderMaterials();
    refreshPolishTemplateSelectIfOpen();
    showMaterialsNotice(
      wasActive
        ? `已取消选用“${item.title}”：后续生成不再注入这条${item.kind === "sample" ? "个人范文" : "风格模板"}。`
        : `已选用“${item.title}”（${item.stage_label}）：同一环节旧模板已自动让位；生成或润色时会注入它。`,
      "success",
    );
  } catch (error) {
    state.materialsBusy = "";
    renderMaterials();
    showMaterialsNotice(error.message || "操作失败，请稍后重试。", "error");
  }
}

function syncMaterialStageSelect(preferredStage = "") {
  const kind = $("materialKindSelect").value;
  const select = $("materialStageSelect");
  const stages = materialsStages().filter((stage) =>
    kind === "sample" ? stage.key === "sample" : stage.key !== "sample",
  );
  if (!stages.length) {
    select.innerHTML = '<option value="">暂无可用环节</option>';
    select.disabled = true;
    return;
  }
  select.innerHTML = stages
    .map((stage) => `<option value="${stage.key}">${escapeHtml(stage.label)}</option>`)
    .join("");
  select.disabled = kind === "sample";
  const valid = stages.some((stage) => stage.key === preferredStage);
  if (valid) select.value = preferredStage;
  else if (kind === "sample") select.value = "sample";
  else select.value = stages.some((stage) => stage.key === "draft") ? "draft" : stages[0].key;
}

const MATERIAL_VARIABLE_FALLBACK = [
  { key: "project_title", label: "书名", description: "项目书名" },
  { key: "genre", label: "题材", description: "项目题材" },
  { key: "sub_genre", label: "子题材", description: "项目子类型" },
  { key: "logline", label: "一句话简介", description: "项目一句话故事" },
  { key: "style_guide", label: "文风指南", description: "项目文风指南" },
  { key: "chapter_no", label: "章节序号", description: "当前章节序号" },
  { key: "chapter_title", label: "章节标题", description: "当前章节标题" },
  { key: "chapter_summary", label: "章节规划摘要", description: "当前章节摘要" },
  { key: "chapter_target_words", label: "本章目标字数", description: "章节目标字数" },
  { key: "chapter_function", label: "章节功能", description: "蓝图章节功能类型" },
  { key: "volume_title", label: "所属卷名", description: "当前章节所属分卷名称" },
  { key: "volume_goal", label: "卷目标", description: "当前分卷关联的卷目标" },
  { key: "today", label: "今天日期", description: "生成当天日期 YYYY-MM-DD" },
];

function materialVariables() {
  const list = state.materials?.variables;
  return Array.isArray(list) && list.length ? list : MATERIAL_VARIABLE_FALLBACK;
}

function renderMaterialVariableChips() {
  const container = $("materialVariableChips");
  if (!container) return;
  const content = $("materialContentInput")?.value || "";
  container.innerHTML = materialVariables()
    .map((item) => {
      const used = content.includes(`{{${item.key}}}`);
      return `<button class="material-variable-chip ${used ? "is-used" : ""}" type="button" data-material-variable="${escapeHtml(item.key)}" title="${escapeHtml(item.description || item.label)}">
        ${escapeHtml(item.label)} <code>{{${escapeHtml(item.key)}}}</code>
      </button>`;
    })
    .join("");
}

function insertMaterialVariable(key) {
  const textarea = $("materialContentInput");
  if (!textarea) return;
  const token = `{{${key}}}`;
  const start = textarea.selectionStart ?? textarea.value.length;
  const end = textarea.selectionEnd ?? textarea.value.length;
  textarea.value = `${textarea.value.slice(0, start)}${token}${textarea.value.slice(end)}`;
  textarea.focus();
  const cursor = start + token.length;
  textarea.setSelectionRange(cursor, cursor);
  renderMaterialVariableChips();
}

function hideMaterialTemplatePreview() {
  const preview = $("materialTemplatePreview");
  if (preview) {
    preview.classList.add("hidden");
    preview.textContent = "";
  }
}

async function previewMaterialTemplate() {
  if (!state.currentProject) return;
  const errorEl = $("materialModalError");
  const content = $("materialContentInput").value.trim();
  if (!content) {
    errorEl.textContent = "请先填写模板正文再预览。";
    return;
  }
  errorEl.textContent = "";
  const preview = $("materialTemplatePreview");
  const button = $("previewMaterialTemplateBtn");
  button.disabled = true;
  button.textContent = "预览中…";
  try {
    const chapterId = state.currentChapter?.project_id === state.currentProject.id
      ? state.currentChapter.id
      : (state.chapters || []).find((item) => item.project_id === state.currentProject.id)?.id || "";
    const data = await request(
      `/api/projects/${state.currentProject.id}/materials/preview`,
      {
        method: "POST",
        body: JSON.stringify({
          title: $("materialTitleInput").value.trim(),
          content,
          note: $("materialNoteInput").value.trim(),
          stage: $("materialStageSelect").value || "draft",
          chapter_id: chapterId || null,
        }),
      },
    );
    const lines = [];
    if (data.rendered_title) lines.push(`【标题】${data.rendered_title}`);
    if (data.rendered_note) lines.push(`【适用说明】${data.rendered_note}`);
    lines.push(data.rendered_content || "");
    if ((data.variables_used || []).length) {
      lines.push(`\n已替换变量：${data.variables_used.map((key) => `{{${key}}}`).join("、")}`);
    } else {
      lines.push("\n未使用模板变量，将按原文注入。");
    }
    if ((data.unknown_variables || []).length) {
      lines.push(`未识别变量（保存时会被拒绝）：${data.unknown_variables.map((key) => `{{${key}}}`).join("、")}`);
    }
    if (data.chapter) {
      lines.push(`预览章节：第 ${data.chapter.chapter_no} 章《${data.chapter.title}》`);
    } else {
      lines.push("当前没有章节，仅替换项目级变量。");
    }
    preview.textContent = lines.join("\n");
    preview.classList.remove("hidden");
    renderMaterialVariableChips();
  } catch (error) {
    errorEl.textContent = error.message || "预览模板失败。";
  } finally {
    button.disabled = false;
    button.textContent = "预览变量效果";
  }
}

function setMaterialModalBusy(busy) {
  $("saveMaterialBtn").disabled = busy;
  $("saveMaterialBtn").textContent = busy ? "保存中…" : "保存素材";
  $("cancelMaterialBtn").disabled = busy;
  $("closeMaterialModalBtn").disabled = busy;
}

async function openMaterialModal(itemId = "") {
  if (!state.currentProject) return;
  if (!state.materials || state.materials.project_id !== state.currentProject.id) {
    await loadMaterials({ quiet: true });
  }
  if (!state.currentProject || !state.materials || state.materials.project_id !== state.currentProject.id) return;
  const item = itemId
    ? (state.materials.items || []).find((row) => row.id === itemId)
    : null;
  state.editingMaterialId = item?.id || "";
  state.materialSaving = false;
  $("materialModalTitle").textContent = item ? "编辑素材" : "新增素材";
  $("materialModalHint").textContent = item
    ? "修改标题、正文或环节后保存；如果是已选用素材，勾选状态决定保存后是否继续选用。"
    : "风格模板写“希望 AI 怎么学这种文风”，个人范文粘贴“具体段落”；保存后不会自动启用，除非勾选下方“立即选用”。";
  $("materialModalError").textContent = "";
  $("materialKindSelect").value = item?.kind === "sample" ? "sample" : "template";
  syncMaterialStageSelect(item?.stage || "draft");
  $("materialTitleInput").value = item?.title || "";
  $("materialContentInput").value = item?.content || "";
  $("materialNoteInput").value = item?.note || "";
  $("materialTagsInput").value = item?.tags || "";
  $("materialActiveCheck").checked = Boolean(item?.is_active);
  renderMaterialVariableChips();
  hideMaterialTemplatePreview();
  setMaterialModalBusy(false);
  $("materialModal").classList.remove("hidden");
  $("materialTitleInput").focus();
}

function closeMaterialModal(force = false) {
  if (state.materialSaving && !force) return;
  $("materialModal").classList.add("hidden");
  state.editingMaterialId = "";
  if ($("materialModalError")) $("materialModalError").textContent = "";
}

async function saveMaterialFromModal() {
  if (state.materialSaving || !state.currentProject) return;
  const errorEl = $("materialModalError");
  errorEl.textContent = "";
  const title = $("materialTitleInput").value.trim();
  const content = $("materialContentInput").value.trim();
  const kind = $("materialKindSelect").value === "sample" ? "sample" : "template";
  const stage = kind === "sample" ? "sample" : $("materialStageSelect").value;
  if (!title) {
    errorEl.textContent = "请填写素材标题。";
    return;
  }
  if (!content) {
    errorEl.textContent = "请填写模板正文或范文内容。";
    return;
  }
  if (!stage) {
    errorEl.textContent = "请选择素材用于哪个环节。";
    return;
  }
  const payload = {
    kind,
    stage,
    title,
    content,
    note: $("materialNoteInput").value.trim(),
    tags: $("materialTagsInput").value.trim(),
    is_active: $("materialActiveCheck").checked,
  };
  const pid = state.currentProject.id;
  const editingId = state.editingMaterialId;
  state.materialSaving = true;
  setMaterialModalBusy(true);
  try {
    if (editingId) {
      await request(`/api/projects/${pid}/materials/${editingId}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
    } else {
      await request(`/api/projects/${pid}/materials`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
    }
    if (!state.currentProject || state.currentProject.id !== pid) return;
    closeMaterialModal(true);
    await loadMaterials({
      notice: editingId ? `已保存素材“${title}”。` : `已新增素材“${title}”。`,
      quiet: true,
    });
  } catch (error) {
    errorEl.textContent = error.message || "保存素材失败，请稍后重试。";
  } finally {
    state.materialSaving = false;
    setMaterialModalBusy(false);
  }
}

function openMaterialDeleteModal(itemId) {
  const item = (state.materials?.items || []).find((row) => row.id === itemId);
  if (!item) return;
  state.deleteMaterialId = itemId;
  state.deleteMaterialSaving = false;
  $("materialDeleteHint").textContent = `确定删除“${item.title}”吗？删除后无法恢复；如果它正在选用，对应环节会回到未选用状态。`;
  $("confirmDeleteMaterialBtn").disabled = false;
  $("confirmDeleteMaterialBtn").textContent = "删除";
  $("cancelDeleteMaterialBtn").disabled = false;
  $("closeMaterialDeleteModalBtn").disabled = false;
  $("materialDeleteModal").classList.remove("hidden");
}

function closeMaterialDeleteModal(force = false) {
  if (state.deleteMaterialSaving && !force) return;
  $("materialDeleteModal").classList.add("hidden");
  state.deleteMaterialId = "";
}

async function confirmDeleteMaterial() {
  if (state.deleteMaterialSaving || !state.deleteMaterialId || !state.currentProject) return;
  const pid = state.currentProject.id;
  const itemId = state.deleteMaterialId;
  const item = (state.materials?.items || []).find((row) => row.id === itemId);
  state.deleteMaterialSaving = true;
  $("confirmDeleteMaterialBtn").disabled = true;
  $("confirmDeleteMaterialBtn").textContent = "删除中…";
  $("cancelDeleteMaterialBtn").disabled = true;
  $("closeMaterialDeleteModalBtn").disabled = true;
  try {
    await request(`/api/projects/${pid}/materials/${itemId}`, { method: "DELETE" });
    if (!state.currentProject || state.currentProject.id !== pid) return;
    closeMaterialDeleteModal(true);
    await loadMaterials({
      notice: `已删除素材“${item?.title || ""}”。`,
      quiet: true,
    });
  } catch (error) {
    closeMaterialDeleteModal(true);
    showMaterialsNotice(error.message || "删除素材失败，请稍后重试。", "error");
  } finally {
    state.deleteMaterialSaving = false;
    $("confirmDeleteMaterialBtn").disabled = false;
    $("confirmDeleteMaterialBtn").textContent = "删除";
    $("cancelDeleteMaterialBtn").disabled = false;
    $("closeMaterialDeleteModalBtn").disabled = false;
  }
}

function handleMaterialsContentClick(event) {
  const categoryButton = event.target.closest("[data-material-category]");
  if (categoryButton) {
    state.materialsCategory = categoryButton.dataset.materialCategory || "all";
    renderMaterials();
    return;
  }
  if (event.target.closest("[data-material-open-add]")) {
    void openMaterialModal();
    return;
  }
  if (event.target.closest("[data-material-reset-filter]")) {
    state.materialsSearch = "";
    state.materialsCategory = "all";
    $("materialsSearchInput").value = "";
    renderMaterials();
    return;
  }
  const editButton = event.target.closest("[data-material-edit]");
  if (editButton) {
    void openMaterialModal(editButton.dataset.materialEdit);
    return;
  }
  const deleteButton = event.target.closest("[data-material-delete]");
  if (deleteButton) {
    openMaterialDeleteModal(deleteButton.dataset.materialDelete);
    return;
  }
  const toggleButton = event.target.closest("[data-material-toggle-active]");
  if (toggleButton) {
    void toggleMaterialActive(toggleButton.dataset.materialToggleActive);
  }
}

/* ===== AI 正文润色 ===== */
async function openPolishModal() {
  if (!state.currentProject || !state.currentChapter || state.polishRunning) return;
  if (state.currentChapter.locked) return;
  if (!$("chapterEditor").value.trim()) return;
  const pid = state.currentProject.id;
  state.polishTargetChapterId = state.currentChapter.id;
  state.polishRunning = false;
  $("polishInstructionInput").value = "";
  $("polishModalError").textContent = "";
  if (!state.materials || state.materials.project_id !== pid) {
    await loadMaterials({ quiet: true });
  }
  if (!state.currentProject || state.currentProject.id !== pid) return;
  refreshPolishTemplateSelect();
  $("polishModal").classList.remove("hidden");
  updatePolishModalUI();
}

function closePolishModal(force = false) {
  if (state.polishRunning && !force) return;
  $("polishModal").classList.add("hidden");
  state.polishTargetChapterId = "";
  if ($("polishInstructionInput")) $("polishInstructionInput").value = "";
  if ($("polishModalError")) $("polishModalError").textContent = "";
}

function refreshPolishTemplateSelectIfOpen() {
  if ($("polishModal") && !$("polishModal").classList.contains("hidden")) {
    refreshPolishTemplateSelect();
    updatePolishModalUI();
  }
}

function refreshPolishTemplateSelect() {
  const select = $("polishTemplateSelect");
  if (!select) return;
  const pid = state.currentProject?.id;
  const data = state.materials && state.materials.project_id === pid ? state.materials : null;
  const activeByStage = data?.stats?.active_by_stage || {};
  const activePolish = activeByStage.polish || null;
  const activeGeneral = activeByStage.general || null;
  const activeSample = activeByStage.sample || null;
  const templates = (data?.items || [])
    .filter((item) => item.kind === "template" && ["polish", "general"].includes(item.stage))
    .sort((a, b) => {
      const stageRank = (item) => (item.stage === "polish" ? 0 : 1);
      if (stageRank(a) !== stageRank(b)) return stageRank(a) - stageRank(b);
      if (Boolean(a.is_active) !== Boolean(b.is_active)) return a.is_active ? -1 : 1;
      return String(a.title).localeCompare(String(b.title), "zh-CN");
    });
  let autoLabel = "自动";
  if (!data) {
    autoLabel += "：素材库未读取，按通用标准润色";
  } else if (activePolish) {
    autoLabel += `：使用已选用润色模板“${activePolish.title}”`;
  } else if (activeGeneral) {
    autoLabel += `：未单独选用润色模板，回退通用模板“${activeGeneral.title}”`;
  } else {
    autoLabel += "：未选用润色模板，按通用标准润色";
  }
  if (activeSample) autoLabel += ` + 个人范文“${activeSample.title}”`;
  const options = [`<option value="">${escapeHtml(autoLabel)}</option>`];
  templates.forEach((item) => {
    const stageLabel = item.stage === "polish" ? "润色模板" : "通用模板";
    options.push(
      `<option value="${item.id}">${escapeHtml(`${stageLabel}${item.is_active ? "（已选用）" : "（未选用）"} · ${item.title}`)}</option>`,
    );
  });
  const previous = select.value || "";
  select.innerHTML = options.join("");
  const stillExists = previous && [...select.options].some((option) => option.value === previous);
  select.value = stillExists ? previous : "";
  renderPolishTemplateInfo();
}

function renderPolishTemplateInfo() {
  const el = $("polishTemplateInfo");
  if (!el) return;
  const pid = state.currentProject?.id;
  const data = state.materials && state.materials.project_id === pid ? state.materials : null;
  if (!data) {
    el.innerHTML = '<strong>本次参考：</strong>素材库尚未读取；将按通用标准润色，不注入范文。';
    return;
  }
  const activeByStage = data.stats?.active_by_stage || {};
  const activePolish = activeByStage.polish || null;
  const activeGeneral = activeByStage.general || null;
  const activeSample = activeByStage.sample || null;
  const selectedId = $("polishTemplateSelect")?.value || "";
  const selectedItem = selectedId
    ? (data.items || []).find((item) => item.id === selectedId)
    : null;
  const parts = [];
  if (selectedItem) {
    parts.push(`模板：“${escapeHtml(selectedItem.title)}”（${escapeHtml(selectedItem.stage_label)}）`);
  } else if (activePolish) {
    parts.push(`模板：已选用的“${escapeHtml(activePolish.title)}”`);
  } else if (activeGeneral) {
    parts.push(`模板：未单独选用润色模板，回退通用模板“${escapeHtml(activeGeneral.title)}”`);
  } else {
    parts.push("模板：没有已选用的润色模板，按通用标准润色");
  }
  parts.push(activeSample ? `个人范文：“${escapeHtml(activeSample.title)}”` : "个人范文：未选用");
  el.innerHTML = `<strong>本次参考：</strong>${parts.join("；")}。本次选择只对这一次润色生效，不会改变素材库的选用状态。`;
}

function updatePolishModalUI() {
  const running = state.polishRunning;
  $("runPolishBtn").disabled = running;
  $("runPolishBtn").textContent = running ? "正在润色，请稍候…" : "开始润色";
  $("cancelPolishBtn").disabled = running;
  $("closePolishModalBtn").disabled = running;
  $("polishTemplateSelect").disabled = running;
  $("polishInstructionInput").disabled = running;
  renderPolishTemplateInfo();
}

async function runPolish() {
  if (state.polishRunning || !state.currentProject || !state.currentChapter) return;
  const chapterId = state.polishTargetChapterId || state.currentChapter.id;
  if (state.currentChapter.id !== chapterId) {
    closePolishModal(true);
    return;
  }
  const pid = state.currentProject.id;
  const materialId = $("polishTemplateSelect").value || null;
  const instruction = $("polishInstructionInput").value.trim();
  $("polishModalError").textContent = "";
  state.polishRunning = true;
  updatePolishModalUI();
  updatePolishButton();
  try {
    const data = await request(`/api/chapters/${chapterId}/polish`, {
      method: "POST",
      body: JSON.stringify({ material_id: materialId, instruction }),
    });
    if (!state.currentProject || state.currentProject.id !== pid) return;
    if (!state.currentChapter || state.currentChapter.id !== chapterId) return;
    const editor = $("chapterEditor");
    editor.value = data.content_md || "";
    state.chapterDirty = false;
    clearEditorRecovery(chapterId);
    state.currentChapter.word_count = data.word_count || 0;
    const versionNo = data.version?.version_no ?? "";
    const materialSuffix = data.material_title ? ` · 参考“${data.material_title}”` : "";
    setInlineStatus(
      "saveStatus",
      `AI 润色稿已保存为 v${versionNo} · ${data.word_count || 0} 字${materialSuffix}`,
      "success",
    );
    $("versionInfo").textContent = `正文版本 v${versionNo} · ${data.word_count || 0} 字`;
    closePolishModal(true);
    await loadChapters();
    if (state.currentChapter && state.currentChapter.id === chapterId) {
      await loadReviews(chapterId);
      if (!$("versionHistoryPanel").classList.contains("hidden")) {
        await loadVersionHistory();
      }
      updateReviewButtons();
    }
  } catch (error) {
    $("polishModalError").textContent = error.message || "正文润色失败，请稍后重试。";
  } finally {
    state.polishRunning = false;
    updatePolishModalUI();
    updatePolishButton();
  }
}

$("materialsContent").addEventListener("click", handleMaterialsContentClick);
$("materialsSearchInput").addEventListener("input", () => {
  state.materialsSearch = $("materialsSearchInput").value || "";
  if (state.materials) renderMaterials();
});
$("refreshMaterialsBtn").addEventListener("click", () => {
  void loadMaterials();
});
$("addMaterialBtn").addEventListener("click", () => {
  void openMaterialModal();
});
$("materialKindSelect").addEventListener("change", () => {
  syncMaterialStageSelect($("materialStageSelect").value);
});
$("materialModal").addEventListener("input", () => {
  if ($("materialModalError").textContent) $("materialModalError").textContent = "";
  hideMaterialTemplatePreview();
  if (document.activeElement?.id === "materialContentInput") renderMaterialVariableChips();
});
$("materialVariableChips").addEventListener("click", (event) => {
  const chip = event.target.closest("[data-material-variable]");
  if (chip) insertMaterialVariable(chip.dataset.materialVariable);
});
$("previewMaterialTemplateBtn").addEventListener("click", () => {
  void previewMaterialTemplate();
});
$("materialModal").addEventListener("change", () => {
  if ($("materialModalError").textContent) $("materialModalError").textContent = "";
});
$("polishModal").addEventListener("input", () => {
  if ($("polishModalError").textContent) $("polishModalError").textContent = "";
});
$("closeMaterialModalBtn").addEventListener("click", () => closeMaterialModal());
$("cancelMaterialBtn").addEventListener("click", () => closeMaterialModal());
$("saveMaterialBtn").addEventListener("click", () => {
  void saveMaterialFromModal();
});
$("closeMaterialDeleteModalBtn").addEventListener("click", () => closeMaterialDeleteModal());
$("cancelDeleteMaterialBtn").addEventListener("click", () => closeMaterialDeleteModal());
$("confirmDeleteMaterialBtn").addEventListener("click", () => {
  void confirmDeleteMaterial();
});
$("polishDraftBtn").addEventListener("click", () => {
  void openPolishModal();
});
$("closePolishModalBtn").addEventListener("click", () => closePolishModal());
$("cancelPolishBtn").addEventListener("click", () => closePolishModal());
$("runPolishBtn").addEventListener("click", () => {
  void runPolish();
});
$("polishTemplateSelect").addEventListener("change", renderPolishTemplateInfo);

/* ===== 投稿资料与投稿大纲 ===== */
const SUBMISSION_TEXT_FIELDS = {
  pen_name: "submissionPenName",
  contact: "submissionContact",
  target_platform: "submissionTargetPlatform",
  genre_tags: "submissionGenreTags",
  word_count_note: "submissionWordCountNote",
  completion_status: "submissionCompletionStatus",
  selling_points: "submissionSellingPoints",
  synopsis: "submissionSynopsis",
  outline_md: "submissionOutlineInput",
  character_intro: "submissionCharacterIntro",
  author_intro: "submissionAuthorIntro",
  notes: "submissionNotes",
};

function resetSubmissionInputs() {
  Object.values(SUBMISSION_TEXT_FIELDS).forEach((id) => {
    const field = $(id);
    if (field) field.value = "";
  });
  if ($("submissionInstruction")) $("submissionInstruction").value = "";
  if ($("submissionContextChips")) $("submissionContextChips").innerHTML = "";
  if ($("submissionProfileMeta")) $("submissionProfileMeta").textContent = "";
  if ($("submissionSaveHint")) $("submissionSaveHint").textContent = "";
  if ($("submissionGenerateHint")) $("submissionGenerateHint").textContent = "";
  if ($("submissionOutlineMeta")) $("submissionOutlineMeta").textContent = "";
  if ($("submissionNotice")) {
    $("submissionNotice").classList.add("hidden");
    $("submissionNotice").textContent = "";
    $("submissionNotice").classList.remove("error");
  }
  if ($("submissionLoading")) $("submissionLoading").classList.add("hidden");
  if ($("submissionContent")) $("submissionContent").classList.add("hidden");
  if ($("submissionPreviewDirtyHint")) $("submissionPreviewDirtyHint").textContent = "";
  if ($("submissionPreviewBody")) $("submissionPreviewBody").innerHTML = "";
  if ($("submissionPreviewModal")) $("submissionPreviewModal").classList.add("hidden");
}

function showSubmissionNotice(message, type = "success") {
  state.submissionNotice = message || "";
  state.submissionNoticeType = type;
  renderSubmissionNotice();
}

function renderSubmissionNotice() {
  const el = $("submissionNotice");
  if (!el) return;
  if (!state.submissionNotice) {
    el.classList.add("hidden");
    el.textContent = "";
    el.classList.remove("error");
    return;
  }
  el.textContent = state.submissionNotice;
  el.classList.remove("hidden");
  el.classList.toggle("error", state.submissionNoticeType === "error");
}

function fillSubmissionForm(profile, options = {}) {
  const { preserveInstruction = false } = options;
  const data = profile || {};
  Object.entries(SUBMISSION_TEXT_FIELDS).forEach(([field, id]) => {
    const input = $(id);
    if (input) input.value = data[field] || "";
  });
  if (!preserveInstruction && $("submissionInstruction")) {
    $("submissionInstruction").value = "";
  }
  const hasAiMeta = Boolean(data.ai_model_name || data.ai_generated_at);
  state.submissionAiMeta = hasAiMeta
    ? {
        model_name: data.ai_model_name || "",
        generated_at: data.ai_generated_at || "",
      }
    : null;
  state.submissionDirty = false;
  state.submissionFormProjectId = state.currentProject?.id || "";
}

function collectSubmissionForm() {
  const payload = {};
  Object.entries(SUBMISSION_TEXT_FIELDS).forEach(([field, id]) => {
    payload[field] = ($(id)?.value || "").trim();
  });
  if (state.submissionAiMeta) {
    payload.ai_model_name = state.submissionAiMeta.model_name || "";
    payload.ai_generated_at = state.submissionAiMeta.generated_at || null;
  }
  return payload;
}

function submissionHasLocalContent() {
  return Object.values(SUBMISSION_TEXT_FIELDS).some((id) => ($(id)?.value || "").trim().length > 0);
}

function renderSubmissionContextChips(stats) {
  const el = $("submissionContextChips");
  if (!el) return;
  const source = stats || {};
  const chips = [
    {
      text: `章节 ${source.written_chapter_count || 0}/${source.source_chapter_count || 0} 有正文`,
      ready: Number(source.source_chapter_count || 0) > 0,
    },
    {
      text: `设定 ${source.source_setting_count || 0} 条`,
      ready: Number(source.source_setting_count || 0) > 0,
    },
    {
      text: `分卷 ${source.source_volume_count || 0} 卷`,
      ready: Number(source.source_volume_count || 0) > 0,
    },
    {
      text: source.source_has_premise ? "总概要已写" : "总概要未写",
      ready: Boolean(source.source_has_premise),
    },
  ];
  el.innerHTML = chips
    .map(
      (chip) =>
        `<span class="inspiration-context-chip ${chip.ready ? "ready" : ""}">${escapeHtml(chip.text)}</span>`,
    )
    .join("");
}

function updateSubmissionUI() {
  if (!$("submissionContent")) return;
  const busy = state.submissionBusy;
  const dirty = state.submissionDirty;
  const data = state.submission;
  const profile = data?.profile || {};
  const stats = data?.stats || {};
  const outline = $("submissionOutlineInput")?.value || "";
  const outlineChars = outline.replace(/\s+/g, "").length;
  const localHasContent = submissionHasLocalContent();
  const aiMeta = state.submissionAiMeta;

  $("saveSubmissionProfileBtn").disabled = Boolean(busy);
  $("saveSubmissionProfileBtn").textContent = busy === "save" ? "保存中…" : "保存投稿资料";
  $("saveSubmissionOutlineBtn").disabled = Boolean(busy);
  $("saveSubmissionOutlineBtn").textContent = busy === "save" ? "保存中…" : "保存大纲";
  $("generateSubmissionOutlineBtn").disabled = Boolean(busy);
  $("generateSubmissionOutlineBtn").textContent =
    busy === "generate"
      ? "AI 正在整理…"
      : outline.trim()
        ? "重新生成投稿大纲"
        : "生成投稿大纲";
  $("submissionInstruction").disabled = busy === "generate";
  $("submissionOutlineInput").readOnly = busy === "generate";
  $("submissionOutlineInput").disabled = false;

  $("previewSubmissionBtn").disabled = Boolean(busy) || !localHasContent;
  $("copySubmissionBtn").disabled = Boolean(busy) || !localHasContent;
  $("exportSubmissionTxtBtn").disabled = Boolean(busy) || !localHasContent;

  $("submissionProfileMeta").textContent = dirty
    ? "有未保存修改"
    : profile.updated_at
      ? `已保存 · ${formatDateTime(profile.updated_at)}`
      : "尚未保存";
  $("submissionSaveHint").textContent =
    busy === "save"
      ? "正在保存投稿资料…"
      : dirty
        ? "有未保存修改；保存后才会写入本地备份，并用于排版预览、复制和导出。"
        : profile.updated_at
          ? `已保存于 ${formatDateTime(profile.updated_at)}，可复制或导出。`
          : "尚未保存；填写后点“保存投稿资料”。";

  const sourceEmpty =
    !Number(stats.source_chapter_count || 0) &&
    !Number(stats.source_volume_count || 0) &&
    !Number(stats.source_setting_count || 0) &&
    !stats.source_has_premise;
  $("submissionGenerateHint").textContent =
    busy === "generate"
      ? "AI 正在读取作品资料并整理投稿大纲，请稍候…"
      : sourceEmpty
        ? "当前项目还没有章节、分卷、设定或总概要；先补一些作品资料，生成会更贴合。"
        : `会参考：章节 ${stats.written_chapter_count || 0}/${stats.source_chapter_count || 0} 有正文 · 分卷 ${stats.source_volume_count || 0} 卷 · 设定 ${stats.source_setting_count || 0} 条 · 总概要${stats.source_has_premise ? "已写" : "未写"}`;

  const metaParts = [];
  if (outline.trim()) metaParts.push(`编辑区约 ${outlineChars} 字`);
  else metaParts.push("尚未填写投稿大纲");
  if (aiMeta?.generated_at) {
    const modelText = aiMeta.model_name ? `（${aiMeta.model_name}）` : "";
    metaParts.push(`AI 生成于 ${formatDateTime(aiMeta.generated_at)}${modelText}`);
  }
  if (dirty) metaParts.push("尚未保存");
  $("submissionOutlineMeta").textContent = metaParts.join(" · ");
}

function renderSubmission(options = {}) {
  const data = state.submission;
  if (!data) return;
  $("submissionLoading").classList.add("hidden");
  $("submissionContent").classList.remove("hidden");
  renderSubmissionContextChips(data.stats || {});
  updateSubmissionUI();
}

async function loadSubmission(options = {}) {
  const { notice = "", syncForm = false, quiet = false } = options;
  if (!state.currentProject) return;
  const pid = state.currentProject.id;
  const token = ++state.submissionRequestToken;
  const hasData = state.submission && state.submission.project_id === pid;
  if (!hasData) {
    $("submissionContent").classList.add("hidden");
    $("submissionLoading").classList.remove("hidden");
  }
  if (!quiet) state.submissionBusy = "load";
  try {
    const data = await request(`/api/projects/${pid}/submission`);
    if (token !== state.submissionRequestToken || !state.currentProject || state.currentProject.id !== pid) return;
    const needFill =
      syncForm ||
      !hasData ||
      state.submissionFormProjectId !== pid;
    state.submission = data;
    if (needFill) fillSubmissionForm(data.profile);
    if (notice) showSubmissionNotice(notice, "success");
    else if (!quiet) {
      state.submissionNotice = "";
      state.submissionNoticeType = "success";
    }
    renderSubmission();
  } catch (error) {
    if (token !== state.submissionRequestToken || !state.currentProject || state.currentProject.id !== pid) return;
    showSubmissionNotice(error.message || "投稿资料读取失败。", "error");
    if (hasData) renderSubmission();
  } finally {
    if (token === state.submissionRequestToken) {
      state.submissionBusy = "";
      $("submissionLoading").classList.add("hidden");
      renderSubmissionNotice();
      if ($("submissionContent")) updateSubmissionUI();
    }
  }
}

async function saveSubmissionProfile(options = {}) {
  const { successMessage = "投稿资料已保存。", quiet = false } = options;
  if (state.submissionBusy || !state.currentProject) return null;
  const pid = state.currentProject.id;
  const payload = collectSubmissionForm();
  state.submissionBusy = "save";
  updateSubmissionUI();
  try {
    const data = await request(`/api/projects/${pid}/submission/profile`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    if (!state.currentProject || state.currentProject.id !== pid) return null;
    state.submission = data;
    state.submissionBusy = "";
    fillSubmissionForm(data.profile, { preserveInstruction: true });
    renderSubmission();
    if (!quiet) showSubmissionNotice(successMessage, "success");
    return data;
  } catch (error) {
    state.submissionBusy = "";
    updateSubmissionUI();
    showSubmissionNotice(error.message || "保存投稿资料失败，请稍后重试。", "error");
    return null;
  } finally {
    state.submissionBusy = "";
    updateSubmissionUI();
  }
}

async function generateSubmissionOutline() {
  if (state.submissionBusy || !state.currentProject) return;
  const existingOutline = $("submissionOutlineInput").value.trim();
  if (
    existingOutline &&
    !window.confirm("重新生成会替换编辑区里现有的投稿大纲，原内容不会自动保存为版本；确定继续吗？")
  ) {
    return;
  }
  const pid = state.currentProject.id;
  const instruction = $("submissionInstruction").value.trim();
  state.submissionBusy = "generate";
  state.submissionNotice = "";
  renderSubmissionNotice();
  updateSubmissionUI();
  try {
    const data = await request(`/api/projects/${pid}/submission/generate`, {
      method: "POST",
      body: JSON.stringify({ instruction }),
    });
    if (!state.currentProject || state.currentProject.id !== pid) return;
    $("submissionOutlineInput").value = data.outline_md || "";
    state.submissionAiMeta = {
      model_name: data.model_name || "",
      generated_at: data.generated_at || "",
    };
    state.submissionDirty = true;
    showSubmissionNotice(
      "AI 已生成投稿大纲提案，尚未保存；请核对人物、情节与正文一致，再点“保存大纲”或“保存投稿资料”。",
      "success",
    );
    state.submissionBusy = "";
    updateSubmissionUI();
  } catch (error) {
    state.submissionBusy = "";
    updateSubmissionUI();
    showSubmissionNotice(error.message || "AI 生成投稿大纲失败，请稍后重试。", "error");
  } finally {
    state.submissionBusy = "";
    updateSubmissionUI();
  }
}

function renderSubmissionInlineText(text) {
  return escapeHtml(text).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

function renderSubmissionPreviewText(markdown) {
  const lines = String(markdown || "").replace(/\r\n/g, "\n").split("\n");
  const html = [];
  let listItems = [];
  const flushList = () => {
    if (!listItems.length) return;
    html.push(`<ul class="submission-preview-list">${listItems.join("")}</ul>`);
    listItems = [];
  };
  lines.forEach((rawLine) => {
    const line = rawLine.trim();
    if (!line) {
      flushList();
      return;
    }
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    if (heading) {
      flushList();
      const level = Math.min(4, heading[1].length);
      html.push(
        `<h${level} class="submission-preview-h${level}">${renderSubmissionInlineText(heading[2].trim())}</h${level}>`,
      );
      return;
    }
    const listItem = line.match(/^[-*]\s+(.*)$/);
    if (listItem) {
      listItems.push(`<li>${renderSubmissionInlineText(listItem[1].trim())}</li>`);
      return;
    }
    flushList();
    const quote = line.match(/^>\s?(.*)$/);
    if (quote) {
      html.push(`<blockquote class="submission-preview-quote">${renderSubmissionInlineText(quote[1].trim())}</blockquote>`);
      return;
    }
    html.push(`<p class="submission-preview-p">${renderSubmissionInlineText(line)}</p>`);
  });
  flushList();
  return html.join("");
}

async function ensureSubmissionSavedForOutput() {
  if (state.submissionDirty) {
    const saved = await saveSubmissionProfile({ quiet: true });
    if (!saved) return null;
  }
  if (
    !state.submission ||
    !state.submission.project_id ||
    !(Number(state.submission.stats?.filled_field_count || 0) > 0) ||
    !String(state.submission.rendered_md || "").trim()
  ) {
    showSubmissionNotice("还没有可输出的投稿资料，请先填写并保存。", "error");
    return null;
  }
  return state.submission;
}

async function writeClipboardText(text) {
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {}
  }
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.top = "-1000px";
  textarea.style.opacity = "0";
  document.body.appendChild(textarea);
  textarea.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch (_) {
    ok = false;
  }
  textarea.remove();
  return ok;
}

async function copySubmissionText(fromPreview = false) {
  if (state.submissionBusy) return;
  const data = await ensureSubmissionSavedForOutput();
  if (!data) return;
  const text = data.rendered_md || "";
  const ok = await writeClipboardText(text);
  if (ok) {
    showSubmissionNotice(
      `已复制投稿资料文本（${text.replace(/\s+/g, "").length} 字），可直接粘贴到投稿系统或文档。`,
      "success",
    );
    if (fromPreview) {
      $("submissionPreviewDirtyHint").textContent = `已复制投稿资料文本（${text.replace(/\s+/g, "").length} 字）。`;
    }
  } else {
    showSubmissionNotice("当前浏览器不允许自动复制，请打开“预览排版”后手动选择文本复制。", "error");
  }
}

function downloadSubmissionTxt(text) {
  const title = (state.currentProject?.title || "小说").replace(/[\\/:*?"<>|]/g, "_").trim() || "小说";
  const filename = `${title}_投稿资料.txt`;
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return filename;
}

async function exportSubmissionTxt(fromPreview = false) {
  if (state.submissionBusy) return;
  const data = await ensureSubmissionSavedForOutput();
  if (!data) return;
  const filename = downloadSubmissionTxt(data.rendered_md || "");
  showSubmissionNotice(`已导出 TXT：${filename}`, "success");
  if (fromPreview) {
    $("submissionPreviewDirtyHint").textContent = `已导出 TXT：${filename}`;
  }
  return filename;
}

async function openSubmissionPreview() {
  if (state.submissionBusy) return;
  const data = await ensureSubmissionSavedForOutput();
  if (!data) return;
  $("submissionPreviewBody").innerHTML = renderSubmissionPreviewText(data.rendered_md || "");
  const savedAt = data.profile?.updated_at
    ? `预览的是最近保存的版本 · ${formatDateTime(data.profile.updated_at)}`
    : "预览的是最近保存的版本";
  $("submissionPreviewDirtyHint").textContent = savedAt;
  $("submissionPreviewModal").classList.remove("hidden");
}

function closeSubmissionPreviewModal() {
  if ($("submissionPreviewModal")) $("submissionPreviewModal").classList.add("hidden");
}

$("submissionContent").addEventListener("input", (event) => {
  if (event.target.id === "submissionInstruction") return;
  if (!event.target.matches("input, textarea, select")) return;
  state.submissionDirty = true;
  updateSubmissionUI();
});
$("refreshSubmissionBtn").addEventListener("click", () => {
  if (
    state.submissionDirty &&
    !window.confirm("当前有未保存的投稿资料修改，刷新会丢弃这些修改，确定继续吗？")
  ) {
    return;
  }
  void loadSubmission({ syncForm: true });
});
$("saveSubmissionProfileBtn").addEventListener("click", () => {
  void saveSubmissionProfile({ successMessage: "投稿资料已保存，排版预览、复制和导出都会使用这份内容。" });
});
$("saveSubmissionOutlineBtn").addEventListener("click", () => {
  void saveSubmissionProfile({ successMessage: "投稿大纲已保存；可以预览排版、复制文本或导出 TXT。" });
});
$("generateSubmissionOutlineBtn").addEventListener("click", () => {
  void generateSubmissionOutline();
});
$("previewSubmissionBtn").addEventListener("click", () => {
  void openSubmissionPreview();
});
$("copySubmissionBtn").addEventListener("click", () => {
  void copySubmissionText(false);
});
$("exportSubmissionTxtBtn").addEventListener("click", () => {
  void exportSubmissionTxt(false);
});
$("closeSubmissionPreviewBtn").addEventListener("click", () => {
  closeSubmissionPreviewModal();
});
$("closeSubmissionPreviewBottomBtn").addEventListener("click", () => {
  closeSubmissionPreviewModal();
});
$("previewCopySubmissionBtn").addEventListener("click", () => {
  void copySubmissionText(true);
});
$("previewExportSubmissionBtn").addEventListener("click", () => {
  void exportSubmissionTxt(true);
});

$("tabMaterials").addEventListener("click", () => switchProjectTab("materials"));
$("tabSubmission").addEventListener("click", () => switchProjectTab("submission"));

$("tabOverview").addEventListener("click", () => switchProjectTab("overview"));
$("tabStructure").addEventListener("click", () => switchProjectTab("structure"));
$("tabSettings").addEventListener("click", () => switchProjectTab("settings"));
$("tabCharacters").addEventListener("click", () => switchProjectTab("characters"));
$("tabStoryTimeline").addEventListener("click", () => switchProjectTab("storyTimeline"));
$("tabForeshadows").addEventListener("click", () => switchProjectTab("foreshadows"));
$("reloadStoryTimelineBtn").addEventListener("click", () => {
  void loadStoryTimeline();
});
$("storyTimelineFilters").addEventListener("click", (event) => {
  const button = event.target.closest("[data-story-type]");
  if (!button) return;
  const st = state.storyTimeline;
  if (st.type === button.dataset.storyType) return;
  st.type = button.dataset.storyType;
  st.offset = 0;
  syncStoryTimelineFilterControls();
  void loadStoryTimeline();
});
$("storyTimelineApplyBtn").addEventListener("click", () => {
  const st = state.storyTimeline;
  st.query = $("storyTimelineSearchInput").value.trim();
  st.from = $("storyTimelineFrom").value.trim();
  st.to = $("storyTimelineTo").value.trim();
  st.includeProposed = $("storyTimelineIncludeProposed").checked;
  st.offset = 0;
  void loadStoryTimeline();
});
$("storyTimelineResetBtn").addEventListener("click", () => {
  const st = state.storyTimeline;
  st.type = "all";
  st.query = "";
  st.from = "";
  st.to = "";
  st.includeProposed = false;
  st.offset = 0;
  syncStoryTimelineFilterControls();
  void loadStoryTimeline();
});
$("storyTimelineSearchInput").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    $("storyTimelineApplyBtn").click();
  }
});
$("storyTimelinePrevBtn").addEventListener("click", () => {
  const st = state.storyTimeline;
  st.offset = Math.max(0, (st.offset || 0) - (st.limit || 100));
  void loadStoryTimeline();
});
$("storyTimelineNextBtn").addEventListener("click", () => {
  const st = state.storyTimeline;
  st.offset = (st.offset || 0) + (st.limit || 100);
  void loadStoryTimeline();
});
$("storyTimelineList").addEventListener("click", (event) => {
  const button = event.target.closest("[data-story-jump-chapter]");
  if (!button) return;
  void openChapterFromOverview(button.dataset.storyJumpChapter);
});
$("tabOutline").addEventListener("click", () => switchProjectTab("outline"));
$("tabWriting").addEventListener("click", () => switchProjectTab("writing"));
$("addSettingBtn").addEventListener("click", () => {
  const preset = SETTING_CATEGORY_ORDER.includes(state.settingsFilter) ? state.settingsFilter : "character";
  openSettingEntryModal("", preset);
});
$("addRelationshipBtn").addEventListener("click", () => openRelationshipModal(""));
$("settingsRelationsAddBtn").addEventListener("click", () => openRelationshipModal(""));
$("previewSettingsContextBtn").addEventListener("click", openSettingsContextPreview);
$("settingsSearchInput").addEventListener("input", (event) => {
  state.settingsSearch = event.target.value;
  renderSettingsLibrary();
});
$("settingsCategoryFilters").addEventListener("click", (event) => {
  const button = event.target.closest("[data-setting-filter]");
  if (!button) return;
  state.settingsFilter = button.dataset.settingFilter;
  renderSettingsLibrary();
});
$("settingsEntryList").addEventListener("click", (event) => {
  const presetButton = event.target.closest("[data-setting-add-preset]");
  if (presetButton) {
    const preset = presetButton.dataset.settingAddPreset;
    openSettingEntryModal("", preset === "all" ? "character" : preset);
    return;
  }
  const card = event.target.closest("[data-setting-open-id]");
  if (card) openSettingEntryModal(card.dataset.settingOpenId);
});
$("settingsRelationList").addEventListener("click", (event) => {
  const row = event.target.closest("[data-relation-open-id]");
  if (row) openRelationshipModal(row.dataset.relationOpenId);
});
$("closeSettingEntryBtn").addEventListener("click", closeSettingEntryModal);
$("cancelSettingEntryBtn").addEventListener("click", closeSettingEntryModal);
$("saveSettingEntryBtn").addEventListener("click", saveSettingEntry);
$("deleteSettingBtn").addEventListener("click", deleteSettingEntry);
$("settingCategorySelect").addEventListener("change", () => updateSettingCategoryUI(false));
$("settingEntryModal").addEventListener("click", (event) => {
  if (event.target === $("settingEntryModal")) closeSettingEntryModal();
});
$("closeRelationshipModalBtn").addEventListener("click", closeRelationshipModal);
$("cancelRelationshipBtn").addEventListener("click", closeRelationshipModal);
$("saveRelationshipBtn").addEventListener("click", saveRelationship);
$("deleteRelationshipBtn").addEventListener("click", deleteRelationship);
$("relationshipModal").addEventListener("click", (event) => {
  if (event.target === $("relationshipModal")) closeRelationshipModal();
});
$("closeSettingsContextBtn").addEventListener("click", closeSettingsContextModal);
$("closeSettingsContextBtnBottom").addEventListener("click", closeSettingsContextModal);
$("settingsContextModal").addEventListener("click", (event) => {
  if (event.target === $("settingsContextModal")) closeSettingsContextModal();
});
$("addCharacterStateBtn").addEventListener("click", () => {
  void openCharacterStateModal();
});
$("characterSearchInput").addEventListener("input", (event) => {
  state.characterSearch = event.target.value;
  renderCharacterStates();
});
const handleCharacterFilterClick = (event) => {
  const button = event.target.closest("[data-character-filter]");
  if (!button) return;
  state.characterFilter = button.dataset.characterFilter || "all";
  renderCharacterStates();
};
$("characterStats").addEventListener("click", handleCharacterFilterClick);
$("characterFilters").addEventListener("click", handleCharacterFilterClick);
$("characterReminder").addEventListener("click", handleCharacterFilterClick);
$("characterStateList").addEventListener("click", (event) => {
  void handleCharacterStateClick(event);
});
$("closeCharacterStateModalBtn").addEventListener("click", closeCharacterStateModal);
$("cancelCharacterStateBtn").addEventListener("click", closeCharacterStateModal);
$("saveCharacterStateBtn").addEventListener("click", saveCharacterStateFromModal);
$("deleteCharacterStateBtn").addEventListener("click", deleteCharacterStateFromModal);
$("characterStateStatusSelect").addEventListener("change", updateCharacterStateModalCopy);
$("characterStateChapterSelect").addEventListener("change", updateCharacterStateModalCopy);
$("characterStateEntrySelect").addEventListener("change", () => {
  if (state.editingCharacterStateId) return;
  const entryId = $("characterStateEntrySelect").value;
  const character = (state.characterStates?.characters || []).find((item) => item.id === entryId);
  if (!character) return;
  $("characterStateChapterSelect").value = defaultCharacterStateChapterId(character);
  $("characterStateLocationInput").value = character.current_location || "";
  updateCharacterStateModalCopy();
});
$("characterStateModal").addEventListener("click", (event) => {
  if (event.target === $("characterStateModal")) closeCharacterStateModal();
});
$("addForeshadowBtn").addEventListener("click", () => openForeshadowModal());
$("foreshadowSearchInput").addEventListener("input", (event) => {
  state.foreshadowSearch = event.target.value;
  renderForeshadowTracker();
});
const handleForeshadowFilterClick = (event) => {
  const button = event.target.closest("[data-foreshadow-filter]");
  if (!button) return;
  const filter = button.dataset.foreshadowFilter;
  if (filter === "proposed") {
    $("foreshadowProposedSection").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  setForeshadowFilter(filter);
};
$("foreshadowStats").addEventListener("click", handleForeshadowFilterClick);
$("foreshadowFilters").addEventListener("click", handleForeshadowFilterClick);
$("foreshadowTrackerList").addEventListener("click", (event) => {
  void handleForeshadowTrackerClick(event);
});
$("foreshadowProposedList").addEventListener("click", (event) => {
  void handleForeshadowTrackerClick(event);
});
$("closeForeshadowModalBtn").addEventListener("click", closeForeshadowModal);
$("cancelForeshadowBtn").addEventListener("click", closeForeshadowModal);
$("saveForeshadowBtn").addEventListener("click", saveForeshadowFromModal);
$("foreshadowOperationSelect").addEventListener("change", updateForeshadowModalCopy);
$("foreshadowModal").addEventListener("click", (event) => {
  if (event.target === $("foreshadowModal")) closeForeshadowModal();
});
$("tabConsistency").addEventListener("click", () => switchProjectTab("consistency"));
$("tabInspiration").addEventListener("click", () => {
  void switchProjectTab("inspiration");
});
$("refreshInspirationBtn").addEventListener("click", () => {
  if (
    state.inspirationDirty &&
    !window.confirm("当前总概要输入有未保存修改，刷新会丢失这些输入，确定继续吗？")
  ) {
    return;
  }
  state.inspirationDirty = false;
  void loadInspiration({ syncForm: true });
});
$("saveInspirationProfileBtn").addEventListener("click", () => {
  void saveInspirationProfile();
});
$("generatePremiseReviewBtn").addEventListener("click", () => {
  void generatePremiseReview();
});
$("generateVolumeGoalsBtn").addEventListener("click", () => {
  void generateVolumeProposal();
});
$("addInspirationGoalBtn").addEventListener("click", () => openInspirationGoalModal());
$("inspirationContent").addEventListener("click", handleInspirationContentClick);
$("inspirationContent").addEventListener("input", (event) => {
  const trackedIds = [
    "inspirationPremise",
    "inspirationProtagonist",
    "inspirationCoreConflict",
    "inspirationDesiredDirection",
  ];
  if (!trackedIds.includes(event.target.id)) return;
  state.inspirationDirty = true;
  updateInspirationProfileMeta();
});
$("closeInspirationGoalModalBtn").addEventListener("click", closeInspirationGoalModal);
$("cancelInspirationGoalBtn").addEventListener("click", closeInspirationGoalModal);
$("saveInspirationGoalBtn").addEventListener("click", () => {
  void saveInspirationGoal();
});
$("deleteInspirationGoalBtn").addEventListener("click", () => {
  void deleteInspirationGoal();
});
$("inspirationGoalModal").addEventListener("click", (event) => {
  if (event.target === $("inspirationGoalModal")) closeInspirationGoalModal();
});
$("inspirationGoalTitleInput").addEventListener("input", () => {
  const error = $("inspirationGoalModalError");
  if (error) error.textContent = "";
});
$("tabWritingStats").addEventListener("click", () => switchProjectTab("writingStats"));
$("refreshWritingStatsBtn").addEventListener("click", () => {
  void loadWritingStats();
});
$("writingStatsRange").addEventListener("click", (event) => {
  const button = event.target.closest("[data-writing-range]");
  if (!button) return;
  setWritingStatsRange(button.dataset.writingRange);
});
$("writingGoalForm").addEventListener("submit", saveWritingGoal);
$("writingGoalForm").addEventListener("click", (event) => {
  const preset = event.target.closest("[data-writing-goal-preset]");
  if (!preset) return;
  $("writingGoalInput").value = preset.dataset.writingGoalPreset;
  updateWritingGoalPresetState();
});
$("writingGoalInput").addEventListener("input", updateWritingGoalPresetState);
$("writingChart").addEventListener("click", (event) => {
  if (!event.target.closest("[data-writing-go-start]")) return;
  void switchProjectTab("writing");
});
$("recheckConsistencyBtn").addEventListener("click", () => {
  void loadConsistency({ notice: "已重新检查。" });
});
$("consistencySearchInput").addEventListener("input", (event) => {
  state.consistencySearch = event.target.value;
  renderConsistency();
});
$("consistencyCategoryFilters").addEventListener("click", (event) => {
  const button = event.target.closest("[data-consistency-category]");
  if (!button) return;
  setConsistencyCategory(button.dataset.consistencyCategory);
});
$("consistencySeverityFilters").addEventListener("click", (event) => {
  const button = event.target.closest("[data-consistency-filter]");
  if (!button) return;
  setConsistencyFilter(button.dataset.consistencyFilter);
});
$("consistencyStats").addEventListener("click", (event) => {
  const button = event.target.closest("[data-consistency-stat]");
  if (!button) return;
  state.consistencyCategory = "all";
  state.consistencyFilter = button.dataset.consistencyStat || "all";
  renderConsistency();
});
$("consistencyReminder").addEventListener("click", (event) => {
  const button = event.target.closest("[data-consistency-reminder-category]");
  if (!button) return;
  state.consistencyCategory = button.dataset.consistencyReminderCategory || "all";
  state.consistencyFilter = "warning";
  renderConsistency();
});
$("consistencyList").addEventListener("click", (event) => {
  void handleConsistencyListClick(event);
});
$("closeConsistencyDismissModalBtn").addEventListener("click", closeConsistencyDismissModal);
$("cancelConsistencyDismissBtn").addEventListener("click", closeConsistencyDismissModal);
$("confirmConsistencyDismissBtn").addEventListener("click", () => {
  void confirmConsistencyDismiss();
});
$("consistencyDismissModal").addEventListener("click", (event) => {
  if (event.target === $("consistencyDismissModal")) closeConsistencyDismissModal();
});
$("overviewContinueBtn").addEventListener("click", () => {
  const next = state.projectOverview?.next_chapter;
  if (next?.id) void openChapterFromOverview(next.id);
});
$("overviewWordSettingsBtn").addEventListener("click", openWordSettingsModal);
$("overviewManageStructureBtn").addEventListener("click", () => void switchProjectTab("structure"));
$("overviewAddVolumeBtn").addEventListener("click", () => openVolumeModal(""));
$("overviewRefreshBtn").addEventListener("click", () => void loadProjectOverview());
$("overviewStatsGrid").addEventListener("click", handleOverviewClick);
$("overviewVolumesList").addEventListener("click", handleOverviewClick);
$("overviewTodosList").addEventListener("click", handleOverviewClick);
$("overviewChapterList").addEventListener("click", handleOverviewClick);
$("overviewChapterFilters").addEventListener("click", (event) => {
  const button = event.target.closest("[data-overview-filter]");
  if (!button) return;
  state.overviewChapterFilter = button.dataset.overviewFilter;
  if (state.projectOverview) renderOverviewChapters(state.projectOverview);
});
$("structureWordSettingsBtn").addEventListener("click", openWordSettingsModal);
$("addVolumeBtn").addEventListener("click", () => openVolumeModal(""));
$("structureAddChapterBtn").addEventListener("click", () =>
  openChapterSettingsModal("create", "")
);
$("structureTree").addEventListener("click", handleStructureClick);
$("closeWordSettingsBtn").addEventListener("click", closeWordSettingsModal);
$("cancelWordSettingsBtn").addEventListener("click", closeWordSettingsModal);
$("saveWordSettingsBtn").addEventListener("click", saveWordSettings);
$("wordSettingsModal").addEventListener("click", (event) => {
  if (event.target === $("wordSettingsModal")) closeWordSettingsModal();
});
$("closeVolumeModalBtn").addEventListener("click", closeVolumeModal);
$("cancelVolumeModalBtn").addEventListener("click", closeVolumeModal);
$("saveVolumeBtn").addEventListener("click", saveVolume);
$("volumeModal").addEventListener("click", (event) => {
  if (event.target === $("volumeModal")) closeVolumeModal();
});
$("closeChapterSettingsBtn").addEventListener("click", closeChapterSettingsModal);
$("cancelChapterSettingsBtn").addEventListener("click", closeChapterSettingsModal);
$("saveChapterSettingsBtn").addEventListener("click", saveChapterSettings);
$("toggleChapterLockFromSettingsBtn").addEventListener("click", toggleChapterLockFromSettings);
$("deleteChapterFromSettingsBtn").addEventListener("click", deleteChapterFromSettings);
$("chapterSettingsModal").addEventListener("click", (event) => {
  if (event.target === $("chapterSettingsModal")) closeChapterSettingsModal();
});
$("testModelBtn").addEventListener("click", testModel);
$("modelSettingsBtn").addEventListener("click", openModelSettings);
$("closeModelSettingsBtn").addEventListener("click", closeModelSettings);
$("saveModelConfigBtn").addEventListener("click", () => saveModelConfig());
$("saveTestModelConfigBtn").addEventListener("click", () =>
  saveModelConfig({ andTest: true })
);
$("modelSettingsModal").addEventListener("click", (event) => {
  if (event.target === $("modelSettingsModal")) closeModelSettings();
});
$("generateOutlineBtn").addEventListener("click", generateOutline);
$("saveOutlineBtn").addEventListener("click", saveOutline);
$("approveOutlineBtn").addEventListener("click", approveOutline);
$("outlineVersionSelect").addEventListener("change", (event) => {
  selectOutline(event.target.value);
});
document.querySelectorAll(".level-tab").forEach((button) => {
  button.addEventListener("click", () => switchOutlineLevel(button.dataset.level));
});
$("outlineTitle").addEventListener("input", () => {
  state.outlineDirty = true;
  setInlineStatus("outlineStatus", "有未保存修改");
});
$("outlineEditor").addEventListener("input", () => {
  state.outlineDirty = true;
  setInlineStatus("outlineStatus", "有未保存修改");
});

/* ---------- 提示词管理 ---------- */

function promptPassesFilter(item) {
  const group = $("promptGroupFilter").value;
  const status = $("promptStatusFilter").value;
  const keyword = $("promptSearchInput").value.trim().toLowerCase();
  if (group && item.group !== group) return false;
  if (status === "custom" && !item.is_custom) return false;
  if (status === "disabled" && !item.disabled) return false;
  if (status === "default" && (item.is_overridden || item.disabled)) return false;
  if (keyword) {
    const haystack = `${item.label} ${item.group} ${item.description} ${item.id}`.toLowerCase();
    if (!haystack.includes(keyword)) return false;
  }
  return true;
}

function currentPromptItem() {
  const items = state.promptManager.data?.items || [];
  return items.find((item) => item.id === state.promptManager.selectedId) || null;
}

async function openPromptManagerModal() {
  $("promptManagerModal").classList.remove("hidden");
  state.promptManager.notice = "";
  state.promptManager.lastError = "";
  await loadPromptManager({ keepSelection: true });
}

function closePromptManagerModal() {
  $("promptManagerModal").classList.add("hidden");
}

async function loadPromptManager({ selectId = "", notice = "", keepSelection = false } = {}) {
  state.promptManager.loading = true;
  try {
    const data = await request("/api/prompts");
    state.promptManager.data = data;
    state.promptManager.lastError = "";
    const items = data.items || [];
    const wanted = selectId || (keepSelection ? state.promptManager.selectedId : "");
    state.promptManager.selectedId = items.some((item) => item.id === wanted)
      ? wanted
      : items[0]?.id || "";
    state.promptManager.dirty = false;
    state.promptManager.editorPromptId = "";
    state.promptManager.notice = notice;
  } catch (error) {
    state.promptManager.lastError = error.message || "加载提示词失败";
  } finally {
    state.promptManager.loading = false;
  }
  renderPromptManager({ syncEditor: true });
}

function renderPromptManager({ syncEditor = false } = {}) {
  const pm = state.promptManager;
  const data = pm.data;
  if (!data) {
    $("promptList").innerHTML = `<p class="hint job-history-message error">${escapeHtml(pm.lastError || "正在加载提示词…")}</p>`;
    $("promptManagerSummary").textContent = "";
    return;
  }
  const groupSelect = $("promptGroupFilter");
  const previousGroup = groupSelect.value;
  groupSelect.innerHTML = '<option value="">全部分组</option>' + (data.groups || [])
    .map((group) => `<option value="${escapeHtml(group.name)}">${escapeHtml(group.name)}（${group.items}）</option>`)
    .join("");
  groupSelect.value = (data.groups || []).some((group) => group.name === previousGroup) ? previousGroup : "";

  const filtered = (data.items || []).filter(promptPassesFilter);
  const stats = data.stats || {};
  $("promptManagerSummary").textContent =
    `共 ${stats.total || 0} 条提示词 · 覆盖 ${stats.overridden || 0} · 停用 ${stats.disabled || 0} · 分组 ${stats.groups || 0}` +
    (pm.notice ? ` · ${pm.notice}` : "");

  const list = filtered.length
    ? filtered.map((item) => {
        const badges = [
          item.is_custom ? '<span class="prompt-badge custom">已覆盖</span>' : "",
          item.disabled ? '<span class="prompt-badge disabled">已停用</span>' : "",
          !item.is_overridden && !item.disabled ? '<span class="prompt-badge default">默认</span>' : "",
        ].filter(Boolean).join("");
        return `
          <button class="prompt-list-item ${item.id === pm.selectedId ? "active" : ""}" type="button" data-prompt-id="${escapeHtml(item.id)}">
            <span class="prompt-list-item-main">
              <strong>${escapeHtml(item.label)}</strong>
              <span class="hint">${escapeHtml(item.group)} · ${escapeHtml(item.id)}</span>
            </span>
            <span class="prompt-list-item-badges">${badges}</span>
          </button>`;
      }).join("")
    : '<p class="hint">没有符合筛选条件的提示词。</p>';
  $("promptList").innerHTML = list;

  const item = currentPromptItem();
  const hasItem = Boolean(item);
  $("promptSaveBtn").disabled = !hasItem || pm.saving || !pm.dirty;
  $("promptResetOneBtn").disabled = !hasItem || pm.saving;
  $("promptEnabledToggle").disabled = !hasItem || pm.saving;
  $("promptEditorInput").disabled = !hasItem || pm.saving;

  if (!item) {
    $("promptEditorTitle").textContent = "选择左侧提示词";
    $("promptEditorBadges").innerHTML = "";
    $("promptEditorDesc").textContent = "";
    $("promptPlaceholderHint").textContent = "";
    $("promptEnabledToggle").checked = true;
    $("promptEditorInput").value = "";
    $("promptDefaultPreview").textContent = "";
    $("promptEditorHint").textContent = pm.lastError || "";
    return;
  }

  $("promptEditorTitle").textContent = item.label;
  $("promptEditorBadges").innerHTML = [
    `<span class="prompt-badge group">${escapeHtml(item.group)}</span>`,
    item.is_overridden ? `<span class="prompt-badge ${item.disabled ? "disabled" : "custom"}">${item.disabled ? "覆盖已停用" : "已覆盖"}</span>` : '<span class="prompt-badge default">使用默认</span>',
  ].join("");
  $("promptEditorDesc").textContent = item.description || "";
  $("promptPlaceholderHint").textContent = (item.placeholders || []).length
    ? `可用占位符：${item.placeholders.map((name) => `{${name}}`).join("、")}（保存时会校验：不可缺失、不可新增未定义占位符）`
    : "此提示词没有占位符；可以直接改写或恢复默认。";
  $("promptDefaultPreview").textContent = item.default_text || "";
  $("promptEnabledToggle").checked = Boolean(item.enabled);
  if (syncEditor || pm.editorPromptId !== item.id) {
    $("promptEditorInput").value = item.override_text || item.default_text || "";
    pm.editorPromptId = item.id;
    pm.dirty = false;
  }
  $("promptEditorHint").textContent = pm.lastError
    ? pm.lastError
    : pm.dirty
      ? "有未保存修改，点击“保存覆盖”后生效；内容留空保存等于恢复默认。"
      : item.enabled ? "当前启用；保存后下一次 AI 调用立即生效。" : "当前已停用：生成时自动回退默认提示词，勾选启用并保存可恢复覆盖。";
  $("promptEditorHint").classList.toggle("error-hint", Boolean(pm.lastError));
}

async function savePromptOverride() {
  const pm = state.promptManager;
  const item = currentPromptItem();
  if (!item || pm.saving) return;
  // 保存中会重渲染面板（同步按钮禁用与已保存覆盖），需先抓取编辑中的内容与启用开关，
  // 否则重渲染会把开关重置成旧值，导致停用/启用保存丢失。
  const content = $("promptEditorInput").value;
  const enabled = $("promptEnabledToggle").checked;
  pm.saving = true;
  pm.lastError = "";
  renderPromptManager();
  try {
    const updated = await request(`/api/prompts/${encodeURIComponent(item.id)}`, {
      method: "PUT",
      body: JSON.stringify({
        content,
        enabled,
      }),
    });
    pm.saving = false;
    await loadPromptManager({ selectId: updated.id, notice: `“${updated.label}”已保存` });
  } catch (error) {
    pm.saving = false;
    pm.lastError = error.message || "保存失败";
    renderPromptManager();
  }
}

async function resetPromptOverride(single) {
  const pm = state.promptManager;
  const item = currentPromptItem();
  if (!item || pm.saving) return;
  if (!window.confirm(single ? `确定把“${item.label}”恢复为默认提示词吗？` : "确定把全部提示词恢复为默认并重新启用吗？")) return;
  pm.saving = true;
  pm.lastError = "";
  try {
    if (single) {
      const updated = await request(`/api/prompts/${encodeURIComponent(item.id)}/reset`, { method: "POST" });
      pm.saving = false;
      await loadPromptManager({ selectId: updated.id, notice: `“${item.label}”已恢复默认` });
    } else {
      await request("/api/prompts/reset-all", { method: "POST" });
      pm.saving = false;
      await loadPromptManager({ notice: "全部提示词已恢复默认" });
    }
  } catch (error) {
    pm.saving = false;
    pm.lastError = error.message || "恢复默认失败";
    renderPromptManager();
  }
}

/* ---------- 写作参数 / 模型性能 ---------- */

const GEN_SETTING_FIELDS = [
  ["gsMaxOutputTokens", "max_output_tokens"],
  ["gsConcurrency", "concurrency"],
  ["gsTimeoutSeconds", "timeout_seconds"],
  ["gsChapterMinWords", "chapter_min_words"],
  ["gsChapterMaxWords", "chapter_max_words"],
  ["gsContextTokenLimit", "context_token_limit"],
  ["gsRepairViewChars", "repair_view_chars"],
  ["gsContextMaxEntities", "context_max_entities"],
  ["gsContextMaxForeshadows", "context_max_foreshadows"],
  ["gsProjectTokenBudget", "project_token_budget"],
  ["gsChapterTokenBudget", "chapter_token_budget"],
  ["gsContextCacheTtl", "context_cache_ttl_seconds"],
  ["gsTitleMaxChars", "precheck_title_max_chars"],
  ["gsPlantQuota", "precheck_foreshadow_plant_quota"],
];
const GEN_SETTING_LABELS = {
  max_output_tokens: "输出上限",
  concurrency: "并发数",
  timeout_seconds: "超时时间",
  chapter_min_words: "章节最小字数",
  chapter_max_words: "章节最大字数",
  context_token_limit: "上下文 token 上限",
  repair_view_chars: "修复视图字数",
  context_max_entities: "上下文实体上限",
  context_max_foreshadows: "上下文伏笔上限",
  project_token_budget: "项目 token 预算",
  chapter_token_budget: "单章 token 预算",
  context_cache_ttl_seconds: "上下文缓存 TTL",
  precheck_title_max_chars: "章节标题最大长度",
  precheck_foreshadow_plant_quota: "单章新埋伏笔配额",
};
const OVERRIDE_KEY_LABELS = {
  max_output_tokens: "输出上限 tokens",
  concurrency: "并发数",
  timeout_seconds: "超时秒数",
  chapter_min_words: "章节最小字数",
  chapter_max_words: "章节最大字数",
  context_token_limit: "上下文 token 上限",
  repair_view_chars: "修复视图字数",
  context_max_entities: "上下文实体上限",
  context_max_foreshadows: "上下文伏笔上限",
};

function flattenOverrides(overrides) {
  const rows = [];
  for (const entry of overrides || []) {
    const values = entry.values || {};
    for (const [key, value] of Object.entries(values)) {
      rows.push({
        scope: entry.scope === "model" ? "model" : "provider",
        match: entry.match || "",
        key,
        value: value === null || value === undefined ? "" : String(value),
      });
    }
  }
  return rows;
}

function renderGenerationSettingsSummary() {
  const gs = state.generationSettings;
  const data = gs.data;
  const hint = $("generationSettingsHint");
  if (hint) {
    hint.textContent = gs.error || gs.notice || "";
    hint.classList.toggle("error-hint", Boolean(gs.error));
  }
  if (!data) {
    $("generationSettingsSummary").textContent = gs.error || (gs.loading ? "正在读取写作参数…" : "写作参数尚未加载");
    $("generationSettingsSummary").classList.toggle("error-hint", Boolean(gs.error));
    return;
  }
  const effective = data.effective || {};
  const context = data.context || {};
  const matched = effective.matched_overrides || [];
  const matchedText = matched.length
    ? matched.map((item) => `${item.scope === "model" ? "模型" : "供应商"}「${item.match}」`).join("、")
    : "无";
  $("generationSettingsSummary").textContent =
    `当前模型：${context.model || "未设置"} · 接口：${context.base_url || "未设置"}（模型设置超时 ${context.model_timeout || "—"} 秒）` +
    `｜生效值：输出上限 ${effective.max_output_tokens} tokens · 并发 ${effective.concurrency} · 超时 ${effective.timeout_seconds ?? "跟随模型设置"} 秒` +
    ` · 章节 ${effective.chapter_min_words}–${effective.chapter_max_words} 字 · 上下文 ${effective.context_token_limit} tokens · 修复视图 ${effective.repair_view_chars} 字` +
    ` · 语义上下文召回：${effective.context_semantic_enabled ? "开启" : "关闭"}` +
    ` · token 预算：项目 ${effective.project_token_budget ? effective.project_token_budget : "不限"} / 单章 ${effective.chapter_token_budget ? effective.chapter_token_budget : "不限"}` +
    ` · 上下文缓存 TTL ${effective.context_cache_ttl_seconds ?? 0} 秒` +
    ` · 预检短路：${effective.precheck_short_circuit === false ? "关闭" : "开启"}` +
    ` · 审稿二次复判：${effective.review_consensus_recheck === false ? "关闭" : "开启"}` +
    ` · 命中覆盖：${matchedText}` +
    (gs.notice ? `｜${gs.notice}` : "") +
    (gs.error ? `｜${gs.error}` : "");
  $("generationSettingsSummary").classList.toggle("error-hint", Boolean(gs.error));
}

function renderOverrideRows() {
  const rows = state.generationSettings.overrides || [];
  if (!rows.length) {
    $("overrideList").innerHTML = '<p class="hint">还没有按供应商/模型覆盖，当前全部使用上方全局参数。</p>';
    return;
  }
  const keyOptions = Object.entries(OVERRIDE_KEY_LABELS)
    .map(([key, label]) => `<option value="${key}">${escapeHtml(label)}</option>`)
    .join("");
  $("overrideList").innerHTML = rows.map((row, index) => `
    <div class="override-row" data-override-index="${index}">
      <label>范围
        <select data-override-field="scope">
          <option value="provider" ${row.scope === "provider" ? "selected" : ""}>供应商</option>
          <option value="model" ${row.scope === "model" ? "selected" : ""}>模型</option>
        </select>
      </label>
      <label>匹配值（子串）
        <input data-override-field="match" value="${escapeHtml(row.match)}" placeholder="${row.scope === "model" ? "例如 deepseek-chat" : "例如 api.deepseek.com"}" />
      </label>
      <label>参数
        <select data-override-field="key">${keyOptions}</select>
      </label>
      <label>覆盖值
        <input data-override-field="value" type="${row.key === "timeout_seconds" || row.key !== "" ? "number" : "text"}" min="0" step="1" value="${escapeHtml(row.value)}" placeholder="${row.key === "timeout_seconds" ? "留空=跟随模型设置" : "整数"}" />
      </label>
      <button class="ghost danger override-remove-btn" type="button" data-remove-override="${index}" title="移除这一行">移除</button>
    </div>`).join("");
  rows.forEach((row, index) => {
    const select = $("overrideList").querySelector(`.override-row[data-override-index="${index}"] select[data-override-field="key"]`);
    if (select) select.value = row.key;
  });
}

function populateGenerationSettingsForm() {
  const data = state.generationSettings.data;
  const config = data?.config || {};
  for (const [inputId, key] of GEN_SETTING_FIELDS) {
    const input = $(inputId);
    if (!input) continue;
    const value = config[key];
    input.value = value === null || value === undefined ? "" : value;
  }
  $("gsPrecheckEnabled").checked = config.precheck_enabled !== false;
  $("gsPrecheckShortCircuit").checked = config.precheck_short_circuit !== false;
  $("gsReviewConsensusRecheck").checked = config.review_consensus_recheck !== false;
  $("gsContextSemanticEnabled").checked = config.context_semantic_enabled === true;
  $("gsForbiddenWords").value = (config.precheck_forbidden_words || []).join("\n");
  $("gsMetaPhrases").value = (config.precheck_meta_phrases || []).join("\n");
  state.generationSettings.overrides = flattenOverrides(config.overrides || []);
  renderOverrideRows();
  renderGenerationSettingsSummary();
}

async function openGenerationSettingsModal() {
  $("generationSettingsModal").classList.remove("hidden");
  state.generationSettings.notice = "";
  state.generationSettings.error = "";
  state.generationSettings.data = null;
  state.generationSettings.loading = true;
  populateGenerationSettingsForm();
  try {
    state.generationSettings.data = await request("/api/generation-settings");
  } catch (error) {
    state.generationSettings.error = error.message || "读取写作参数失败";
  } finally {
    state.generationSettings.loading = false;
  }
  populateGenerationSettingsForm();
}

function closeGenerationSettingsModal() {
  $("generationSettingsModal").classList.add("hidden");
}

function collectGenerationSettings() {
  const config = {};
  for (const [inputId, key] of GEN_SETTING_FIELDS) {
    const raw = $(inputId).value.trim();
    if (key === "timeout_seconds") {
      config[key] = raw === "" ? null : Number(raw);
      continue;
    }
    if (raw === "") throw new Error(`“${GEN_SETTING_LABELS[key] || key}”不能为空`);
    config[key] = Number(raw);
  }
  config.precheck_enabled = $("gsPrecheckEnabled").checked;
  config.precheck_short_circuit = $("gsPrecheckShortCircuit").checked;
  config.review_consensus_recheck = $("gsReviewConsensusRecheck").checked;
  config.context_semantic_enabled = $("gsContextSemanticEnabled").checked;
  config.precheck_forbidden_words = $("gsForbiddenWords").value;
  config.precheck_meta_phrases = $("gsMetaPhrases").value;
  const grouped = [];
  const groupMap = new Map();
  for (const [index, row] of (state.generationSettings.overrides || []).entries()) {
    const match = (row.match || "").trim();
    if (!match) throw new Error(`第 ${index + 1} 条覆盖缺少匹配值`);
    const rawValue = String(row.value ?? "").trim();
    if (rawValue === "" && row.key !== "timeout_seconds") {
      throw new Error(`第 ${index + 1} 条覆盖的“${OVERRIDE_KEY_LABELS[row.key] || row.key}”不能为空`);
    }
    const groupKey = `${row.scope}::${match}`;
    let group = groupMap.get(groupKey);
    if (!group) {
      group = { scope: row.scope, match, values: {} };
      groupMap.set(groupKey, group);
      grouped.push(group);
    }
    group.values[row.key] = row.key === "timeout_seconds" && rawValue === "" ? null : Number(rawValue);
  }
  config.overrides = grouped;
  return config;
}

async function saveGenerationSettings() {
  const gs = state.generationSettings;
  if (gs.saving) return;
  let config;
  try {
    config = collectGenerationSettings();
  } catch (error) {
    gs.error = error.message || "参数填写有误";
    renderGenerationSettingsSummary();
    return;
  }
  gs.saving = true;
  gs.error = "";
  gs.notice = "";
  $("saveGenerationSettingsBtn").disabled = true;
  try {
    gs.data = await request("/api/generation-settings", {
      method: "PUT",
      body: JSON.stringify({ config }),
    });
    gs.notice = "参数已保存并立即生效";
  } catch (error) {
    gs.error = error.message || "保存参数失败";
  } finally {
    gs.saving = false;
    $("saveGenerationSettingsBtn").disabled = false;
  }
  if (gs.error) {
    // 保存失败时保留用户刚填的内容，并在底部按钮旁显示错误，避免误以为已重置。
    renderGenerationSettingsSummary();
  } else {
    populateGenerationSettingsForm();
  }
}

async function resetGenerationSettings() {
  const gs = state.generationSettings;
  if (gs.saving) return;
  if (!window.confirm("确定把所有写作参数、审稿前置词表和覆盖规则恢复为默认吗？")) return;
  gs.saving = true;
  gs.error = "";
  gs.notice = "";
  try {
    gs.data = await request("/api/generation-settings/reset", { method: "POST" });
    gs.notice = "已恢复全部默认参数";
  } catch (error) {
    gs.error = error.message || "恢复默认失败";
  } finally {
    gs.saving = false;
  }
  populateGenerationSettingsForm();
}

/* ---------- 动态账本 GC ---------- */

const LEDGER_GC_DEFS = [
  {
    action: "rejected_facts",
    title: "已忽略事实",
    desc: "状态为“已忽略”的人工/模型事实，归档后不再占用上下文。",
    unit: "条",
    renderItem: (item) => `${item.entity_name || "未命名实体"}：${item.content || ""}`,
  },
  {
    action: "recovered_foreshadows",
    title: "已回收伏笔",
    desc: "完整回收链路（埋设/推进/回收）归档为历史记录，后续不再作为活跃伏笔注入。",
    unit: "组",
    renderItem: (item) => `${item.title || item.key}（第 ${item.planted_chapter_no ?? "?"} 章埋设 → 第 ${item.latest_chapter_no ?? "?"} 章回收 · ${item.event_count} 条事件）`,
  },
  {
    action: "inactive_characters",
    title: "长期离场角色",
    desc: "最近状态为 inactive（离场/暂退）且超过静默章节阈值未再登场的人物设定，归档后不再进入角色状态与设定上下文。",
    unit: "人",
    renderItem: (item) => `${item.name}（最后状态在第 ${item.last_chapter_no} 章 · 已静默 ${item.gap} 章）`,
  },
  {
    action: "resolved_threats",
    title: "已解决威胁",
    desc: "名称标记为 threat 且内容或状态字段显示已解除/解决/击败等的已确认威胁事实组。",
    unit: "组",
    renderItem: (item) => `${item.name}（${item.event_count} 条事实：${item.latest_content || ""}）`,
  },
];

async function openLedgerGcModal() {
  if (!state.currentProject) return;
  $("ledgerGcModal").classList.remove("hidden");
  state.ledgerGc.notice = "";
  state.ledgerGc.error = "";
  state.ledgerGc.selected = [];
  await loadLedgerGcPreview();
}

function closeLedgerGcModal() {
  $("ledgerGcModal").classList.add("hidden");
  if (state.currentProject && !$("projectFactsModal").classList.contains("hidden")) {
    void loadProjectFacts();
  }
}

async function loadLedgerGcPreview() {
  if (!state.currentProject) return;
  const lg = state.ledgerGc;
  const gap = Math.max(1, Math.min(100, parseInt($("ledgerGcStaleGapInput").value, 10) || 8));
  $("ledgerGcStaleGapInput").value = gap;
  lg.loading = true;
  lg.error = "";
  renderLedgerGc();
  try {
    const preview = await request(`/api/projects/${state.currentProject.id}/ledger-gc/preview?stale_gap=${gap}`);
    lg.preview = preview;
    lg.selected = lg.selected.filter((action) => (preview.candidates?.[action]?.count || 0) > 0);
  } catch (error) {
    lg.error = error.message || "账本 GC 扫描失败";
    lg.preview = null;
  } finally {
    lg.loading = false;
  }
  renderLedgerGc();
}

function renderLedgerGc() {
  const lg = state.ledgerGc;
  const preview = lg.preview;
  const applyBtn = $("applyLedgerGcBtn");
  if (!preview) {
    $("ledgerGcSummary").textContent = lg.loading ? "正在扫描账本…" : "";
    $("ledgerGcCandidates").innerHTML = `<p class="hint ${lg.error ? "job-history-message error" : ""}">${escapeHtml(lg.error || "正在扫描账本…")}</p>`;
    applyBtn.disabled = true;
    $("ledgerGcHint").textContent = "";
    return;
  }
  const active = preview.active || {};
  const archived = preview.archived || {};
  $("ledgerGcSummary").textContent =
    `当前进度到第 ${preview.progress_chapter_no || 0} 章 · 角色静默阈值 ${preview.stale_gap} 章 · ` +
    `活跃：已确认事实 ${active.facts_confirmed || 0} / 待确认 ${active.facts_proposed || 0} · 实体 ${active.entities || 0} · 未回收伏笔 ${active.open_foreshadows || 0} · 活跃角色 ${active.characters || 0} · 活跃威胁 ${active.threats || 0}` +
    `｜已归档：事实 ${archived.facts || 0} · 角色 ${archived.characters || 0}`;
  const cards = LEDGER_GC_DEFS.map((def) => {
    const data = preview.candidates?.[def.action] || { count: 0, items: [] };
    const count = Number(data.count || 0);
    const checked = lg.selected.includes(def.action);
    const items = (data.items || []).slice(0, 6).map((item) => `<li>${escapeHtml(def.renderItem(item))}</li>`).join("");
    return `
      <section class="ledger-gc-card ${count ? "" : "empty"}">
        <div class="ledger-gc-card-head">
          <label class="ledger-gc-check">
            <input type="checkbox" data-gc-action="${def.action}" ${checked ? "checked" : ""} ${count === 0 || lg.applying ? "disabled" : ""} />
            <strong>${escapeHtml(def.title)}</strong>
            <span class="ledger-gc-count">${count} ${def.unit}${data.event_count ? ` · ${data.event_count} 条事件` : ""}</span>
          </label>
        </div>
        <p class="hint">${escapeHtml(def.desc)}</p>
        ${items ? `<ul class="ledger-gc-items">${items}</ul>` : '<p class="hint">当前没有可归档项。</p>'}
        ${count > (data.items || []).length ? `<p class="hint">仅预览前 ${(data.items || []).length} 项，单次应用每类最多处理 30 项。</p>` : ""}
      </section>`;
  }).join("");
  $("ledgerGcCandidates").innerHTML = cards;
  applyBtn.disabled = lg.applying || lg.loading || !lg.selected.length;
  applyBtn.textContent = lg.applying ? "正在归档…" : `归档选中项（${lg.selected.length} 类）`;
  $("ledgerGcHint").textContent = lg.error || lg.notice || (preview.total_actions ? `共扫描到 ${preview.total_actions} 项可整理内容；勾选后会按类批量归档。` : "账本很干净，当前没有需要归档的内容。");
  $("ledgerGcHint").classList.toggle("error-hint", Boolean(lg.error));
}

async function applyLedgerGc() {
  const lg = state.ledgerGc;
  if (!state.currentProject || !lg.preview || !lg.selected.length || lg.applying) return;
  const labels = lg.selected.map((action) => {
    const def = LEDGER_GC_DEFS.find((item) => item.action === action);
    const count = lg.preview.candidates?.[action]?.count || 0;
    return `${def?.title || action} ${count} 项`;
  }).join("、");
  if (!window.confirm(`确定归档以下内容吗？${labels}。归档不会删除原始记录，但会从后续上下文注入中移除。`)) return;
  lg.applying = true;
  lg.error = "";
  lg.notice = "";
  renderLedgerGc();
  try {
    const result = await request(`/api/projects/${state.currentProject.id}/ledger-gc/apply`, {
      method: "POST",
      body: JSON.stringify({ actions: lg.selected, stale_gap: lg.preview.stale_gap || 8 }),
    });
    lg.preview = result.preview;
    const appliedCount = result.applied || {};
    lg.notice = `已归档：已忽略事实 ${appliedCount.rejected_facts || 0} 条 · 已回收伏笔 ${appliedCount.recovered_foreshadows || 0} 组（${appliedCount.recovered_foreshadow_events || 0} 条事件） · 离场角色 ${appliedCount.inactive_characters || 0} 人 · 已解决威胁 ${appliedCount.resolved_threats || 0} 组（${appliedCount.resolved_threat_events || 0} 条事件）`;
    lg.selected = [];
    if (state.currentChapter) await loadFacts(state.currentChapter.id);
    refreshOverviewIfOpen();
    if (state.activeTab === "characters") void loadCharacterStates();
    if (state.activeTab === "settings") void loadSettingsLibrary();
  } catch (error) {
    lg.error = error.message || "归档失败";
  } finally {
    lg.applying = false;
  }
  renderLedgerGc();
}

checkHealth();
loadProjects().catch((error) => {
  setStatus("apiStatus", error.message, "error");
});
