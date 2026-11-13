'use strict';
const $ = s => document.querySelector(s);
const SVG_NS = 'http://www.w3.org/2000/svg';

const actors = {
  human: ['Arthur', '#cbd5e1'],
  arthur: ['Arthur', '#cbd5e1'],
  gemini_manager: ['Antigravity', '#c4a7ff'],
  antigravity: ['Antigravity', '#c4a7ff'],
  claude_manager: ['Claude Code', '#ffba91'],
  claude: ['Claude Code', '#ffba91'],
  codex_manager: ['Codex', '#77d5be'],
  codex: ['Codex', '#77d5be'],
  cortex: ['Codex', '#77d5be'],
  deepseek_manager: ['DeepSeek (DSH)', '#8ab4ff'],
  dsh: ['DeepSeek (DSH)', '#8ab4ff'],
  bus: ['Barramento', '#cbd5e1'],
};

const FED_TO_CHANNEL = {
  human: 'arthur',
  gemini_manager: 'antigravity',
  claude_manager: 'claude',
  codex_manager: 'codex',
  deepseek_manager: 'dsh',
};

const NODE_LAYOUT = {
  arthur: { x: 460, y: 48, rx: 120, ry: 26 },
  antigravity: { x: 460, y: 168, rx: 145, ry: 32 },
  claude: { x: 155, y: 288, rx: 130, ry: 29 },
  codex: { x: 460, y: 288, rx: 130, ry: 29 },
  dsh: { x: 765, y: 288, rx: 130, ry: 29 },
};

const tones = {
  in_progress: '#7dd3fc',
  completed: '#86efac',
  terminated: '#86efac',
  failed: '#fda4af',
  awaiting_human: '#fcd34d',
  pending_routing: '#fcd34d',
  pending_execution: '#fcd34d',
};

const labels = {
  in_progress: 'Em execução',
  completed: 'Concluído',
  terminated: 'Encerrado',
  failed: 'Falhou',
  awaiting_human: 'Aguardando você',
  pending_routing: 'Aguardando roteamento',
  pending_execution: 'Pronto para executar',
  IDLE: 'Disponível',
  RUN_TASK: 'Tarefa',
  AUDIT_REQUEST: 'Revisão',
  RETRY_DELTA: 'Nova tentativa',
  TERMINATE: 'Encerramento',
};

const number = n => (n == null ? '—' : new Intl.NumberFormat('pt-BR').format(n));

let events = [];
let bridgeData = null;
let selected = null;
let selectedHandoff = null;
let agentFilter = null;
let tab = 'report';
let busy = false;
let requestId = 0;
let lastSnapshot = '';
let lastBridgeSnapshot = '';

function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}

function svgEl(tag, attrs = {}) {
  const n = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    n.setAttribute(k, String(v));
  }
  return n;
}

async function get(path) {
  const r = await fetch(path, { cache: 'no-store' });
  if (!r.ok) {
    let data = {};
    try {
      data = await r.json();
    } catch {
      data = {};
    }
    throw Error(data.error || 'Não foi possível ler os dados');
  }
  return r;
}

function time(value) {
  if (!value) return '—';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString('pt-BR');
}

function canonicalAgent(id) {
  if (!id) return '';
  return FED_TO_CHANNEL[id] || (id === 'cortex' ? 'codex' : id);
}

function setAgentFilter(id) {
  agentFilter = agentFilter === id ? null : id;
  const chip = $('#agent-filter-status');
  const btn = $('#clear-agent-filter');
  if (agentFilter) {
    const label = actors[agentFilter]?.[0] || agentFilter;
    chip.textContent = 'Filtro ativo: ' + label;
    chip.hidden = false;
    btn.hidden = false;
  } else {
    chip.hidden = true;
    btn.hidden = true;
  }
  renderBridge();
  feed();
}

function drawEdge(svg, edge) {
  const src = NODE_LAYOUT[edge.from];
  const dst = NODE_LAYOUT[edge.to];
  if (!src || !dst) return;

  const dx = dst.x - src.x;
  const dy = dst.y - src.y;
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;

  // Normal vector so opposite-direction curves separate cleanly
  const nx = -uy;
  const ny = ux;
  const curveOffset = edge.from === 'arthur' && edge.to === 'antigravity' ? 0 : 22;

  const startX = src.x + ux * (src.rx * 0.42) + nx * (curveOffset * 0.35);
  const startY = src.y + uy * src.ry + ny * (curveOffset * 0.35);
  const endX = dst.x - ux * (dst.rx * 0.42) + nx * (curveOffset * 0.35);
  const endY = dst.y - uy * dst.ry + ny * (curveOffset * 0.35);

  const cx = (startX + endX) / 2 + nx * curveOffset * 1.45;
  const cy = (startY + endY) / 2 + ny * curveOffset * 1.45;

  const active = edge.total > 0;
  const strokeTone = actors[edge.from]?.[1] || '#84ddc4';
  const highlighted = !agentFilter || edge.from === agentFilter || edge.to === agentFilter;

  const path = svgEl('path', {
    d: `M ${startX.toFixed(1)} ${startY.toFixed(1)} Q ${cx.toFixed(1)} ${cy.toFixed(1)} ${endX.toFixed(1)} ${endY.toFixed(1)}`,
    fill: 'none',
    stroke: active ? strokeTone : '#334155',
    'stroke-width': active ? Math.min(4.2, 1.8 + Math.log2(edge.total + 1) * 0.8).toFixed(1) : '1.4',
    'stroke-dasharray': active ? 'none' : '5 5',
    'stroke-opacity': highlighted ? (active ? '0.88' : '0.45') : '0.18',
    'marker-end': active ? 'url(#arrow-active)' : 'url(#arrow-idle)',
  });
  svg.append(path);

  // Midpoint badge for quadratic Bezier (t=0.5)
  const mx = 0.25 * startX + 0.5 * cx + 0.25 * endX;
  const my = 0.25 * startY + 0.5 * cy + 0.25 * endY;
  const labelText = active ? `${edge.handoffs}h · ${edge.spool}s` : '0';

  const g = svgEl('g', { class: highlighted ? 'graph-edge-label' : 'graph-edge-label dimmed' });
  const rect = svgEl('rect', {
    x: (mx - 28).toFixed(1),
    y: (my - 10).toFixed(1),
    width: 56,
    height: 20,
    rx: 6,
    fill: '#0b121d',
    stroke: active ? strokeTone : '#273242',
    'stroke-width': '1',
  });
  const text = svgEl('text', {
    x: mx.toFixed(1),
    y: (my + 4).toFixed(1),
    'text-anchor': 'middle',
    fill: active ? '#edf2fa' : '#64748b',
    'font-size': '10',
  });
  text.textContent = labelText;
  g.append(rect, text);
  svg.append(g);
}

function drawNode(svg, node) {
  const pos = NODE_LAYOUT[node.id];
  if (!pos) return;
  const isSelected = agentFilter === node.id;
  const dimmed = agentFilter && !isSelected;

  const g = svgEl('g', {
    class: 'graph-node' + (isSelected ? ' selected' : '') + (dimmed ? ' dimmed' : ''),
    tabindex: '0',
    role: 'button',
    'aria-label': `${node.label}: ${node.role}. Clique para filtrar`,
  });

  const rect = svgEl('rect', {
    x: pos.x - pos.rx,
    y: pos.y - pos.ry,
    width: pos.rx * 2,
    height: pos.ry * 2,
    rx: 12,
    fill: '#121b28',
    stroke: node.tone,
    'stroke-width': isSelected || node.kind === 'primary' ? '2.4' : '1.4',
    'stroke-dasharray': node.status === 'rejoining' ? '5 3' : 'none',
  });

  const title = svgEl('text', {
    x: pos.x,
    y: pos.y - 3,
    'text-anchor': 'middle',
    fill: node.tone,
    'font-size': '13',
    'font-weight': '700',
  });
  title.textContent = node.label + (node.pending_spool > 0 ? ` (${node.pending_spool})` : '');

  const sub = svgEl('text', {
    x: pos.x,
    y: pos.y + 15,
    'text-anchor': 'middle',
    fill: '#a0adc0',
    'font-size': '10',
  });
  const tag = node.status === 'rejoining' ? 'REINTEGRANDO · ' : '';
  sub.textContent = tag + node.role.slice(0, 34);

  g.append(rect, title, sub);
  g.addEventListener('click', () => setAgentFilter(node.id));
  g.addEventListener('keydown', e => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      setAgentFilter(node.id);
    }
  });
  svg.append(g);
}

function renderTopology(data) {
  const svg = $('#channel-graph');
  svg.replaceChildren();

  const defs = svgEl('defs');
  for (const [id, fill] of [['arrow-active', '#84ddc4'], ['arrow-idle', '#475569']]) {
    const m = svgEl('marker', {
      id,
      viewBox: '0 0 10 10',
      refX: '8',
      refY: '5',
      markerWidth: '6',
      markerHeight: '6',
      orient: 'auto-start-reverse',
    });
    m.append(svgEl('path', { d: 'M 0 1 L 10 5 L 0 9 z', fill }));
    defs.append(m);
  }
  svg.append(defs);

  for (const edge of data.edges || []) {
    drawEdge(svg, edge);
  }
  for (const node of data.nodes || []) {
    drawNode(svg, node);
  }

  const cards = $('#agent-cards');
  cards.replaceChildren();
  for (const node of data.nodes || []) {
    const card = el('button', undefined, 'agent-card' + (agentFilter === node.id ? ' selected' : ''));
    card.type = 'button';
    card.style.setProperty('--actor', node.tone);
    const head = el('div', undefined, 'agent-card-head');
    head.append(
      el('strong', node.label, 'actor'),
      el('span', node.status === 'rejoining' ? 'REINTEGRANDO' : 'ATIVO', 'status-pill ' + node.status)
    );
    card.append(
      head,
      el('div', node.role, 'agent-role'),
      el('div', `Spool fila: ${node.pending_spool} · Env: ${node.sent_recent} · Rec: ${node.received_recent}`, 'agent-stats')
    );
    card.addEventListener('click', () => setAgentFilter(node.id));
    cards.append(card);
  }
}

function renderHandoffs(data) {
  const box = $('#handoff-feed');
  box.replaceChildren();
  const query = ($('#handoff-search').value || '').toLocaleLowerCase('pt-BR');
  const items = (data.handoffs || []).filter(h => {
    if (agentFilter && h.from_agent !== agentFilter && h.to_agent !== agentFilter) return false;
    if (!query) return true;
    return [h.subject, h.filename, h.from_raw, h.to_raw, h.action, h.status]
      .join(' ')
      .toLocaleLowerCase('pt-BR')
      .includes(query);
  });

  $('#handoff-count').textContent = `${items.length} mostrados (${data.total_handoffs || 0} no Inbox)`;
  if (!items.length) {
    box.append(el('p', 'Nenhum handoff encontrado para o filtro atual.', 'muted'));
    return;
  }

  for (const h of items) {
    const card = el('article', undefined, 'handoff-item' + (selectedHandoff === h.rel_path ? ' selected' : ''));
    const tone = actors[h.from_agent]?.[1] || '#84ddc4';
    card.style.setProperty('--actor', tone);
    const by = el('div', undefined, 'byline');
    const fromLabel = actors[h.from_agent]?.[0] || h.from_raw;
    const toLabel = actors[h.to_agent]?.[0] || h.to_raw;
    const aliasTag = (h.from_raw !== h.from_agent || h.to_raw !== h.to_agent) ? ` (${h.from_raw} → ${h.to_raw})` : '';
    by.append(
      el('span', `${fromLabel} ➔ ${toLabel}${aliasTag}`, 'actor'),
      el('span', h.action, 'badge'),
      el('span', time(h.timestamp), 'time')
    );
    const foot = el('div', undefined, 'handoff-foot');
    foot.append(el('span', h.filename, 'turn-id'));
    const btn = el('button', 'Ler Handoff →', 'detail-button');
    btn.addEventListener('click', () => openHandoff(h));
    foot.append(btn);
    card.append(by, el('p', h.subject, 'intent'), foot);
    box.append(card);
  }
}

function renderSpool(data) {
  const box = $('#spool-feed');
  box.replaceChildren();
  const spool = (data.recent_spool || []).filter(s => !agentFilter || s.from_agent === agentFilter || s.to_agent === agentFilter);
  const approvals = data.approvals || [];
  $('#spool-count').textContent = `${spool.length} envelopes · ${approvals.length} aprovações`;

  if (!spool.length) {
    box.append(el('p', 'Nenhum envelope recente no arquivo de spool (~/.inter-harness/spool/archive).', 'muted'));
  } else {
    for (const s of spool) {
      const card = el('article', undefined, 'spool-item');
      card.style.setProperty('--actor', actors[s.to_agent]?.[1] || '#84ddc4');
      const by = el('div', undefined, 'byline');
      by.append(
        el('span', `${actors[s.from_agent]?.[0] || s.from_agent} ➔ ${actors[s.to_agent]?.[0] || s.to_agent}`, 'actor'),
        el('span', s.action, 'badge'),
        el('span', `depth=${s.depth}${s.auto ? ' · auto' : ''}`, 'badge'),
        el('span', s.expired ? 'expirado' : 'ativo', 'time')
      );
      card.append(by, el('p', s.subject || s.id, 'intent'), el('div', `${s.id} · ${s.handoff || 'sem arquivo'}`, 'turn-id'));
      box.append(card);
    }
  }

  if (approvals.length) {
    const hdr = el('div', 'Aprovações SHA-256 recentes', 'eyebrow approval-eyebrow');
    box.append(hdr);
    for (const ap of approvals.slice(0, 5)) {
      const row = el('div', `✅ ${ap.id} · ${ap.approved_by} (${time(ap.approved_at)})`, 'turn-id');
      box.append(row);
    }
  }
}

function renderBridge() {
  if (!bridgeData) return;
  const totalPending = Object.values(bridgeData.spool_queues || {}).reduce((a, b) => a + b, 0);
  $('#handoff-summary').textContent = `${bridgeData.total_handoffs || 0} handoffs no Vault · ${totalPending} pendentes no spool`;
  renderTopology(bridgeData);
  renderHandoffs(bridgeData);
  renderSpool(bridgeData);
}

async function openHandoff(h) {
  selected = null;
  selectedHandoff = h.rel_path;
  tree();
  feed();
  renderHandoffs(bridgeData || {});
  const id = ++requestId;
  $('#inspector').hidden = false;
  document.body.classList.add('inspecting');
  $('#tabs').hidden = true;
  $('#inspect-title').textContent = `${h.filename} · ${actors[h.from_agent]?.[0] || h.from_raw} ➔ ${actors[h.to_agent]?.[0] || h.to_raw}`;
  const content = $('#content');
  content.replaceChildren(el('p', 'Carregando handoff…', 'muted'));
  $('#inspector').focus({ preventScroll: true });
  try {
    const text = await (await get('/api/handoffs/' + encodeURIComponent(h.rel_path))).text();
    if (id !== requestId) return;
    content.replaceChildren(markdown(text));
  } catch (err) {
    if (id === requestId) content.replaceChildren(el('p', err.message));
  }
}

function tree() {
  const root = $('#tree');
  root.replaceChildren();
  const map = new Map(events.map(e => [e.turn_id, e]));
  for (const e of events) {
    let depth = 0, p = e, seen = new Set();
    while (map.has(p.parent_turn_id) && !seen.has(p.parent_turn_id)) {
      seen.add(p.parent_turn_id);
      p = map.get(p.parent_turn_id);
      depth++;
    }
    const b = el('button', `${String(events.indexOf(e) + 1).padStart(2, '0')} · ${labels[e.signal] || e.signal}`);
    b.style.setProperty('--indent', Math.min(depth, 5) * 12 + 'px');
    b.style.setProperty('--tone', tones[e.status] || '#607089');
    b.append(el('span', actors[e.sender]?.[0] || e.sender, 'tree-agent'));
    b.title = e.intent;
    b.classList.toggle('selected', selected === e.turn_id);
    b.addEventListener('click', () => select(e.turn_id));
    root.append(b);
  }
}

function feed() {
  const box = $('#feed');
  box.replaceChildren();
  const query = $('#search').value.toLocaleLowerCase('pt-BR');
  const signal = $('#signal-filter').value;
  const shown = events.filter(e =>
    (!selected || e.turn_id === selected) &&
    (!signal || e.signal === signal) &&
    (!agentFilter || canonicalAgent(e.sender) === agentFilter || canonicalAgent(e.target) === agentFilter) &&
    (!query || [e.intent, e.sender, actors[e.sender]?.[0], e.turn_id].join(' ').toLocaleLowerCase('pt-BR').includes(query))
  );
  $('#count').textContent = `${shown.length} de ${events.length} turnos`;
  if (!shown.length) {
    box.append(el('p', 'Nenhum turno registrado nesta sala.', 'muted'));
    return;
  }
  for (const e of shown) {
    const a = actors[e.sender] || [e.sender, '#cbd5e1'];
    const card = el('article');
    card.style.setProperty('--actor', a[1]);
    card.style.setProperty('--tone', tones[e.status] || '#9aaac0');
    const by = el('div', undefined, 'byline');
    by.append(
      el('span', a[0], 'actor'),
      el('span', labels[e.signal] || e.signal, 'badge'),
      el('span', !e.is_current && e.status === 'in_progress' ? 'Registro histórico' : (labels[e.status] || e.status), 'status'),
      el('span', time(e.timestamp), 'time')
    );
    card.append(
      by,
      el('p', e.intent, 'intent'),
      el('div', `Etapa ${String(events.indexOf(e) + 1).padStart(2, '0')} · ${e.target === 'auto' ? 'Próximo agente a definir' : (actors[e.target]?.[0] || e.target)}`, 'turn-id')
    );
    const b = el('button', 'Ver detalhes →', 'detail-button');
    b.addEventListener('click', () => select(e.turn_id));
    card.append(b);
    if (e.is_current && e.status === 'in_progress') card.classList.add('running');
    box.append(card);
  }
}

function select(id) {
  selected = id;
  selectedHandoff = null;
  $('#tabs').hidden = false;
  tree();
  feed();
  renderHandoffs(bridgeData || {});
  $('#inspector').hidden = false;
  document.body.classList.add('inspecting');
  $('#inspect-title').textContent = 'Etapa ' + String(events.findIndex(e => e.turn_id === id) + 1).padStart(2, '0') + ' · ' + (actors[events.find(e => e.turn_id === id)?.sender]?.[0] || 'Agente');
  $('#inspector').focus({ preventScroll: true });
  inspect();
}

// Conservative Markdown subset: DOM construction only, raw HTML stays visible text.
function inline(n, text) {
  const pattern = /(\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\))/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    n.append(document.createTextNode(text.slice(last, match.index)));
    if (match[2]) n.append(el('strong', match[2]));
    else if (match[3]) n.append(el('code', match[3]));
    else {
      const a = el('a', match[4]);
      a.href = match[5];
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      n.append(a);
    }
    last = match.index + match[0].length;
  }
  n.append(document.createTextNode(text.slice(last)));
}

function markdown(text) {
  const out = document.createDocumentFragment();
  let code = null, list = null;
  for (const line of text.split('\n')) {
    if (line.startsWith('```')) {
      if (code) {
        out.append(el('pre', code.join('\n')));
        code = null;
      } else {
        code = [];
      }
      continue;
    }
    if (code) {
      code.push(line);
      continue;
    }
    const h = line.match(/^(#{1,3})\s+(.*)/);
    const li = line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)/);
    if (li) {
      if (!list) {
        list = el('ul');
        out.append(list);
      }
      const item = el('li');
      inline(item, li[1]);
      list.append(item);
      continue;
    }
    list = null;
    if (!line.trim()) continue;
    const n = el(h ? 'h' + h[1].length : line.startsWith('>') ? 'blockquote' : 'p');
    inline(n, h ? h[2] : line.replace(/^>\s?/, ''));
    out.append(n);
  }
  if (code) out.append(el('pre', code.join('\n')));
  return out;
}

async function artifact(name) {
  return (await get('/api/artifacts/' + encodeURIComponent(name))).text();
}

async function inspect() {
  const id = ++requestId;
  const e = events.find(x => x.turn_id === selected);
  if (!e) return;
  for (const b of $('#tabs').children) b.setAttribute('aria-selected', b.dataset.tab === tab ? 'true' : 'false');
  const content = $('#content');
  content.replaceChildren(el('p', 'Carregando…', 'muted'));
  try {
    let value, rich = false;
    if (tab === 'report') {
      const ref = e.report_ref || e.payload_ref;
      const marker = ref?.replaceAll('\\', '/');
      value = marker?.startsWith('.chat-room/artifacts/') ? await artifact(marker.slice('.chat-room/artifacts/'.length)) : 'Este turno ainda não tem relatório. Consulte a proveniência e o envelope enviado.';
      rich = true;
    } else if (tab === 'envelope' || tab === 'raw') {
      const name = e.artifact_files?.[tab];
      value = name ? await artifact(name) : 'Não registrado neste turno legado ou ainda não executado.';
    } else if (tab === 'verification') {
      value = JSON.stringify(e.verification, null, 2) + '\n\n' + (e.verification_output || 'Sem saída de verificação registrada.');
    } else if (tab === 'jev') {
      value = JSON.stringify(e.jev_routing_meta, null, 2);
    } else {
      value = JSON.stringify({
        root_turn_id: e.root_turn_id,
        parent_turn_id: e.parent_turn_id,
        phase: e.phase,
        task_ref: e.task_ref,
        task_sha256: e.task_sha256,
        report_ref: e.report_ref,
        report_sha256: e.report_sha256,
        history: e.history,
      }, null, 2);
    }
    if (id !== requestId) return;
    content.replaceChildren(rich ? markdown(value) : el('pre', value));
  } catch (err) {
    if (id === requestId) content.replaceChildren(el('p', err.message));
  }
}

async function refresh() {
  if (busy) return;
  busy = true;
  try {
    const [state, data, usage, bridge] = await Promise.all([
      get('/api/state').then(r => r.json()),
      get('/api/events').then(r => r.json()),
      get('/api/usage').then(r => r.json()),
      get('/api/bridge').then(r => r.json()),
    ]);
    renderUsage(usage);
    const bridgeSnap = JSON.stringify(bridge);
    if (bridgeSnap !== lastBridgeSnapshot) {
      bridgeData = bridge;
      lastBridgeSnapshot = bridgeSnap;
      renderBridge();
    }
    $('#epic').textContent = state.epic_intent;
    $('#status').textContent = labels[state.status] || state.status;
    $('#budget').textContent = state.room_absent ? 'Sem sala ativa' : `${state.turn_count} / ${state.max_turns}`;
    $('#active').textContent = state.status === 'in_progress' ? (actors[state.active_target]?.[0] || state.active_target) : 'Nenhuma';
    $('#lock').textContent = state.lock ? 'Em uso' : 'Livre';
    $('#room').textContent = 'SALA ' + state.room_id;
    $('#updated').textContent = state.updated_at ? 'Atualizado ' + time(state.updated_at) : 'Canal Único ativo';
    const snapshot = JSON.stringify(data);
    if (snapshot !== lastSnapshot) {
      events = data;
      lastSnapshot = snapshot;
      tree();
      feed();
      if (selected) inspect();
    }
    $('#error').hidden = true;
  } catch (err) {
    $('#error').textContent = err.message;
    $('#error').hidden = false;
  } finally {
    busy = false;
  }
}

function renderUsage(data) {
  const container = $('#usage-cards');
  const signature = JSON.stringify(data);
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  container.replaceChildren();
  for (const provider of data.providers) {
    const card = el('div', undefined, 'usage-card');
    card.style.setProperty('--actor', actors[provider.provider]?.[1] || '#aab');
    const heading = el('div', undefined, 'usage-heading');
    heading.append(el('span', provider.name, 'actor'), el('span', provider.latest ? 'Informado pelo CLI' : 'Sem telemetria', 'usage-source'));
    card.append(heading);
    const latest = provider.latest;
    card.append(
      el('strong', latest ? number(latest.total_tokens) : '—', 'usage-value'),
      el('span', latest ? 'tokens · último retorno' : 'Tokens não informados', 'usage-caption')
    );
    if (latest) {
      const breakdown = el('div', undefined, 'usage-breakdown');
      breakdown.append(
        el('span', 'Entrada ' + number(latest.total_input_tokens)),
        el('span', 'Saída ' + number(latest.output_tokens)),
        el('span', 'Cache lido ' + number(latest.cached_input_tokens))
      );
      card.append(breakdown);
      card.append(el('p', 'Registrado em ' + time(latest.timestamp), 'muted'));
      if (latest.estimated_cost_usd !== null) card.append(el('p', 'Estimativa do CLI: US$ ' + latest.estimated_cost_usd.toFixed(4), 'muted'));
      const details = el('details');
      details.append(el('summary', 'Fonte e histórico'));
      details.append(el('p', latest.note, 'muted'));
      for (const sample of provider.samples) {
        details.append(el('p', `${time(sample.timestamp)} · ${number(sample.total_tokens)} tokens · ${sample.source}`, 'usage-history'));
      }
      card.append(details);
    } else {
      card.append(el('p', provider.latest_attempt ? 'O retorno disponível não inclui contagem de tokens.' : 'Ainda não há uma resposta com métricas nesta sala.', 'muted'));
    }
    const quota = el('div', undefined, 'quota-line');
    quota.append(el('span', 'Cota da conta: não conectada'));
    const link = el('a', 'Sobre uso e cotas ↗');
    link.href = provider.docs_url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    quota.append(link);
    card.append(quota);
    container.append(card);
  }
}

$('#search').addEventListener('input', feed);
$('#signal-filter').addEventListener('change', feed);
$('#handoff-search').addEventListener('input', () => renderHandoffs(bridgeData || {}));
$('#clear-agent-filter').addEventListener('click', () => {
  agentFilter = null;
  $('#agent-filter-status').hidden = true;
  $('#clear-agent-filter').hidden = true;
  renderBridge();
  feed();
});
$('#refresh').addEventListener('click', refresh);
$('#clear').addEventListener('click', () => {
  selected = null;
  selectedHandoff = null;
  $('#search').value = '';
  $('#signal-filter').value = '';
  tree();
  feed();
  renderHandoffs(bridgeData || {});
  $('#inspector').hidden = true;
  document.body.classList.remove('inspecting');
  requestId++;
});
$('#close').addEventListener('click', () => {
  selectedHandoff = null;
  $('#inspector').hidden = true;
  document.body.classList.remove('inspecting');
  renderHandoffs(bridgeData || {});
  requestId++;
});
for (const b of $('#tabs').children) {
  b.addEventListener('click', () => {
    tab = b.dataset.tab;
    inspect();
  });
}
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') $('#close').click();
});
setInterval(() => {
  if ($('#auto').checked) refresh();
}, 3000);
refresh();
