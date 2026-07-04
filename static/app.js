const $ = (selector) => document.querySelector(selector);

const statusRow = $("#statusRow");
const resultEl = $("#result");
const emptyState = $("#emptyState");
const loadingState = $("#loadingState");
const questionEl = $("#question");
const keywordsEl = $("#keywords");
const lawKeyEl = $("#lawKey");
const analyzeButton = $("#analyzeButton");

const typeKeywordMap = {
  contract_change: ["협약 변경", "협약변경", "사전 승인", "통보", "연구개발과제협약", "연구개발기관"],
  budget: ["연구개발비", "정부지원연구개발비", "비목", "사용용도", "정산", "협약 변경"],
  institution: ["연구개발기관", "주관연구개발기관", "공동연구개발기관", "기관 변경", "협약 변경", "사전 승인"],
  period: ["연구개발기간", "기간 변경", "단계", "협약 변경", "승인", "통보"],
  general: ["국가연구개발혁신법", "시행령", "행정규칙", "승인", "보고", "통보"],
};

async function init() {
  const savedLawKey = localStorage.getItem("rndLawOc") || "";
  lawKeyEl.value = savedLawKey;
  $("#reviewType").addEventListener("change", () => {
    keywordsEl.value = typeKeywordMap[$("#reviewType").value].join(", ");
  });
  $("#makeKeywords").addEventListener("click", makeKeywords);
  $("#clearButton").addEventListener("click", clearResult);
  analyzeButton.addEventListener("click", analyze);
  lawKeyEl.addEventListener("change", () => {
    localStorage.setItem("rndLawOc", lawKeyEl.value.trim());
  });
  await refreshHealth();
}

async function refreshHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    statusRow.innerHTML = "";
    statusRow.append(chip(`법령 API ${data.law_api_configured ? "키 설정" : "키 필요"}`, data.law_api_configured ? "good" : "warn"));
    statusRow.append(chip(`AI ${data.openai_configured ? data.openai_model : "규칙기반"}`, data.openai_configured ? "good" : "warn"));
  } catch (err) {
    statusRow.innerHTML = `<span class="status-chip warn">서버 연결 실패</span>`;
  }
}

function chip(text, type = "") {
  const span = document.createElement("span");
  span.className = `status-chip ${type}`;
  span.textContent = text;
  return span;
}

function makeKeywords() {
  const base = typeKeywordMap[$("#reviewType").value] || [];
  const text = questionEl.value;
  const extras = [];
  const checks = [
    ["연구개발비", "연구개발비"],
    ["비목", "비목"],
    ["기간", "연구개발기간"],
    ["기관", "연구개발기관"],
    ["책임자", "연구책임자"],
    ["장비", "연구장비"],
    ["부정", "제재처분"],
    ["신고", "공익신고"],
  ];
  for (const [needle, keyword] of checks) {
    if (text.includes(needle) && !base.includes(keyword)) extras.push(keyword);
  }
  keywordsEl.value = [...new Set([...base, ...extras])].join(", ");
}

async function analyze() {
  const question = questionEl.value.trim();
  const keywords = keywordsEl.value.split(",").map((item) => item.trim()).filter(Boolean);
  const lawApiKey = lawKeyEl.value.trim();
  if (lawApiKey) localStorage.setItem("rndLawOc", lawApiKey);
  if (question.length < 5) {
    renderError("사안을 조금 더 구체적으로 입력해 주세요.");
    return;
  }
  setLoading(true);
  try {
    const res = await fetch("/api/analyze", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({question, keywords, lawApiKey}),
    });
    const data = await res.json();
    if (!data.ok) {
      renderError((data.errors || []).map((err) => err.message).join("\n") || "검토 실패");
      return;
    }
    renderResult(data);
  } catch (err) {
    renderError(`요청 실패: ${err.message}`);
  } finally {
    setLoading(false);
  }
}

function setLoading(isLoading) {
  analyzeButton.disabled = isLoading;
  loadingState.classList.toggle("hidden", !isLoading);
  emptyState.classList.add("hidden");
  if (isLoading) resultEl.classList.add("hidden");
}

function clearResult() {
  resultEl.innerHTML = "";
  resultEl.classList.add("hidden");
  emptyState.classList.remove("hidden");
}

function renderError(message) {
  emptyState.classList.add("hidden");
  resultEl.classList.remove("hidden");
  resultEl.innerHTML = `<div class="error-box">${escapeHtml(message).replace(/\n/g, "<br>")}</div>`;
}

function renderResult(data) {
  const result = data.result || {};
  const decision = result.decision || {};
  const retrieval = data.retrieval || {};
  const suggested = retrieval.suggested || {};
  const evidence = result.evidence || [];
  const badgeClass = badgeTone(decision.label || "");
  const keywordTags = (data.keywords || []).map((kw) => `<span class="tag">${escapeHtml(kw)}</span>`).join("");
  const reviewedRules = (result.reviewed_rules || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("");
  const gaps = (result.gaps || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("");
  const actions = (result.recommended_actions || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("");
  const flow = (result.flow || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("");

  resultEl.innerHTML = `
    <div class="result-header">
      <div class="decision-line">
        <span class="decision-badge ${badgeClass}">${escapeHtml(decision.label || "검토 결과")}</span>
        <span class="tag">신뢰도 ${escapeHtml(decision.confidence || "확인 필요")}</span>
        <span class="tag">${data.used_ai ? "AI 판단" : "규칙 기반 초안"}</span>
      </div>
      <p class="summary-text">${escapeHtml(result.summary || "")}</p>
      <p class="summary-text">${escapeHtml(decision.rationale || "")}</p>
      <div class="keyword-tags">${keywordTags}</div>
      <div class="meta-grid">
        <div class="metric"><strong>${suggested.total ?? 0}</strong><span>조문 후보</span></div>
        <div class="metric"><strong>${(retrieval.details || []).length}</strong><span>상세 원문</span></div>
        <div class="metric"><strong>${data.used_ai ? "ON" : "OFF"}</strong><span>AI 호출</span></div>
      </div>
    </div>

    ${noteBlock(suggested.note, data.ai_error)}

    <div class="section-block">
      <h3>검토 규정</h3>
      <ul class="plain-list">${reviewedRules || "<li>원문 조회 필요</li>"}</ul>
    </div>

    <div class="section-block">
      <h3>근거 조항</h3>
      <div class="evidence-list">${evidence.length ? evidence.map(renderEvidence).join("") : "<p class='summary-text'>표시할 원문 근거가 없습니다.</p>"}</div>
    </div>

    <div class="section-block">
      <h3>위계 검토</h3>
      <p class="summary-text">${escapeHtml(result.hierarchy_review || "")}</p>
    </div>

    <div class="section-block">
      <h3>쟁점·결손</h3>
      <ul class="plain-list">${gaps || "<li>해당 없음</li>"}</ul>
    </div>

    <div class="section-block">
      <h3>권고 조치</h3>
      <ul class="plain-list">${actions || "<li>근거 조문 원문을 확인하십시오.</li>"}</ul>
    </div>

    ${flow ? `<div class="section-block"><h3>절차 흐름</h3><ul class="plain-list">${flow}</ul></div>` : ""}

    <div class="section-block">
      <p class="summary-text">${escapeHtml(result.disclaimer || "")}</p>
    </div>
  `;
  emptyState.classList.add("hidden");
  resultEl.classList.remove("hidden");
}

function noteBlock(note, aiError) {
  const lines = [];
  if (note) lines.push(note);
  if (aiError) lines.push(`AI 호출 실패: ${aiError.message}`);
  if (!lines.length) return "";
  return `<div class="section-block"><div class="error-box">${lines.map(escapeHtml).join("<br>")}</div></div>`;
}

function renderEvidence(item) {
  const source = item.source_url ? `<a class="source-link" href="${escapeAttr(item.source_url)}" target="_blank" rel="noreferrer">원문</a>` : "";
  return `
    <article class="evidence-card">
      <div class="evidence-title">
        <strong>${escapeHtml(item.document_title || "")} ${escapeHtml(item.unit_label || "")}</strong>
        <span class="tag">${escapeHtml(item.provision_id || "")}</span>
        <span class="tag">${escapeHtml(item.expression_type || "확인 필요")}</span>
        ${source}
      </div>
      <div class="quote">${escapeHtml(item.quote || "")}</div>
      <p class="application">${escapeHtml(item.application || "")}</p>
    </article>
  `;
}

function badgeTone(label) {
  if (label.includes("불승인") || label.includes("제한") || label.includes("부족")) return "risk";
  if (label.includes("추가") || label.includes("필요") || label.includes("조회")) return "warn";
  return "";
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;",
  })[char]);
}

function escapeAttr(value) {
  return escapeHtml(value).replace(/`/g, "&#096;");
}

init();
