"use strict";

const savedScroll = {};
const filters = {
  sources: {query: "", owner: ""},
  tasks: {state: "open"},
  reviews: {state: "open"},
  experience: {state: "current"},
};
const listCache = new Map();
function clearListCache() { listCache.clear(); }
function lessonState(value) {
  return ({active: say("生效中", "Active"), proposed: say("待审核", "Proposed"),
    paused: say("已暂停", "Paused"), retired: say("已废止", "Retired")})[value] || label(value);
}
function isPending(r) {
  return !r.verdict || ["needs_revision", "needs_decision"].includes(r.verdict);
}
function openReviews(state) {
  filters.reviews.state = state;
  savedScroll.reviews = 0;
  setView("reviews");
}
function openPending() { openReviews("open"); }
function sourceName(ref) { return ref.display_title || ref.reference_id; }
function exactRef(ref) { return ref.reference_id + " rev " + ref.revision + " (SHA-256 " + ref.content_sha256 + ")"; }
function copyFollowup(ref, latest, handback) {
  const lines = [say("请在「" + board.project + "」的原工作对话中，接着查看《" + sourceName(ref) + "》第 " + ref.revision + " 版。",
    "Please continue work on “" + sourceName(ref) + "” revision " + ref.revision + " in the original " + board.project + " work chat."), exactRef(ref)];
  if (handback) lines.push(say("本次交稿 ", "Submission ") + handback.handback_id + " r" + handback.revision + " · " + label(handback.verdict || "pending"));
  if (latest.revision !== ref.revision) lines.push(say("资料已有新版，请核对两版差异是否影响本次工作。", "A newer source is available. Check whether the changes affect this work."), exactRef(latest));
  return copyText(lines.join("\n"), say("已复制，可贴进原工作对话", "Copied for your original work chat"));
}
function workList(items, onOpen) {
  const list = text("ul", "work-list");
  for (const ref of items) {
    const row = document.createElement("li");
    const source = text("div", "file-label");
    source.append(button(sourceName(ref), "doc-title", () => onOpen(ref)), taskTag(ref));
    row.append(source, text("span", "rev", "r" + ref.revision));
    list.append(row);
  }
  return list;
}
function showHandback(r) {
  const title = sourceName(r.sources[0]);
  const meta = text("div", "entry-meta");
  meta.append(text("span", "byline", member(r.binding_id)), taskTag(r));
  const tag = text("div", "actions");
  tag.append(text("span", "rev", say("交稿第 ", "Submission r") + r.revision + say(" 版", "")),
    pill(label(r.verdict || "pending"), isPending(r) ? "amber" : "green"));
  openDialog(word("reviews"), title, meta, tag);
  const body = $("drawer-body");
  body.append(sectionHeading(say("本次提交的 " + r.sources.length + " 份资料", "Submitted files (" + r.sources.length + ")")),
    workList(r.sources, ref => showSource(ref, () => showHandback(r), r)));
}
async function showHistory(ref, back) {
  openDialog(word("sources"), say("版本记录", "Version history") + " · " + sourceName(ref));
  const serial = readSerial, body = $("drawer-body");
  body.append(button(say("‹ 返回原文", "‹ Back to source"), "text-btn", back));
  const list = text("div", "version-list");
  body.append(list);
  async function loadPage(page) {
    const params = new URLSearchParams({id: ref.reference_id, rev: ref.revision, sha: ref.content_sha256, page, stamp: board.stamp});
    try {
      const data = await api("history?" + params);
      if (serial !== readSerial) return;
      for (const item of data.items) {
        const row = text("article", "version-row");
        const top = text("div", "review-top");
        top.append(button(say("查看第 " + item.revision + " 版", "Open revision " + item.revision), "text-btn",
          () => showSource(item, () => showHistory(ref, back))), text("small", "mono", item.content_sha256.slice(0, 8)));
        row.append(top);
        if (!item.receipts.length) row.append(text("p", "detail", say("已共享，尚无可见交稿记录", "Shared · no visible submission")));
        for (const receipt of item.receipts) {
          row.append(text("p", "detail", receipt.handback_id + " · " + say("交稿第 ", "submission r") +
            receipt.revision + say(" 版 · ", " · ") + label(receipt.verdict || "pending")));
        }
        if (item.more_receipts) row.append(text("small", "", say("另有交稿记录", "Additional submissions exist")));
        list.append(row);
      }
      if (data.more) list.append(button(say("更早版本", "Earlier revisions"), "secondary", e => {
        e.currentTarget.remove();
        loadPage(page + 1);
      }));
    } catch (err) {
      if (serial === readSerial) list.append(text("p", "message", errorText(err.message)));
    }
  }
  await loadPage(0);
}
function recentPublications(groups) {
  const feed = text("div", "feed");
  if (!groups.length) feed.append(text("p", "empty", say("尚无项目共享资料。", "No project-shared work yet.")));
  for (const batch of groups) {
    const first = batch.items[0], multi = batch.items.length > 1;
    const row = text(multi ? "details" : "div", "feed-item");
    const line = text(multi ? "summary" : "div", "feed-line");
    const mark = text("span", "doc-icon");
    mark.append(icon("files"));
    const name = text("div", "feed-name");
    if (multi) {
      const title = text("strong", "", sourceName(first));
      title.append(text("small", "inline-rev", "r" + first.revision));
      name.append(title);
    } else name.append(button(sourceName(first), "doc-title", () => showSource(first)));
    const meta = text("div", "entry-meta");
    meta.append(text("small", "detail", member(first.owner_binding_id)), taskTag(batch.items));
    name.append(meta);
    line.append(mark, name, text("span", "feed-count", multi
      ? say("同批 " + batch.items.length + " 份", batch.items.length + " files") : "r" + first.revision),
      text("time", "detail feed-time", time(batch.at)));
    row.append(line);
    if (multi) row.append(workList(batch.items, ref => showSource(ref)));
    feed.append(row);
  }
  return feed;
}
function selectFilter(name, value, choices, onChange) {
  const holder = text("label", "field-filter");
  holder.append(text("span", "", name));
  const select = document.createElement("select");
  select.setAttribute("aria-label", name);
  for (const [key, caption] of choices) select.add(new Option(caption, key));
  select.value = value;
  select.addEventListener("change", () => onChange(select.value));
  holder.append(select);
  return holder;
}
function stateChoices(section) {
  const keys = {tasks: ["open", "active", "waiting", "paused", "complete"],
    reviews: ["open", "pending", "needs_revision", "needs_decision", "received", "technically_received"],
    experience: ["current", "active", "proposed", "paused", "retired"]}[section];
  return [...keys.map(key => {
    if (key === "open") return [key, section === "reviews" ? say("只看待跟进", "Needs attention") : say("进行中与等待中", "Active and waiting")];
    if (key === "current") return [key, say("当前项目经验", "Current lessons")];
    return [key, section === "experience" ? lessonState(key) : label(key)];
  }), ["", say("全部状态", "All statuses")]];
}
function browseSection(parent, section) {
  const controls = text("div", "list-tools");
  const count = text("span", "filter-count");
  count.setAttribute("aria-live", "polite");
  const result = text("div", "browse-results");
  const values = filters[section];
  let requestSerial = 0, timer;
  const key = () => JSON.stringify([board.stamp, section, values]);
  async function loadPage(append = false) {
    const cacheKey = key(), serial = ++requestSerial;
    const old = listCache.get(cacheKey);
    let page = append && old ? old.page + 1 : 0;
    let data = append ? null : old;
    const stillCurrent = () => result.isConnected && serial === requestSerial && cacheKey === key();
    if (!data && !append && !Object.values(values).some(Boolean)) data = board[section];
    try {
      if (!data) {
        result.setAttribute("aria-busy", "true");
        if (!append) result.replaceChildren(text("p", "empty", say("正在查找…", "Searching…")));
        const params = new URLSearchParams({section, page, stamp: board.stamp});
        for (const [field, val] of Object.entries(values)) if (val) params.set(field, val);
        data = await api("page?" + params);
      }
      if (!stillCurrent()) return;
      if (append && old) data = {...data, items: [...old.items, ...data.items]};
      listCache.set(cacheKey, data);
      count.textContent = say("共 " + data.total + " 项", data.total + (data.total === 1 ? " result" : " results"));
      result.replaceChildren();
      if (data.available === false) result.append(text("p", "empty", say("项目尚无可用经验索引。", "Experience index unavailable.")));
      else if (!data.items.length) result.append(text("p", "empty", say("没有符合当前条件的记录。", "No records match these filters.")));
      else if (section === "sources") result.append(sourceTable(data.items));
      else if (section === "tasks") result.append(taskRows(data.items));
      else if (section === "reviews") result.append(reviewList(data.items));
      else {
        const grid = text("div", "split");
        for (const item of data.items) grid.append(experienceCard(item));
        result.append(grid);
      }
      if (data.more) result.append(button(say("显示更多", "Show more"), "secondary load-more", e => {
        e.currentTarget.disabled = true;
        loadPage(true);
      }));
    } catch (err) {
      if (stillCurrent()) {
        count.textContent = "";
        result.replaceChildren(text("p", "message", errorText(err.message)),
          button(word("refresh"), "secondary", refresh));
      }
    } finally {
      if (stillCurrent()) result.setAttribute("aria-busy", "false");
    }
  }
  if (section === "sources") {
    const input = document.createElement("input");
    input.type = "search"; input.maxLength = 160; input.value = values.query;
    input.placeholder = say("搜索全部资料的标题或编号", "Search all titles or source IDs");
    input.setAttribute("aria-label", input.placeholder);
    function search() {
      values.query = input.value.trim();
      clearTimeout(timer);
      timer = setTimeout(loadPage, 150);
    }
    input.addEventListener("input", e => { if (!e.isComposing) search(); });
    input.addEventListener("compositionend", search);
    controls.append(input, selectFilter(say("共享者", "Shared by"), values.owner,
      [["", say("全部岗位", "All roles")], ...board.owners.map(o => [o.id, o.name])],
      val => { values.owner = val; loadPage(); }));
  } else {
    controls.append(selectFilter(say("状态", "Status"), values.state, stateChoices(section),
      val => { values.state = val; loadPage(); }));
  }
  controls.append(count);
  parent.append(controls, result);
  loadPage();
}
