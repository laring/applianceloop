"use strict";

function createSpecGuide({$, state, data, base, clean, notice}) {
  const editor = $("spec"), list = $("guide-list"), help = $("field-help"), dialog = $("ai-dialog");
  let guide, timer, checking = false, pending, generation, preview, undo;
  const post = (action, spec, signal, goal) => data(base(state.project.id) + "/spec/" + action,
    {method: "POST", signal, body: JSON.stringify({spec, goal})});

  function status() {
    $("draft-status").textContent = editor.value !== state.cleanSpec ? "未保存" : "";
  }

  function explainLine() {
    if (!guide) return;
    const line = editor.value.slice(0, editor.selectionStart).split("\n").length;
    const section = guide.sections.filter(s => s.line <= line).at(-1);
    const field = guide.locations[line];
    const tip = field?.label || section?.title;
    const comment = editor.value.split("\n")[line-1]?.match(/(?:^|\s)#\s*(.+)$/)?.[1];
    help.innerHTML = !tip ? "点击下方章节定位原文。TBD 表示待确定，draft 表示草稿。" :
      `<strong>第 ${line} 行 · ${clean(tip)}</strong><small>${clean(field?.path || section.key)}</small>${clean(comment || section.summary || section.hint)}`;
    for (const el of list.querySelectorAll("[data-section]")) {
      el.setAttribute("aria-current", String(el.dataset.section === section?.key));
    }
  }

  function render() {
    $("check-draft").textContent = checking ? "返回说明" : "本地检查";
    $("check-draft").setAttribute("aria-expanded", String(checking));
    if (!guide) return;
    if (checking) {
      list.innerHTML = guide.issues.map(issue => issue.line ?
        `<button class="guide-item" data-line="${issue.line}"><span>第 ${issue.line} 行</span>${clean(issue.text)}</button>` :
        `<p class="guide-item">${clean(issue.text)}</p>`).join("") ||
        '<p class="guide-item">未发现明显缺项。参数是否可行仍需工程验证。</p>';
    } else {
      const sections = [...guide.sections].sort((a,b) => Number(!a.summary) - Number(!b.summary));
      list.innerHTML = sections.map(s => `<button class="guide-item" data-line="${s.line}" data-section="${clean(s.key)}">
        <span>${s.status ? clean(s.status) + " · " : ""}第 ${s.line} 行</span><strong>${clean(s.title)}</strong><code>${clean(s.key)}</code>
        <small>${clean(s.hint)}</small>${s.summary ? `<p>${clean(s.summary)}</p>` : ""}</button>`).join("");
    }
    explainLine();
  }

  function invalidate() {
    clearTimeout(timer);
    pending?.abort();
    pending = null;
    guide = null;
    list.replaceChildren();
    help.textContent = "正在解析当前定义…";
    status();
  }

  async function show() {
    if (guide || !state.project) return;
    invalidate();
    const request = pending = new AbortController();
    try {
      const result = await post("explain", editor.value, request.signal);
      if (request !== pending) return;
      guide = result;
      render();
    } catch (error) {
      if (request === pending) help.textContent = error.message;
    }
  }

  function saved() {
    undo = null;
    $("undo-ai").hidden = true;
    status();
  }

  function reset() {
    generation?.abort();
    if (dialog.open) dialog.close();
    $("ai-goal").value = "";
    checking = false;
    saved();
    invalidate();
    render();
  }

  function jump(line) {
    const lines = editor.value.split("\n");
    const start = lines.slice(0, line-1).reduce((n, s) => n + s.length + 1, 0);
    editor.focus({preventScroll: true});
    editor.setSelectionRange(start, start + lines[line-1].length);
    editor.scrollTop = Math.max(0, (line-3) * parseFloat(getComputedStyle(editor).lineHeight));
    editor.scrollLeft = 0;
    if (editor.getBoundingClientRect().top < -40) editor.scrollIntoView({block: "center"});
    explainLine();
  }

  list.addEventListener("click", event => {
    const row = event.target.closest("[data-line]");
    if (row) jump(Number(row.dataset.line));
  });
  $("check-draft").onclick = () => {
    checking = !checking;
    render();
    list.scrollTop = 0;
  };
  editor.addEventListener("input", () => {
    saved();
    invalidate();
    timer = setTimeout(show, 350);
  });
  for (const type of ["click", "keyup", "select"]) editor.addEventListener(type, explainLine);

  const message = $("ai-status"), generate = $("generate-ai"), apply = $("apply-ai");
  function clearPreview() {
    preview = null;
    $("ai-changes").replaceChildren();
    message.textContent = "";
    message.classList.remove("error");
    apply.hidden = true;
  }

  $("optimize-spec").onclick = () => {
    clearPreview();
    dialog.showModal();
  };
  dialog.addEventListener("close", () => {
    generation?.abort();
    clearPreview();
  });
  $("ai-goal").addEventListener("input", clearPreview);
  generate.onclick = async () => {
    clearPreview();
    const request = generation = new AbortController();
    const source = editor.value;
    const project = state.project.id;
    generate.disabled = $("ai-goal").disabled = true;
    message.textContent = "正在生成建议，原文将保留…";
    try {
      const result = await post("optimize", source, request.signal, $("ai-goal").value);
      if (request.signal.aborted) return;
      preview = {source, project, changes: result.changes};
      message.textContent = [result.model, result.summary || (result.changes.length ? "请核对建议。" : "暂无需要修改的字段。")].filter(Boolean).join(" · ");
      $("ai-changes").innerHTML = result.changes.map((c,i) => `<label>
        <input type="checkbox" value="${i}" checked><strong>第 ${c.line} 行 · ${clean(c.path)}</strong>
        <del>原值　${clean(c.before)}</del><ins>建议　${clean(c.after)}</ins>${clean(c.reason)}</label>`).join("");
      apply.hidden = !result.changes.length;
      apply.disabled = false;
    } catch (error) {
      if (request.signal.aborted) return;
      message.classList.add("error");
      message.textContent = error.message;
      if (error.message.includes("IIINNOW") && ["localhost","127.0.0.1"].includes(location.hostname)) {
        const link = document.createElement("a");
        link.href = "http://127.0.0.1:5173/";
        link.target = "_blank";
        link.rel = "noopener";
        link.textContent = " 打开 IIINNOW ↗";
        message.append(link);
      }
    } finally {
      if (generation === request) generate.disabled = $("ai-goal").disabled = false;
    }
  };

  $("ai-changes").onchange = () => { apply.disabled = !$("ai-changes").querySelector(":checked"); };
  apply.onclick = () => {
    if (!preview || preview.source !== editor.value || preview.project !== state.project?.id) {
      clearPreview();
      message.textContent = "定义已变化，请重新生成建议。";
      return;
    }
    const changes = [...$("ai-changes").querySelectorAll(":checked")].map(box => preview.changes[box.value])
      .sort((a,b) => b.start - a.start);
    if (!changes.length) return;
    let draft = preview.source;
    for (const c of changes) {
      const end = c.start + c.before.length;
      if (draft.slice(c.start, end) !== c.before) {
        message.textContent = "原值不匹配，请重新生成建议。";
        return;
      }
      draft = draft.slice(0, c.start) + c.after + draft.slice(end);
    }
    undo = preview.source;
    editor.value = draft;
    $("undo-ai").hidden = false;
    dialog.close();
    invalidate();
    show();
    jump(changes.at(-1).line);
    notice("已应用 " + changes.length + " 项建议。请核对后点击「保存定义」。");
  };
  $("undo-ai").onclick = () => {
    if (undo === null) return;
    editor.value = undo;
    saved();
    invalidate();
    show();
    notice("已撤销本次优化。");
  };
  return {show, reset, saved};
}
