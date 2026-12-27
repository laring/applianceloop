"use strict";

const $ = id => document.getElementById(id);
const status = {
  IDLE: ["未运行", "·"], PENDING: ["待执行", "…"], RUNNING: ["运行中", "↻"],
  PASS: ["通过", "✓"], FAIL: ["失败", "×"], WARN: ["有警告", "!"], SKIP: ["跳过", "–"]
};
const titles = {
  tools: "工具准备", spec: "产品定义检查", pins: "引脚校验",
  netlist: "电路网表与 ERC", bom: "BOM 同步", board: "布板与 DRC", assembly: "结构装配",
  skeleton: "整机包络", "fw-test": "固件单元测试", "fw-build": "ARM 固件编译", qualification: "样机验证与放行条件"
};
const types = {"lit-fan": "桌面风扇", "ambient-lamp": "氛围灯", "desktop-humidifier": "加湿器 · 外贴液位", humidifier: "加湿器 · 交流电极", blank: "通用产品"};
const symbols = {"lit-fan": "风", "ambient-lamp": "灯", "desktop-humidifier": "水", humidifier: "极"};
const state = {
  projects: [], templates: {}, project: null, runs: [], run: null, stage: null, token: "",
  generation: 0, timer: null, detailKey: "", preview: [], busy: false, cleanSpec: "", questionsLoaded: false
};
const clean = value => String(value ?? "").replace(/[&<>"']/g, c =>
  ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
// Textareas normalize Windows line endings before exposing their value.
const normalizeSpec = spec => spec.replace(/\r\n?/g, "\n");
const safeStatus = s => Object.hasOwn(status, s) ? s : "IDLE";
const badge = s => `<span class="badge ${safeStatus(s)}">${status[safeStatus(s)][0]}</span>`;
const terminal = s => ["PASS", "FAIL", "WARN", "SKIP"].includes(s);
const active = s => s === "queued" || s === "running";
const stamp = date => date ? new Date(date).toLocaleString("zh-CN", {hour12: false}) : "";
const base = id => "/products/" + encodeURIComponent(id);
const fileUrl = (run, path) => "/runs/" + encodeURIComponent(run) + "/files/" + path.split("/").map(encodeURIComponent).join("/");
const canRun = () => state.project && !state.busy && !state.runs.some(r => active(r.status));
const displayName = stage => titles[stage.name] || stage.title;
const runBadge = run => !run ? "IDLE" : active(run.status) ? "RUNNING" : run.status === "failed" ?
  "FAIL" : (run.attention || (run.stages || []).some(s => s.status === "SKIP" || s.status === "WARN")) ? "WARN" : "PASS";

async function api(path, options = {}) {
  const response = await fetch("/api" + path, {
    ...options, cache: "no-store",
    headers: {"X-Appliance-Workbench": "1", ...(state.token ? {Authorization: "Bearer " + state.token} : {}),
      ...(options.body ? {"Content-Type": "application/json"} : {})}
  });
  if (response.status === 401) {
    if (path === "/templates" && !state.token) {
      const saved = sessionStorage.getItem("vpes-token") || sessionStorage.getItem("tk");
      if (saved) {
        state.token = saved;
        return api(path, options);
      }
    }
    $("token-button").hidden = false;
    if (state.token) {
      state.token = "";
      sessionStorage.removeItem("vpes-token");
      sessionStorage.removeItem("tk");
    }
  }
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "请求失败 (HTTP " + response.status + ")");
  }
  return response;
}
const data = async (path, options) => (await api(path, options)).json();

function notice(text = "", error = false) {
  const panel = $("notice");
  panel.hidden = !text;
  panel.textContent = text;
  panel.classList.toggle("error", error);
}

function matchingProjects() {
  const term = $("filter").value.trim().toLowerCase();
  return state.projects.filter(p => (p.name + " " + (types[p.template] || "")).toLowerCase().includes(term));
}

function listProjects() {
  $("projects").innerHTML = matchingProjects().map(p => `<div class="project-row">
    <button class="project" data-project="${clean(p.id)}"
    aria-current="${state.project?.id === p.id}"><span class="project-symbol" aria-hidden="true">${symbols[p.template] || "项"}</span>
    <span><strong>${clean(p.name)}</strong><small>${clean(types[p.template] || p.template)}${active(p.last_run?.status) ? " · 运行中" : ""}</small></span></button>
    <button type="button" class="project-delete" data-delete="${clean(p.id)}"
      title="删除项目 · ${clean(p.id)}" aria-label="删除项目 ${clean(p.name)}（${clean(p.id)}）">
      <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="M3 6h18M9 6V3h6v3M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7"/>
      </svg>
    </button></div>`).join("") ||
    `<p class="sidebar-note">${state.projects.length ? "没有匹配的项目" : "还没有项目"}</p>`;
}

function selectTab(tab) {
  for (const b of $("tabs").querySelectorAll("button")) {
    const selected = b.dataset.tab === tab;
    b.setAttribute("aria-pressed", String(selected));
    $(b.dataset.tab).hidden = !selected;
  }
  if (tab === "questions") loadQuestions();
  if (tab === "definition") specGuide.show();
}

function questionCard(item) {
  const closed = Boolean(item.confirmation);
  const previous = item.history || [];
  const label = closed ? "已确认" : previous.length ? "待补实测" : "待确认";
  return `<article class="question">
      <div class="question-title">
        <h3>${clean(item.id)} <span class="badge ${closed ? "PASS" : "WARN"}">${label}</span></h3>
        ${closed ? "" : '<button class="primary" type="button" data-confirm-review>确认并关闭</button>'}
      </div>
      <p>${clean(item.text)}</p>
      ${!closed && item.candidate ? `<div class="question-reference">
        <strong>样机候选 · ${clean(item.candidate)}</strong>
        <a href="https://www.noctua.at/en/products/nf-a9-5v-pwm/specifications" target="_blank" rel="noopener noreferrer">厂家规格 ↗</a>
        <a href="https://cdn.noctua.at/media/Noctua_PWM_specifications_white_paper.pdf" target="_blank" rel="noopener noreferrer">PWM 与测速资料 ↗</a>
        <button class="secondary" type="button" data-fill-reference>参考值填入空白项</button>
      </div><p>接线前请核对 PWM 电平和接头方向。实测项请填写样机结果。</p>` :
      !closed && item.measurement ? "<p>按字段单位填写样机实测值。确认后数值会写入产品定义，用于工程检查。</p>" :
      !closed && item.recommend ? `<p>${clean(item.recommend)}</p>` : ""}
      ${previous.length ? `<details><summary>历史签署记录</summary>
        ${previous.map(review => `<p>${clean(review.by)} · ${clean(stamp(review.at))}</p>
          <dl>${Object.entries(review.values || {}).map(([key, value]) => {
            const name = item.fields.find(field => field.key === key)?.label ||
                         (key === "level_test" ? "原水位核对记录" : key);
            return `<dt>${clean(name)}</dt><dd>${clean(value)}</dd>`;
          }).join("")}</dl>`).join("")}
      </details>` : ""}
      ${closed ? `<div class="review-confirmation"><strong>确认人 ${clean(item.confirmation.by)}</strong>
        <span>${clean(stamp(item.confirmation.at))}</span>
        <button class="secondary" type="button" data-review-rerun="${item.measurement ? "qualification" : "spec"}">${item.measurement ? "重跑定义与样机检查" : "重跑产品定义检查"}</button></div>` : ""}
      <form data-question="${clean(item.id)}" data-revision="${clean(item.revision)}">
        ${closed ? "" : `<div class="review-confirmation">
          <div class="review-identity"><label>确认人 <input type="text" name="confirmed_by" maxlength="80" placeholder="填写实际核对人的姓名"></label>
            <p>由项目负责人或实际核对人署名。</p></div>
          <label class="review-declaration"><input type="checkbox" name="verified">
            ${item.measurement ? "我已核对样机、测量条件与记录，实测结果符合要求。" :
              item.candidate ? "我已核对实际参数，实测结果通过，相关产品定义已对齐。" : "我已核对记录和依据，同意关闭此项。"}</label>
          <p class="question-message" role="status">${Object.keys(item.values).length ? "已保存 · 待确认" : ""}</p>
        </div>`}
        <table class="question-table">
          <thead><tr><th scope="col">核对项</th><th scope="col">参考值</th><th scope="col">实际数据或结论</th></tr></thead>
          <tbody>${item.fields.map(field => {
            const val = clean(item.values[field.key] || "");
            const attrs = `name="${clean(field.key)}" aria-label="${clean(field.label)}" maxlength="2000" data-reference="${clean(field.reference)}"`;
            const reference = field.key === "source" && field.reference ?
              `<a href="${clean(field.reference)}" target="_blank" rel="noopener noreferrer">厂家资料 ↗</a>` :
              clean(field.reference || "待填写");
            return `<tr><th scope="row">${clean(field.label)}</th><td class="ref">${reference}</td>
              <td>${closed ? `<span class="question-value">${val}</span>` : field.number ?
                `<input type="number" step="${clean(field.number)}" ${attrs} value="${val}">` : field.key.endsWith("_test") || field.key === "result" ?
                `<textarea rows="2" ${attrs}>${val}</textarea>` : `<input type="text" ${attrs} value="${val}">`}</td></tr>`;
          }).join("")}</tbody>
        </table>
        ${closed ? "" : '<div class="question-actions"><button class="secondary">保存记录</button></div>'}
      </form></article>`;
}

async function loadQuestions() {
  if (state.questionsLoaded) return;
  const generation = state.generation;
  const list = $("question-list");
  list.textContent = "正在读取待确认项…";
  try {
    const items = await data(base(state.project.id) + "/questions");
    if (generation !== state.generation || state.questionsLoaded) return;
    state.questionsLoaded = true;
    list.innerHTML = items.map(questionCard).join("") || "<p>当前项目没有待确认项。</p>";
  } catch (error) {
    if (generation === state.generation) list.textContent = "读取待确认项失败。" + error.message;
  }
}

function reportStages() {
  const results = state.run?.stages || [];
  return state.project.stages.map(stage => {
    const actual = results.find(result => result.name === stage.name || result.title === stage.title);
    return {...stage, ...(actual || {status: "IDLE"}), name: stage.name};
  });
}

function preferredStage(project, run) {
  const results = run?.stages || [];
  const focused = results.find(s => s.status === "FAIL") || results.find(s => s.status === "RUNNING") ||
    results.find(s => s.name === "board" && s.status === "PASS") || results[0];
  return project.stages.find(s => s.name === focused?.name || s.title === focused?.title)?.name || project.stages[0]?.name;
}

function renderFlow() {
  const run = state.run;
  const stages = reportStages();
  const recorded = run?.stages || [];
  const count = name => recorded.filter(s => s.status === name).length;
  const ran = recorded.filter(s => terminal(s.status)).length;
  const statusCode = runBadge(run);
  $("run-caption").textContent = run ? stamp(run.created) + " · 已结束 " + ran + " / " + recorded.length + " 个阶段" :
    "选择阶段单独运行，或运行整条流程。";
  $("run-status").className = "badge " + statusCode;
  $("run-status").textContent = run?.status === "done" && count("SKIP") ? "部分完成" : status[statusCode][0];
  $("progress").max = recorded.length || stages.length || 1;
  $("progress").value = ran;
  $("counts").innerHTML = ["PASS", "FAIL", "WARN", "SKIP"].map(s =>
    `<span>${status[s][0]}<strong>${count(s)}</strong></span>`).join("");
  $("run-all").disabled = !canRun();
  $("save-spec").disabled = !canRun();
  $("stages").innerHTML = stages.map(stage => {
    const code = safeStatus(stage.status);
    return `<button class="stage" data-stage="${clean(stage.name)}" aria-pressed="${state.stage === stage.name}">
      <span aria-hidden="true" class="stage-symbol ${code}">${status[code][1]}</span>
      <span><span class="stage-title">${clean(displayName(stage))}</span><span class="stage-summary">${clean(stage.summary || (code === "RUNNING" ? "正在运行工程工具" : stage.title === displayName(stage) ? "" : stage.title))}</span></span>
      ${badge(code)}</button>`;
  }).join("");
  showDetail(stages.find(s => s.name === state.stage) || stages[0]);
}

function showDetail(stage) {
  const run = state.run;
  const artifacts = (run?.artifacts || []).filter(a => a.stage === stage?.name);
  const key = JSON.stringify([state.project.id, run?.id, stage, artifacts, canRun(), run?.error]);
  if (key === state.detailKey) return;
  state.detailKey = key;
  state.preview.forEach(url => URL.revokeObjectURL(url));
  state.preview = [];
  if (!stage) return;
  const code = safeStatus(stage.status);
  const individual = state.templates[state.project.template]?.runner !== "generic" && stage.name !== "tools";
  const summary = stage.summary || run?.error || (code === "RUNNING" ? "结果会在该阶段结束后显示。" : "本次暂时没有阶段结果。");
  const ruleWarnings = code === "WARN" && stage.name === "spec" ?
    (stage.log || "").split("\n").filter(line => line.startsWith("[WARN] ")).map(line => line.slice(7)) : [];
  const report = (run?.artifacts || []).find(a => a.stage === "report");
  $("detail").innerHTML = `<div class="detail-title"><h2>${clean(displayName(stage))}</h2>${badge(code)}</div>
    <p>${clean(ruleWarnings.length ? summary.split("；[WARN]")[0] : summary)}</p>
    ${ruleWarnings.length ? `<ul>${ruleWarnings.map(warning => `<li>${clean(warning)}</li>`).join("")}</ul>` : ""}
    ${terminal(code) && code !== "SKIP" ? `<p>耗时 ${clean(stage.seconds)} 秒</p>` : ""}
    <div class="detail-actions">
      ${individual ? `<button class="secondary" id="run-stage" ${canRun() ? "" : "disabled"}>运行此阶段</button>` : ""}
      ${["spec", "qualification"].includes(stage.name) && code === "WARN" ? '<button class="secondary" id="review-stage">查看待确认</button>' : ""}
      ${report ? `<button class="quiet" data-file="${clean(report.path)}">下载本次报告</button>` : ""}
    </div>
    ${artifacts.length ? `<div class="evidence"><h3>本次产物</h3>${artifacts.map((a, index) =>
      `${a.path.endsWith(".png") ? `<figure><img id="preview-${index}" alt="本次工程预览图" hidden></figure>` : ""}
       <button class="file" data-file="${clean(a.path)}">${clean(a.path.split("/").pop())} <small>↓</small></button>`).join("")}</div>` : ""}
    ${stage.log || (run?.log?.length && !run.artifacts) ? `<section class="evidence"><h3>${stage.log ? "阶段日志" : "历史任务日志"}</h3><pre>${clean(stage.log || run.log.join("\n"))}</pre></section>` : ""}`;
  $("run-stage")?.addEventListener("click", () => launch([stage.name]));
  $("review-stage")?.addEventListener("click", () => selectTab("questions"));
  artifacts.forEach(async (a, index) => {
    if (!a.path.endsWith(".png")) return;
    try {
      const blob = await (await api(fileUrl(run.id, a.path))).blob();
      if (state.detailKey !== key) return;
      const url = URL.createObjectURL(blob);
      state.preview.push(url);
      const img = $("preview-" + index);
      img.src = url;
      img.hidden = false;
    } catch (error) {
      if (state.detailKey === key) notice("预览加载失败。仍可下载产物。", true);
    }
  });
}

function history() {
  $("runs").innerHTML = state.runs.map(run => `<div class="run-row">
    <strong>${clean(stamp(run.created))}</strong>${badge(runBadge(run))}
    <button class="quiet" data-run="${clean(run.id)}">查看结果</button></div>`).join("") || "<p>还没有运行记录。</p>";
}

async function refreshProjects() {
  state.projects = await data("/products");
  listProjects();
}

async function openProject(id) {
  const dirty = $("spec").value !== state.cleanSpec || $("question-list").querySelector('[data-dirty="true"]');
  if (state.project?.id !== id && dirty && !confirm("本项目有未保存的编辑。仍要切换项目吗？")) return;
  const generation = ++state.generation;
  clearTimeout(state.timer);
  notice();
  try {
    const [project, spec, runs] = await Promise.all([data(base(id)), data(base(id) + "/spec"), data(base(id) + "/runs")]);
    if (generation !== state.generation) return;
    const latest = runs[0] ? await data("/runs/" + runs[0].id) : null;
    if (generation !== state.generation) return;
    if (!state.projects.some(p => p.id === id)) return;
    Object.assign(state, {project, runs, run: latest, stage: preferredStage(project, latest), cleanSpec: normalizeSpec(spec.spec), busy: false});
    state.questionsLoaded = false;
    $("question-list").replaceChildren();
    sessionStorage.setItem("vpes-project", id);
    $("project-name").textContent = project.name;
    $("project-type").textContent = types[project.template] || project.template;
    $("project-description").textContent = state.templates[project.template]?.desc || "";
    $("spec").value = spec.spec;
    state.revision = spec.revision;
    specGuide.reset();
    $("empty").hidden = true;
    $("project-content").hidden = false;
    listProjects();
    history();
    selectTab("flow");
    renderFlow();
    if (active(latest?.status)) poll(latest.id, generation);
  } catch (error) {
    if (generation === state.generation) notice(error.message, true);
  }
}

function poll(id, generation) {
  clearTimeout(state.timer);
  state.timer = setTimeout(async () => {
    if (state.generation !== generation) return;
    try {
      const run = await data("/runs/" + id);
      if (state.generation !== generation) return;
      state.runs = state.runs.map(r => r.id === id ? run : r);
      if (state.run?.id === id) state.run = run;
      renderFlow();
      if (active(run.status)) {
        poll(id, generation);
      } else {
        history();
        await refreshProjects();
      }
    } catch (error) {
      if (state.generation !== generation) return;
      notice("读取任务状态失败，正在重试。", true);
      poll(id, generation);
    }
  }, 1000);
}

async function launch(stages) {
  if (!canRun()) return;
  if ($("spec").value !== state.cleanSpec) {
    notice("产品定义有未保存的编辑，请先保存。", true);
    selectTab("definition");
    return;
  }
  const generation = state.generation;
  state.busy = true;
  notice();
  try {
    renderFlow();
    const run = await data(base(state.project.id) + "/runs", {method: "POST", body: JSON.stringify({stages})});
    if (state.generation !== generation) return;
    state.run = run;
    state.runs = [run, ...state.runs];
    state.stage = stages[0] || run.stages[0]?.name;
    selectTab("flow");
    history();
    poll(run.id, generation);
  } catch (error) {
    if (state.generation === generation) notice(error.message, true);
  } finally {
    if (state.generation === generation) {
      state.busy = false;
      renderFlow();
    }
  }
}

async function init(token) {
  state.token = token || "";
  notice();
  data("/health").then(health => {
    const tools = Object.entries(health.tools);
    const ready = tools.filter(([, ok]) => ok).length;
    $("connection-dot").classList.toggle("ready", ready === tools.length);
    $("connection").textContent = "工程工具 " + ready + " / " + tools.length + " 可用";
    $("tool-list").innerHTML = tools.map(([name, ok]) => `<div><span>${clean(name)}</span><span>${ok ? "可用" : "缺少"}</span></div>`).join("");
  }).catch(() => { $("connection").textContent = "工程服务连接失败"; });
  try {
    const templates = await data("/templates");
    $("token-button").hidden = !state.token;
    if (state.token) sessionStorage.setItem("vpes-token", state.token);
    else {
      sessionStorage.removeItem("vpes-token");
      sessionStorage.removeItem("tk");
    }
    state.templates = Object.fromEntries(templates.map(t => [t.id, t]));
    $("create-form").elements.template.innerHTML = templates.map(t =>
      `<option value="${clean(t.id)}">${clean(t.name)}</option>`).join("");
    $("new-project").disabled = false;
    await refreshProjects();
    const saved = sessionStorage.getItem("vpes-project");
    const first = state.projects.find(p => p.id === saved) || state.projects[0];
    if (first) await openProject(first.id);
    else $("empty-text").textContent = "点击左侧的新建，选择工程模板。也可以从产品规划生成规格骨架。";
  } catch (error) {
    $("projects").textContent = "等待连接";
    $("empty-text").textContent = "暂时无法载入项目。";
    notice(error.message, true);
  }
}

$("filter").addEventListener("input", listProjects);
$("question-list").addEventListener("click", event => {
  const confirmButton = event.target.closest("[data-confirm-review]");
  if (confirmButton) {
    saveReview(confirmButton.closest(".question").querySelector("form"), true);
    return;
  }
  const rerun = event.target.closest("[data-review-rerun]");
  if (rerun) {
    const stages = rerun.dataset.reviewRerun === "qualification" ? ["spec", "qualification"] : ["spec"];
    launch(state.templates[state.project.template]?.runner === "generic" ? [] : stages);
    return;
  }
  const button = event.target.closest("[data-fill-reference]");
  if (!button) return;
  const form = button.closest(".question").querySelector("form");
  const model = form.elements.namedItem("model");
  const message = form.querySelector(".question-message");
  if (model.value.trim() && model.value.trim().toLowerCase() !== model.dataset.reference.toLowerCase()) {
    message.classList.add("error");
    message.textContent = "已填写其他型号，请按该型号的资料填写参数。";
    message.scrollIntoView({block: "nearest"});
    return;
  }
  for (const input of form.querySelectorAll("[data-reference]")) {
    if (!input.value.trim() && input.dataset.reference) {
      input.value = input.dataset.reference;
      form.dataset.dirty = "true";
    }
  }
  message.classList.remove("error");
  if (form.dataset.dirty) message.textContent = "参考值已填入，等待保存。";
});
$("question-list").addEventListener("input", event => {
  const form = event.target.closest("form");
  if (form) form.dataset.dirty = "true";
});
async function saveReview(form, confirm) {
  const card = form.closest(".question");
  const generation = state.generation;
  const message = form.querySelector(".question-message");
  const submitted = Object.fromEntries(new FormData(form));
  const {confirmed_by, verified, ...values} = submitted;
  const buttons = card.querySelectorAll("button");
  const controls = confirm ? form.querySelectorAll("input, textarea") : [];
  message.classList.remove("error");
  if (confirm && $("spec").value !== state.cleanSpec) {
    message.classList.add("error");
    message.textContent = "请先保存其他产品定义编辑，再确认此项。";
    return;
  }
  for (const control of [...buttons, ...controls]) control.disabled = true;
  try {
    const url = base(state.project.id) + "/questions/" + encodeURIComponent(form.dataset.question);
    if (confirm) {
      const result = await data(url + "/confirm", {
        method: "POST", body: JSON.stringify({values, confirmed_by, verified: verified === "on", revision: form.dataset.revision})
      });
      if (generation !== state.generation) return;
      if ($("spec").value === state.cleanSpec) $("spec").value = result.spec;
      state.cleanSpec = normalizeSpec(result.spec);
      state.revision = result.item.revision;
      specGuide.reset();
      card.outerHTML = questionCard(result.item);
      for (const question of $("question-list").querySelectorAll("form")) question.dataset.revision = result.item.revision;
      notice("已确认 " + result.item.id + "。可重跑产品定义检查，更新验证结果。");
      return;
    }
    await data(url, {method: "PUT", body: JSON.stringify({values})});
    const unchanged = JSON.stringify(submitted) === JSON.stringify(Object.fromEntries(new FormData(form)));
    if (unchanged) delete form.dataset.dirty;
    message.textContent = unchanged ? "已保存 · 待确认" : "已保存上一版，当前编辑待保存";
  } catch (error) {
    message.classList.add("error");
    message.textContent = error.message;
    message.scrollIntoView({block: "nearest"});
  } finally {
    for (const control of [...buttons, ...controls]) control.disabled = false;
  }
}
$("question-list").addEventListener("submit", event => {
  event.preventDefault();
  saveReview(event.target, false);
});
const deleteDialog = $("delete-dialog");
function confirmDeletion(project) {
  deleteDialog.dataset.id = project.id;
  $("delete-name").textContent = project.name;
  $("delete-id").textContent = "项目编号 " + project.id;
  $("delete-error").hidden = true;
  deleteDialog.showModal();
}

async function removeFromList(id) {
  const index = matchingProjects().findIndex(p => p.id === id);
  state.projects = state.projects.filter(p => p.id !== id);
  listProjects();
  if (state.project?.id !== id) return;

  ++state.generation;
  clearTimeout(state.timer);
  state.preview.forEach(url => URL.revokeObjectURL(url));
  Object.assign(state, {project: null, runs: [], run: null, stage: null, preview: [], detailKey: "",
    cleanSpec: "", busy: false, questionsLoaded: false});
  sessionStorage.removeItem("vpes-project");
  $("spec").value = "";
  specGuide.reset();
  $("question-list").replaceChildren();
  $("project-content").hidden = true;
  $("empty").hidden = false;
  const matches = matchingProjects();
  const next = matches[index] || matches.at(-1);
  if (next) {
    $("empty-text").textContent = "正在加载项目…";
    await openProject(next.id);
  } else {
    $("empty-text").textContent = state.projects.length ? "请清除搜索条件或选择其他项目。" : "点击左侧的「新建」创建项目。";
  }
}

deleteDialog.addEventListener("cancel", e => {
  if ($("delete-confirm").disabled) e.preventDefault();
});
$("delete-confirm").addEventListener("click", async () => {
  const id = deleteDialog.dataset.id;
  const project = state.projects.find(p => p.id === id);
  if (!project || $("delete-confirm").disabled) return;
  const errorBox = $("delete-error");
  errorBox.hidden = true;
  $("delete-cancel").disabled = $("delete-confirm").disabled = true;
  $("delete-confirm").textContent = "删除中…";
  try {
    await api(base(id), {method: "DELETE"});
  } catch (error) {
    errorBox.textContent = "无法删除项目。" + error.message;
    errorBox.hidden = false;
    return;
  } finally {
    $("delete-cancel").disabled = $("delete-confirm").disabled = false;
    $("delete-confirm").textContent = "确认删除";
  }
  deleteDialog.close();
  notice();
  await removeFromList(id);
  if ($("notice").hidden) notice("已删除项目「" + project.name + "」。");
});

$("projects").addEventListener("click", e => {
  const remove = e.target.closest("[data-delete]");
  if (remove) {
    const project = state.projects.find(p => p.id === remove.dataset.delete);
    if (project) confirmDeletion(project);
    return;
  }
  const b = e.target.closest("[data-project]");
  if (b && b.dataset.project !== state.project?.id) openProject(b.dataset.project);
});
$("tabs").addEventListener("click", e => {
  if (e.target.dataset.tab) selectTab(e.target.dataset.tab);
});
$("stages").addEventListener("click", e => {
  const b = e.target.closest("[data-stage]");
  if (!b) return;
  state.stage = b.dataset.stage;
  for (const item of $("stages").children) item.setAttribute("aria-pressed", String(item === b));
  showDetail(reportStages().find(s => s.name === state.stage));
  if (matchMedia("(max-width: 805px)").matches) $("detail").scrollIntoView({block: "start"});
});
$("detail").addEventListener("click", async e => {
  const b = e.target.closest("[data-file]");
  if (!b || !state.run) return;
  const path = b.dataset.file;
  try {
    const url = URL.createObjectURL(await (await api(fileUrl(state.run.id, path))).blob());
    const link = document.createElement("a");
    link.href = url;
    link.download = path.split("/").pop();
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) { notice(error.message, true); }
});
$("runs").addEventListener("click", async e => {
  const b = e.target.closest("[data-run]");
  if (!b) return;
  const generation = state.generation;
  try {
    const run = await data("/runs/" + b.dataset.run);
    if (state.generation !== generation) return;
    state.run = run;
    state.stage = preferredStage(state.project, run);
    selectTab("flow");
    renderFlow();
  } catch (error) { notice(error.message, true); }
});
$("run-all").addEventListener("click", () => launch([]));
$("save-spec").addEventListener("click", async () => {
  const project = state.project;
  const spec = $("spec").value;
  try {
    const result = await data(base(project.id) + "/spec", {method: "PUT", body: JSON.stringify({spec, revision: state.revision})});
    if (state.project?.id === project.id) {
      state.cleanSpec = spec;
      state.revision = result.revision;
      specGuide.saved();
      if (!$("question-list").querySelector('[data-dirty="true"]')) state.questionsLoaded = false;
      notice("定义已保存。重新运行阶段可验证本次修改。");
    }
  } catch (error) { notice(error.message, true); }
});
$("new-project").addEventListener("click", () => $("project-dialog").showModal());
$("token-button").addEventListener("click", () => $("token-dialog").showModal());
document.querySelectorAll("[data-close]").forEach(b => b.addEventListener("click", () => $(b.dataset.close).close()));
$("token-form").addEventListener("submit", e => {
  e.preventDefault();
  const token = e.currentTarget.elements.token.value.trim();
  e.currentTarget.reset();
  $("token-dialog").close();
  init(token);
});
$("create-form").addEventListener("submit", async e => {
  e.preventDefault();
  const form = e.currentTarget;
  const errorBox = $("create-error");
  $("create-project").disabled = true;
  errorBox.hidden = true;
  try {
    const p = await data("/products", {method: "POST", body: JSON.stringify(Object.fromEntries(new FormData(form)))});
    form.reset();
    $("project-dialog").close();
    await refreshProjects();
    await openProject(p.id);
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  } finally { $("create-project").disabled = false; }
});
if (window.parent !== window && document.referrer) {
  const origin = new URL(document.referrer).origin;
  if (["http://127.0.0.1:8020", "http://localhost:8020"].includes(origin)) {
    window.parent.postMessage("vpes-ready", origin);
  }
}
const specGuide = createSpecGuide({$, state, data, base, clean, notice});
init();
