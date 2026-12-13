"use strict";

const $ = (id) => document.getElementById(id);
const say = (zh, en) => (english ? en : zh);
let english = false;
let ticket = "";
const launchKey = /^[A-Za-z0-9_-]{43}$/.test(location.hash.slice(1))
  ? location.hash.slice(1)
  : "";
try {
  english = sessionStorage.getItem("tc-language") === "en";
  ticket = launchKey || sessionStorage.getItem("tc-session") || "";
  if (ticket) sessionStorage.setItem("tc-session", ticket);
} catch {
  ticket = launchKey;
}
if (launchKey) history.replaceState(null, "", location.pathname + location.search);

const words = {
  workspace: ["项目工作区", "Workspace"],
  overview: ["项目总览", "Overview"],
  brief: ["项目全局简报", "Project brief"],
  reviews: ["交稿跟进", "Submissions"],
  tasks: ["任务与成员", "Tasks & people"],
  sources: ["共享资料", "Shared work"],
  experience: ["项目经验", "Project lessons"],
  optional: ["可选", "Optional"],
  tools: ["本机工具", "Local tools"],
  local: ["本机", "This computer"],
  localBoard: ["本地看板", "Local board"],
  refresh: ["刷新", "Refresh"],
  skip: ["跳至内容", "Skip to content"],
};
const labels = {
  active: ["进行中", "Active"],
  waiting: ["等待中", "Waiting"],
  paused: ["已暂停", "Paused"],
  complete: ["已完成", "Complete"],
  revoked: ["已撤权", "Revoked"],
  proposed: ["提议中", "Proposed"],
  retired: ["已停用", "Retired"],
  received: ["已收件", "Received"],
  technically_received: ["技术已收件", "Technical receipt"],
  needs_revision: ["需要修订", "Revision requested"],
  needs_decision: ["需作决定", "Decision needed"],
  pending: ["待核对", "Awaiting review"],
  unknown: ["证据不足", "Evidence needed"],
  candidate: ["候选可用", "Candidate"],
  not_applicable: ["条件不符", "Conditions differ"],
  review_required: ["需要重估", "Recheck"],
};
const boardViews = new Set(["reviews", ...Array.from(document.querySelectorAll(".nav[data-view]"), el => el.dataset.view)]);
function requestedView() {
  const requested = new URLSearchParams(location.search).get("view");
  return boardViews.has(requested) ? requested : "overview";
}
let board,
  view = requestedView(),
  notifications,
  routes,
  release,
  toastTimer;
let readSerial = 0;
const word = (key) => words[key][english ? 1 : 0];
const label = (key) =>
  labels[key]?.[english ? 1 : 0] || key || say("未知", "Unknown");
const text = (tag, cls, value) => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (value !== undefined) el.textContent = value;
  return el;
};
const box = (...children) => {
  const el = text("div");
  el.append(...children);
  return el;
};
function button(caption, className, handler) {
  const el = text("button", className, caption);
  el.type = "button";
  el.addEventListener("click", handler);
  return el;
}
function icon(kind) {
  const el = text("i", "ico " + kind);
  el.setAttribute("aria-hidden", "true");
  return el;
}
function pill(value, color) {
  return text("span", "pill " + color, value);
}
function time(value) {
  if (!value) return say("暂无记录", "No record");
  return new Intl.DateTimeFormat(english ? "en-GB" : "zh-CN", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(new Date(value));
}
function member(id) {
  return (
    board.members.items.find((x) => x.binding_id === id)?.display_name ||
    board.owners.find((x) => x.id === id)?.name || id
  );
}
function task(id) {
  return board.tasks.items.find((x) => x.task_id === id)?.title || id;
}
function taskTag(references, showLabel = true) {
  const tasks = new Map();
  for (const ref of Array.isArray(references) ? references : [references]) {
    if (ref.task_id) tasks.set(ref.task_id, ref.task_title || task(ref.task_id));
  }
  const prefix = say("关联任务：", "Linked task: ");
  const title = [...tasks.values()].join(say("、", ", ")) || say("未关联", "Unassigned");
  const tag = text("span", "task-tag");
  if (showLabel) tag.append(text("span", "task-tag-label", prefix));
  tag.append(text("span", "task-tag-title", title));
  tag.title = prefix + title;
  return tag;
}
function announce(message) {
  $("toast").textContent = message;
  $("toast").classList.add("shown");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").classList.remove("shown"), 2400);
}
function clearAnnouncement() {
  clearTimeout(toastTimer);
  $("toast").classList.remove("shown");
  $("toast").textContent = "";
}
async function api(path, body) {
  const options = {
    cache: "no-store",
    headers: { "X-TaskCarry-Board": ticket },
  };
  if (body !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  const response = await fetch("/api/" + path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "unavailable");
  return data;
}
function errorText(reason) {
  if (reason === "access")
    return say(
      "请从本机启动入口重新打开这个项目的看板。",
      "Reopen this board from its local launcher.",
    );
  if (reason === "BOARD_CHANGED")
    return say(
      "项目已有更新，请刷新后继续。",
      "The project changed. Refresh to continue.",
    );
  if (reason === "CAPTURE_CHANGED" || reason === "CAPTURE_UNAVAILABLE")
    return say("这个对话的设置已有变化，请按成员卡上的最新状态重试。",
      "This chat's settings changed. Check the member card and try again.");
  if (reason === "CAPTURE_HOOK_CHANGED") return say("这个对话的保存配置已手动修改。请让管家核对本目录的设置。","This chat's capture settings were edited manually. Ask your manager to check the workspace settings.");
  if (reason === "HOST_UNAVAILABLE") return say("无法启动本机 Codex 读取程序。请确认 Codex 已安装，再重试。","The local Codex reader could not start. Check that Codex is installed and retry.");
  if (reason === "HOST_PROTOCOL_ERROR" || reason === "HOST_REQUEST_FAILED") return say("Codex 未返回可核实的对话格式，请让管家检查本机读取程序。","Codex did not return a verifiable conversation format. Ask the manager to check the local reader.");
  if (reason === "HOST_TIMEOUT" || reason === "BUSY") return say("读取程序或项目正忙，请稍后再试。","The reader or project is busy. Please retry shortly.");
  if (reason === "invalid")
    return say(
      "请核对输入的两项信息，再试一次。",
      "Check both fields and try again.",
    );
  return say(
    "暂时无法核实这项内容。请刷新或重新打开项目。",
    "This information is unavailable. Refresh or reopen the project.",
  );
}
function heading(title, sub) {
  const row = text("div", "page-heading");
  row.append(box(text("h1", "", title), text("p", "meta", sub)));
  return row;
}
function sectionHeading(title, action) {
  const row = text("div", "section-head");
  row.append(text("h2", "", title));
  if (action) row.append(action);
  return row;
}
function openDialog(kicker, title, ...children) {
  clearAnnouncement();
  readSerial++;
  $("drawer-kicker").textContent = kicker;
  $("drawer-title").textContent = title;
  $("drawer-body").replaceChildren(...children);
  if (!$("drawer").open) $("drawer").showModal();
}
function kv(entries) {
  const list = text("dl", "kv");
  for (const [key, value] of entries)
    list.append(text("dt", "", key), text("dd", "", value ?? "—"));
  return list;
}
async function refresh() {
  if ($("drawer").open) $("drawer").close();
  $("content").setAttribute("aria-busy", "true");
  $("refresh").disabled = true;
  try {
    board = await api("board");
    clearListCache();
    notifications = null;
    if (view === "tools") await loadTools();
    render();
  } catch (err) {
    board = null;
    const message = text("section", "empty-page");
    message.append(
      text("h1", "", say("本地项目看板", "Local project board")),
      text("p", "detail", errorText(err.message)),
    );
    $("content").replaceChildren(message);
  } finally {
    $("refresh").disabled = false;
    $("content").setAttribute("aria-busy", "false");
  }
}
async function setView(next, fromHistory = false) {
  clearAnnouncement();
  if (view !== next) {
    savedScroll[view] = window.scrollY;
    if (!fromHistory) {
      const url = new URL(location.href);
      if (next === "overview") url.searchParams.delete("view");
      else url.searchParams.set("view", next);
      history.pushState(null, "", url.pathname + url.search);
    }
  }
  view = next;
  if (view === "tools" && !notifications) await loadTools();
  render();
  window.scrollTo(0, savedScroll[next] || 0);
}
function syncLabels() {
  document.documentElement.lang = english ? "en" : "zh-CN";
  document
    .querySelectorAll("[data-t]")
    .forEach((el) => (el.textContent = word(el.dataset.t)));
  document.querySelectorAll("[data-view]").forEach((el) => {
    const selected = el.dataset.view === view || (view === "reviews" && el.dataset.view === "overview");
    el.classList.toggle("active", selected);
    if (selected) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  });
  $("lang").textContent = english ? "中文" : "EN";
  $("crumb-view").textContent = word(view);
  $("dismiss").setAttribute("aria-label", say("关闭", "Close"));
}
function metric(name, n, kind, action) {
  const el = button("", "metric", action);
  const mark = text("span", "metric-icon");
  mark.append(icon(kind));
  el.append(text("span", "name", name), text("strong", "", n), mark);
  return el;
}
function kicker(kind, name) {
  const el = text("div", "panel-kicker");
  el.append(icon(kind), text("span", "", name));
  return el;
}
function reviewVersion(revision, verdict, color) {
  const el = pill("r" + revision + " " + label(verdict), color);
  el.title = say("交稿第 " + revision + " 版 · ", "Submission revision " + revision + " · ") + label(verdict);
  return el;
}
function reviewRow(r) {
  const row = text("li", "submission-row");
  const meta = text("div", "entry-meta");
  meta.append(text("span", "byline", member(r.binding_id)), taskTag(r));
  const timeline = text("div", "review-versions");
  if (r.previous)
    timeline.append(
      reviewVersion(r.previous.handback_revision, r.previous.verdict, "gray"),
      text("span", "revision-arrow", "→"),
    );
  timeline.append(reviewVersion(r.revision, r.verdict || "pending", isPending(r) ? "amber" : "green"));
  row.append(
    text("h3", "submission-title", sourceName(r.sources[0])), meta, timeline,
    button(say("查看本次交稿 · " + r.sources.length + " 份", "View submission · " + r.sources.length + (r.sources.length === 1 ? " file" : " files")), "text-btn review-open", () =>
      showHandback(r),
    ),
  );
  return row;
}
function reviewList(items) {
  const list = text("ul", "submission-list");
  for (const item of items) list.append(reviewRow(item));
  return list;
}
function experienceCard(item) {
  const el = text("article", "panel insight");
  el.append(kicker("diamond", word("experience")));
  if (!item || item.withheld) {
    el.append(
      text(
        "p",
        "empty",
        item
          ? say("依据暂不可读", "Evidence unavailable")
          : say("尚无可读的经验", "No lessons available"),
      ),
    );
    return el;
  }
  el.append(text("h3", "", item.problem), text("p", "detail", item.suggestion));
  el.append(text("p", "detail", say("适用范围 · ", "Scope · ") +
    (item.scope === "project" ? board.project : task(item.task_id))));
  el.append(
    pill(
      lessonState(item.state),
      item.state === "active" ? "green" : "gray",
    ),
  );
  const actions = text("div", "actions");
  actions.append(
    button(say("查看依据与反馈 →", "View evidence and feedback →"), "text-btn", () =>
      showExperience(item),
    ),
  );
  el.append(actions);
  return el;
}
function showExperience(item, back) {
  const rule = (list) =>
    (list || []).map((x) => x.key + " = " + x.equals).join(" · ") || "—";
  const grouped = (item.exclusion_groups || [])
    .map((group) => "(" + rule(group) + ")")
    .join(" / ");
  openDialog(
    word("experience"),
    item.problem,
    text("p", "detail", item.suggestion),
    kv([
      [
        say("适用范围", "Scope"),
        item.scope === "project" ? word("workspace") : task(item.task_id),
      ],
      [
        say("经验状态", "Lifecycle"),
        lessonState(item.state),
      ],
      [say("适用前提", "Prerequisites"), rule(item.applies_when)],
      [
        say("反例", "Exceptions"),
        [rule(item.exclusions), grouped].filter(Boolean).join(" / "),
      ],
      [say("重估条件", "Recheck when"), rule(item.reevaluate_when)],
      [
        say("尚待核对的条件", "Conditions to check"),
        (item.missing_evidence || [])
          .map((x) => (typeof x === "string" ? x : x.key))
          .filter(Boolean)
          .join(" · ") || "—",
      ],
      [
        say("依据的版次", "Evidence revision"),
        item.reason_codes.includes("bound_version_changed")
          ? say(
              "所引用的资料已有新版",
              "The referenced source has a newer revision",
            )
          : "—",
      ],
      [
        say("同版反馈 / 反例", "Feedback / counterevidence"),
        (item.feedback_limited ? "≥" : "") +
          item.feedback_count +
          " / " +
          item.feedback_warning,
      ],
    ]),
  );
  if (back) $("drawer-body").prepend(button(say("‹ 返回资料", "‹ Back to source"), "text-btn", back));
  for (const feedback of item.feedback) {
    const row = text("p", "reading-note");
    row.append(text("strong", "", member(feedback.owner_binding_id) || ""), document.createTextNode(" · " + feedback.summary));
    $("drawer-body").append(row);
  }
  for (const ref of item.basis) {
    const name = ref.display_title || ref.reference_id;
    const caption = name + " · r" + ref.revision + say(" 原文", " original");
    const row = text("div", "actions");
    row.append(
      button(caption, "text-btn", () => showSource(ref)),
      text(
        "span",
        "source-id",
        say("当前 r", "Current r") + ref.current_revision,
      ),
    );
    $("drawer-body").append(row);
  }
}
async function copyText(value, message) {
  const languageAtCopy = english;
  try {
    await navigator.clipboard.writeText(value);
    if (languageAtCopy === english) announce(message);
  } catch {
    const input = document.createElement("textarea");
    input.value = value;
    input.readOnly = true;
    openDialog(word("sources"), say("复制引用", "Copy reference"), input);
    input.select();
  }
}
function copyRef(ref) {
  return copyText(ref.reference_id + " rev " + ref.revision + " (" + ref.content_sha256.slice(0, 8) + ")",
    say("已复制准确引用", "Exact reference copied"));
}
async function showSource(ref, back, handback) {
  openDialog(
    word("sources"),
    ref.display_title || ref.reference_id,
    text("p", "detail", say("正在读取…", "Reading…")),
  );
  const token = readSerial;
  const body = $("drawer-body");
  let original = "";
  const pre = text("pre", "preview");
  const actions = text("div", "actions");
  async function readPage(offset) {
    try {
      const params = new URLSearchParams({
        id: ref.reference_id,
        rev: ref.revision,
        sha: ref.content_sha256,
        offset,
      });
      const data = await api("source?" + params);
      if (token !== readSerial || !$("drawer").open) return;
      original += data.text || "";
      pre.textContent = original;
      actions.replaceChildren(
        button(say("复制给工作对话", "Copy for work chat"), "primary", () => copyFollowup(ref, data.current, handback)),
        button(say("复制准确引用", "Copy exact reference"), "secondary", () => copyRef(ref)),
        button(say("版本记录", "Version history"), "secondary", () =>
          showHistory(ref, () => showSource(ref, back, handback))),
      );
      if (data.next !== null)
        actions.append(
          button(say("读下一页", "Read next page"), "secondary", (e) => {
            e.currentTarget.disabled = true;
            readPage(data.next);
          }),
        );
      const info = document.createElement("details");
      info.append(text("summary", "", say("资料信息与指纹", "Source details and hash")), kv([
          [say("资料编号", "Source"), ref.reference_id],
          [say("关联任务", "Linked task"), data.task_title || task(data.task_id)],
          [say("共享者", "Shared by"), member(data.owner_binding_id)],
          [say("大小", "Size"), data.size + " B"],
        ]), text("p", "full-hash", "SHA-256  " + ref.content_sha256));
      const versionBar = text("div", "actions");
      if (back) versionBar.append(button(say("‹ 返回", "‹ Back"), "text-btn", back));
      versionBar.append(text("span", "rev", say("资料第 ", "Source r") + ref.revision + say(" 版", "")));
      versionBar.append(taskTag(data));
      if (data.current.revision !== ref.revision)
        versionBar.append(button(say("查看最新版 r", "View latest r") + data.current.revision, "text-btn",
          () => showSource(data.current, () => showSource(ref, back, handback))));
      let content = pre;
      if (data.image) {
        content = document.createElement("img");
        content.className = "source-image";
        content.alt = ref.display_title || ref.reference_id;
        content.addEventListener("error", () => content.replaceWith(text("p", "empty",
          say("浏览器无法显示这张图，可复制资料引用。", "This image could not be displayed. You can copy its reference."))));
        content.src = "data:" + data.media_type + ";base64," + data.image;
      } else if (data.text === null) {
        content = text("p", "empty", data.image_unavailable === "size"
          ? say("这张图超过 4 MiB，可复制准确引用在工作对话中查看。", "Image exceeds 4 MiB. Use its reference in your work chat.")
          : say("此格式只显示文件信息。", "Metadata only for this format."));
      }
      body.replaceChildren(versionBar, actions, content, info);
      for (const related of data.related) {
        const caption = say("相关经验 · ", "Related lesson · ") + related.note.problem +
          " (" + say("引用 ", "cites ") + related.cited_revisions.map(n => "r" + n).join(", ") + ")";
        body.append(button(caption, "text-btn", () =>
          showExperience(related.note, () => showSource(ref, back, handback))));
      }
      if (data.limited)
        body.append(
          text(
            "p",
            "detail",
            say("已到预览大小上限。", "Preview size limit reached."),
          ),
        );
    } catch (err) {
      if (token === readSerial)
        body.replaceChildren(text("p", "message", errorText(err.message)));
    }
  }
  await readPage(0);
}
function sourceTable(items) {
  const frame = text("div", "tablebox");
  if (!items.length) {
    frame.append(
      text(
        "p",
        "empty",
        say("尚无项目共享资料。", "No project-shared work yet."),
      ),
    );
    return frame;
  }
  const table = document.createElement("table");
  const head = table.createTHead().insertRow();
  for (const name of [
    say("成果名称", "Work"),
    say("关联任务", "Linked task"),
    say("修订", "Revision"),
    say("共享者", "Shared by"),
    say("指纹 / 复制", "Hash / Copy"),
    say("更新时间", "Updated"),
  ])
    head.append(text("th", "", name));
  const body = table.createTBody();
  for (const ref of items) {
    const row = body.insertRow();
    const doc = text("div", "doc-row");
    const mark = text("span", "doc-icon");
    mark.append(icon("files"));
    doc.append(
      mark,
      box(
        button(ref.display_title || ref.reference_id, "doc-title", () =>
          showSource(ref),
        ),
        text("small", "", ref.reference_id),
      ),
    );
    row.insertCell().append(doc);
    row.insertCell().append(taskTag(ref, false));
    row.insertCell().append(text("span", "rev", "r" + ref.revision));
    row.insertCell().textContent = member(ref.owner_binding_id);
    const copy = button(ref.content_sha256.slice(0, 8), "copy", () =>
      copyRef(ref),
    );
    copy.append(icon("files"));
    copy.setAttribute(
      "aria-label",
      say("复制引用 ", "Copy reference ") + ref.reference_id,
    );
    row.insertCell().append(copy);
    row.insertCell().textContent = ref.published_at
      ? time(ref.published_at)
      : say("时间未知", "Unknown");
  }
  frame.append(table);
  return frame;
}
function gotoButton(name, target) {
  return button(name + " →", "text-btn", () => setView(target));
}
function overview(main) {
  main.append(
    heading(
      board.project,
      say("最近项目更新  ", "Last project update  ") + time(board.updated_at),
    ),
  );
  const kpis = text("section", "kpis");
  kpis.append(
    metric(say("工作任务", "Tasks"), board.tasks.total, "tasks", () => setView("tasks")),
    metric(say("已登记岗位", "Registered roles"), board.members.total, "grid", async () => {
      await setView("tasks");
      $("people-section").scrollIntoView();
    }),
    metric(word("sources"), board.sources.total, "files", () => setView("sources")),
    metric(
      say("待处理交稿", "Pending reviews"),
      board.reviews.pending,
      "diamond",
      openPending,
    ),
  );
  const pending = board.reviews.items.filter(isPending).slice(0, 3);
  main.append(
    kpis,
    sectionHeading(say("需要跟进", "Needs attention"),
      button(say("查看交稿记录 →", "All submissions →"), "text-btn", () => openReviews(""))),
    pending.length ? reviewList(pending) : text("p", "empty overview-empty", say("当前没有待跟进的交稿。", "No submissions need attention.")),
    sectionHeading(
      say("最近共享", "Recent publications"),
      gotoButton(say("全部资料", "All sources"), "sources"),
    ),
    recentPublications(board.recent),
  );
}
function more(main, section) {
  const group = board[section];
  if (!group.more) return;
  const area = text("div", "section-foot");
  area.append(
    button(say("显示更多", "Show more"), "secondary", async (e) => {
      e.currentTarget.disabled = true;
      try {
        const batch = await api(
          "page?" +
            new URLSearchParams({
              section,
              page: group.page + 1,
              stamp: board.stamp,
            }),
        );
        group.items.push(...batch.items);
        group.page = batch.page;
        group.more = batch.more;
        render();
      } catch (err) {
        announce(errorText(err.message));
        render();
      }
    }),
  );
  main.append(area);
}
function taskRows(items) {
  const list = text("div", "list");
  for (const item of items) {
    const card = text("article", "line-card task-row");
    card.append(
      text("h3", "", item.title || item.task_id),
      pill(
        label(item.state),
        { active: "blue", waiting: "amber", paused: "gray", complete: "green" }[
          item.state
        ] || "gray",
      ),
    );
    list.append(card);
  }
  if (!list.children.length)
    list.append(text("p", "empty", say("暂无任务。", "No tasks yet.")));
  return list;
}
function tasks(main) {
  main.append(heading(word("tasks"), board.project), sectionHeading(say("工作任务", "Tasks")));
  browseSection(main, "tasks");
  const people = text("section", "section-gap");
  people.id = "people-section";
  people.append(sectionHeading(say("项目成员", "Members")));
  const cards = text("div", "members");
  const former = text("div", "members");
  const captureSlots = new Map();
  for (const m of board.members.items) {
    const card = text("article", "panel member");
    const name = m.role_label || m.display_name || m.binding_id;
    card.append(text("h3", "", name), text("p", "detail", board.project));
    if (board.settings_enabled && m.state === "active" && ["governor", "worker"].includes(m.role)) {
      const slot = text("div", "member-capture");
      card.append(slot);
      captureSlots.set(m.binding_id, {slot, name});
    }
    (m.state === "revoked" ? former : cards).append(card);
  }
  people.append(cards);
  if (captureSlots.size) {
    const help = text("p", "capture-help", say(
      "开启后，队友可按需读取这个对话最近共享的 8 轮问答。关闭后停止新增，已共享的问答仍可读。",
      "When on, teammates can read the last 8 shared exchanges in this chat. Turning sharing off stops new exchanges and keeps those already shared available."));
    help.id = "member-capture-help";
    people.append(help);
  }
  if (former.childElementCount) {
    const past = document.createElement("details");
    past.className = "former-members";
    past.append(text("summary", "", say("已撤回的岗位", "Revoked roles") + " (" + former.childElementCount + ")"), former);
    people.append(past);
  }
  main.append(people);
  more(main, "members");
  if (captureSlots.size) memberCaptures(captureSlots);
}
async function loadTools() {
  try {
    notifications = await api("reminders");
  } catch {
    notifications = { error: true };
  }
}
function formPanel(action) {
  const real = board.settings_enabled && !board.standby;
  const secretField = (name, title) => {
    const wrap = text("label", "form-label", title);
    const input = document.createElement("input");
    input.name = name;
    input.type = "password";
    input.autocomplete = "off";
    input.required = true;
    input.readOnly = !real;
    input.maxLength = name === "url" ? 2048 : 1024;
    wrap.append(input);
    return [wrap, input];
  };
  const form = document.createElement("form");
  const [addressLabel, url] = secretField(
    "url",
    say("机器人 Webhook 地址", "Robot webhook URL"),
  );
  url.placeholder = "https://open.feishu.cn/open-apis/bot/v2/hook/…";
  const [keyLabel, secret] = secretField(
    "secret",
    say("签名密钥", "Signing key"),
  );
  const submit = text(
    "button",
    "primary",
    say("保存并开启提醒", "Save and turn on"),
  );
  submit.type = "submit";
  const updateSubmit = () => { submit.disabled = !real || !url.value.trim() || !secret.value.trim(); };
  updateSubmit();
  form.addEventListener("input", updateSubmit);
  const actions = text("div", "actions");
  actions.append(submit);
  const info = text(
    "p",
    "detail",
    real
      ? say(
          "本项目新共享的成果会发送到这个机器人所在的群。",
          "New project shares go to the group for this robot.",
        )
      : say(
          "此预览只展示设置。请在自己的项目看板中配置。",
          "Settings preview. Configure notifications in your own project board.",
        ),
  );
  form.append(info, addressLabel, keyLabel, actions);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!real) return;
    const values = { action: "enable", url: url.value, secret: secret.value };
    url.value = "";
    secret.value = "";
    submit.disabled = true;
    await change(values);
    updateSubmit();
  });
  openDialog(
    word("tools"),
    action === "change"
      ? say("更换飞书机器人", "Change Feishu robot")
      : say("设置飞书机器人", "Set up Feishu robot"),
    form,
  );
}
async function change(body) {
  try {
    notifications = await api("reminders", body);
    if ($("drawer").open) $("drawer").close();
    render();
    announce(say("提醒设置已更新", "Notification settings updated"));
  } catch (err) {
    announce(errorText(err.message));
  }
}
function toolsPage(main) {
  main.append(heading(word("tools"), board.project));
  const card = text("section", "panel tool-card");
  card.append(
    kicker("sliders", say("项目通知", "Project notifications")),
    text("h3", "", say("飞书群提醒", "Feishu group updates")),
  );
  const n = notifications;
  if (!n || n.error || !n.supported)
    card.append(
      text(
        "p",
        "detail",
        n?.error
          ? say("状态暂不可读", "Status unavailable")
          : say("此功能适用于 Windows。", "Available on Windows."),
      ),
    );
  else {
    card.append(
      pill(
        n.enabled
          ? n.running
            ? say("提醒已开启", "On")
            : say("已开启，后台未确认", "Enabled, process unconfirmed")
          : n.configured
            ? say("提醒已暂停", "Paused")
            : say("尚未配置", "Not configured"),
        n.enabled ? "green" : "gray",
      ),
    );
    card.append(
      text(
        "p",
        "detail",
        say(
          "只把本项目新共享的成果发到指定群。关闭看板后，已开启的提醒会继续发送。",
          "New project shares go to the chosen group. Closing the board leaves enabled updates running.",
        ),
      ),
      kv([
        [
          say("登录后自动恢复", "At Windows sign-in"),
          n.login_start === null
            ? say("未知", "Unknown")
            : n.login_start
              ? say("已开启", "On")
              : say("未开启", "Off"),
        ],
        [
          say("最近成功发送", "Last accepted"),
          time(n.last_success ? n.last_success * 1000 : null),
        ],
        [
          say("已发送 / 失败 / 待核实", "Accepted / failed / unknown"),
          [n.accepted, n.failed, n.unknown].join(" / "),
        ],
      ]),
    );
    const a = text("div", "actions");
    const setup = button(
      n.configured
        ? say("更换机器人", "Change robot")
        : say("设置机器人", "Set up robot"),
      "primary",
      () => formPanel(n.configured ? "change" : "first"),
    );
    a.append(setup);
    if (n.configured) {
      const toggle = button(
        n.enabled
          ? say("暂停群提醒", "Pause updates")
          : say("恢复群提醒", "Resume updates"),
        "secondary",
        () => change({ action: n.enabled ? "pause" : "resume" }),
      );
      toggle.disabled = !board.settings_enabled || board.standby;
      a.append(toggle);
      const forget = button(
        say("停用并清除", "Turn off and clear"),
        "secondary",
        () =>
          openDialog(
            word("tools"),
            say("清除本项目的机器人？", "Clear this project’s robot?"),
            text(
              "p",
              "detail",
              board.project +
                " · " +
                say(
                  "群提醒将停止，保存的地址和签名密钥会从本机订阅中清除。",
                  "Updates will stop and saved credentials will be cleared.",
                ),
            ),
            button(say("确认停用并清除", "Confirm removal"), "secondary", () =>
              change({ action: "forget" }),
            ),
            button(say("取消", "Cancel"), "secondary", () => $("drawer").close()),
          ),
      );
      forget.disabled = toggle.disabled;
      a.append(forget);
    }
    card.append(a);
    if (!board.settings_enabled || board.standby)
      card.append(text("p", "detail", say("如需管理群提醒，请打开负责发送提醒的电脑上的主项目看板。",
        "To manage these updates, open the primary project board on the computer that sends them.")));
  }
  main.append(card);
  const pair = text("div", "split");
  const route = text("article", "panel tool-card");
  route.append(
    kicker("window", say("跨机协作", "Remote access")),
    text("h3", "", say("本机协作入口", "Local collaboration routes")),
  );
  const result = text("div", "route-result");
  result.setAttribute("role", "status");
  const check = button("", "secondary", async () => {
    routes = { state: "checking" };
    showRoutes();
    try {
      routes = await api("routes", {});
    } catch {
      routes = { state: "unknown" };
    }
    routes.checkedAt = new Date();
    if (route.isConnected) showRoutes();
    else if (view === "tools") render();
  });
  function showRoutes() {
    result.replaceChildren();
    check.disabled = routes?.state === "checking";
    check.textContent = !routes ? say("检查入口", "Check routes") : check.disabled
      ? say("正在检查…", "Checking…") : say("重新检查", "Check again");
    if (routes?.state === "checked") {
      const state = enabled => enabled ? say("已配置", "Configured") : say("未配置", "Not configured");
      result.append(kv([
        [say("私网入口（Serve）", "Private HTTPS (Serve)"), state(routes.serve)],
        [say("公网入口（Funnel）", "Public HTTPS (Funnel)"), state(routes.funnel)],
      ]));
    } else {
      const message = {
        checking: say("正在读取本机 Tailscale 配置…", "Reading this computer’s Tailscale settings…"),
        unavailable: say("本机未找到 Tailscale。安装后可重新检查。", "Tailscale was not found on this computer. Install it and check again."),
        timeout: say("检查超时。请确认 Tailscale 正在运行，再重新检查。", "The check timed out. Make sure Tailscale is running and try again."),
        unknown: say("未能读取入口状态。请查看本机 Tailscale 后重新检查。", "Could not read the route status. Check Tailscale on this computer and try again."),
      };
      result.append(text("p", "detail", message[routes?.state] ||
        say("查看这台电脑已配置的 Tailscale HTTPS 入口。", "Check the Tailscale HTTPS routes configured on this computer.")));
    }
    if (routes?.checkedAt)
      result.append(text("p", "detail", say("检查时间 ", "Checked at ") +
        routes.checkedAt.toLocaleTimeString(english ? "en-GB" : "zh-CN", {hour12: false})));
  }
  showRoutes();
  route.append(result, check);
  const version = text("article", "panel tool-card");
  version.append(
    kicker("files", say("版本", "Version")),
    text("h3", "", say("官方发行版本", "Official releases")),
    text(
      "p",
      "detail",
      say("本机运行版本 ", "Running version ") + board.runtime_version,
    ),
  );
  if (release) {
    const msg =
      release.confirmed && release.version
        ? say("已核实的正式版本 ", "Verified stable release ") + release.version
        : say(
            "本次未能确认最新正式版。",
            "Latest stable release not confirmed.",
          );
    version.append(text("p", "detail", msg));
  }
  version.append(
    button(say("检查更新", "Check for updates"), "secondary", async (e) => {
      e.currentTarget.disabled = true;
      try {
        release = await api("release", {});
      } catch {
        release = { state: "unknown" };
      }
      render();
    }),
  );
  if (release?.url) {
    const link = text("a", "text-btn", say(" 查看发行页", " Release details"));
    link.href = release.url;
    link.target = "_blank";
    link.rel = "noreferrer";
    version.append(link);
  }
  pair.append(route, version);
  main.append(pair);
}
const queryApi = (name, fields) =>
  api(name + "?" + new URLSearchParams(Object.entries(fields).filter(([, v]) => v !== undefined && v !== null && v !== "")));
async function openBriefEntry(revision, id) {
  const page = view;
  try {
    const {entry} = await queryApi("project_overview", {revision, entry_id:id});
    if (view === page) openDialog(word("brief"), entry.title, text("p","detail",entry.summary), ...recordLinks(entry));
  } catch (err) { announce(errorText(err.message)); }
}

function projectBrief(main) {
  const panel = text("section", "panel project-brief");
  panel.setAttribute("aria-label", word("brief"));
  main.append(heading(word("brief"), board.project), panel);
  renderSnapshot(panel);
}

async function renderSnapshot(panel, revision, cursors = []) {
  try {
    panel.setAttribute("aria-busy", "true");
    panel.querySelectorAll("button").forEach(el => { el.disabled = true; });
    const result = await queryApi("project_overview", { revision, cursor: cursors.at(-1), limit: 12 });
    if (!panel.isConnected) return;
    panel.replaceChildren();
    if (!result.published) {
      panel.append(text("p", "meta", say("管家尚未发布简报。", "The first project brief is pending.")));
      return;
    }
    panel.append(text("p", "meta", "r" + result.revision + " · " + time(result.updated_at)));
    if (result.later_evidence) panel.append(text("p","meta",say("此版之后还有项目更新。","New project records are available since this revision.")));
    for (const entry of result.items) {
      const row = text("div", "brief-entry");
      row.append(button(entry.title, "text-btn", () => openBriefEntry(result.revision, entry.id)), text("p", "detail", entry.summary));
      panel.append(row);
    }
    const actions = text("div", "actions");
    if (cursors.length) actions.append(button(say("上一页", "Previous page"), "quiet",
      () => renderSnapshot(panel, result.revision, cursors.slice(0, -1))));
    if (result.next_cursor) actions.append(button(say("下一页", "Next page"), "quiet",
      () => renderSnapshot(panel, result.revision, [...cursors, result.next_cursor])));
    if (result.revision > 1) actions.append(button(say("上一版", "Previous revision"), "quiet",
      () => renderSnapshot(panel, result.revision - 1)));
    if (revision) actions.append(button(say("返回最新版", "Latest revision"), "quiet", () => renderSnapshot(panel)));
    if (actions.childElementCount) panel.append(actions);
  } catch (err) {
    if (panel.isConnected) panel.replaceChildren(text("p", "meta", errorText(err.message)));
  } finally {
    panel.removeAttribute("aria-busy");
  }
}

async function openDecision(title, fields) {
  openDialog(say("项目历史", "Project history"), title);
  const serial = readSerial;
  const body = $("drawer-body");
  const pre = text("pre", "preview");
  const next = button(say("下一页", "Next page"), "quiet", () => read(offset));
  let offset = 0;
  async function read(position) {
    next.disabled = true;
    try {
      const data = await queryApi("project_history", { ...fields, offset: position });
      if (serial !== readSerial) return;
      pre.textContent += data.text;
      offset = data.next_offset;
      next.hidden = data.complete;
      next.disabled = false;
      if (data.complete) {
        const record = JSON.parse(pre.textContent);
        pre.textContent = JSON.stringify(record, null, 2);
      }
    } catch (err) { if (serial === readSerial) announce(errorText(err.message)); }
  }
  body.append(pre, next);
  await read(0);
}

function recordLinks(record) {
  const links = (record.sources || []).map(ref => button(ref.reference_id + " · r" + ref.revision, "text-btn",
    () => showSource(ref)));
  if (record.decision) links.push(button(say("查看决定依据", "Read the decision"), "text-btn",
    () => openDecision(say("决定原件", "Decision record"), record.decision)));
  return links;
}

const chosenChat = new Map();
async function memberCaptures(slots, focusOwner) {
  let inventory;
  try { inventory = await api("capture"); }
  catch (err) {
    for (const {slot} of slots.values()) {
      if (slot.isConnected) slot.replaceChildren(button(say("重新读取对话设置","Retry conversation settings"),
        "text-btn", () => memberCaptures(slots)));
    }
    return;
  }
  for (const [owner, {slot, name}] of slots) {
    if (!slot.isConnected) continue;
    const chats = inventory.sessions.filter(item => item.owner === owner);
    slot.replaceChildren();
    const active = chats.filter(item => item.state === "active");
    const configured = chats.filter(item => item.generation > 0);
    const item = chats.length === 1 ? chats[0] : chats.find(c => c.conversation_id === chosenChat.get(owner))
      || (active.length === 1 ? active[0] : configured.length === 1 ? configured[0] : null);
    if (chats.length > 1) {
      const selector = text("select","chat-select");
      selector.setAttribute("aria-label", say("选择对话","Select chat") + " · " + name);
      const placeholder = text("option","",say("选择要设置的对话","Select a chat")); placeholder.value = "";
      selector.append(placeholder);
      for (const c of chats) {
        const option = text("option","", (c.provider || "AGY") + " · " + c.conversation_id.slice(0,8)
          + (c.state === "active" ? say(" · 已开启"," · On") : ""));
        option.value = c.conversation_id; option.title = c.conversation_id; selector.append(option);
      }
      selector.value = item?.conversation_id || "";
      selector.onchange = () => { chosenChat.set(owner, selector.value); memberCaptures(slots,owner); };
      slot.append(selector);
    }
    const on = item?.state === "active";
    const caption = say("保存对话原文","Save transcript");
    async function change(action) {
      status.textContent = on ? say("关闭中", "Stopping…") : say("开启中", "Starting…");
      toggle.setAttribute("aria-busy","true");
      slot.querySelectorAll("button,select").forEach(el => { el.disabled = true; });
      try {
        await api("capture",{owner,conversation_id:item.conversation_id,action,generation:item.generation});
      } catch (err) { announce(errorText(err.message)); }
      await memberCaptures(slots,owner);
    }
    const toggle = button("", "capture-toggle", () => {
      if (item) change(on ? "close" : item.state === "paused" ? "resume" : "enable");
    });
    const status = text("small","meta capture-state",on ? say("开启","On") : say("关闭","Off"));
    status.setAttribute("aria-hidden","true");
    toggle.append(text("span","capture-title",caption),status,text("span","switch-track"));
    toggle.setAttribute("role","switch"); toggle.setAttribute("aria-checked",String(on));
    toggle.setAttribute("aria-label",caption + " · " + name);
    const reason = board.standby ? say("备用看板仅可查看设置。","Settings are read-only on this standby board.")
      : !chats.length ? say("此岗位尚未关联可共享的对话。","This role has no linked conversation available for sharing.")
      : !item ? say("先选择要设置的对话。","Select a conversation first.") : "";
    toggle.disabled = Boolean(reason);
    toggle.setAttribute("aria-describedby","member-capture-help");
    const controls = text("div","capture-controls");
    if (reason) {
      controls.tabIndex = 0;
      controls.setAttribute("aria-label",name + " · " + reason);
      controls.title = reason;
    }
    controls.append(toggle);
    if (on && item.reader_issue) {
      const issue = item.reader_issue === "source_unavailable"
        ? say("在已授权的工作目录中找不到这个对话，请管家核对目录。","The chat is missing from its authorized workspace. Ask the manager to check the folder.")
        : item.reader_issue === "host_contract"
          ? say("Codex 返回的格式已改变，已暂停采集。已有记录可读。","Capture is paused because the Codex response format changed. Earlier exchanges are available.")
          : item.reader_issue === "history_changed"
            ? say("原来的保存位置已找不到。请核对对话，再关闭并重新开启以从下一轮保存。","The previous turn boundary is missing. Check this chat, then switch sharing off and on to start from the next turn.")
            : say("Codex 暂未返回这轮对话，读取程序会重试。","Codex could not return this turn yet. The reader will retry.");
      controls.append(text("small", "meta", issue));
    }
    slot.append(controls);
    if (focusOwner === owner && !reason) toggle.focus({preventScroll:true});
  }
}

function render() {
  syncLabels();
  if (!board) return;
  const main = $("content");
  main.replaceChildren();
  if (view === "overview") overview(main);
  else if (view === "brief") projectBrief(main);
  else if (view === "tasks") tasks(main);
  else if (["sources", "experience", "reviews"].includes(view)) {
    main.append(heading(word(view), board.project));
    if (view === "experience") {
      main.append(text("p", "detail", say(
        "选配台账：仅存放显式登记、带来源与适用前提的关键经验（不会自动采集日常对话；不使用本项完全不影响多 AI 协作与版本交接）。",
        "Optional ledger: stores only lessons explicitly recorded with source revisions and preconditions (never auto-scraped from casual chat; completely optional for multi-AI collaboration)."
      )));
    }
    browseSection(main, view);
  } else {
    toolsPage(main);
    if (board.settings_enabled) {
      if (notifications?.configured) {
        const prefs = text("section","panel");
        const caption = say("内部团队群的讨论提醒","Discussion notices for an internal team group");
        const select = text("select","quiet"); select.setAttribute("aria-label",caption);
        for (const [mode,zh,en] of [["off","关闭","Off"],["mentions","明确请人跟进时","When follow-up is requested"],["all","所有纪要更新","All memo updates"]]) {
          const option = text("option","",say(zh,en)); option.value = mode; select.append(option);
        }
        select.value = notifications.discussions || "off";
        select.onchange = async () => {
          select.disabled = true;
          try { const saved = await api("discussion-notices",{mode:select.value}); notifications.discussions = saved.mode; }
          catch (err) { select.value = notifications.discussions || "off"; announce(errorText(err.message)); }
          finally { select.disabled = false; }
        };
        prefs.append(sectionHeading(caption),select); main.append(prefs);
      }
    }
  }
  document.title = board.project + " · " + word(view) + " | TaskCarry";
}
$("dismiss").addEventListener("click", () => $("drawer").close());
$("drawer").addEventListener("close", () => {
  if ($("drawer").open) return;
  readSerial++;
  $("drawer-body").replaceChildren();
});
document
  .querySelectorAll("[data-view]")
  .forEach((el) =>
    el.addEventListener("click", () => setView(el.dataset.view)),
  );
window.addEventListener("popstate", () => {
  if ($("drawer").open) $("drawer").close();
  setView(requestedView(), true);
});
$("refresh").addEventListener("click", refresh);
$("lang").addEventListener("click", () => {
  clearAnnouncement();
  english = !english;
  try {
    sessionStorage.setItem("tc-language", english ? "en" : "zh");
  } catch {}
  if ($("drawer").open) $("drawer").close();
  if (board) render();
  else refresh();
});
syncLabels();
refresh();
