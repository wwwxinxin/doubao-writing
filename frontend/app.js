const state = {
  projects: [],
  currentProject: null,
  chapters: [],
  currentChapter: null,
  dirty: false,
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
  el.textContent = text;
  el.className = type ? `badge ${type}` : "badge";
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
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
      setStatus("modelStatus", "未配置模型，仅可手动写作", "muted");
    }
  } catch (_) {
    setStatus("modelStatus", "模型状态未知", "error");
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

async function selectProject(projectId) {
  if (state.dirty && !window.confirm("当前章节有未保存修改，切换后将丢失，确定继续吗？")) {
    return;
  }

  state.currentProject = state.projects.find((p) => p.id === projectId) || null;
  state.currentChapter = null;
  state.dirty = false;

  if (!state.currentProject) return;

  $("emptyState").classList.add("hidden");
  $("chapterWorkspace").classList.remove("hidden");
  $("currentProjectName").textContent = state.currentProject.title;
  $("currentProjectMeta").textContent =
    [state.currentProject.genre, state.currentProject.logline].filter(Boolean).join(" · ") ||
    "暂无题材和简介";

  await loadChapters();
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
  if (state.dirty && !window.confirm("当前章节有未保存修改，切换后将丢失，确定继续吗？")) {
    return;
  }

  state.currentChapter = state.chapters.find((c) => c.id === chapterId) || null;
  state.dirty = false;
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
  $("saveStatus").className = "save-status";
  $("saveStatus").textContent = "保存中…";
  $("saveChapter").disabled = true;

  try {
    const version = await request(
      `/api/chapters/${state.currentChapter.id}/content`,
      {
        method: "PUT",
        body: JSON.stringify({
          content_md: content,
          label: null,
        }),
      }
    );

    state.dirty = false;
    $("saveStatus").className = "save-status success";
    $("saveStatus").textContent = `已保存为 v${version.version_no}`;
    $("versionInfo").textContent = `当前版本 v${version.version_no}`;
    await loadChapters();
  } catch (error) {
    $("saveStatus").className = "save-status error";
    $("saveStatus").textContent = error.message;
  } finally {
    $("saveChapter").disabled = false;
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
  state.dirty = true;
  $("saveStatus").className = "save-status";
  $("saveStatus").textContent = "有未保存修改";
});

checkHealth();
loadProjects().catch((error) => {
  setStatus("apiStatus", error.message, "error");
});
