const state = {vehicles: [], vehicle: null, conversationId: localStorage.getItem('dm-conversation') || null, busy: false};
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = value => value === null || value === undefined ? '—' : Number(value).toFixed(2);

function toast(text) { $('toast').textContent = text; $('toast').hidden = false; setTimeout(() => $('toast').hidden = true, 4500); }
async function api(path, options = {}) {
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
  let data;
  try { data = await response.json(); } catch { data = {detail: await response.text()}; }
  if (!response.ok) {
    const detail = data.detail;
    const message = typeof detail === 'object' ? (detail.message || JSON.stringify(detail)) : (detail || `HTTP ${response.status}`);
    throw new Error(message);
  }
  return data;
}
function addMessage(text, role = 'assistant') {
  const div = document.createElement('div'); div.className = `message ${role}`; div.textContent = text;
  $('chat').appendChild(div); div.scrollIntoView({behavior: 'smooth', block: 'end'}); return div;
}
function addCard(html, className = '') {
  const div = document.createElement('section'); div.className = `card ${className}`; div.innerHTML = html;
  $('chat').appendChild(div); return div;
}

async function init() {
  try {
    const [config, data] = await Promise.all([api('/api/config'), api('/api/vehicles')]);
    $('modeBadge').textContent = `${config.agent_mode === 'local' ? 'Локальный демо-планировщик' : 'LLM agent'}${config.demo_kb ? ' · СИНТЕТИЧЕСКАЯ KB' : ''}`;
    state.vehicles = data.vehicles;
    $('vehicleSelect').innerHTML = state.vehicles.map(v => `<option value="${esc(v.vehicle_id)}">${esc(v.vehicle_id)} · ${esc(v.make)} ${esc(v.model)}</option>`).join('');
    if (state.vehicles.length > 1) $('vehicleSelect').selectedIndex = 1;
    selectVehicle();
  } catch (error) { toast(`Ошибка запуска: ${error.message}`); }
}
function selectVehicle() {
  state.vehicle = state.vehicles[$('vehicleSelect').selectedIndex];
  if (!state.vehicle) return;
  $('vehicleMeta').textContent = `${state.vehicle.make} ${state.vehicle.model} · двигатель ${state.vehicle.engine_model}`;
  $('sessionSelect').innerHTML = [...state.vehicle.sessions].reverse().map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
}
$('vehicleSelect').addEventListener('change', selectVehicle);
$('diagnoseButton').addEventListener('click', () => send('Получить результат диагностики'));
document.querySelectorAll('[data-command]').forEach(b => b.addEventListener('click', () => send(b.dataset.command)));
document.querySelectorAll('[data-inspection]').forEach(b => b.addEventListener('click', () => recordInspection(b.dataset.inspection)));
$('chatForm').addEventListener('submit', event => {event.preventDefault(); const text = $('messageInput').value.trim(); if (text) {$('messageInput').value = ''; send(text);}});

async function send(message) {
  if (state.busy || !state.vehicle) return;
  state.busy = true; $('diagnoseButton').disabled = true;
  addMessage(message, 'user'); const loading = addMessage('Выполняю…', 'loading');
  try {
    const result = await api('/api/chat', {method: 'POST', body: JSON.stringify({
      message, conversation_id: state.conversationId, vehicle_id: state.vehicle.vehicle_id,
      session_id: $('sessionSelect').value, detail_mode: $('detailMode').value,
    })});
    state.conversationId = result.conversation_id; localStorage.setItem('dm-conversation', state.conversationId);
    loading.remove(); addMessage(result.reply);
    for (const card of result.cards || []) renderCard(card);
  } catch (error) {loading.remove(); addMessage(`Ошибка: ${error.message}`);}
  finally {state.busy = false; $('diagnoseButton').disabled = false;}
}
async function recordInspection(result) {
  if (state.busy || !state.vehicle) return;
  state.busy = true; $('diagnoseButton').disabled = true;
  addMessage(result === 'mismatch' ? 'Метки не совпали' : 'Метки совпали', 'user');
  const loading = addMessage('Сохраняю результат осмотра…', 'loading');
  try {
    const inspection = await api('/api/inspections', {method: 'POST', body: JSON.stringify({
      vehicle_id: state.vehicle.vehicle_id, session_id: $('sessionSelect').value,
      hypothesis: 'F08_EARLY_INJECTION_TIMING', result, conversation_id: state.conversationId,
    })});
    loading.remove(); addMessage(`Осмотр сохранён: ${inspection.result_label}. ${inspection.next_action}`);
    inspectionCard(inspection);
  } catch (error) {loading.remove(); addMessage(`Ошибка: ${error.message}`);}
  finally {state.busy = false; $('diagnoseButton').disabled = false;}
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
  const ml = d.ml, decision = d.decision;
  const state = decision.state;
  const cls = state === 'NORMAL' ? 'normal'
    : ['PROBABLE_ANOMALY', 'WARNING_ANOMALY'].includes(state) ? 'anomaly'
    : ['RECORDING_FAILED', 'MODEL_DATA_MISMATCH', 'DATA_INCONSISTENT'].includes(state) ? 'failed' : 'warning';
  const title = state === 'NORMAL' ? 'Отклонений в этой записи не обнаружено'
    : state === 'PROBABLE_ANOMALY' ? `Требуется проверка: ${ml.anomaly_title}`
    : state === 'WARNING_ANOMALY' ? `Требуется проверка с предупреждением: ${ml.anomaly_title}`
    : state === 'MODEL_DATA_MISMATCH' ? 'Ошибка модели: тип неисправности не подходит двигателю'
    : ['RECORDING_FAILED', 'DATA_INCONSISTENT'].includes(state) ? 'Состояние двигателя не оценено'
    : 'Дефект уверенно не установлен';
  const mismatch = decision.engine_fault_mismatch;
  const details = mismatch ? `<div class="warning-banner">${esc(mismatch.message)} Нормативы другого двигателя не применяются. Повторите проверку или проведите дефектовку; заявка не создаётся.</div>` : '';
  const warning = state === 'WARNING_ANOMALY'
    ? `<div class="warning-banner">Запись с предупреждением. Заявка возможна только после явного подтверждения механика.</div>` : '';
  addCard(`<h2>${esc(title)}</h2><div>${esc(d.vehicle_id)} · ${esc(d.session_id)} · ${esc(d.engine_model)}</div>
    <div class="metrics"><div class="metric">score<strong>${fmt(ml.anomaly_score)}</strong></div><div class="metric">confidence<strong>${fmt(ml.confidence)}</strong></div><div class="metric">запись<strong>${esc(ml.signal_quality)}</strong></div></div>
    ${details}${warning}
    <div class="reasons">Вердикт ML — вероятное отклонение, не окончательный диагноз. Решение о выпуске в рейс принимает специалист.</div>`, cls);
}
function historyCard(data) {
  const rows = data.checks.map(c => `<tr><td>${esc(c.session_id)}</td><td>${esc(c.status || c.error || '—')}</td><td>${fmt(c.anomaly_score)}</td><td>${fmt(c.confidence)}</td></tr>`).join('');
  const points = data.checks.map((c, i) => c.anomaly_score === null || c.anomaly_score === undefined ? null : {x: 35 + i * (430 / Math.max(1, data.checks.length - 1)), y: 135 - c.anomaly_score * 110, score: c.anomaly_score});
  const path = points.map((p, i) => p ? `${i === 0 || !points[i - 1] ? 'M' : 'L'} ${p.x} ${p.y}` : '').join(' ');
  const circles = points.filter(Boolean).map(p => `<circle cx="${p.x}" cy="${p.y}" r="6" fill="#176b45"><title>score ${p.score}</title></circle>`).join('');
  const tickets = data.tickets.length ? `<div class="references">Заявки: ${data.tickets.map(t => `<strong>${esc(t.ticket_id)}</strong> (${esc(t.urgency)})`).join(', ')}</div>` : '';
  addCard(`<h3>История и anomaly_score</h3><table class="history-table"><thead><tr><th>Проверка</th><th>Статус</th><th>Score</th><th>Conf.</th></tr></thead><tbody>${rows}</tbody></table>
    <svg class="chart" viewBox="0 0 500 160" role="img" aria-label="График anomaly_score"><line x1="30" y1="135" x2="480" y2="135" stroke="#aab5ad"/><line x1="30" y1="25" x2="30" y2="135" stroke="#aab5ad"/><text x="4" y="30" font-size="11">1,0</text><text x="4" y="140" font-size="11">0,0</text><path d="${path}" fill="none" stroke="#176b45" stroke-width="3"/>${circles}</svg>
    <div class="reasons">Показаны только фактические проверки. Пропуски — нет результата. График не является прогнозом срока отказа.</div>${tickets}`);
}
function inspectionCard(d) {
  addCard(`<h3>Результат осмотра сохранён</h3><strong>${esc(d.vehicle_id)} · ${esc(d.session_id)} · ${esc(d.result_label)}</strong><p>${esc(d.hypothesis_status)}</p><div class="reasons">${esc(d.next_action)}</div>`, d.result === 'mismatch' ? 'warning' : 'normal');
}
function draftCard(d) {
  const t = d.ticket;
  const operations = t.operations.map((op, i) => `<li><label><input type="checkbox" data-draft="${esc(d.draft_id)}" data-step="${i + 1}"> ${esc(op)}</label></li>`).join('');
  const refs = t.references.map(r => `${esc(r.manual)}, PDF стр. ${r.pdf_page}`).join('<br>');
  const parts = t.spare_parts.length ? t.spare_parts.map(esc).join(', ') : 'Не требуются / не указаны';
  const inspection = d.inspection
    ? `<div class="reasons"><strong>Основание осмотра:</strong> ${d.inspection.result === 'mismatch' ? 'метки не совпали' : 'метки совпали'} · ${esc(d.inspection.inspection_id)}</div>` : '';
  const urgency = `<label class="urgency">Приоритет
    <select id="urgency-${esc(d.draft_id)}">
      ${['low','medium','high'].map(value => `<option value="${value}" ${t.urgency === value ? 'selected' : ''}>${value === 'low' ? 'low — проверка на следующей проверке' : value === 'medium' ? 'medium — дефектовка на ближайшем ТО' : 'high — дефектовка до выпуска в рейс'}</option>`).join('')}
    </select></label>`;
  const ack = d.requires_warning_ack
    ? `<div class="warning-banner"><label><input type="checkbox" id="ack-${esc(d.draft_id)}"> Я ознакомлен с предупреждением о качестве записи и подтверждаю заявку сознательно</label></div>`
    : '';
  const card = addCard(`<h3>Проект заявки на ремонт · ${esc(d.draft_id)}</h3><strong>${esc(t.vehicle_id)} · ${esc(t.session_id)} · ${esc(t.anomaly_type)} · ${esc(t.urgency)}</strong><p>${esc(t.conclusion)}</p>
    ${ack}${urgency}${inspection}
    <ol class="steps">${operations}</ol><div class="references">${refs}</div><div class="references"><strong>Запчасти:</strong> ${parts}</div><details class="reasons"><summary>На чём основан приоритет</summary>${d.urgency_reasons.map(esc).join('<br>')}</details>
    <div class="draft-actions"><button class="primary" id="confirm-${esc(d.draft_id)}" ${d.requires_warning_ack ? 'disabled' : ''}>Подтвердить и отправить</button></div><div id="result-${esc(d.draft_id)}"></div>`);
  card.querySelectorAll('input[data-step]').forEach(box => box.addEventListener('change', () => api(`/api/drafts/${d.draft_id}/steps`, {method:'POST', body:JSON.stringify({step:Number(box.dataset.step),done:box.checked})}).catch(e => toast(e.message))));
  const ackBox = $(`ack-${d.draft_id}`);
  if (ackBox) ackBox.addEventListener('change', () => { const button = $(`confirm-${d.draft_id}`); if (button) button.disabled = !ackBox.checked; });
  $(`confirm-${d.draft_id}`).addEventListener('click', event => submitDraft(d, event.currentTarget));
}
async function submitDraft(d, button) {
  const ackBox = $(`ack-${d.draft_id}`);
  if (d.requires_warning_ack && !ackBox?.checked) return toast('Подтвердите предупреждение о качестве записи');
  button.disabled = true; button.textContent = 'Отправляем…';
  try {
    const urgency = $(`urgency-${d.draft_id}`)?.value || d.ticket.urgency;
    await api(`/api/drafts/${d.draft_id}/confirm`, {method: 'POST', body: JSON.stringify({
      urgency, warning_acknowledged: Boolean(ackBox?.checked),
    })});
    const result = await api(`/api/drafts/${d.draft_id}/submit`, {method: 'POST'});
    $(`result-${d.draft_id}`).innerHTML = `<div class="ticket-success">✓ Заявка создана: <strong>${esc(result.ticket_id)}</strong></div>`;
    button.textContent = 'Отправлено';
  } catch (error) {button.disabled = false; button.textContent = 'Подтвердить и отправить'; toast(error.message);}
}
function ticketCard(t) {addCard(`<h3>Заявка создана</h3><div class="ticket-success">${esc(t.ticket_id)}</div>`, 'normal');}

$('mechanicTab').addEventListener('click', () => switchView(false));
$('fleetTab').addEventListener('click', () => switchView(true));
function switchView(fleet) {
  $('mechanicView').hidden = fleet; $('fleetView').hidden = !fleet;
  $('mechanicTab').classList.toggle('active', !fleet); $('fleetTab').classList.toggle('active', fleet);
  if (fleet) loadFleet();
}
$('refreshFleet').addEventListener('click', () => loadFleet(true));
async function loadFleet(refresh = false) {
  $('fleetList').innerHTML = 'Загрузка последних проверок…';
  try {fleetSummary(await api(`/api/fleet${refresh ? '?refresh=true' : ''}`), true);} catch (e) {$('fleetList').textContent = e.message;}
}
function fleetSummary(data, dashboard = false) {
  const counts = `<div class="count normal"><strong>${data.counts.normal}</strong>Норма</div><div class="count attention"><strong>${data.counts.attention}</strong>Внимание</div><div class="count quarantine"><strong>${data.counts.quarantine}</strong>Карантин</div><div class="count repair"><strong>${data.counts.in_repair}</strong>В ремонте</div>`;
  const rows = data.vehicles.map(v => `<div class="fleet-row" data-vehicle="${esc(v.vehicle_id)}"><strong>${esc(v.vehicle_id)} · ${esc(v.make)} ${esc(v.model)}</strong><span class="state ${esc(v.fleet_state)}">${v.fleet_state === 'normal' ? 'Норма' : v.fleet_state === 'attention' ? 'Внимание' : 'Карантин'}</span><div>${esc(v.engine_model)} ${v.in_repair ? '<span class="repair-tag">Есть заявка</span>' : ''}</div><div class="reason">${esc(v.reason)}</div></div>`).join('');
  if (dashboard) {$('fleetCounts').innerHTML = counts; $('fleetList').innerHTML = rows; $('fleetList').querySelectorAll('[data-vehicle]').forEach(row => row.addEventListener('click', () => openVehicle(row.dataset.vehicle)));}
  else {const card = addCard(`<h3>Сводка по парку</h3><div class="count-grid">${counts}</div><div class="fleet-list">${rows}</div>`); card.querySelectorAll('[data-vehicle]').forEach(row => row.addEventListener('click', () => openVehicle(row.dataset.vehicle)));}
}
function openVehicle(id) {const index = state.vehicles.findIndex(v => v.vehicle_id === id); if (index >= 0) {$('vehicleSelect').selectedIndex = index; selectVehicle(); switchView(false); send('Покажи историю и график');}}

$('voiceButton').addEventListener('click', () => {
  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition) return toast('Голосовой ввод не поддерживается браузером. Введите текст.');
  const recognition = new Recognition(); recognition.lang = 'ru-RU'; recognition.interimResults = false;
  $('voiceButton').textContent = '…'; recognition.onresult = e => {$('messageInput').value = e.results[0][0].transcript;}; recognition.onerror = () => toast('Не удалось распознать речь'); recognition.onend = () => {$('voiceButton').textContent = '🎙';}; recognition.start();
});
init();
