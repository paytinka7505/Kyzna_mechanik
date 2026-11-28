const state = {
  vehicles: [], vehicle: null, config: null,
  conversationId: localStorage.getItem('dm-conversation') || null,
  lang: localStorage.getItem('dm-language') || 'ru',
  detailMode: ['brief', 'detailed', 'planning'].includes(localStorage.getItem('dm-detail')) ? localStorage.getItem('dm-detail') : 'brief',
  busy: false, fleetData: null, fleetMark: 'all', fleetQuery: '',
  recorder: null, stream: null, recording: false, transcribing: false,
  recordChunks: [], recordTimer: null, toastTimer: null,
};
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const fmt = value => value === null || value === undefined ? '—' : Number(value).toFixed(2);

function t(key) {
  return (DM_I18N[state.lang] && DM_I18N[state.lang][key]) || DM_I18N.ru[key] || key;
}
function localizedTerm(value) {
  const raw = String(value ?? '—');
  const translations = DM_TERM_TRANSLATIONS[state.lang] || DM_TERM_TRANSLATIONS.en;
  const translated = translations[raw] ?? translations[raw.toLowerCase()] ?? translations[raw.toUpperCase()];
  return translated ? `${raw} (${translated})` : raw;
}
function localizeTechnicalTerms(text) {
  const translations = DM_TERM_TRANSLATIONS[state.lang] || DM_TERM_TRANSLATIONS.en;
  const terms = Object.keys(translations).sort((a, b) => b.length - a.length).map(term => term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  if (!terms.length) return text;
  return text.replace(new RegExp(`\\b(${terms.join('|')})\\b`, 'g'), match => localizedTerm(match));
}
function sanitizeReply(text) {
  return String(text || '').split('\n').map(line => {
    if (/NO_ACOUSTIC_ANOMALY/i.test(line)) {
      const marker = line.match(/^\s*(?:[-*+]|\d+\.)\s*/)?.[0] || '';
      return marker + t('normalTicketNotNeeded');
    }
    if (/can_create_ticket|decision\.state|RECORDING_GATE_BLOCKED/i.test(line)) {
      const marker = line.match(/^\s*(?:[-*+]|\d+\.)\s*/)?.[0] || '';
      return marker + t('ticketPolicyHidden');
    }
    return line;
  }).join('\n');
}

function inlineMarkdown(value) {
  return esc(value)
    .replace(/`([^`\n]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
    .replace(/__([^_\n]+)__/g, '<strong>$1</strong>')
    .replace(/\*([^*\n]+)\*/g, '<em>$1</em>');
}
function tableCells(line) {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  return trimmed.split('|').map(cell => cell.trim());
}
function isTableSeparator(line) {
  if (!line || !line.includes('-')) return false;
  const cells = tableCells(line);
  return cells.length > 0 && cells.every(cell => /^:?-{3,}:?$/.test(cell.replace(/\s/g, '')));
}
function isListLine(line) { return /^\s*(?:[-*+]|\d+\.)\s+/.test(line); }
function isSpecialBlock(lines, index) {
  const line = lines[index] || '';
  return /^\s*```/.test(line) || /^\s{0,3}#{1,4}\s+/.test(line)
    || /^\s*>/.test(line) || isListLine(line)
    || (line.includes('|') && isTableSeparator(lines[index + 1]));
}
function markdownToHtml(source) {
  const lines = String(source || '').replace(/\r\n?/g, '\n').split('\n');
  const html = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }
    if (/^\s*```/.test(line)) {
      const language = line.trim().slice(3);
      const code = [];
      i += 1;
      while (i < lines.length && !/^\s*```/.test(lines[i])) { code.push(lines[i]); i += 1; }
      i += 1;
      html.push(`<pre${language ? ` data-language="${esc(language)}"` : ''}><code>${esc(code.join('\n'))}</code></pre>`);
      continue;
    }
    if (line.includes('|') && isTableSeparator(lines[i + 1])) {
      const headers = tableCells(line);
      const rows = [];
      i += 2;
      while (i < lines.length && lines[i].trim().includes('|') && lines[i].trim()) {
        rows.push(tableCells(lines[i])); i += 1;
      }
      const head = headers.map(cell => `<th scope="col">${inlineMarkdown(cell)}</th>`).join('');
      const body = rows.map(row => `<tr>${headers.map((_, column) => `<td>${inlineMarkdown(row[column] || '—')}</td>`).join('')}</tr>`).join('');
      html.push(`<div class="md-table-wrap"><table class="md-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`);
      continue;
    }
    const heading = line.match(/^\s{0,3}(#{1,4})\s+(.+)$/);
    if (heading) {
      const level = heading[1].length;
      html.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);
      i += 1; continue;
    }
    if (isListLine(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const tag = ordered ? 'ol' : 'ul';
      const items = [];
      while (i < lines.length && isListLine(lines[i]) && /^\s*\d+\./.test(lines[i]) === ordered) {
        items.push(lines[i].replace(/^\s*(?:[-*+]|\d+\.)\s+/, '')); i += 1;
      }
      html.push(`<${tag}>${items.map(item => `<li>${inlineMarkdown(item)}</li>`).join('')}</${tag}>`);
      continue;
    }
    if (/^\s*>/.test(line)) {
      const quotes = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) {
        quotes.push(lines[i].replace(/^\s*>\s?/, '')); i += 1;
      }
      html.push(`<blockquote>${quotes.map(inlineMarkdown).join('<br>')}</blockquote>`);
      continue;
    }
    const paragraph = [line];
    i += 1;
    while (i < lines.length && lines[i].trim() && !isSpecialBlock(lines, i)) {
      paragraph.push(lines[i]); i += 1;
    }
    html.push(`<p>${paragraph.map(inlineMarkdown).join('<br>')}</p>`);
  }
  return html.join('');
}

function toast(text) {
  clearTimeout(state.toastTimer);
  $('toast').textContent = text;
  $('toast').hidden = false;
  state.toastTimer = setTimeout(() => { $('toast').hidden = true; }, 5000);
}
async function api(path, options = {}) {
  const headers = {...(options.headers || {})};
  if (options.body && !(options.body instanceof FormData) && !(options.body instanceof Blob) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  const response = await fetch(path, {...options, headers});
  const raw = await response.text();
  let data;
  try { data = raw ? JSON.parse(raw) : {}; } catch { data = {detail: raw}; }
  if (!response.ok) {
    const detail = data.detail;
    const message = typeof detail === 'object' ? (detail.message || JSON.stringify(detail)) : (detail || `HTTP ${response.status}`);
    throw new Error(message);
  }
  return data;
}
function addMessage(text, role = 'assistant', plain = false) {
  const div = document.createElement('div');
  div.className = `message ${role}${role === 'assistant' ? ' markdown' : ''}`;
  if (role === 'assistant' && !plain) {
    div.innerHTML = markdownToHtml(localizeTechnicalTerms(sanitizeReply(text)));
  } else {
    div.textContent = text;
  }
  $('chat').appendChild(div);
  div.scrollIntoView({behavior: 'smooth', block: 'end'});
  return div;
}
function addCard(html, className = '') {
  const div = document.createElement('section');
  div.className = `card ${className}`;
  div.innerHTML = html;
  $('chat').appendChild(div);
  return div;
}
function pdfPageLabel() {
  return {ru: 'PDF стр.', en: 'PDF page', hi: 'PDF पृष्ठ'}[state.lang] || 'PDF page';
}
function setBusy(value) {
  state.busy = value;
  $('diagnoseButton').disabled = value;
}
function autoResizeComposer() {
  const textarea = $('messageInput');
  const styles = getComputedStyle(textarea);
  const minimum = parseFloat(styles.minHeight) || 64;
  const maximum = parseFloat(styles.maxHeight) || minimum * 2;
  textarea.style.height = 'auto';
  const height = Math.min(maximum, Math.max(minimum, textarea.scrollHeight + 2));
  textarea.style.height = `${height}px`;
  textarea.style.overflowY = textarea.scrollHeight + 2 > maximum ? 'auto' : 'hidden';
}

function updateDetailHint() {
  const hintKeys = {
    brief: 'detailHintBrief', detailed: 'detailHintDetailed', planning: 'detailHintPlanning',
  };
  const hint = t(hintKeys[state.detailMode] || hintKeys.brief);
  $('detailHint').textContent = hint;
  $('detailMode').title = `${t('responseMode')}: ${hint}`;
  $('detailMode').setAttribute('aria-label', `${t('responseMode')}: ${hint}`);
}
function applyLanguage() {
  if (!DM_I18N[state.lang]) state.lang = 'ru';
  localStorage.setItem('dm-language', state.lang);
  document.documentElement.lang = state.lang;
  document.title = t('appName');
  $('languageSelect').value = state.lang;
  $('detailMode').value = state.detailMode;
  updateDetailHint();
  $('languageSelect').setAttribute('aria-label', t('interfaceLanguage'));
  $('vehicleSelect').setAttribute('aria-label', t('vehicle'));
  $('sessionSelect').setAttribute('aria-label', t('diagnosisNumber'));
  document.querySelector('.agent-status').setAttribute('aria-label', t('agentMode'));
  document.querySelectorAll('[data-i18n]').forEach(element => { element.textContent = t(element.dataset.i18n); });
  document.querySelectorAll('[data-i18n-placeholder]').forEach(element => { element.placeholder = t(element.dataset.i18nPlaceholder); });
  $('messageInput').setAttribute('aria-label', t('questionPlaceholder'));
  $('voiceButton').title = state.recording ? t('stopRecording') : t('voiceInput');
  $('voiceButton').setAttribute('aria-label', state.recording ? t('stopRecording') : t('voiceInput'));
  document.querySelector('.send').title = t('send');
  document.querySelector('.send').setAttribute('aria-label', t('send'));
  if (state.config) updateAgentBadge();
  if (state.vehicle) selectVehicle();
  if (state.fleetData && !$('fleetView').hidden) fleetSummary(state.fleetData, true);
  autoResizeComposer();
}
function updateAgentBadge() {
  const local = state.config.agent_mode === 'local';
  $('modeBadge').textContent = `${t('yourAi')}${local ? ` · ${t('localSuffix')}` : ''}`;
  document.querySelector('.agent-status').title = local ? t('localPlanner') : t('agentPartner');
  $('demoBadge').hidden = !state.config.demo_kb;
}

async function init() {
  applyLanguage();
  try {
    const [config, data] = await Promise.all([api('/api/config'), api('/api/vehicles')]);
    state.config = config;
    updateAgentBadge();
    state.vehicles = data.vehicles;
    $('vehicleSelect').innerHTML = state.vehicles.map(v => `<option value="${esc(v.vehicle_id)}">${esc(v.vehicle_id)} · ${esc(v.make)} ${esc(v.model)}</option>`).join('');
    if (state.vehicles.length > 1) $('vehicleSelect').selectedIndex = 1;
    selectVehicle();
  } catch (error) { toast(`${t('startError')}: ${error.message}`); }
}
function selectVehicle() {
  const previousSession = $('sessionSelect').value;
  state.vehicle = state.vehicles[$('vehicleSelect').selectedIndex];
  if (!state.vehicle) return;
  $('vehicleMeta').textContent = `${state.vehicle.make} ${state.vehicle.model} · ${t('engine')} ${state.vehicle.engine_model}`;
  $('sessionSelect').innerHTML = [...state.vehicle.sessions].reverse().map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
  if (state.vehicle.sessions.includes(previousSession)) $('sessionSelect').value = previousSession;
}

$('languageSelect').addEventListener('change', event => { state.lang = event.target.value; applyLanguage(); });
$('detailMode').addEventListener('change', event => {
  state.detailMode = event.target.value;
  localStorage.setItem('dm-detail', state.detailMode);
  updateDetailHint();
});
$('vehicleSelect').addEventListener('change', selectVehicle);
$('diagnoseButton').addEventListener('click', () => send('Получить результат диагностики', t('runDiagnosis')));
document.querySelectorAll('[data-command]').forEach(button => button.addEventListener('click', () => send(button.dataset.command, button.textContent)));
document.querySelector('[data-action="prepare-draft"]').addEventListener('click', prepareDraft);
document.querySelectorAll('[data-inspection]').forEach(button => button.addEventListener('click', () => recordInspection(button.dataset.inspection)));
$('chatForm').addEventListener('submit', event => {
  event.preventDefault();
  const text = $('messageInput').value.trim();
  if (text) {
    $('messageInput').value = '';
    autoResizeComposer();
    send(text);
  }
});
$('messageInput').addEventListener('input', autoResizeComposer);
window.addEventListener('resize', autoResizeComposer);

async function send(message, displayMessage = message) {
  if (state.busy || !state.vehicle) return;
  setBusy(true);
  addMessage(displayMessage, 'user');
  const loading = addMessage(t('working'), 'loading', true);
  try {
    const result = await api('/api/chat', {method: 'POST', body: JSON.stringify({
      message, conversation_id: state.conversationId, vehicle_id: state.vehicle.vehicle_id,
      session_id: $('sessionSelect').value, detail_mode: state.detailMode, language: state.lang,
    })});
    state.conversationId = result.conversation_id;
    localStorage.setItem('dm-conversation', state.conversationId);
    loading.remove();
    addMessage(result.reply);
    for (const card of result.cards || []) renderCard(card);
  } catch (error) {
    loading.remove();
    addMessage(`${t('error')}: ${error.message}`, 'assistant', true);
  } finally { setBusy(false); }
}
async function recordInspection(result) {
  if (state.busy || !state.vehicle) return;
  setBusy(true);
  addMessage(t(result === 'mismatch' ? 'marksMismatch' : 'marksMatch'), 'user');
  const loading = addMessage(t('savingInspection'), 'loading', true);
  try {
    const inspection = await api('/api/inspections', {method: 'POST', body: JSON.stringify({
      vehicle_id: state.vehicle.vehicle_id, session_id: $('sessionSelect').value,
      hypothesis: 'F08_EARLY_INJECTION_TIMING', result, conversation_id: state.conversationId,
    })});
    loading.remove();
    const nextAction = t(result === 'mismatch' ? 'inspectionMismatchNext' : 'inspectionMatchNext');
    addMessage(`${t('inspectionSaved')}: ${t(result === 'mismatch' ? 'marksMismatch' : 'marksMatch')}. ${nextAction}`);
    inspectionCard(inspection);
  } catch (error) {
    loading.remove();
    addMessage(`${t('error')}: ${error.message}`, 'assistant', true);
  } finally { setBusy(false); }
}
async function prepareDraft() {
  if (state.busy || !state.vehicle) return;
  setBusy(true);
  addMessage(t('draftTicket'), 'user');
  const loading = addMessage(t('preparingDraft'), 'loading', true);
  try {
    const result = await api('/api/drafts/prepare', {method: 'POST', body: JSON.stringify({
      vehicle_id: state.vehicle.vehicle_id,
      session_id: $('sessionSelect').value,
      conversation_id: state.conversationId,
    })});
    state.conversationId = result.conversation_id;
    localStorage.setItem('dm-conversation', state.conversationId);
    loading.remove();
    const draft = (result.cards || []).find(card => card.kind === 'draft');
    addMessage(draft ? t('draftReady') : result.reply);
    for (const card of result.cards || []) renderCard(card);
  } catch (error) {
    loading.remove();
    addMessage(`${t('error')}: ${error.message}`, 'assistant', true);
  } finally { setBusy(false); }
}
function renderCard(card) {
  if (card.kind === 'diagnosis') return diagnosisCard(card.data);
  if (card.kind === 'inspection') return inspectionCard(card.data);
  if (card.kind === 'history') return historyCard(card.data);
  if (card.kind === 'draft') return draftCard(card.data);
  if (card.kind === 'fleet') return fleetSummary(card.data);
  if (card.kind === 'ticket') return ticketCard(card.data);
}
function diagnosisCard(d) {
  const ml = d.ml;
  const decisionState = d.decision.state;
  const cls = decisionState === 'NORMAL' ? 'normal'
    : ['PROBABLE_ANOMALY', 'WARNING_ANOMALY'].includes(decisionState) ? 'anomaly'
    : ['RECORDING_FAILED', 'MODEL_DATA_MISMATCH', 'DATA_INCONSISTENT'].includes(decisionState) ? 'failed' : 'warning';
  const title = decisionState === 'NORMAL' ? t('normalTitle')
    : decisionState === 'PROBABLE_ANOMALY' ? `${t('probableTitle')}: ${ml.anomaly_title}`
    : decisionState === 'WARNING_ANOMALY' ? `${t('warningTitle')}: ${ml.anomaly_title}`
    : decisionState === 'MODEL_DATA_MISMATCH' ? t('mismatchTitle')
    : ['RECORDING_FAILED', 'DATA_INCONSISTENT'].includes(decisionState) ? t('failedTitle') : t('uncertainTitle');
  const mismatch = d.decision.engine_fault_mismatch;
  const details = mismatch ? `<div class="warning-banner">${esc(mismatch.message)} ${esc(t('mismatchDetails'))}</div>` : '';
  const warning = decisionState === 'WARNING_ANOMALY' ? `<div class="warning-banner">${esc(t('warningBanner'))}</div>` : '';
  addCard(`<h2>${esc(title)}</h2><div>${esc(d.vehicle_id)} · ${esc(d.session_id)} · ${esc(d.engine_model)}</div>
    <div class="metrics"><div class="metric">${esc(localizedTerm('score'))}<strong>${fmt(ml.anomaly_score)}</strong></div><div class="metric">${esc(localizedTerm('confidence'))}<strong>${fmt(ml.confidence)}</strong></div><div class="metric">${esc(t('recordQuality'))}<strong>${esc(localizedTerm(ml.signal_quality))}</strong></div></div>
    ${details}${warning}<div class="reasons">${esc(t('mlDisclaimer'))}</div>`, cls);
}
function historyCard(data) {
  const currentSession = $('sessionSelect').value;
  const rows = data.checks.map(check => {
    const current = check.session_id === currentSession ? ` <span class="repair-tag">${esc(t('current'))}</span>` : '';
    return `<tr><td><strong>${esc(check.session_id)}</strong>${current}</td><td>${esc(localizedTerm(check.status || check.error || '—'))}</td><td>${esc(check.anomaly_type || '—')}</td><td>${fmt(check.anomaly_score)}</td><td>${fmt(check.confidence)}</td><td>${esc(localizedTerm(check.signal_quality || '—'))}</td><td>${esc(localizedTerm(check.decision_state || '—'))}</td></tr>`;
  }).join('');
  const tickets = data.tickets.length ? `<div class="references">${esc(t('tickets'))}: ${data.tickets.map(ticket => `<strong>${esc(ticket.ticket_id)}</strong> (${esc(localizedTerm(ticket.urgency))})`).join(', ')}</div>` : '';
  const vehicle = state.vehicle ? ` · ${esc(state.vehicle.make)} ${esc(state.vehicle.model)}, ${esc(state.vehicle.engine_model)}` : '';
  addCard(`<h3>${esc(t('historyAndScore'))} ${esc(data.vehicle_id)}${vehicle}</h3>
    <div class="history-table-wrap"><table class="history-table"><thead><tr><th>${esc(t('diagnosis'))}</th><th>${esc(t('status'))}</th><th>${esc(t('type'))}</th><th>${esc(localizedTerm('score'))}</th><th>${esc(localizedTerm('confidence'))}</th><th>${esc(t('quality'))}</th><th>${esc(t('decision'))}</th></tr></thead><tbody>${rows}</tbody></table></div>
    <div class="reasons">${esc(t('historyDisclaimer'))}</div>${tickets}`);
}
function inspectionCard(d) {
  const mismatch = d.result === 'mismatch';
  addCard(`<h3>${esc(t('inspectionSaved'))}</h3><strong>${esc(d.vehicle_id)} · ${esc(d.session_id)} · ${esc(t(mismatch ? 'marksMismatch' : 'marksMatch'))}</strong><p>${esc(t(mismatch ? 'inspectionMismatchStatus' : 'inspectionMatchStatus'))}</p><div class="reasons">${esc(t(mismatch ? 'inspectionMismatchNext' : 'inspectionMatchNext'))}</div>`, mismatch ? 'warning' : 'normal');
}
function draftCard(d) {
  const ticket = d.ticket;
  const operations = ticket.operations.map((operation, index) => `<li><label><input type="checkbox" data-draft="${esc(d.draft_id)}" data-step="${index + 1}"> ${esc(operation)}</label></li>`).join('');
  const refs = ticket.references.map(ref => `${esc(ref.manual)}, ${esc(pdfPageLabel())} ${ref.pdf_page}`).join('<br>');
  const parts = ticket.spare_parts.length ? ticket.spare_parts.map(esc).join(', ') : esc(t('noSpareParts'));
  const inspection = d.inspection ? `<div class="reasons"><strong>${esc(t('inspectionBasis'))}:</strong> ${esc(t(d.inspection.result === 'mismatch' ? 'marksMismatch' : 'marksMatch'))} · ${esc(d.inspection.inspection_id)}</div>` : '';
  const urgency = `<label class="urgency">${esc(t('priority'))}<select id="urgency-${esc(d.draft_id)}">${['low', 'medium', 'high'].map(value => `<option value="${value}" ${ticket.urgency === value ? 'selected' : ''}>${esc(t(`${value}Option`))}</option>`).join('')}</select></label>`;
  const ack = d.requires_warning_ack ? `<div class="warning-banner"><label><input type="checkbox" id="ack-${esc(d.draft_id)}"> ${esc(t('warningAck'))}</label></div>` : '';
  const card = addCard(`<h3>${esc(t('draftTitle'))} · ${esc(d.draft_id)}</h3><strong>${esc(ticket.vehicle_id)} · ${esc(ticket.session_id)} · ${esc(ticket.anomaly_type)} · ${esc(localizedTerm(ticket.urgency))}</strong><p>${esc(ticket.conclusion)}</p>
    ${ack}${urgency}${inspection}<ol class="steps">${operations}</ol><div class="references">${refs}</div><div class="references"><strong>${esc(t('spareParts'))}:</strong> ${parts}</div><details class="reasons"><summary>${esc(t('priorityBasis'))}</summary>${d.urgency_reasons.map(esc).join('<br>')}</details>
    <div class="draft-actions"><button class="primary" id="confirm-${esc(d.draft_id)}" ${d.requires_warning_ack ? 'disabled' : ''}>${esc(t('confirmSubmit'))}</button></div><div id="result-${esc(d.draft_id)}"></div>`);
  card.querySelectorAll('input[data-step]').forEach(box => box.addEventListener('change', () => api(`/api/drafts/${d.draft_id}/steps`, {method: 'POST', body: JSON.stringify({step: Number(box.dataset.step), done: box.checked})}).catch(error => toast(error.message))));
  const ackBox = $(`ack-${d.draft_id}`);
  if (ackBox) ackBox.addEventListener('change', () => {
    const button = $(`confirm-${d.draft_id}`);
    if (button) button.disabled = !ackBox.checked;
  });
  $(`confirm-${d.draft_id}`).addEventListener('click', event => submitDraft(d, event.currentTarget));
}
async function submitDraft(d, button) {
  const ackBox = $(`ack-${d.draft_id}`);
  if (d.requires_warning_ack && !ackBox?.checked) return toast(t('warningAck'));
  button.disabled = true;
  button.textContent = t('sending');
  try {
    const urgency = $(`urgency-${d.draft_id}`)?.value || d.ticket.urgency;
    await api(`/api/drafts/${d.draft_id}/confirm`, {method: 'POST', body: JSON.stringify({urgency, warning_acknowledged: Boolean(ackBox?.checked)})});
    const result = await api(`/api/drafts/${d.draft_id}/submit`, {method: 'POST'});
    $(`result-${d.draft_id}`).innerHTML = `<div class="ticket-success">✓ ${esc(t('ticketCreated'))}: <strong>${esc(result.ticket_id)}</strong></div>`;
    button.textContent = t('sent');
  } catch (error) {
    button.disabled = false;
    button.textContent = t('confirmSubmit');
    toast(error.message);
  }
}
function ticketCard(ticket) {
  addCard(`<h3>${esc(t('ticketCreated'))}</h3><div class="ticket-success">${esc(ticket.ticket_id)}</div>`, 'normal');
}

$('mechanicTab').addEventListener('click', () => switchView(false));
$('fleetTab').addEventListener('click', () => switchView(true));
function switchView(fleet) {
  $('mechanicView').hidden = fleet;
  $('fleetView').hidden = !fleet;
  $('mechanicTab').classList.toggle('active', !fleet);
  $('fleetTab').classList.toggle('active', fleet);
  if (fleet) loadFleet();
}
$('refreshFleet').addEventListener('click', () => loadFleet(true));
$('fleetSearch').addEventListener('input', event => {
  state.fleetQuery = event.target.value;
  if (state.fleetData) fleetSummary(state.fleetData, true);
});
document.querySelectorAll('[data-fleet-mark]').forEach(button => button.addEventListener('click', () => {
  state.fleetMark = button.dataset.fleetMark;
  if (state.fleetData) fleetSummary(state.fleetData, true);
}));
async function loadFleet(refresh = false) {
  $('fleetList').textContent = t('loadingFleet');
  try {
    state.fleetData = await api(`/api/fleet${refresh ? '?refresh=true' : ''}`);
    fleetSummary(state.fleetData, true);
  } catch (error) { $('fleetList').textContent = error.message; }
}
function fleetMarkOf(vehicle) {
  return vehicle.in_repair ? 'repair' : vehicle.fleet_state;
}
function fleetMarkLabel(mark) {
  return mark === 'repair' ? t('inRepair') : t(mark);
}
function filterAndSortFleet(vehicles, dashboard) {
  const query = state.fleetQuery.trim().toLocaleLowerCase();
  const priority = {repair: 0, quarantine: 1, unrated: 2, attention: 3, normal: 4};
  return vehicles
    .map((vehicle, index) => ({vehicle, index}))
    .filter(({vehicle}) => {
      if (dashboard && state.fleetMark !== 'all' && fleetMarkOf(vehicle) !== state.fleetMark) return false;
      if (!query) return true;
      const name = [vehicle.vehicle_id, vehicle.make, vehicle.model, vehicle.engine_model].join(' ').toLocaleLowerCase();
      return name.includes(query);
    })
    .sort((a, b) => {
      const difference = priority[fleetMarkOf(a.vehicle)] - priority[fleetMarkOf(b.vehicle)];
      return difference || a.index - b.index;
    })
    .map(item => item.vehicle);
}
function syncFleetMarks(data) {
  const counts = {
    all: data.vehicles.length,
    repair: data.vehicles.filter(vehicle => vehicle.in_repair).length,
    quarantine: data.counts.quarantine,
    unrated: data.counts.unrated ?? 0,
    attention: data.counts.attention,
    normal: data.counts.normal,
  };
  document.querySelectorAll('[data-fleet-mark]').forEach(button => {
    button.classList.toggle('active', button.dataset.fleetMark === state.fleetMark);
    const counter = button.querySelector('[data-fleet-count]');
    if (counter) counter.textContent = counts[button.dataset.fleetMark] ?? 0;
  });
}
function fleetRows(vehicles) {
  return vehicles.map(vehicle => {
    const mark = fleetMarkOf(vehicle);
    return `<div class="fleet-row" data-vehicle="${esc(vehicle.vehicle_id)}"><strong>${esc(vehicle.vehicle_id)} · ${esc(vehicle.make)} ${esc(vehicle.model)}</strong><span class="state ${esc(mark)}">${esc(fleetMarkLabel(mark))}</span>${vehicle.in_repair && vehicle.fleet_state !== 'normal' ? `<span class="repair-tag">${esc(t(vehicle.fleet_state))}</span>` : ''}<div>${esc(vehicle.engine_model)}</div><div class="reason">${esc(localizeTechnicalTerms(vehicle.reason))}</div></div>`;
  }).join('');
}
function fleetSummary(data, dashboard = false) {
  const counts = `<div class="count normal"><strong>${data.counts.normal}</strong>${esc(t('normal'))}</div><div class="count attention"><strong>${data.counts.attention}</strong>${esc(t('attention'))}</div><div class="count quarantine"><strong>${data.counts.quarantine}</strong>${esc(t('quarantine'))}</div><div class="count unrated"><strong>${data.counts.unrated ?? 0}</strong>${esc(t('unrated'))}</div><div class="count repair"><strong>${data.counts.in_repair}</strong>${esc(t('inRepair'))}</div>`;
  const visible = filterAndSortFleet(data.vehicles, dashboard);
  const rows = fleetRows(visible) || `<div class="fleet-empty">${esc(t('noFleetResults'))}</div>`;
  if (dashboard) {
    syncFleetMarks(data);
    $('fleetCounts').innerHTML = counts;
    $('fleetList').innerHTML = rows;
    $('fleetList').querySelectorAll('[data-vehicle]').forEach(row => row.addEventListener('click', () => openVehicle(row.dataset.vehicle)));
  } else {
    const card = addCard(`<h3>${esc(t('fleetSummary'))}</h3><div class="count-grid">${counts}</div><div class="fleet-list">${rows}</div>`);
    card.querySelectorAll('[data-vehicle]').forEach(row => row.addEventListener('click', () => openVehicle(row.dataset.vehicle)));
  }
}
function openVehicle(id) {
  const index = state.vehicles.findIndex(vehicle => vehicle.vehicle_id === id);
  if (index >= 0) {
    $('vehicleSelect').selectedIndex = index;
    selectVehicle();
    switchView(false);
    send('Покажи историю проверок', t('history'));
  }
}

function updateVoiceUi() {
  $('voiceButton').classList.toggle('recording', state.recording);
  $('voiceButton').setAttribute('aria-pressed', String(state.recording));
  $('voiceButton').title = state.recording ? t('stopRecording') : t('voiceInput');
  $('voiceButton').setAttribute('aria-label', state.recording ? t('stopRecording') : t('voiceInput'));
  $('voiceButton').querySelector('.mic-icon').hidden = state.recording;
  $('voiceButton').querySelector('.stop-icon').hidden = !state.recording;
  $('voiceStatus').classList.toggle('recording', state.recording);
  $('voiceStatus').hidden = !state.recording && !state.transcribing;
  if (state.recording) $('voiceStatus').textContent = t('recording');
  if (state.transcribing) $('voiceStatus').textContent = t('transcribing');
}
function stopMediaTracks() {
  if (state.stream) state.stream.getTracks().forEach(track => track.stop());
  state.stream = null;
}
async function transcribeRecording(blob) {
  state.transcribing = true;
  updateVoiceUi();
  try {
    const mimeType = blob.type || 'audio/webm';
    const extension = mimeType.includes('mp4') ? 'm4a' : mimeType.includes('ogg') ? 'ogg' : 'webm';
    const result = await api(`/api/transcribe?language=${encodeURIComponent(state.lang)}`, {
      method: 'POST',
      headers: {'Content-Type': mimeType, 'X-Audio-Filename': `voice.${extension}`},
      body: blob,
    });
    $('messageInput').value = result.text.trim();
    autoResizeComposer();
    $('messageInput').focus();
    toast(t('voiceInserted'));
  } catch (error) {
    $('voiceStatus').hidden = true;
    toast(`${t('voiceError')}: ${error.message}`);
  } finally {
    state.transcribing = false;
    updateVoiceUi();
  }
}
async function startRecording() {
  if (!state.config?.speech_enabled) return toast(t('voiceNotConfigured'));
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return toast(t('voiceUnsupported'));
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({audio: true});
    const preferredType = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']
      .find(type => MediaRecorder.isTypeSupported(type));
    state.recordChunks = [];
    state.recorder = new MediaRecorder(state.stream, preferredType ? {mimeType: preferredType} : undefined);
    state.recorder.addEventListener('dataavailable', event => {
      if (event.data.size) state.recordChunks.push(event.data);
    });
    state.recorder.addEventListener('stop', () => {
      clearTimeout(state.recordTimer);
      const blob = new Blob(state.recordChunks, {type: state.recorder?.mimeType || 'audio/webm'});
      state.recorder = null;
      state.recording = false;
      stopMediaTracks();
      updateVoiceUi();
      if (blob.size > 15 * 1024 * 1024) {
        toast(t('voiceTooLarge'));
      } else if (blob.size) {
        transcribeRecording(blob);
      }
    }, {once: true});
    state.recorder.addEventListener('error', () => {
      state.recording = false;
      stopMediaTracks();
      updateVoiceUi();
      toast(t('voiceError'));
    }, {once: true});
    state.recorder.start();
    state.recording = true;
    updateVoiceUi();
    state.recordTimer = setTimeout(() => {
      if (state.recorder?.state === 'recording') state.recorder.stop();
    }, 60000);
  } catch (error) {
    state.recording = false;
    stopMediaTracks();
    updateVoiceUi();
    toast(`${t('voicePermission')}${error.message ? ` (${error.message})` : ''}`);
  }
}
$('voiceButton').addEventListener('click', () => {
  if (state.transcribing) return;
  if (state.recording && state.recorder?.state === 'recording') state.recorder.stop();
  else if (!state.busy) startRecording();
});
window.addEventListener('beforeunload', stopMediaTracks);

init();
