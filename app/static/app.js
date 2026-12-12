// 3단계 검토 화면: 시작(드롭) → 검토(썸네일·뷰어·종류별 패널) → 완료(결과 미리보기·검증 카드).
// 좌표는 PDF 포인트·왼쪽 위 원점. 화면 픽셀 = 포인트 × 배율(--s). 외부 요청 없음.
import * as pdfjs from "./pdfjs/pdf.min.mjs";
import { icon } from "./icons.js";

pdfjs.GlobalWorkerOptions.workerSrc = "./pdfjs/pdf.worker.min.mjs";
// 폰트를 내장하지 않은 한글 PDF는 cMap이 있어야 글자가 보인다
const PDF_OPTS = { cMapUrl: "./pdfjs/cmaps/", cMapPacked: true, standardFontDataUrl: "./pdfjs/standard_fonts/" };

const KINDS = ["name", "student_id", "rrn", "phone", "email", "face", "manual"];
const LABEL = { name: "이름", student_id: "학번", rrn: "주민등록번호", phone: "전화번호", email: "이메일", face: "얼굴", manual: "직접 추가" };
const SHORT = { name: "이름", student_id: "학번", rrn: "주민", phone: "전화", email: "메일", face: "얼굴", manual: "직접" };
const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];
const $ = (id) => document.getElementById(id);

// ── 상태 ──
const state = {
  doc: null,       // 서버 응답 {id, pages, candidates}
  pdf: null,       // pdf.js 문서
  items: [],       // {id, page, kind, bbox, preview, on, manual, el}
  scale: 1, fit: true,
  current: 0,      // 지금 보이는 쪽
  selected: null,  // 선택한 직접 추가 상자 id
  history: [],     // 실행 취소용
  collapsed: new Set(),
  nextId: 0,
};
let pageEls = [];  // {wrap, canvas, overlay, task}
let donePdf = null; // 완료 화면의 결과 PDF(pdf.js)
// pdf.js 6은 문서 객체에 destroy()가 없고 loadingTask.destroy()로 정리한다(워커 종료).
// 새 문서를 먼저 연 뒤에 이전 문서를 정리해, 정리 중인 문서를 화면이 쓰지 않게 한다.
const retire = (doc) => { doc?.loadingTask.destroy().catch(() => {}); };
let retired = [];
let renderSeq = 0;

// ── 공통 ──
document.querySelectorAll("[data-icon]").forEach((el) => {
  el.insertAdjacentHTML("afterbegin", icon(el.dataset.icon, Number(el.dataset.size) || 20));
});
$("kind-chips").innerHTML = KINDS.filter((k) => k !== "manual")
  .map((k) => `<li class="chip"><span class="dot" style="--c:var(--k-${k})"></span>${LABEL[k]}</li>`).join("");

// ── 화면 이동: History API로 관리해 브라우저 뒤로/앞으로(⌘[, 마우스 뒤로 버튼)와 맞춘다 ──
// 기록 항목 = {screen, doc}. doc이 지금 열린 문서와 다르면(이미 지운 문서) 시작 화면으로 본다.
let here = "start";
function show(screen) {
  for (const s of ["start", "review", "done"]) $(`screen-${s}`).hidden = s !== screen;
  $("toast").classList.remove("show"); // 이전 화면 알림은 새 화면으로 넘기지 않는다
  here = screen;
}

function navigate(screen) {
  show(screen);
  history.pushState({ screen, doc: state.doc?.id ?? null }, "");
}
history.replaceState({ screen: "start", doc: null }, ""); // 새로고침하면 시작 화면

// 끈 상자나 직접 추가한 상자가 있으면 '작업한 내용'이 있다
const dirty = () => !!state.doc && state.items.some((it) => !it.on || it.manual);

// 지금 문서를 버린다: 서버의 원본·결과·보고서를 지우고(실패해도 30분 TTL이 지운다) 화면 상태를 비운다
function discardDoc({ keepalive = false } = {}) {
  const id = state.doc?.id;
  if (id) fetch(`api/docs/${id}`, { method: "DELETE", keepalive }).catch(() => {});
  retired.push(state.pdf, donePdf); // 다음 문서가 열린 뒤에 정리한다
  Object.assign(state, { doc: null, pdf: null, items: [], history: [], selected: null });
  donePdf = null;
  $("doc-name").textContent = "";
}

// 떠나도 되는지 묻는다(검토 중 작업이 있거나, 완료 화면에서 결과를 버릴 때)
async function okToLeave(from) {
  if (from === "review" && dirty()) {
    return confirmDialog("처음 화면으로 갈까요?", "작업 내용이 사라집니다. 끈 상자와 직접 추가한 상자가 모두 없어져요.", "처음으로");
  }
  if (from === "done") {
    return confirmDialog("처음 화면으로 갈까요?", "가린 결과와 원본이 이 컴퓨터에서 지워져요. 가린 PDF를 내려받았는지 확인하세요.", "처음으로");
  }
  return true;
}

async function goHome() {
  if (here === "start" || !(await okToLeave(here))) return;
  discardDoc();
  navigate("start");
  $("file-input").focus();
}

window.addEventListener("popstate", async (e) => {
  const want = e.state || { screen: "start", doc: null };
  const sameDoc = !!state.doc && want.doc === state.doc.id;
  if (want.screen === "start" || !sameDoc) {
    if (here === "start") return show("start");
    const from = here;
    if (!(await okToLeave(from))) {
      history.pushState({ screen: from, doc: state.doc.id }, ""); // 취소: 떠나기 전 화면으로 되돌린다
      return;
    }
    discardDoc();
    show("start");
    history.replaceState({ screen: "start", doc: null }, "");
    return;
  }
  if (want.screen === "done" && !donePdf) return show("review");
  show(want.screen);
  if (want.screen === "review") { if (state.fit) applyZoom(); sync(); }
});

// 탭을 닫거나 새로고침하면 서버에 남은 파일을 지운다(sendBeacon은 POST만 보내서 쓰지 않는다)
window.addEventListener("pagehide", () => { if (state.doc) discardDoc({ keepalive: true }); });
window.addEventListener("pageshow", (e) => { if (e.persisted && here !== "start") { show("start"); history.replaceState({ screen: "start", doc: null }, ""); } });

$("home").addEventListener("click", goHome);
$("to-start").addEventListener("click", goHome);
$("to-review").addEventListener("click", () => history.back());

let toastTimer;
function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 3500);
}

function confirmDialog(title, text, okLabel) {
  const d = $("confirm");
  $("confirm-title").textContent = title;
  $("confirm-text").textContent = text;
  $("confirm-ok").textContent = okLabel;
  return new Promise((resolve) => {
    const done = (v) => { d.close(); cleanup(); resolve(v); };
    const ok = () => done(true);
    const cancel = () => done(false);
    const onCancel = (e) => { e.preventDefault(); done(false); };
    const cleanup = () => {
      $("confirm-ok").removeEventListener("click", ok);
      $("confirm-cancel").removeEventListener("click", cancel);
      d.removeEventListener("cancel", onCancel);
    };
    $("confirm-ok").addEventListener("click", ok);
    $("confirm-cancel").addEventListener("click", cancel);
    d.addEventListener("cancel", onCancel);
    d.showModal();
    $("confirm-ok").focus();
  });
}

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// ── 시작: 파일 받기(어느 화면이든 창 전체가 드롭 영역) ──
function startError(msg) {
  const e = $("start-error");
  e.textContent = msg;
  e.hidden = !msg;
}

async function takeFile(file) {
  if (!file) return;
  const isPdf = file.type === "application/pdf" || /\.pdf$/i.test(file.name);
  if (!isPdf) {
    const msg = `‘${file.name}’은(는) PDF가 아니에요. PDF 파일만 가릴 수 있어요.`;
    if ($("screen-start").hidden) toast(msg); else startError(msg);
    return;
  }
  if (here !== "start") {
    const text = here === "done" ? "가린 결과와 원본이 이 컴퓨터에서 지워져요." : "지금 검토 중인 내용은 사라져요.";
    if (!(await confirmDialog("새 파일로 바꿀까요?", text, "새 파일 열기"))) return;
    discardDoc();
  }
  await upload(file);
}

$("file-input").addEventListener("change", (e) => { takeFile(e.target.files[0]); e.target.value = ""; });

let dragDepth = 0;
const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
window.addEventListener("dragenter", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  dragDepth++;
  $("drop-overlay").classList.add("show");
});
window.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
window.addEventListener("dragleave", () => {
  if (--dragDepth <= 0) { dragDepth = 0; $("drop-overlay").classList.remove("show"); }
});
window.addEventListener("drop", (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  dragDepth = 0;
  $("drop-overlay").classList.remove("show");
  if (!$("working").hidden) return;
  const files = [...e.dataTransfer.files];
  if (files.length > 1) toast("한 번에 하나씩 가릴 수 있어요. 첫 번째 파일을 열게요.");
  takeFile(files[0]);
});

async function upload(file) {
  show("start");
  startError("");
  $("start-idle").hidden = true;
  $("start-busy").hidden = false;
  $("busy-file").textContent = file.name;
  try {
    const res = await fetch("api/docs", { method: "POST", headers: { "Content-Type": "application/pdf" }, body: await file.arrayBuffer() });
    if (!res.ok) {
      const detail = (await res.json().catch(() => ({}))).detail;
      throw new Error(detail || `서버 오류(${res.status})`);
    }
    const doc = await res.json();
    const pdf = await pdfjs.getDocument({ url: `api/docs/${doc.id}/pdf`, ...PDF_OPTS }).promise;
    retired.splice(0).forEach(retire);
    $("doc-name").textContent = file.name;
    openReview(doc, pdf);
  } catch (err) {
    show("start");
    startError(`파일을 열지 못했어요: ${err.message}`);
  } finally {
    $("start-idle").hidden = false;
    $("start-busy").hidden = true;
  }
}

// ── 검토 ──
function openReview(doc, pdf) {
  state.doc = doc;
  state.pdf = pdf;
  state.items = doc.candidates.map((c) => ({ ...c, on: true, manual: false, el: null }));
  state.nextId = Math.max(-1, ...doc.candidates.map((c) => c.id)) + 1;
  state.history = [];
  state.selected = null;
  state.collapsed.clear();
  state.current = 0;
  state.fit = true;
  navigate("review");
  buildPages();
  buildThumbs();
  buildPanel();
  applyZoom();
  sync();
  $("viewer").scrollTop = 0;
}

function buildPages() {
  const host = $("pages");
  host.innerHTML = "";
  pageEls = state.doc.pages.map((p) => {
    const wrap = document.createElement("div");
    wrap.className = "page";
    wrap.style.setProperty("--w", p.width);
    wrap.style.setProperty("--h", p.height);
    wrap.setAttribute("aria-label", `${p.index + 1}쪽`);
    const canvas = document.createElement("canvas");
    const overlay = document.createElement("div");
    overlay.className = "overlay";
    wrap.append(canvas, overlay);
    host.appendChild(wrap);
    enableDrawing(overlay, p);
    return { wrap, canvas, overlay, task: null };
  });
  for (const it of state.items) mountBox(it);
}

function mountBox(it) {
  const el = document.createElement("div");
  el.className = `box${it.manual ? " manual" : ""}`;
  el.dataset.label = SHORT[it.kind] || it.kind;
  el.style.setProperty("--c", `var(--k-${it.kind})`);
  el.style.setProperty("--x", it.bbox.x0);
  el.style.setProperty("--y", it.bbox.y0);
  el.style.setProperty("--bw", it.bbox.x1 - it.bbox.x0);
  el.style.setProperty("--bh", it.bbox.y1 - it.bbox.y0);
  el.title = it.manual ? "직접 추가한 상자 — 클릭해서 선택, Delete로 지우기" : `${LABEL[it.kind]} — 클릭해서 가리기 켜기/끄기`;
  el.addEventListener("pointerdown", (e) => e.stopPropagation());
  el.addEventListener("click", () => {
    if (it.manual) select(it.id);
    else setOn([it], !it.on);
  });
  if (it.manual) {
    const del = document.createElement("button");
    del.className = "del";
    del.setAttribute("aria-label", "이 상자 지우기");
    del.innerHTML = icon("x", 14);
    del.hidden = true;
    del.addEventListener("click", (e) => { e.stopPropagation(); removeManual(it.id); });
    el.appendChild(del);
  }
  pageEls[it.page].overlay.appendChild(el);
  it.el = el;
}

// 렌더: 배율이 바뀌면 다시 그린다(상자는 CSS 변수로 자동으로 따라온다)
async function renderPages() {
  const seq = ++renderSeq;
  const { pdf } = state;
  const dpr = window.devicePixelRatio || 1;
  for (const [i, pe] of pageEls.entries()) {
    if (seq !== renderSeq || pdf !== state.pdf) return; // 새 문서·새 배율이 오면 그만 그린다
    pe.task?.cancel();
    const page = await pdf.getPage(i + 1);
    if (seq !== renderSeq || pdf !== state.pdf) return;
    const vp = page.getViewport({ scale: state.scale * dpr });
    pe.canvas.width = Math.floor(vp.width);
    pe.canvas.height = Math.floor(vp.height);
    pe.task = page.render({ canvas: pe.canvas, canvasContext: pe.canvas.getContext("2d"), viewport: vp });
    await pe.task.promise.catch(() => {});
  }
}

async function buildThumbs() {
  const { pdf, doc } = state;
  const host = $("thumbs");
  host.innerHTML = "";
  for (const p of state.doc.pages) {
    const b = document.createElement("button");
    b.className = "thumb";
    b.dataset.page = p.index;
    b.innerHTML = `<canvas></canvas><span>${p.index + 1}쪽</span><b class="badge"></b>`;
    b.addEventListener("click", () => goPage(p.index));
    host.appendChild(b);
  }
  for (const p of doc.pages) {
    if (pdf !== state.pdf) return; // 그리는 중에 다른 문서가 열렸다
    const page = await pdf.getPage(p.index + 1);
    const vp = page.getViewport({ scale: (112 * (window.devicePixelRatio || 1)) / p.width });
    const c = host.children[p.index]?.querySelector("canvas");
    if (!c) return;
    c.width = Math.floor(vp.width);
    c.height = Math.floor(vp.height);
    await page.render({ canvas: c, canvasContext: c.getContext("2d"), viewport: vp }).promise.catch(() => {});
  }
}

function buildPanel() {
  const focusId = document.activeElement?.dataset?.focusKey;
  const host = $("groups");
  host.innerHTML = "";
  const present = KINDS.filter((k) => state.items.some((it) => it.kind === k));
  if (!present.length) {
    host.innerHTML = `<p class="empty">찾은 개인정보가 없어요. 가릴 곳이 있으면 문서 위를 드래그해 직접 추가하세요.</p>`;
  }
  for (const k of present) {
    const list = state.items.filter((it) => it.kind === k).sort((a, b) => a.page - b.page || a.bbox.y0 - b.bbox.y0);
    const g = document.createElement("section");
    g.className = `group${state.collapsed.has(k) ? " collapsed" : ""}`;
    g.dataset.kind = k;
    const listId = `items-${k}`;
    g.innerHTML = `
      <div class="group-head">
        <button class="group-toggle" aria-expanded="${!state.collapsed.has(k)}" aria-controls="${listId}" data-focus-key="toggle-${k}">
          ${icon("chevron", 16)}<span class="dot" style="--c:var(--k-${k})"></span>${LABEL[k]}
          <span class="count">${list.length}</span>
        </button>
        <input type="checkbox" class="group-check" aria-label="${LABEL[k]} 모두 가리기" data-focus-key="group-${k}">
      </div>
      <ul class="items" id="${listId}"></ul>`;
    const ul = g.querySelector("ul");
    for (const it of list) {
      const li = document.createElement("li");
      li.className = "item";
      li.dataset.id = it.id;
      const text = it.manual ? "직접 지정한 영역" : it.preview || LABEL[it.kind];
      li.innerHTML = `
        <input type="checkbox" aria-label="${esc(text)}, ${it.page + 1}쪽 가리기" data-focus-key="item-${it.id}">
        <button class="item-go" data-focus-key="go-${it.id}" aria-label="${esc(text)}, ${it.page + 1}쪽으로 이동">
          <span class="preview">${esc(text)}</span><span class="pg">${it.page + 1}쪽</span>
        </button>
        ${it.manual ? `<button class="icon-btn" aria-label="직접 추가한 상자 지우기" data-focus-key="del-${it.id}">${icon("x", 16)}</button>` : ""}`;
      li.querySelector("input").addEventListener("change", (e) => setOn([it], e.target.checked));
      li.querySelector(".item-go").addEventListener("click", () => reveal(it));
      li.querySelector(".icon-btn")?.addEventListener("click", () => removeManual(it.id));
      ul.appendChild(li);
    }
    g.querySelector(".group-toggle").addEventListener("click", () => {
      state.collapsed.has(k) ? state.collapsed.delete(k) : state.collapsed.add(k);
      g.classList.toggle("collapsed");
      g.querySelector(".group-toggle").setAttribute("aria-expanded", String(!state.collapsed.has(k)));
    });
    g.querySelector(".group-check").addEventListener("change", (e) => setOn(list, e.target.checked));
    host.appendChild(g);
  }
  if (focusId) host.querySelector(`[data-focus-key="${focusId}"]`)?.focus();
}

$("select-all").addEventListener("change", (e) => setOn(state.items, e.target.checked));

function setCheck(input, list) {
  const on = list.filter((it) => it.on).length;
  input.checked = list.length > 0 && on === list.length;
  input.indeterminate = on > 0 && on < list.length;
}

// 상태 → 화면(상자 모양, 체크박스, 건수, 배지, 실행 버튼)
function sync() {
  for (const it of state.items) {
    it.el.classList.toggle("off", !it.on);
    it.el.classList.toggle("selected", it.id === state.selected);
    const del = it.el.querySelector(".del");
    if (del) del.hidden = it.id !== state.selected;
    const li = document.querySelector(`.item[data-id="${it.id}"]`);
    if (li) { li.classList.toggle("off", !it.on); li.querySelector("input").checked = it.on; }
  }
  for (const g of document.querySelectorAll(".group")) {
    setCheck(g.querySelector(".group-check"), state.items.filter((it) => it.kind === g.dataset.kind));
  }
  setCheck($("select-all"), state.items);
  const on = state.items.filter((it) => it.on).length;
  const found = state.items.filter((it) => !it.manual).length;
  const manual = state.items.length - found;
  $("summary").innerHTML = `가릴 <b>${on}</b> / 찾음 <b>${found}</b>${manual ? ` · 직접 추가 <b>${manual}</b>` : ""}`;
  $("run-mask").textContent = `가리기 실행 (${on}건)`;
  $("run-mask").disabled = on === 0;
  $("undo").disabled = state.history.length === 0;
  for (const t of document.querySelectorAll(".thumb")) {
    const n = state.items.filter((it) => it.on && it.page === Number(t.dataset.page)).length;
    const b = t.querySelector(".badge");
    b.textContent = n;
    b.classList.toggle("zero", n === 0);
    t.setAttribute("aria-label", `${Number(t.dataset.page) + 1}쪽, 가릴 곳 ${n}건`);
    t.classList.toggle("current", Number(t.dataset.page) === state.current);
  }
  $("page-readout").textContent = `${state.current + 1} / ${state.doc.pages.length}`;
  $("prev-page").disabled = state.current === 0;
  $("next-page").disabled = state.current >= state.doc.pages.length - 1;
}

// ── 편집 동작(모두 실행 취소 가능) ──
function setOn(list, on) {
  const changed = list.filter((it) => it.on !== on);
  if (!changed.length) return sync();
  state.history.push({ type: "set", changes: changed.map((it) => ({ id: it.id, prev: it.on })) });
  for (const it of changed) it.on = on;
  sync();
}

function addManual(page, bbox) {
  const it = { id: state.nextId++, page, kind: "manual", bbox, preview: "", on: true, manual: true, el: null };
  state.items.push(it);
  mountBox(it);
  state.history.push({ type: "add", id: it.id });
  state.selected = it.id;
  buildPanel();
  sync();
}

function removeManual(id, record = true) {
  const i = state.items.findIndex((it) => it.id === id);
  if (i < 0) return;
  const [it] = state.items.splice(i, 1);
  it.el.remove();
  if (record) state.history.push({ type: "del", item: it });
  if (state.selected === id) state.selected = null;
  buildPanel();
  sync();
}

function undo() {
  const h = state.history.pop();
  if (!h) return;
  if (h.type === "set") {
    for (const c of h.changes) { const it = state.items.find((x) => x.id === c.id); if (it) it.on = c.prev; }
  } else if (h.type === "add") {
    removeManual(h.id, false);
  } else if (h.type === "del") {
    state.items.push(h.item);
    mountBox(h.item);
    buildPanel();
  }
  sync();
  toast("실행 취소했어요");
}

function select(id) {
  state.selected = id;
  sync();
}

function enableDrawing(overlay, p) {
  overlay.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    state.selected = null;
    sync();
    const r = overlay.getBoundingClientRect();
    const s = state.scale;
    const pt = (ev) => [
      Math.min(Math.max((ev.clientX - r.left) / s, 0), p.width),
      Math.min(Math.max((ev.clientY - r.top) / s, 0), p.height),
    ];
    const [x, y] = pt(e);
    const ghost = document.createElement("div");
    ghost.className = "box drawing";
    overlay.appendChild(ghost);
    overlay.setPointerCapture(e.pointerId);
    let bbox = { x0: x, y0: y, x1: x, y1: y };
    const move = (ev) => {
      const [x2, y2] = pt(ev);
      bbox = { x0: Math.min(x, x2), y0: Math.min(y, y2), x1: Math.max(x, x2), y1: Math.max(y, y2) };
      ghost.style.setProperty("--x", bbox.x0);
      ghost.style.setProperty("--y", bbox.y0);
      ghost.style.setProperty("--bw", bbox.x1 - bbox.x0);
      ghost.style.setProperty("--bh", bbox.y1 - bbox.y0);
    };
    const up = () => {
      overlay.removeEventListener("pointermove", move);
      ghost.remove();
      if (bbox.x1 - bbox.x0 >= 3 && bbox.y1 - bbox.y0 >= 3) addManual(p.index, bbox); // 3pt 미만은 실수 클릭
    };
    overlay.addEventListener("pointermove", move);
    overlay.addEventListener("pointerup", up, { once: true });
  });
}

// ── 이동·확대 ──
function goPage(i, smooth = true) {
  const pe = pageEls[i];
  if (!pe) return;
  const v = $("viewer");
  v.scrollTo({ top: pe.wrap.offsetTop - 24, behavior: smooth ? "smooth" : "auto" });
  state.current = i;
  sync();
}

function reveal(it) {
  const v = $("viewer");
  const wrap = pageEls[it.page].wrap;
  const top = wrap.offsetTop + it.bbox.y0 * state.scale - v.clientHeight / 3;
  const left = wrap.offsetLeft + it.bbox.x0 * state.scale - v.clientWidth / 3;
  v.scrollTo({ top, left, behavior: "smooth" });
  it.el.classList.remove("flash");
  void it.el.offsetWidth; // 애니메이션 다시 시작
  it.el.classList.add("flash");
  if (it.manual) select(it.id);
}

$("viewer").addEventListener("scroll", () => {
  const mid = $("viewer").scrollTop + $("viewer").clientHeight / 3;
  let cur = 0;
  pageEls.forEach((pe, i) => { if (pe.wrap.offsetTop <= mid) cur = i; });
  if (cur !== state.current) { state.current = cur; sync(); }
}, { passive: true });

function fitScale(viewerEl, pages) {
  const maxW = Math.max(...pages.map((p) => p.width));
  return Math.min(Math.max((viewerEl.clientWidth - 48) / maxW, 0.25), 3);
}

let zoomTimer;
function applyZoom() {
  const v = $("viewer");
  const ratio = v.scrollHeight ? v.scrollTop / v.scrollHeight : 0;
  if (state.fit) state.scale = fitScale(v, state.doc.pages);
  $("pages").style.setProperty("--s", state.scale);
  $("zoom-readout").textContent = `${Math.round(state.scale * 100)}%`;
  $("zoom-out").disabled = state.scale <= ZOOMS[0] + 1e-6;
  $("zoom-in").disabled = state.scale >= ZOOMS.at(-1) - 1e-6;
  v.scrollTop = ratio * v.scrollHeight;
  clearTimeout(zoomTimer);
  zoomTimer = setTimeout(renderPages, 150); // 연속 확대 중에는 CSS로만 늘리고 멈추면 선명하게 다시 그린다
}

function zoomStep(dir) {
  const s = state.scale;
  const next = dir > 0 ? ZOOMS.find((z) => z > s + 1e-6) : [...ZOOMS].reverse().find((z) => z < s - 1e-6);
  if (next === undefined) return;
  state.fit = false;
  state.scale = next;
  applyZoom();
}

$("zoom-in").addEventListener("click", () => zoomStep(1));
$("zoom-out").addEventListener("click", () => zoomStep(-1));
$("zoom-fit").addEventListener("click", () => { state.fit = true; applyZoom(); });
$("prev-page").addEventListener("click", () => goPage(state.current - 1));
$("next-page").addEventListener("click", () => goPage(state.current + 1));
$("undo").addEventListener("click", undo);
window.addEventListener("resize", () => {
  if (!$("screen-review").hidden && state.fit) applyZoom();
  if (!$("screen-done").hidden) renderDone();
});

window.addEventListener("keydown", (e) => {
  if ($("screen-review").hidden || $("confirm").open) return;
  const typing = /^(INPUT|TEXTAREA)$/.test(e.target.tagName) && e.target.type !== "checkbox";
  if (typing) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
  else if ((e.key === "Delete" || e.key === "Backspace") && state.selected !== null) { e.preventDefault(); removeManual(state.selected); }
  else if (e.key === "Escape" && state.selected !== null) select(null);
});

// ── 가리기 실행 → 완료 ──
$("run-mask").addEventListener("click", async () => {
  const targets = state.items.filter((it) => it.on);
  const ok = await confirmDialog(`${targets.length}건을 가릴까요?`,
    `선택한 ${targets.length}건을 영구히 지웁니다. 원본 파일은 바뀌지 않습니다.`, "가리기 실행");
  if (!ok) return;
  const pick = ({ page, kind, bbox }) => ({ page, kind, bbox });
  const declined = state.items.filter((it) => !it.on && !it.manual).map(pick);
  $("working").hidden = false;
  try {
    const res = await fetch(`api/docs/${state.doc.id}/mask`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ targets: targets.map(pick), declined }),
    });
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `서버 오류(${res.status})`);
    const status = res.headers.get("X-Verify") || "fail";
    await openDone(status, targets, declined.length);
  } catch (err) {
    toast(`가리지 못했어요: ${err.message}`);
  } finally {
    $("working").hidden = true;
  }
});

const VERDICT = {
  pass: { icon: "checkCircle", title: "검증 통과",
    text: "가린 자리에서 글자가 읽히지 않았고, 문서의 나머지 부분에서도 남은 개인정보·메타데이터를 찾지 못했어요." },
  partial: { icon: "alert", title: "검증 일부 완료",
    text: "가린 자리는 모두 칠해졌고 글자 레이어에도 남은 개인정보가 없어요. 다만 이 컴퓨터에 OCR(이미지 글자 인식)이 없어 그림 속 글자는 확인하지 못했어요.",
    more: ["보고서에서 확인하지 못한 쪽을 볼 수 있어요.", "스캔본이라면 결과를 직접 한 번 더 살펴보세요."] },
  fail: { icon: "xCircle", title: "검증 실패",
    text: "결과 파일에 개인정보가 남아 있을 수 있어요. 이 파일은 그대로 공유하지 마세요.",
    more: ["검증 보고서에서 어느 쪽에 무엇이 남았는지 확인하세요.", "‘검토로 돌아가기’를 눌러 빠진 곳을 추가하고 다시 가리세요."] },
};

async function openDone(status, targets, declinedCount) {
  const v = VERDICT[status] || VERDICT.fail;
  const card = $("verify-card");
  card.className = `verify-card ${VERDICT[status] ? status : "fail"}`;
  card.innerHTML = `<h2>${icon(v.icon, 24)}${v.title}</h2><p>${v.text}</p>` +
    (v.more ? `<ul>${v.more.map((m) => `<li>${m}</li>`).join("")}</ul>` : "");
  const pages = new Set(targets.map((t) => t.page)).size;
  $("stats").innerHTML =
    `<div class="stat"><b>${targets.length}건</b><span>가린 곳</span></div>` +
    `<div class="stat"><b>${pages}쪽</b><span>가린 곳이 있는 쪽</span></div>` +
    (declinedCount ? `<div class="stat"><b>${declinedCount}건</b><span>가리지 않기로 한 후보</span></div>` : "");
  const id = state.doc.id;
  const v2 = Date.now(); // 다시 가리면 같은 주소의 파일이 바뀌므로 캐시를 피한다
  $("dl-masked").href = `api/docs/${id}/masked?v=${v2}`;
  $("dl-report").href = `api/docs/${id}/report?v=${v2}`;
  const old = donePdf; // 다시 가리기: 새 결과를 연 뒤에 이전 결과를 정리한다
  donePdf = await pdfjs.getDocument({ url: `api/docs/${id}/masked?v=${v2}`, ...PDF_OPTS }).promise;
  retire(old);
  navigate("done");
  await renderDone();
  $("dl-masked").focus();
}

async function renderDone() {
  if (!donePdf) return;
  const host = $("done-pages");
  const v = $("done-viewer");
  const metas = [];
  for (let i = 1; i <= donePdf.numPages; i++) {
    const vp = (await donePdf.getPage(i)).getViewport({ scale: 1 });
    metas.push({ width: vp.width, height: vp.height });
  }
  const s = Math.min(fitScale(v, metas), 1.5);
  host.style.setProperty("--s", s);
  host.innerHTML = "";
  const dpr = window.devicePixelRatio || 1;
  for (let i = 1; i <= donePdf.numPages; i++) {
    const page = await donePdf.getPage(i);
    const wrap = document.createElement("div");
    wrap.className = "page";
    wrap.style.setProperty("--w", metas[i - 1].width);
    wrap.style.setProperty("--h", metas[i - 1].height);
    wrap.setAttribute("aria-label", `결과 ${i}쪽`);
    const c = document.createElement("canvas");
    wrap.appendChild(c);
    host.appendChild(wrap);
    const vp = page.getViewport({ scale: s * dpr });
    c.width = Math.floor(vp.width);
    c.height = Math.floor(vp.height);
    await page.render({ canvas: c, canvasContext: c.getContext("2d"), viewport: vp }).promise.catch(() => {});
  }
}

$("again").addEventListener("click", goHome);
