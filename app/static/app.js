// 3단계 검토 화면: 업로드 → pdf.js로 쪽 렌더링 → 후보 상자 켜기/끄기·드래그로 추가 → 가리기 결과 다운로드.
// 좌표는 PDF 포인트·왼쪽 위 원점. 화면 픽셀 = 포인트 × SCALE.
import * as pdfjs from "./pdfjs/pdf.min.mjs";

pdfjs.GlobalWorkerOptions.workerSrc = "./pdfjs/pdf.worker.min.mjs";

const SCALE = 1.5;
const COLORS = {
  name: "#e11d48", student_id: "#d97706", rrn: "#7c3aed",
  phone: "#2563eb", email: "#059669", face: "#db2777", manual: "#52525b",
};
const LABELS = {
  name: "이름", student_id: "학번", rrn: "주민등록번호",
  phone: "전화번호", email: "이메일", face: "얼굴", manual: "직접 추가",
};

const $file = document.getElementById("file");
const $mask = document.getElementById("mask");
const $status = document.getElementById("status");
const $pages = document.getElementById("pages");
const $verify = document.getElementById("verify");
const $report = document.getElementById("report");

document.getElementById("legend").innerHTML = Object.keys(COLORS)
  .map((k) => `<span style="--c:${COLORS[k]}">${LABELS[k]}</span>`).join("");

let docId = null;
let boxes = []; // {page, kind, bbox:{x0,y0,x1,y1}, on}

function placeBox(el, bbox) {
  el.style.left = `${bbox.x0 * SCALE}px`;
  el.style.top = `${bbox.y0 * SCALE}px`;
  el.style.width = `${(bbox.x1 - bbox.x0) * SCALE}px`;
  el.style.height = `${(bbox.y1 - bbox.y0) * SCALE}px`;
}

function addBox(overlay, box) {
  boxes.push(box);
  const el = document.createElement("div");
  el.className = "box";
  el.style.setProperty("--c", COLORS[box.kind] || COLORS.manual);
  el.title = `${LABELS[box.kind] || box.kind} — 클릭해서 켜기/끄기`;
  placeBox(el, box.bbox);
  el.addEventListener("pointerdown", (e) => e.stopPropagation());
  el.addEventListener("click", () => {
    box.on = !box.on;
    el.classList.toggle("off", !box.on);
    updateStatus();
  });
  overlay.appendChild(el);
}

function enableDrawing(overlay, pageIndex) {
  overlay.addEventListener("pointerdown", (e) => {
    const r = overlay.getBoundingClientRect();
    const x = (e.clientX - r.left) / SCALE;
    const y = (e.clientY - r.top) / SCALE;
    const ghost = document.createElement("div");
    ghost.className = "box drawing";
    ghost.style.setProperty("--c", COLORS.manual);
    overlay.appendChild(ghost);
    overlay.setPointerCapture(e.pointerId);
    let bbox = { x0: x, y0: y, x1: x, y1: y };

    const move = (ev) => {
      const x2 = Math.min(Math.max((ev.clientX - r.left) / SCALE, 0), r.width / SCALE);
      const y2 = Math.min(Math.max((ev.clientY - r.top) / SCALE, 0), r.height / SCALE);
      bbox = { x0: Math.min(x, x2), y0: Math.min(y, y2), x1: Math.max(x, x2), y1: Math.max(y, y2) };
      placeBox(ghost, bbox);
    };
    const up = () => {
      overlay.removeEventListener("pointermove", move);
      ghost.remove();
      if (bbox.x1 - bbox.x0 >= 3 && bbox.y1 - bbox.y0 >= 3) { // 3pt 미만은 실수 클릭으로 본다
        addBox(overlay, { page: pageIndex, kind: "manual", bbox, on: true });
        updateStatus();
      }
    };
    overlay.addEventListener("pointermove", move);
    overlay.addEventListener("pointerup", up, { once: true });
  });
}

function updateStatus() {
  const on = boxes.filter((b) => b.on).length;
  $status.textContent = `가릴 상자 ${on}개 / 전체 ${boxes.length}개 — 상자 클릭: 켜기/끄기, 빈 곳 드래그: 상자 추가`;
  $mask.disabled = !docId;
}

$file.addEventListener("change", async () => {
  const file = $file.files[0];
  if (!file) return;
  docId = null;
  boxes = [];
  $verify.hidden = true;
  $report.hidden = true;
  $pages.innerHTML = "";
  $mask.disabled = true;
  $status.textContent = "개인정보 후보를 찾는 중…";

  const bytes = await file.arrayBuffer();
  const res = await fetch("api/docs", { method: "POST", headers: { "Content-Type": "application/pdf" }, body: bytes });
  if (!res.ok) {
    $status.textContent = `업로드 실패: ${(await res.json().catch(() => ({}))).detail || res.status}`;
    return;
  }
  const doc = await res.json();

  const pdf = await pdfjs.getDocument({ url: `api/docs/${doc.id}/pdf` }).promise;
  for (const p of doc.pages) {
    const page = await pdf.getPage(p.index + 1);
    const viewport = page.getViewport({ scale: SCALE });
    const wrap = document.createElement("div");
    wrap.className = "page";
    const canvas = document.createElement("canvas");
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.floor(viewport.width * ratio);
    canvas.height = Math.floor(viewport.height * ratio);
    canvas.style.width = `${viewport.width}px`;
    canvas.style.height = `${viewport.height}px`;
    const overlay = document.createElement("div");
    overlay.className = "overlay";
    wrap.append(canvas, overlay);
    $pages.appendChild(wrap);
    await page.render({
      canvasContext: canvas.getContext("2d"), canvas, viewport,
      transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : undefined,
    }).promise;

    for (const c of doc.candidates.filter((c) => c.page === p.index)) {
      addBox(overlay, { page: c.page, kind: c.kind, bbox: c.bbox, on: true });
    }
    enableDrawing(overlay, p.index);
  }
  docId = doc.id;
  updateStatus();
});

$mask.addEventListener("click", async () => {
  $mask.disabled = true;
  $status.textContent = "가리는 중…";
  const pick = ({ page, kind, bbox }) => ({ page, kind, bbox });
  const targets = boxes.filter((b) => b.on).map(pick);
  const declined = boxes.filter((b) => !b.on).map(pick); // 사용자가 끈 후보: 재검증 실패로 보지 않음
  const res = await fetch(`api/docs/${docId}/mask`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ targets, declined }),
  });
  if (!res.ok) {
    $status.textContent = `가리기 실패: ${res.status}`;
    $mask.disabled = false;
    return;
  }
  const verdict = res.headers.get("X-Verify"); // pass | partial | fail
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = "masked.pdf";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);

  $verify.textContent = `재검증: ${{ pass: "통과", partial: "일부 미검사" }[verdict] ?? "실패"}`;
  $verify.className = `badge ${verdict === "pass" || verdict === "partial" ? verdict : "fail"}`;
  $verify.hidden = false;
  $report.href = `api/docs/${docId}/report`;
  $report.hidden = false;
  docId = null; // 상자를 다시 눌러도 가리기 버튼이 켜지지 않게
  // 서버가 원본을 지웠으므로 다시 가리려면 새로 올려야 한다.
  $status.textContent = "가리기 완료 — 결과·보고서는 30분 뒤 서버에서 지워집니다. 다시 하려면 PDF를 새로 고르세요.";
});
