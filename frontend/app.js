const state = {
  projects: [],
  currentProject: null,
  chapters: [],
  currentChapter: null,
  chapterDirty: false,
  outlines: [],
  currentOutline: null,
  outlineDirty: false,
  activeTab: "outline",
};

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

function hasUnsavedChanges() {
  return state.chapterDirty || state.outlineDirty;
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
  } catch (error) {
    setStatus("modelStatus", "模型不可用", "error");
    window.alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "测试模型";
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
      const meta = project.genre || project.logline || "未填写题材和简介";
      return `
        <button class="project-item ${active}" data-project-id="${project.id}">
          <span class="item-title">${escapeHtml(project.title)}</span>
          <span class="item-meta">${escapeHtml(meta)}</span>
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

function switchTab(tab) {
  state.activeTab = tab;
  $("tabOutline").classList.toggle("active", tab === "outline");
  $("tabWriting").classList.toggle("active", tab === "writing");
  $("outlinePanel").classList.toggle("hidden", tab !== "outline");
  $("writingPanel").classList.toggle("hidden", tab !== "writing");
}

async function selectProject(projectId) {
  if (hasUnsavedChanges() && !window.confirm("当前内容有未保存修改，切换项目后将丢失，确定继续吗？")) {
    return;
  }

  state.currentProject = state.projects.find((p) => p.id === projectId) || null;
  state.currentChapter = null;
  state.chapterDirty = false;
  state.outlines = [];
  state.currentOutline = null;
  state.outlineDirty = false;

  if (!state.currentProject) return;

  $("emptyState").classList.add("hidden");
  $("chapterWorkspace").classList.remove("hidden");
  $("currentProjectName").textContent = state.currentProject.title;
  $("currentProjectMeta").textContent =
    [state.currentProject.genre, state.currentProject.logline].filter(Boolean).join(" · ") ||
    "暂无题材和简介";

  switchTab("outline");
  resetOutlinePanel();
  resetChapterPanel();

  await Promise.all([loadOutlines(), loadChapters()]);
}

function resetChapterPanel() {
  $("chapterList").innerHTML = '<p class="empty">加载中…</p>';
  $("currentChapterTitle").textContent = "未选择章节";
  $("versionInfo").textContent = "";
  $("chapterEditor").value = "";
  $("chapterEditor").disabled = true;
  $("saveChapter").disabled = true;
  $("saveStatus").textContent = "";
}

async function loadChapters() {
  if (!state.currentProject) return;
  state.chapters = await request(
    `/api/chapters/project/${state.currentProject.id}`
  );
  renderChapters();
}

function renderChapters() {
  const list = $("chapterList");
  if (!state.chapters.length) {
    list.innerHTML = '<p class="empty">还没有章节，先新增第一章。</p>';
    return;
  }

  list.innerHTML = state.chapters
    .map((chapter) => {
      const active = state.currentChapter?.id === chapter.id ? "active" : "";
      return `
        <button class="chapter-item ${active}" data-chapter-id="${chapter.id}">
          <span class="item-title">第 ${chapter.chapter_no} 章 · ${escapeHtml(chapter.title || "未命名")}</span>
          <span class="item-meta">${chapter.word_count || 0} 字 · ${escapeHtml(chapter.status)}</span>
        </button>
      `;
    })
    .join("");

  list.querySelectorAll("[data-chapter-id]").forEach((button) => {
    button.addEventListener("click", () => selectChapter(button.dataset.chapterId));
  });
}

async function selectChapter(chapterId) {
  if (state.chapterDirty && !window.confirm("当前章节有未保存修改，切换后将丢失，确定继续吗？")) {
    return;
  }

  state.currentChapter = state.chapters.find((c) => c.id === chapterId) || null;
  state.chapterDirty = false;
  if (!state.currentChapter) return;

  $("currentChapterTitle").textContent =
    `第 ${state.currentChapter.chapter_no} 章 · ${state.currentChapter.title || "未命名"}`;
  $("chapterEditor").disabled = true;
  $("chapterEditor").value = "加载中…";
  $("saveChapter").disabled = true;
  $("saveStatus").textContent = "";

  const content = await request(`/api/chapters/${chapterId}/content`);
  $("chapterEditor").value = content.content_md || "";
  $("chapterEditor").disabled = false;
  $("saveChapter").disabled = false;
  $("versionInfo").textContent = content.version_no
    ? `当前版本 v${content.version_no} · ${content.word_count} 字`
    : "尚无保存版本";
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

async function saveCurrentChapter() {
  if (!state.currentChapter) return;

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
    setInlineStatus("saveStatus", `已保存为 v${version.version_no}`, "success");
    $("versionInfo").textContent = `当前版本 v${version.version_no}`;
    await loadChapters();
  } catch (error) {
    setInlineStatus("saveStatus", error.message, "error");
  } finally {
    $("saveChapter").disabled = false;
  }
}

function resetOutlinePanel() {
  $("outlineVersionSelect").innerHTML = '<option value="">暂无版本</option>';
  $("outlineTitle").value = "";
  $("outlineEditor").value = "";
  $("outlineTitle").disabled = true;
  $("outlineEditor").disabled = true;
  $("saveOutlineBtn").disabled = true;
  $("approveOutlineBtn").disabled = true;
  $("generateOutlineBtn").disabled = false;
  setInlineStatus("outlineStatus", "");
}

async function loadOutlines() {
  if (!state.currentProject) return;
  state.outlines = await request(
    `/api/outlines/project/${state.currentProject.id}?level=L1`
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

  $("outlineTitle").value = outline.title || "";
  $("outlineEditor").value = outline.content_md || "";
  $("outlineTitle").disabled = outline.locked;
  $("outlineEditor").disabled = outline.locked;
  $("saveOutlineBtn").disabled = outline.locked;
  $("approveOutlineBtn").disabled = outline.locked || outline.status === "approved";

  if (outline.locked) {
    setInlineStatus("outlineStatus", `v${outline.version_no} 已批准锁定`, "success");
  } else {
    setInlineStatus("outlineStatus", `v${outline.version_no} 草稿，可编辑保存`);
  }
}

async function generateOutline() {
  if (!state.currentProject) return;

  const instruction = $("outlineInstruction").value.trim();
  const button = $("generateOutlineBtn");
  button.disabled = true;
  button.textContent = "生成中，请稍候…";
  setInlineStatus("outlineStatus", "正在调用模型生成 L1 总纲，可能需要数十秒…");

  try {
    const outline = await request(
      `/api/outlines/project/${state.currentProject.id}/generate-l1`,
      {
        method: "POST",
        body: JSON.stringify({ instruction: instruction || null }),
      }
    );

    state.outlineDirty = false;
    await loadOutlines();
    selectOutline(outline.id);
    setInlineStatus("outlineStatus", `已生成 v${outline.version_no}，可编辑后批准`, "success");
  } catch (error) {
    setInlineStatus("outlineStatus", error.message, "error");
    window.alert(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "生成 L1 总纲";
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
  if (!window.confirm("批准后该版本将锁定，后续生成章节规划时会以它为准。确定批准吗？")) return;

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
  } catch (error) {
    window.alert(error.message);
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
$("chapterForm").addEventListener("submit", createChapter);
$("saveChapter").addEventListener("click", saveCurrentChapter);
$("chapterEditor").addEventListener("input", () => {
  state.chapterDirty = true;
  setInlineStatus("saveStatus", "有未保存修改");
});

$("tabOutline").addEventListener("click", () => switchTab("outline"));
$("tabWriting").addEventListener("click", () => switchTab("writing"));
$("testModelBtn").addEventListener("click", testModel);
$("generateOutlineBtn").addEventListener("click", generateOutline);
$("saveOutlineBtn").addEventListener("click", saveOutline);
$("approveOutlineBtn").addEventListener("click", approveOutline);
$("outlineVersionSelect").addEventListener("change", (event) => {
  selectOutline(event.target.value);
});
$("outlineTitle").addEventListener("input", () => {
  state.outlineDirty = true;
  setInlineStatus("outlineStatus", "有未保存修改");
});
$("outlineEditor").addEventListener("input", () => {
  state.outlineDirty = true;
  setInlineStatus("outlineStatus", "有未保存修改");
});

checkHealth();
loadProjects().catch((error) => {
  setStatus("apiStatus", error.message, "error");
});
