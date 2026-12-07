const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));

const statusRow = $("#statusRow");
const resultEl = $("#result");
const emptyState = $("#emptyState");
const loadingState = $("#loadingState");
const questionEl = $("#question");
const keywordsEl = $("#keywords");
const lawKeyEl = $("#lawKey");
const includeSectorKtEl = $("#includeSectorKt");
const analyzeButton = $("#analyzeButton");
const searchButton = $("#searchButton");
const searchQueryEl = $("#searchQuery");
const searchRuleFilterEl = $("#searchRuleFilter");
const searchStatusEl = $("#searchStatus");
const searchResultsEl = $("#searchResults");
const rulesGridEl = $("#rulesGrid");
const tierFilterEl = $("#tierFilter");
const rulesCountBadge = $("#rulesCountBadge");
const provisionModal = $("#provisionModal");
const modalTitleEl = $("#modalTitle");
const modalMetaEl = $("#modalMeta");
const modalBodyEl = $("#modalBody");

let cachedRules = [];

const typeKeywordMap = {
  contract_change: ["협약 변경", "협약변경", "사전 승인", "통보", "연구개발과제협약", "연구개발기관"],
  budget: ["연구개발비", "정부지원연구개발비", "비목", "사용용도", "정산", "협약 변경"],
  institution: ["연구개발기관", "주관연구개발기관", "공동연구개발기관", "기관 변경", "협약 변경", "사전 승인"],
  period: ["연구개발기간", "기간 변경", "단계", "협약 변경", "승인", "통보"],
  equipment: ["연구시설", "연구장비", "시설 장비", "등록", "관리", "협약 변경"],
  general: ["국가연구개발혁신법", "시행령", "행정규칙", "승인", "보고", "통보"],
};

async function init() {
  const savedLawKey = sessionStorage.getItem("rndLawOc") || "";
  lawKeyEl.value = savedLawKey;

  $$(".tab-button").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $("#reviewType").addEventListener("change", () => {
    const preset = typeKeywordMap[$("#reviewType").value] || [];
    keywordsEl.value = preset.join(", ");
  });
  $("#makeKeywords").addEventListener("click", makeKeywords);
  $("#clearButton").addEventListener("click", clearResult);
  analyzeButton.addEventListener("click", analyze);
  searchButton.addEventListener("click", runSearch);
  searchQueryEl.addEventListener("keydown", (event) => {
    if (event.key === "Enter") runSearch();
  });
  tierFilterEl.addEventListener("change", renderRulesDirectory);

  lawKeyEl.addEventListener("change", () => {
    const val = lawKeyEl.value.trim();
    if (val) sessionStorage.setItem("rndLawOc", val);
    else sessionStorage.removeItem("rndLawOc");
  });

  $("#closeModal").addEventListener("click", closeModal);
  provisionModal.addEventListener("click", (event) => {
    if (event.target === provisionModal) closeModal();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeModal();
  });

  document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-provision-id]");
    if (trigger) {
      openProvisionModal(trigger.dataset.provisionId);
    }
  });

  await Promise.all([refreshHealth(), loadRules()]);
}

function switchTab(tabName) {
  $$(".tab-button").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  $$(".tab-panel").forEach((panel) => {
    const isTarget = panel.id === `tab-${tabName}`;
    panel.classList.toggle("active", isTarget);
    panel.classList.toggle("hidden", !isTarget);
  });
}

function apiHeaders() {
  const headers = { "Content-Type": "application/json" };
  const lawApiKey = lawKeyEl.value.trim();
  if (lawApiKey) headers["X-Law-Api-Key"] = lawApiKey;
  return headers;
}

async function refreshHealth() {
  try {
    const res = await fetch("/api/health");
    const data = await res.json();
    statusRow.innerHTML = "";
    statusRow.append(chip(`법령 API ${data.law_api_configured ? "키 설정" : "키 필요"}`, data.law_api_configured ? "good" : "warn"));
    statusRow.append(chip(`AI ${data.openai_configured ? data.openai_model : "규칙기반"}`, data.openai_configured ? "good" : "warn"));
    if (data.cache && typeof data.cache.detail_entries === "number") {
      statusRow.append(chip(`캐시 ${data.cache.detail_entries}건 (히트 ${data.cache.detail_hits})`, "good"));
    }
  } catch (err) {
    statusRow.innerHTML = `<span class="status-chip warn">서버 연결 실패</span>`;
  }
}

async function loadRules() {
  try {
    const res = await fetch("/api/rules");
    const data = await res.json();
    cachedRules = data.rule_sets || [];
    rulesCountBadge.textContent = String(cachedRules.length);

    searchRuleFilterEl.innerHTML = `<option value="">전체 등록 규정 (${cachedRules.length}개)</option>`;
    for (const rule of cachedRules) {
      const opt = document.createElement("option");
      opt.value = rule.id;
      opt.textContent = `[${rule.rank_name}] ${rule.title}`;
      searchRuleFilterEl.append(opt);
    }
    renderRulesDirectory();
  } catch (err) {
    rulesGridEl.innerHTML = `<div class="error-box">규정 목록을 불러오지 못했습니다.</div>`;
  }
}

function renderRulesDirectory() {
  const tier = tierFilterEl.value;
  const filtered = tier ? cachedRules.filter((r) => r.tier === tier) : cachedRules;
  if (!filtered.length) {
    rulesGridEl.innerHTML = `<p class="muted-center">해당 조건의 규정이 없습니다.</p>`;
    return;
  }
  rulesGridEl.innerHTML = filtered.map((rule) => {
    const safeLink = safeUrl(rule.source_url);
    const limitations = (rule.known_limitations || [])
      .map((item) => `<p class="helper-note">※ ${escapeHtml(item)}</p>`)
      .join("");
    return `
      <article class="rule-card">
        <div class="rule-meta-row">
          <span class="tag info">${escapeHtml(rule.tier)}</span>
          <span class="tag">${escapeHtml(rule.rank_name)}</span>
          <span class="tag good">${escapeHtml(rule.scope_label || "")}</span>
        </div>
        <h3>${escapeHtml(rule.title)}</h3>
        <div class="rule-meta-row">
          <span class="tag">시행일 ${escapeHtml(rule.effective_date || "-")}</span>
          <span class="tag">대상 ${escapeHtml(rule.unit_types === "both" ? "조문·별표" : "조문")}</span>
          ${safeLink ? `<a class="source-link" href="${escapeAttr(safeLink)}" target="_blank" rel="noreferrer">국가법령정보센터 ↗</a>` : ""}
        </div>
        ${limitations}
      </article>
    `;
  }).join("");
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
    ["연구노트", "연구노트"],
    ["동시수행", "동시수행"],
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
  if (lawApiKey) sessionStorage.setItem("rndLawOc", lawApiKey);
  if (question.length < 5) {
    renderError("사안을 조금 더 구체적으로 입력해 주세요.");
    return;
  }
  setLoading(true);
  try {
    const res = await fetch("/api/analyze", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({
        question,
        keywords,
        includeSectorKt: Boolean(includeSectorKtEl.checked),
      }),
    });
    const data = await res.json();
    if (!data.ok) {
      renderError((data.errors || []).map((err) => err.message).join("\n") || "검토 실패");
      return;
    }
    renderResult(data);
    refreshHealth();
  } catch (err) {
    renderError(`요청 실패: ${err.message}`);
  } finally {
    setLoading(false);
  }
}

async function runSearch() {
  const query = searchQueryEl.value.trim();
  const selectedRuleId = searchRuleFilterEl.value;
  if (query.replace(/\s+/g, "").length < 2) {
    searchStatusEl.textContent = "검색어는 2자 이상 입력해 주세요.";
    return;
  }
  searchButton.disabled = true;
  searchStatusEl.textContent = "법령 원문을 조회하고 있습니다...";
  searchResultsEl.innerHTML = `<div class="progress-line"></div>`;
  try {
    const payload = {
      query,
      includeAll: !selectedRuleId,
      ruleSetIds: selectedRuleId ? [selectedRuleId] : null,
    };
    const res = await fetch("/api/search", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    const errs = data.errors || [];
    const results = data.results || [];
    searchStatusEl.textContent = `총 ${data.total ?? 0}건 중 ${results.length}건 표시 (${data.elapsed_ms ?? 0}ms)`;

    let html = "";
    if (errs.length) {
      html += `<div class="error-box">${errs.map((e) => escapeHtml(e.message)).join("<br>")}</div>`;
    }
    if (!results.length) {
      html += `<p class="muted-center">일치하는 조문이나 별표가 없습니다.</p>`;
    } else {
      html += results.map((item) => {
        const safeLink = safeUrl(item.source_url);
        return `
          <article class="evidence-card">
            <div class="evidence-title">
              <strong>${escapeHtml(item.document_title || "")} ${escapeHtml(item.unit_label || "")} ${item.title ? `(${escapeHtml(item.title)})` : ""}</strong>
              <span class="tag">${escapeHtml(item.rank_name || "")}</span>
              <span class="tag info">점수 ${escapeHtml(item.relevance_score ?? "-")}</span>
              <span class="tag">${escapeHtml(item.provision_id || "")}</span>
              <button class="inline-button" type="button" data-provision-id="${escapeAttr(item.provision_id || "")}">전문 보기</button>
              ${safeLink ? `<a class="source-link" href="${escapeAttr(safeLink)}" target="_blank" rel="noreferrer">원문 ↗</a>` : ""}
            </div>
            <div class="quote">${escapeHtml(item.snippet || "")}</div>
          </article>
        `;
      }).join("");
    }
    searchResultsEl.innerHTML = html;
    refreshHealth();
  } catch (err) {
    searchStatusEl.textContent = "";
    searchResultsEl.innerHTML = `<div class="error-box">검색 실패: ${escapeHtml(err.message)}</div>`;
  } finally {
    searchButton.disabled = false;
  }
}

async function openProvisionModal(provisionId) {
  if (!provisionId) return;
  modalTitleEl.textContent = "조문 원문 불러오는 중...";
  modalMetaEl.innerHTML = `<span class="tag">${escapeHtml(provisionId)}</span>`;
  modalBodyEl.innerHTML = `<div class="progress-line"></div>`;
  provisionModal.classList.remove("hidden");

  try {
    const res = await fetch("/api/provision", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify({ provisionId }),
    });
    const data = await res.json();
    if (data.errors && data.errors.length) {
      modalTitleEl.textContent = "조문 조회 오류";
      modalBodyEl.innerHTML = `<div class="error-box">${data.errors.map((e) => escapeHtml(e.message)).join("<br>")}</div>`;
      return;
    }

    const titleSuffix = data.title ? ` (${data.title})` : "";
    modalTitleEl.textContent = `${data.document_title || ""} ${data.unit_label || ""}${titleSuffix}`;

    const safeSource = safeUrl(data.document_source_url || data.source_url);
    const safeAttach = safeUrl(data.attached_file_url);
    modalMetaEl.innerHTML = `
      <span class="tag">${escapeHtml(data.provision_id || provisionId)}</span>
      ${data.rank_name ? `<span class="tag info">${escapeHtml(data.rank_name)}</span>` : ""}
      ${data.effective_date ? `<span class="tag">시행일 ${escapeHtml(data.effective_date)}</span>` : ""}
      ${safeSource ? `<a class="source-link" href="${escapeAttr(safeSource)}" target="_blank" rel="noreferrer">국가법령정보센터 원문 ↗</a>` : ""}
      ${safeAttach ? `<a class="source-link" href="${escapeAttr(safeAttach)}" target="_blank" rel="noreferrer">별표 첨부파일 ↗</a>` : ""}
    `;

    const structure = data.article_structure;
    const paragraphs = structure && Array.isArray(structure.paragraphs) ? structure.paragraphs : [];
    if (paragraphs.length) {
      const intro = structure.title ? `<div class="quote">${escapeHtml(structure.title)}</div>` : "";
      const paraHtml = paragraphs.map((p) => {
        const subs = (p.subparagraphs || []).map((s) => {
          const items = (s.items || []).map((it) => `<li>${escapeHtml(it.source_text || it.text || "")}</li>`).join("");
          return `<li>${escapeHtml(s.source_text || s.text || "")}${items ? `<ul class="subpara-list">${items}</ul>` : ""}</li>`;
        }).join("");
        return `
          <div class="para-item">
            <div>${escapeHtml(p.source_text || p.text || "")}</div>
            ${subs ? `<ul class="subpara-list">${subs}</ul>` : ""}
          </div>
        `;
      }).join("");
      modalBodyEl.innerHTML = intro + paraHtml;
    } else {
      modalBodyEl.innerHTML = `<div class="quote" style="max-height:none">${escapeHtml(data.content || "본문이 비어 있습니다.")}</div>`;
    }
  } catch (err) {
    modalTitleEl.textContent = "조문 조회 실패";
    modalBodyEl.innerHTML = `<div class="error-box">${escapeHtml(err.message)}</div>`;
  }
}

function closeModal() {
  provisionModal.classList.add("hidden");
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
  const selectedRulesTags = (suggested.selected_rule_sets || [])
    .map((r) => `<span class="tag info">[${escapeHtml(r.rank_name)}] ${escapeHtml(r.title)}</span>`)
    .join("");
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
        <div class="metric"><strong>${(suggested.selected_rule_sets || []).length}</strong><span>선별 규정</span></div>
        <div class="metric"><strong>${suggested.total ?? 0}</strong><span>조문 후보</span></div>
        <div class="metric"><strong>${(retrieval.details || []).length}</strong><span>균형 근거 원문</span></div>
        <div class="metric"><strong>${suggested.elapsed_ms ?? 0}ms</strong><span>조회 시간</span></div>
      </div>
    </div>

    ${noteBlock(suggested.note, data.ai_error)}

    ${selectedRulesTags ? `<div class="section-block"><h3>자동 선별된 탐색 범위</h3><div class="keyword-tags">${selectedRulesTags}</div></div>` : ""}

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
  const safeLink = safeUrl(item.source_url);
  const source = safeLink ? `<a class="source-link" href="${escapeAttr(safeLink)}" target="_blank" rel="noreferrer">원문 ↗</a>` : "";
  const fullBtn = item.provision_id
    ? `<button class="inline-button" type="button" data-provision-id="${escapeAttr(item.provision_id)}">전문 보기</button>`
    : "";
  return `
    <article class="evidence-card">
      <div class="evidence-title">
        <strong>${escapeHtml(item.document_title || "")} ${escapeHtml(item.unit_label || "")}</strong>
        <span class="tag">${escapeHtml(item.provision_id || "")}</span>
        <span class="tag">${escapeHtml(item.expression_type || "확인 필요")}</span>
        ${fullBtn}
        ${source}
      </div>
      <div class="quote">${escapeHtml(item.quote || "")}</div>
      <p class="application">${escapeHtml(item.application || "")}</p>
    </article>
  `;
}

function safeUrl(value) {
  const str = String(value || "").trim();
  if (str.startsWith("https://") || str.startsWith("http://")) return str;
  return "";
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
