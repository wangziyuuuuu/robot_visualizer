const PAGE_SIZE = 6;
const ACTION_CHART_CONFIGS = [
  { side: "left", kind: "position", title: "左臂 - 位置" },
  { side: "left", kind: "rotation", title: "左臂 - 姿态" },
  { side: "left", kind: "gripper", title: "左臂 - 夹爪" },
  { side: "right", kind: "position", title: "右臂 - 位置" },
  { side: "right", kind: "rotation", title: "右臂 - 姿态" },
  { side: "right", kind: "gripper", title: "右臂 - 夹爪" },
];

const ACTION_3D_CAMERAS = {
  left: {
    position: {
      eye: { x: -1.75, y: -0.45, z: 0.25 },
    },
    rotation: {
      eye: { x: -1.75, y: -0.45, z: 0.25 },
    },
  },
  right: {
    position: {
      eye: { x: 1.75, y: 0.45, z: 0.25 },
    },
    rotation: {
      eye: { x: 1.75, y: 0.45, z: 0.25 },
    },
  },
};

const state = {
  manifest: null,
  selectedTask: null,
  selectedDate: null,
  selectedDayManifest: null,
  page: 1,
  dayCache: new Map(),
  observer: null,
  detail: {
    episode: null,
    action: null,
    rafId: null,
    syncTimer: null,
    isSeeking: false,
    wasPlayingBeforeSeek: false,
    playbackRate: 1,
    currentActionKey: "",
    pendingSeekTime: null,
    objectUrls: [],
    abortController: null,
    openSerial: 0,
  },
};

const el = {
  status: document.querySelector("#status"),
  breadcrumbs: document.querySelector("#breadcrumbs"),
  taskView: document.querySelector("#task-view"),
  dateView: document.querySelector("#date-view"),
  episodeView: document.querySelector("#episode-view"),
  emptyView: document.querySelector("#empty-view"),
  taskGrid: document.querySelector("#task-grid"),
  dateGrid: document.querySelector("#date-grid"),
  episodeGrid: document.querySelector("#episode-grid"),
  episodeTitle: document.querySelector("#episode-title"),
  episodeSummary: document.querySelector("#episode-summary"),
  pagerTop: document.querySelector("#pager-top"),
  pagerBottom: document.querySelector("#pager-bottom"),
  overlay: document.querySelector("#episode-overlay"),
  detailClose: document.querySelector("#detail-close"),
  detailTitle: document.querySelector("#detail-title"),
  detailMeta: document.querySelector("#detail-meta"),
  detailPlayToggle: document.querySelector("#detail-play-toggle"),
  detailSeek: document.querySelector("#detail-seek"),
  detailTime: document.querySelector("#detail-time"),
  rateButtons: document.querySelectorAll(".rate-group button"),
};

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
window.addEventListener("hashchange", routeFromHash);

async function init() {
  initDetailControls();
  setStatus("加载任务索引...");
  try {
    state.manifest = await fetchJson("manifest.json");
    setStatus("");
    routeFromHash();
  } catch (error) {
    showLoadError(error);
  }
}

async function routeFromHash() {
  if (!state.manifest) return;

  const route = parseHash();
  state.selectedTask = findTask(route.taskId);
  state.selectedDate = route.date || null;
  state.page = route.page || 1;

  if (!state.selectedTask) {
    showTaskView();
    return;
  }

  if (!state.selectedDate) {
    showDateView();
    return;
  }

  await showEpisodeView();
}

function parseHash() {
  const raw = decodeURIComponent(window.location.hash.replace(/^#\/?/, ""));
  if (!raw) return {};
  const parts = raw.split("/").filter(Boolean);

  if (parts[0] !== "task") return {};
  const taskId = parts[1] || null;
  const date = parts[2] || null;
  const page = Math.max(1, Number.parseInt(parts[3] || "1", 10) || 1);
  return { taskId, date, page };
}

function setHash(parts) {
  window.location.hash = parts.length ? `#/${parts.join("/")}` : "#/";
}

function findTask(taskId) {
  if (!taskId) return null;
  return state.manifest.tasks.find((task) => task.task_id === taskId) || null;
}

function showTaskView() {
  cleanupVideos();
  showOnly(el.taskView);
  renderBreadcrumbs([]);
  el.taskGrid.replaceChildren();

  const tasks = [...(state.manifest.tasks || [])].sort((a, b) =>
    a.task_id.localeCompare(b.task_id),
  );

  if (!tasks.length) {
    showOnly(el.emptyView);
    return;
  }

  const fragment = document.createDocumentFragment();
  for (const task of tasks) {
    const totalEpisodes = (task.dates || []).reduce(
      (sum, item) => sum + Number(item.episode_count || 0),
      0,
    );
    const card = buttonCard("task-card");
    card.innerHTML = `
      <h3>${escapeHtml(task.task_name || task.task_id)}</h3>
      <p class="description">${escapeHtml(task.description || "暂无描述")}</p>
      <div class="stats">
        <span class="stat">${(task.dates || []).length} 天数据</span>
        <span class="stat">${totalEpisodes} episodes</span>
      </div>
    `;
    card.addEventListener("click", () => setHash(["task", task.task_id]));
    fragment.appendChild(card);
  }
  el.taskGrid.appendChild(fragment);
}

function showDateView() {
  cleanupVideos();
  showOnly(el.dateView);
  renderBreadcrumbs([
    { label: state.selectedTask.task_name || state.selectedTask.task_id, current: true },
  ]);
  el.dateGrid.replaceChildren();

  const dates = [...(state.selectedTask.dates || [])].sort((a, b) =>
    String(a.date).localeCompare(String(b.date)),
  );

  const fragment = document.createDocumentFragment();
  for (const item of dates) {
    const card = buttonCard("date-card");
    card.innerHTML = `
      <h3>${escapeHtml(item.date)}</h3>
      <div class="stats">
        <span class="stat">${Number(item.episode_count || 0)} episodes</span>
      </div>
    `;
    card.addEventListener("click", () =>
      setHash(["task", state.selectedTask.task_id, item.date, "1"]),
    );
    fragment.appendChild(card);
  }
  el.dateGrid.appendChild(fragment);
}

async function showEpisodeView() {
  cleanupVideos();
  showOnly(el.episodeView);
  renderBreadcrumbs([
    {
      label: state.selectedTask.task_name || state.selectedTask.task_id,
      onClick: () => setHash(["task", state.selectedTask.task_id]),
    },
    { label: state.selectedDate, current: true },
  ]);

  setStatus("加载 episode 列表...");
  try {
    state.selectedDayManifest = await loadDayManifest(
      state.selectedTask.task_id,
      state.selectedDate,
    );
    setStatus("");
  } catch (error) {
    setStatus("");
    el.episodeGrid.innerHTML = `<div class="empty"><h2>加载失败</h2><p>${escapeHtml(error.message)}</p></div>`;
    return;
  }

  renderEpisodePage();
}

async function loadDayManifest(taskId, date) {
  const cacheKey = `${taskId}/${date}`;
  if (state.dayCache.has(cacheKey)) return state.dayCache.get(cacheKey);
  const manifestUrl = `task_manifests/${taskId}/${date}.json`;
  const data = await fetchJson(manifestUrl);
  data.episodes = [...(data.episodes || [])].sort((a, b) =>
    String(a.episode_id).localeCompare(String(b.episode_id)),
  ).map((episode) => resolveEpisodeAssetPaths(episode, manifestUrl));
  state.dayCache.set(cacheKey, data);
  return data;
}

function resolveEpisodeAssetPaths(episode, manifestUrl) {
  const baseUrl = new URL(manifestUrl, window.location.href);
  const resolved = { ...episode };
  resolved.thumb = episode.thumb ? new URL(episode.thumb, baseUrl).href : "";
  resolved.action = episode.action
    ? new URL(episode.action, baseUrl).href
    : "";
  resolved.videos = Object.fromEntries(
    Object.entries(episode.videos || {}).map(([key, value]) => [
      key,
      new URL(value, baseUrl).href,
    ]),
  );
  return resolved;
}

function renderEpisodePage() {
  cleanupVideos();

  const episodes = state.selectedDayManifest.episodes || [];
  const totalPages = Math.max(1, Math.ceil(episodes.length / PAGE_SIZE));
  state.page = clamp(state.page, 1, totalPages);
  const start = (state.page - 1) * PAGE_SIZE;
  const pageItems = episodes.slice(start, start + PAGE_SIZE);

  el.episodeTitle.textContent = `${state.selectedTask.task_name || state.selectedTask.task_id} / ${state.selectedDate}`;
  el.episodeSummary.textContent = `${episodes.length} episodes`;
  renderPager(totalPages);

  el.episodeGrid.replaceChildren();
  const fragment = document.createDocumentFragment();
  for (const [index, episode] of pageItems.entries()) {
    fragment.appendChild(createEpisodeCard(episode, start + index + 1));
  }
  el.episodeGrid.appendChild(fragment);
  setupVideoObserver();
}

function createEpisodeCard(episode, serial) {
  const card = document.createElement("article");
  card.className = "episode-card";
  card.tabIndex = 0;
  card.innerHTML = `
    <div class="thumb-wrap">
      <video class="thumb-video" muted loop playsinline preload="none" data-src="${escapeAttribute(episode.thumb || "")}"></video>
    </div>
    <div class="episode-body">
      <p class="episode-id">#${serial} ${escapeHtml(shortEpisodeId(episode.episode_id))}</p>
      <div class="episode-meta">${formatDuration(episode.duration_seconds)}</div>
    </div>
  `;

  card.addEventListener("click", () => openEpisodeDetail(episode));
  card.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      openEpisodeDetail(episode);
    }
  });
  return card;
}

function initDetailControls() {
  el.detailClose.addEventListener("click", closeEpisodeDetail);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !el.overlay.classList.contains("hidden")) {
      closeEpisodeDetail();
    }
  });
  el.detailPlayToggle.addEventListener("click", toggleMasterPlayback);
  el.detailSeek.addEventListener("pointerdown", beginDetailSeek);
  el.detailSeek.addEventListener("input", () => {
    if (!state.detail.isSeeking) beginDetailSeek();
    const seekTime = Number(el.detailSeek.value);
    seekAllVideos(seekTime);
    updateActionChartsAt(seekTime, { force: true });
    updateTimeLabel();
  });
  el.detailSeek.addEventListener("change", () => {
    finishDetailSeek(Number(el.detailSeek.value));
  });
  el.detailSeek.addEventListener("pointerup", () => {
    finishDetailSeek(Number(el.detailSeek.value));
  });
  el.detailSeek.addEventListener("pointercancel", () => {
    finishDetailSeek(Number(el.detailSeek.value));
  });
  for (const button of el.rateButtons) {
    button.addEventListener("click", () => setPlaybackRate(Number(button.dataset.rate)));
  }
}

async function openEpisodeDetail(episode) {
  console.log("episode clicked", episode);
  cleanupVideos();
  closeEpisodeDetail({ keepOverlayHidden: true });

  const openSerial = state.detail.openSerial + 1;
  state.detail.openSerial = openSerial;
  state.detail.episode = episode;
  state.detail.action = null;
  state.detail.isSeeking = false;
  state.detail.wasPlayingBeforeSeek = false;
  state.detail.currentActionKey = "";
  state.detail.pendingSeekTime = null;
  state.detail.abortController = new AbortController();
  el.detailSeek.value = "0";
  el.detailSeek.max = "0";
  el.detailTime.textContent = "0.0 / 0.0s";
  el.detailPlayToggle.textContent = "播放";
  setPlaybackRate(state.detail.playbackRate);

  el.detailTitle.textContent = shortEpisodeId(episode.episode_id || "Episode Detail");
  el.detailMeta.innerHTML = `
    <div><strong>episode_id</strong>: ${escapeHtml(episode.episode_id || "")}</div>
    <div><strong>时长</strong>: ${escapeHtml(formatDuration(episode.duration_seconds))}</div>
    <div><strong>采集日期</strong>: ${escapeHtml(state.selectedDate || "")}</div>
  `;

  resetActionCharts();
  el.overlay.classList.remove("hidden");
  document.body.style.overflow = "hidden";

  setStatus("加载详情视频...");
  const videoLoad = setupDetailVideos(episode, openSerial);
  const actionLoad = episode.action ? fetchJson(episode.action) : Promise.resolve(null);

  try {
    const [action] = await Promise.all([actionLoad, videoLoad.then(() => null)]);
    if (state.detail.openSerial !== openSerial) return;
    state.detail.action = action || { arms: {} };
    await renderActionCharts();
    startActionLoop();
    updateActionChartsAt(getMasterVideo()?.currentTime || 0, { force: true });
  } catch (error) {
    console.warn("detail load failed", error);
    if (state.detail.openSerial === openSerial) {
      state.detail.action = { arms: {} };
      resetActionCharts("action.json 加载失败");
    }
  } finally {
    if (state.detail.openSerial === openSerial) {
      setStatus("");
    }
  }
}

function closeEpisodeDetail(options = {}) {
  state.detail.openSerial += 1;
  if (state.detail.abortController) {
    state.detail.abortController.abort();
    state.detail.abortController = null;
  }
  stopActionLoop();
  stopDriftCorrection();
  resetActionCharts();

  for (const video of getDetailVideos()) {
    video.onplay = null;
    video.onpause = null;
    video.ontimeupdate = null;
    video.onloadedmetadata = null;
    video.pause();
    video.removeAttribute("src");
    video.src = "";
    video.load();
  }
  for (const url of state.detail.objectUrls) {
    URL.revokeObjectURL(url);
  }
  state.detail.objectUrls = [];

  state.detail.episode = null;
  state.detail.action = null;
  state.detail.currentActionKey = "";
  state.detail.pendingSeekTime = null;
  state.detail.wasPlayingBeforeSeek = false;
  if (!options.keepOverlayHidden) {
    el.overlay.classList.add("hidden");
    document.body.style.overflow = "";
  }
}

async function setupDetailVideos(episode, openSerial) {
  const videos = getDetailVideoMap();
  const loaders = [];
  for (const camera of Object.keys(videos)) {
    const video = videos[camera];
    const src = episode.videos?.[camera] || "";
    video.pause();
    video.removeAttribute("src");
    video.src = "";
    video.currentTime = 0;
    video.playbackRate = state.detail.playbackRate;
    video.muted = true;
    video.preload = "auto";
    video.onloadedmetadata = () => {
      updateVideoStackAspect(camera);
      updateSeekMax();
      applyPendingSeek(video);
    };
    video.oncanplay = () => {
      applyPendingSeek(video);
    };
    if (src) {
      loaders.push(loadDetailVideoSource(video, src, openSerial));
    }
  }

  const master = videos.head_left;
  if (master) {
    master.onplay = () => {
      playFollowers();
      el.detailPlayToggle.textContent = "暂停";
      startDriftCorrection();
    };
    master.onpause = () => {
      pauseFollowers();
      el.detailPlayToggle.textContent = "播放";
      stopDriftCorrection();
    };
    master.ontimeupdate = () => {
      if (!state.detail.isSeeking) {
        el.detailSeek.value = String(master.currentTime || 0);
      }
      updateTimeLabel();
    };
  }
  await Promise.all(loaders);
}

async function loadDetailVideoSource(video, src, openSerial) {
  try {
    const response = await fetch(src, {
      cache: "force-cache",
      signal: state.detail.abortController?.signal,
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const blob = await response.blob();
    if (state.detail.openSerial !== openSerial) return;
    const objectUrl = URL.createObjectURL(blob);
    state.detail.objectUrls.push(objectUrl);
    video.src = objectUrl;
    video.load();
  } catch (error) {
    if (error.name === "AbortError") return;
    console.warn("video blob load failed, fallback to direct URL", error);
    if (state.detail.openSerial !== openSerial) return;
    video.src = src;
    video.load();
  }
}

function getDetailVideoMap() {
  const map = {};
  for (const card of document.querySelectorAll(".detail-video-card")) {
    map[card.dataset.camera] = card.querySelector("video");
  }
  return map;
}

function getDetailVideos() {
  return Object.values(getDetailVideoMap());
}

function getMasterVideo() {
  return getDetailVideoMap().head_left || null;
}

function getFollowerVideos() {
  const videos = getDetailVideoMap();
  return Object.entries(videos)
    .filter(([camera]) => camera !== "head_left")
    .map(([, video]) => video);
}

function toggleMasterPlayback() {
  const master = getMasterVideo();
  if (!master || !master.src) return;
  if (master.paused) {
    state.detail.pendingSeekTime = null;
    if (isAtVideoEnd(master)) {
      seekAllVideos(0);
    }
    master.play().catch(() => {});
  } else {
    master.pause();
  }
}

function playFollowers() {
  for (const video of getFollowerVideos()) {
    if (video.src && video.paused) {
      video.play().catch(() => {});
    }
  }
}

function pauseFollowers() {
  for (const video of getFollowerVideos()) {
    video.pause();
  }
}

function setPlaybackRate(rate) {
  state.detail.playbackRate = rate;
  for (const video of getDetailVideos()) {
    video.playbackRate = rate;
  }
  for (const button of el.rateButtons) {
    button.classList.toggle("active", Number(button.dataset.rate) === rate);
  }
}

function updateSeekMax() {
  const master = getMasterVideo();
  const duration = master && Number.isFinite(master.duration) ? master.duration : 0;
  el.detailSeek.max = String(duration || 0);
  updateTimeLabel();
}

function updateTimeLabel() {
  const master = getMasterVideo();
  const current = master?.currentTime || 0;
  const duration = Number.isFinite(master?.duration) ? master.duration : 0;
  el.detailTime.textContent = `${current.toFixed(1)} / ${duration.toFixed(1)}s`;
}

function seekAllVideos(timeSeconds) {
  state.detail.pendingSeekTime = timeSeconds;
  for (const video of getDetailVideos()) {
    applySeek(video, timeSeconds);
  }
}

function beginDetailSeek() {
  const master = getMasterVideo();
  state.detail.wasPlayingBeforeSeek = !!master && !master.paused;
  state.detail.isSeeking = true;
  if (state.detail.wasPlayingBeforeSeek) {
    master.pause();
  }
}

function finishDetailSeek(timeSeconds) {
  seekAllVideos(timeSeconds);
  state.detail.pendingSeekTime = null;
  state.detail.isSeeking = false;
  el.detailSeek.value = String(timeSeconds);
  updateActionChartsAt(timeSeconds, { force: true });
  updateTimeLabel();

  const shouldResume = state.detail.wasPlayingBeforeSeek;
  state.detail.wasPlayingBeforeSeek = false;
  if (shouldResume) {
    const master = getMasterVideo();
    if (master && master.src && !isAtVideoEnd(master)) {
      master.play().catch(() => {});
    }
  }
}

function applyPendingSeek(video) {
  if (state.detail.pendingSeekTime === null) return;
  applySeek(video, state.detail.pendingSeekTime);
}

function applySeek(video, timeSeconds) {
  if (!video.src || !Number.isFinite(video.duration) || video.duration <= 0) return;
  const target = clamp(timeSeconds, 0, Math.max(0, video.duration - 0.02));
  try {
    video.currentTime = target;
  } catch (error) {
    console.warn("video seek failed", error);
  }
}

function isAtVideoEnd(video) {
  if (!video || !Number.isFinite(video.duration) || video.duration <= 0) return false;
  return video.ended || video.currentTime >= video.duration - 0.05;
}

function startDriftCorrection() {
  stopDriftCorrection();
  state.detail.syncTimer = window.setInterval(() => {
    const master = getMasterVideo();
    if (!master || master.paused) return;
    const masterTime = master.currentTime || 0;
    for (const video of getFollowerVideos()) {
      if (!video.src || Number.isNaN(video.currentTime)) continue;
      if (Math.abs(video.currentTime - masterTime) > 0.15) {
        video.currentTime = masterTime;
      }
      if (master.paused && !video.paused) {
        video.pause();
      }
    }
  }, 250);
}

function stopDriftCorrection() {
  if (state.detail.syncTimer) {
    window.clearInterval(state.detail.syncTimer);
    state.detail.syncTimer = null;
  }
}

function startActionLoop() {
  stopActionLoop();
  const draw = () => {
    const master = getMasterVideo();
    updateActionChartsAt(master?.currentTime || 0);
    state.detail.rafId = window.requestAnimationFrame(draw);
  };
  state.detail.rafId = window.requestAnimationFrame(draw);
}

function stopActionLoop() {
  if (state.detail.rafId) {
    window.cancelAnimationFrame(state.detail.rafId);
    state.detail.rafId = null;
  }
}

function updateVideoStackAspect(camera) {
  const card = document.querySelector(`.detail-video-card[data-camera="${camera}"]`);
  if (!card) return;
  const video = card.querySelector("video");
  const stack = card.querySelector(".video-stack");
  if (video.videoWidth && video.videoHeight) {
    stack.style.aspectRatio = `${video.videoWidth} / ${video.videoHeight}`;
  }
}

async function renderActionCharts() {
  if (!state.detail.action || typeof Plotly === "undefined") {
    resetActionCharts("Plotly 未加载");
    return;
  }

  const plots = [];
  for (const config of ACTION_CHART_CONFIGS) {
    const node = getActionChartNode(config);
    if (!node) continue;
    node.classList.remove("is-loading");
    node.replaceChildren();
    const arm = state.detail.action.arms?.[config.side] || {};
    const layout = buildActionLayout(arm, config);
    plots.push(
      Plotly.newPlot(node, buildActionTraces(arm, config), layout, {
        displayModeBar: false,
        responsive: true,
      }).then(() => {
        if (config.kind === "position" || config.kind === "rotation") {
          return Plotly.relayout(node, { "scene.camera": get3dCamera(config) });
        }
        return null;
      }),
    );
  }
  await Promise.all(plots);
}

function buildActionTraces(arm, config) {
  if (config.kind === "position") {
    return build3dTraces(arm.position || [], config.title, ["x", "y", "z"]);
  }
  if (config.kind === "rotation") {
    return build3dTraces(arm.rotation_rpy || [], config.title, ["roll", "pitch", "yaw"]);
  }
  return buildGripperTraces(arm);
}

function build3dTraces(points, title, axisNames) {
  const { x, y, z } = splitTriples(points);
  return [
    {
      type: "scatter3d",
      mode: "lines",
      name: title,
      x,
      y,
      z,
      line: { color: "#49a6c8", width: 4 },
      hoverinfo: "skip",
    },
    {
      type: "scatter3d",
      mode: "markers",
      name: "当前",
      x: [],
      y: [],
      z: [],
      marker: { color: "#f4d35e", size: 5, symbol: "circle" },
      hovertemplate: `${axisNames[0]}=%{x:.3f}<br>${axisNames[1]}=%{y:.3f}<br>${axisNames[2]}=%{z:.3f}<extra>当前</extra>`,
    },
  ];
}

function buildGripperTraces(arm) {
  const times = arm.t || [];
  const gripper = arm.gripper || [];
  return [
    {
      type: "scatter",
      mode: "lines",
      name: "夹爪",
      x: times,
      y: gripper,
      line: { color: "#49a6c8", width: 2 },
      hoverinfo: "skip",
    },
    {
      type: "scatter",
      mode: "markers",
      name: "当前",
      x: [],
      y: [],
      marker: { color: "#f4d35e", size: 8 },
      hovertemplate: "t=%{x:.2f}s<br>gripper=%{y:.3f}<extra>当前</extra>",
    },
  ];
}

function buildActionLayout(arm, config) {
  const common = {
    title: { text: config.title, font: { size: 12, color: "#eaf2f5" } },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    margin: { l: 10, r: 10, t: 30, b: 16 },
    autosize: true,
    showlegend: false,
    font: { color: "#dce9ef", size: 10 },
  };

  if (config.kind === "gripper") {
    return {
      ...common,
      margin: { l: 44, r: 14, t: 30, b: 34 },
      xaxis: chartAxis("t"),
      yaxis: chartAxis("value"),
      shapes: [
        {
          type: "line",
          xref: "x",
          yref: "paper",
          x0: 0,
          x1: 0,
          y0: 0,
          y1: 1,
          line: { color: "#f4d35e", width: 2 },
        },
      ],
    };
  }

  const labels = config.kind === "position"
    ? ["x", "y", "z"]
    : ["roll", "pitch", "yaw"];
  return {
    ...common,
    scene: {
      xaxis: sceneAxis(labels[0]),
      yaxis: sceneAxis(labels[1]),
      zaxis: sceneAxis(labels[2]),
      bgcolor: "rgba(0,0,0,0)",
      aspectmode: "data",
      camera: get3dCamera(config),
      domain: { x: [0, 1], y: [0, 0.94] },
    },
  };
}

function updateActionChartsAt(timeSeconds, options = {}) {
  const action = state.detail.action;
  if (!action || typeof Plotly === "undefined") return;

  const leftIndex = nearestActionIndex(action.arms?.left?.t || [], timeSeconds);
  const rightIndex = nearestActionIndex(action.arms?.right?.t || [], timeSeconds);
  const key = `${leftIndex}/${rightIndex}`;
  if (!options.force && key === state.detail.currentActionKey) return;
  state.detail.currentActionKey = key;

  for (const config of ACTION_CHART_CONFIGS) {
    const arm = action.arms?.[config.side] || {};
    const index = config.side === "left" ? leftIndex : rightIndex;
    const node = getActionChartNode(config);
    if (!node || index < 0) continue;
    updateOneActionChart(node, arm, config, index);
  }
}

function updateOneActionChart(node, arm, config, index) {
  if (config.kind === "position") {
    update3dMarker(node, arm.position?.[index]);
    return;
  }
  if (config.kind === "rotation") {
    update3dMarker(node, arm.rotation_rpy?.[index]);
    return;
  }
  const t = arm.t?.[index];
  const value = arm.gripper?.[index];
  const x = Number.isFinite(t) && value !== null && value !== undefined ? [t] : [];
  const y = Number.isFinite(t) && value !== null && value !== undefined ? [value] : [];
  Plotly.restyle(node, { x: [x], y: [y] }, [1]);
  if (Number.isFinite(t)) {
    Plotly.relayout(node, { "shapes[0].x0": t, "shapes[0].x1": t });
  }
}

function update3dMarker(node, point) {
  const valid = Array.isArray(point) && point.length >= 3 && point.every(Number.isFinite);
  Plotly.restyle(
    node,
    {
      x: [valid ? [point[0]] : []],
      y: [valid ? [point[1]] : []],
      z: [valid ? [point[2]] : []],
    },
    [1],
  );
}

function nearestActionIndex(times, timeSeconds) {
  if (!times.length) return -1;
  let low = 0;
  let high = times.length - 1;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (times[mid] < timeSeconds) low = mid + 1;
    else high = mid;
  }
  if (low <= 0) return 0;
  const before = low - 1;
  return Math.abs(times[before] - timeSeconds) <= Math.abs(times[low] - timeSeconds)
    ? before
    : low;
}

function splitTriples(values) {
  const x = [];
  const y = [];
  const z = [];
  for (const item of values || []) {
    if (Array.isArray(item) && item.length >= 3) {
      x.push(item[0]);
      y.push(item[1]);
      z.push(item[2]);
    } else {
      x.push(null);
      y.push(null);
      z.push(null);
    }
  }
  return { x, y, z };
}

function chartAxis(title) {
  return {
    title: { text: title, font: { size: 10 } },
    color: "#b7c7d0",
    gridcolor: "rgba(255,255,255,0.12)",
    zerolinecolor: "rgba(255,255,255,0.18)",
    tickfont: { size: 9 },
  };
}

function sceneAxis(title) {
  return {
    title: { text: title, font: { size: 10 } },
    color: "#b7c7d0",
    gridcolor: "rgba(255,255,255,0.12)",
    zerolinecolor: "rgba(255,255,255,0.18)",
    showbackground: false,
    tickfont: { size: 8 },
  };
}

function get3dCamera(config) {
  return ACTION_3D_CAMERAS[config.side]?.[config.kind] || {
    eye: { x: 1.35, y: 1.35, z: 0.95 },
  };
}

function getActionChartNode(config) {
  return document.querySelector(`#action-${config.side}-${config.kind}`);
}

function resetActionCharts(message = "加载 action...") {
  state.detail.currentActionKey = "";
  for (const config of ACTION_CHART_CONFIGS) {
    const node = getActionChartNode(config);
    if (!node) continue;
    if (typeof Plotly !== "undefined" && node.data) {
      Plotly.purge(node);
    }
    node.replaceChildren();
    node.classList.add("is-loading");
    node.textContent = message;
  }
}

function setupVideoObserver() {
  state.observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        const video = entry.target;
        if (entry.isIntersecting) {
          attachAndPlay(video);
        } else {
          pauseAndRelease(video);
        }
      }
    },
    { threshold: 0.25 },
  );

  for (const video of el.episodeGrid.querySelectorAll("video")) {
    state.observer.observe(video);
  }
}

function attachAndPlay(video) {
  const src = video.dataset.src;
  if (!src) return;
  if (!video.src) {
    video.src = src;
    video.load();
  }
  video.play().catch(() => {});
}

function pauseAndRelease(video) {
  video.pause();
  video.removeAttribute("src");
  video.load();
}

function cleanupVideos() {
  if (state.observer) {
    state.observer.disconnect();
    state.observer = null;
  }
  for (const video of el.episodeGrid.querySelectorAll("video")) {
    pauseAndRelease(video);
  }
}

function renderPager(totalPages) {
  const template = `
    <button type="button" data-page="prev" ${state.page <= 1 ? "disabled" : ""}>上一页</button>
    <span class="page-label">${state.page} / ${totalPages}</span>
    <button type="button" data-page="next" ${state.page >= totalPages ? "disabled" : ""}>下一页</button>
  `;
  el.pagerTop.innerHTML = template;
  el.pagerBottom.innerHTML = template;

  for (const pager of [el.pagerTop, el.pagerBottom]) {
    pager.onclick = onPagerClick;
  }
}

function onPagerClick(event) {
  const target = event.target.closest("button[data-page]");
  if (!target || target.disabled) return;
  const nextPage = target.dataset.page === "prev" ? state.page - 1 : state.page + 1;
  setHash(["task", state.selectedTask.task_id, state.selectedDate, String(nextPage)]);
}

function renderBreadcrumbs(items) {
  el.breadcrumbs.replaceChildren();
  const home = document.createElement("button");
  home.type = "button";
  home.className = "breadcrumb-button";
  home.textContent = "任务";
  home.addEventListener("click", () => setHash([]));
  el.breadcrumbs.appendChild(home);

  for (const item of items) {
    const sep = document.createElement("span");
    sep.textContent = ">";
    el.breadcrumbs.appendChild(sep);

    if (item.current) {
      const current = document.createElement("span");
      current.className = "breadcrumb-current";
      current.textContent = item.label;
      el.breadcrumbs.appendChild(current);
    } else {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "breadcrumb-button";
      button.textContent = item.label;
      button.addEventListener("click", item.onClick);
      el.breadcrumbs.appendChild(button);
    }
  }
}

function showOnly(view) {
  for (const item of [el.taskView, el.dateView, el.episodeView, el.emptyView]) {
    item.classList.toggle("hidden", item !== view);
  }
}

function buttonCard(className) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  return button;
}

async function fetchJson(url) {
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`${url} 加载失败：HTTP ${response.status}`);
  }
  return response.json();
}

function showLoadError(error) {
  showOnly(el.emptyView);
  const fileHint =
    window.location.protocol === "file:"
      ? "当前是双击打开模式；如果浏览器禁止读取本地 JSON，请在项目根目录运行 python -m http.server 后访问 visualizer/。"
      : "请确认 manifest.json 已生成。";
  el.emptyView.innerHTML = `
    <h2>加载任务索引失败</h2>
    <p>${escapeHtml(error.message)}</p>
    <p>${escapeHtml(fileHint)}</p>
  `;
  setStatus("加载失败");
}

function setStatus(message) {
  el.status.textContent = message;
}

function clamp(value, min, max) {
  return Math.min(Math.max(value, min), max);
}

function shortEpisodeId(episodeId) {
  const text = String(episodeId || "");
  return text.length > 34 ? `${text.slice(0, 20)}...${text.slice(-10)}` : text;
}

function formatDuration(seconds) {
  const value = Number(seconds);
  if (!Number.isFinite(value)) return "时长未知";
  return `${value.toFixed(1)} 秒`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function escapeAttribute(value) {
  return escapeHtml(value).replaceAll("`", "&#096;");
}
