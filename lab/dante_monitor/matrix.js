(() => {
  'use strict';
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
  const list = v => Array.isArray(v) ? v : [];
  const name = d => d.name || 'Dante ' + d.device;
  const label = c => [...new Set([c.friendly_name, c.name].filter(Boolean))].join(' / ');
  const txKey = (d, c) => 't' + d + '/' + c;
  const sapKey = (s, c) => 's' + s + '/' + c;
  const statuses = {0:'Нет подписки', 9:'DYNAMIC', 10:'STATIC', 14:'MANUAL'};
  let all = false, latest, focus, scroll = [0, 0];
  const expanded = new Map();
  let pointer;
  function toggle(id, title, open) {
    const action = open ? 'Свернуть' : 'Развернуть';
    return '<button class="mx-toggle" id="mx-'+esc(id)+'" aria-expanded="'+open+'" title="'+action+' · '+esc(title)+'" aria-label="'+esc(action+' '+title)+'">'+
      (open?'−':'+')+'<span> '+esc(title)+'</span></button>';
  }
  const style = `<style>
  #matrix{grid-column:1/-1;min-width:0;--row:clamp(144px,19vw,218px);--cell:32px;--names:104px}
  #matrix .mx-mode{display:flex;gap:4px;background:#0b1219;padding:4px;border-radius:10px}
  #matrix button{border:none;padding:7px 12px;border-radius:7px;font-size:13px}
  #matrix button[aria-pressed=true]{background:#193837;color:var(--a)}
  #matrix .mx-scroll{overflow:auto;max-height:72vh;overscroll-behavior:contain;scrollbar-color:#567083 #101821}
  #matrix table{border-collapse:separate;border-spacing:0;table-layout:fixed;width:calc(var(--row) + var(--n)*var(--cell));font-size:12px}
  #matrix :is(th,td){padding:0;border:0;border-bottom:1px solid var(--line);border-right:1px solid var(--line);height:var(--cell);line-height:16px;overflow:hidden;text-align:center;font-size:12px}
  #matrix th{position:sticky;z-index:1;background:#131f2a;color:#c0cfd9}
  #matrix thead th{top:0;z-index:2;background:#162430}
  #matrix thead tr+tr th{top:var(--cell);background:#101a24}
  #matrix tr>:first-child{left:0;text-align:left;padding:0 6px;width:var(--row);min-width:var(--row);max-width:var(--row);text-overflow:ellipsis;overflow:hidden}
  #matrix thead tr>:first-child{z-index:3;background:#192b36}
  #matrix .mx-head{position:sticky;left:var(--row);display:block;width:0;min-width:min(100%,calc(94vw - var(--row) - 12px));overflow:hidden;text-overflow:ellipsis;font-weight:600}
  #matrix .mx-ch{height:var(--names);vertical-align:bottom;padding-bottom:3px}
  #matrix .mx-ch span{writing-mode:vertical-rl;transform:rotate(180deg);overflow:hidden;white-space:nowrap;text-overflow:ellipsis;height:80px;display:block;margin:auto;text-align:left;font-size:12px}
  #matrix .mx-ch b{display:block;font:600 12px/16px Consolas,monospace;color:#eef4fa}
  #matrix .mx-rx{font-size:13px;color:#eff6fc}
  #matrix .mx-rx small{margin-left:6px;font-size:12px}
  #matrix .mx-rx:has(.warn) b{color:var(--warn)}
  #matrix .mx-rx b{font:500 12px Consolas,monospace;color:var(--a)}
  #matrix td{color:#304251;cursor:help;font-size:17px}
  #matrix td.mx-on{color:var(--a);background:#123738}
  #matrix td.mx-sap{color:var(--b);background:#1f304a}
  #matrix td.mx-warn{color:var(--warn);background:#3e3125}
  #matrix .mx-toggle{color:inherit;text-align:left;display:block;width:100%;overflow:hidden;text-overflow:ellipsis;padding:0 4px;height:calc(var(--cell) - 1px);font-size:12px;white-space:nowrap}
  #matrix .mx-toggle:hover{background:#294250}
  #matrix .mx-group th{background:#1b3040;color:var(--a)}
  #matrix .mx-group:has([aria-expanded=true]) th{top:calc(var(--cell) + var(--names));z-index:2}
  #matrix .mx-group td{background:#14232f}
  #matrix .mx-summary{background:#203347}
  #matrix .mx-single .mx-toggle{text-align:center;font-size:16px}
  #matrix .mx-single .mx-toggle span{display:none}
  #matrix td.mx-total{font:600 12px/16px Consolas,monospace}
  #matrix tr.mx-row>*,#matrix .mx-col{box-shadow:inset 0 0 0 200px #79caff26;color:#daeefa}
  #matrix tr.mx-row>.mx-col{box-shadow:inset 0 0 0 2px #92e7ff,inset 0 0 0 200px #79caff38}
  #matrix .mx-mode{flex-wrap:wrap}
  #matrix .mx-legend{display:flex;gap:8px 18px;flex-wrap:wrap;padding:12px 18px;font-size:12px;color:var(--muted)}
  #matrix .mx-info{padding:0 18px 12px;overflow-wrap:anywhere;font-size:13px}
  #matrix .mx-muted{color:var(--muted)}

  </style>`;

  function prepare(s) {
    const groups = [], rows = [], used = new Set();
    for (const d of list(s.devices)) {
      if (d.stale) continue;
      const cols = list(d.tx_channels).map(c => ({
        key:txKey(d.device,c.number), number:c.number, title:label(c), offline:d.online === false
      }));
      if (cols.length) groups.push({id:'tx-'+d.device,name:name(d), cols, type:'Dante'});
      const inputs = new Map(list(d.subscriptions).map(([rx,code,src]) => [rx,{code,src}]));
      const issues = new Map(list(d.subscription_issues).map(([rx, severity, status]) => [rx,status || severity]));
      const slots = new Map();
      for (const flow of list(d.flows)) {
        list(flow.slots).forEach((group,i) => list(group).forEach(rx =>
          slots.set(rx, {flow:flow.flow, key:Number.isFinite(flow.sap) ? sapKey(flow.sap,i+1) : null})));
      }
      for (const c of list(d.rx_channels)) {
        const input = inputs.get(c.number);
        const slot = slots.get(c.number);
        const key = input?.src ? txKey(...input.src) : slot?.key;
        if (key) used.add(key);
        const problem = issues.get(c.number);
        if (!all && !input && !key && !problem) continue;
        const status = problem || (input ? statuses[input.code] || 'Код ' + input.code : key ? 'Нет статуса' : 'Свободен');
        const warning = !!problem || (!!input && ![9,10,14].includes(input.code)) || (!!key && !input) || d.online === false;
        rows.push({id:'rx-'+d.device, device:name(d), c, key, status, warning, flow:slot?.flow, assigned:!!input});
      }
    }
    for (const a of list(s.sessions)) {
      const cols = Array.from({length:a.channel_count || 0}, (_, i) =>
        ({key:sapKey(a.sap,i+1), number:i+1, title:'Канал ' + (i+1)}));
      groups.push({id:'sap-'+a.sap,name:a.name || 'AES67 №'+a.sap, type:'AES67', cols});
    }
    if (!all) for (const g of groups) g.cols = g.cols.filter(c => used.has(c.key));
    return {groups:groups.filter(g => g.cols.length), rows};
  }

  window.routingMatrix = s => {
    latest = s;
    const old = document.querySelector('#matrix .mx-scroll');
    if (old) scroll = [old.scrollLeft,old.scrollTop];
    focus = document.activeElement?.closest('#matrix') ? document.activeElement.id : null;
    const {groups, rows} = prepare(s);
    const receivers = new Map();
    for (const r of rows) {
      if (!receivers.has(r.id)) receivers.set(r.id, []);
      receivers.get(r.id).push(r);
    }
    const cols = [], sources = new Map();
    const headers = groups.map(g => {
      const open = expanded.get(g.id) ?? g.cols.length <= 16;
      const title = g.name+' · '+g.type;
      for (const c of g.cols) sources.set(c.key, c);
      if (open) {
        for (const c of g.cols) cols.push({...c, type:g.type, full:
          g.name+' · '+(g.type==='AES67'?'AES67 ':'TX ')+c.number+(c.title?' · '+c.title:'')});
      } else {
        cols.push({keys:new Set(g.cols.map(c=>c.key)), type:g.type, full:title,
          title:g.name, number:g.cols.length});
      }
      return '<th scope="colgroup" colspan="'+(open?g.cols.length:1)+'"><div class="mx-head '+(!open || g.cols.length===1?'mx-single ':'')+(g.type==='AES67'?'blue':'ok')+'">'+toggle(g.id,title,open)+'</div></th>';
    }).join('');
    const channels = cols.map(c => '<th scope="col" class="mx-ch'+(c.keys?' mx-summary':'')+'" title="'+esc(c.full)+'"><span>'+esc(c.title || 'TX')+'</span><b>'+esc(c.number)+'</b></th>').join('');
    const unresolved = r => r.assigned && !sources.has(r.key);
    function line(head, entries, summary) {
      const cells = cols.map(c => {
        const hits = entries.filter(r => c.keys ? c.keys.has(r.key) : r.key === c.key);
        if (!hits.length) return '<td>·</td>';
        const bad = hits.some(r => r.warning || sources.get(r.key)?.offline);
        const count = summary || c.keys ? String(hits.length) : '';
        return '<td class="'+(bad?'mx-warn':c.type==='AES67'?'mx-sap':'mx-on')+(count?' mx-total':'')+'">'+(bad?'!':'✓')+count+'</td>';
      }).join('');
      return '<tr'+(summary?' class="mx-group"':'')+'>'+head+(cells || '<td class="mx-muted">—</td>')+'</tr>';
    }
    const body = [...receivers].map(([id, entries]) => {
      const open = expanded.get(id) ?? entries.length <= 16;
      const title = entries[0].device+' · '+entries.length+' RX';
      const warning = entries.some(r => r.warning || unresolved(r));
      const head = '<th scope="row" title="'+esc(title)+'">'+toggle(id,(warning?'⚠ ':'')+title,open)+'</th>';
      if (!open) return line(head,entries,true);
      const banner = '<tr class="mx-group">'+head+'<td colspan="'+(cols.length||1)+'"></td></tr>';
      return banner+entries.map(r => {
        const missing = unresolved(r);
        const source = missing ? [r.c.tx_device_name,r.c.tx_channel_name].filter(Boolean).join(' · ') : '';
        const detail = r.device+' · '+r.status+(missing?' · Не подтверждён':'')+(source?' · '+source:'')+(r.flow?' · Поток '+r.flow:'');
        const full = 'RX '+r.c.number+' · '+(r.c.name || 'Без имени')+' · '+detail;
        return line('<th scope="row" class="mx-rx" title="'+esc(full)+'"><b>RX '+esc(r.c.number)+'</b> '+esc(r.c.name)+'<small class="'+(r.warning || missing?'warn':'')+'">'+esc(r.status)+'</small></th>',[r],false);
      }).join('');
    }).join('');
    const count = sources.size+' TX · '+rows.length+' RX';
    const table = '<div class="mx-scroll" id="mx-surface" tabindex="0" aria-label="Матрица маршрутов"><table style="--n:'+(cols.length||1)+'"><colgroup><col style="width:var(--row)"><col span="'+(cols.length||1)+'" style="width:var(--cell)"></colgroup><thead><tr><th>Передатчики →</th>'+(headers || '<th>Нет источников</th>')+'</tr><tr><th>Приёмники ↓<br><small>'+count+'</small></th>'+(channels || '<th>—</th>')+'</tr></thead><tbody>'+body+'</tbody></table></div>';
    const stale = list(s.devices).filter(d => d.stale).length;
    return '<section class="full" id="matrix">'+style+
      '<div class="title"><h2>Матрица маршрутов</h2><div class="mx-mode"><button id="mx-collapse">Свернуть все</button><button id="mx-expand">Развернуть все</button></div><div class="mx-mode"><button id="mx-active" aria-pressed="'+!all+'">С назначениями</button><button id="mx-all" aria-pressed="'+all+'">Все каналы</button></div></div>'+
      (rows.length ? table : '<div class="empty">'+(all?'Нет приёмных каналов':'Нет назначений. Выберите «Все каналы».')+'</div>')+
      '<div class="mx-legend"><span class="ok">✓ Dante</span><span class="blue">✓ AES67</span><span class="warn">! Требует проверки</span><span>· Нет назначения</span><span>Число рядом со знаком — количество назначений</span><span>Только чтение</span>'+(stale?'<span class="warn">Исключены устаревшие узлы: '+stale+'</span>':'')+'</div>'+
      '<div class="mx-info">Наведите указатель или коснитесь ячейки для просмотра маршрута</div></section>';
  };

  window.restoreMatrix = () => {
    const root = document.querySelector('#matrix');
    if (!root) return;
    const pane = root.querySelector('.mx-scroll');
    if (pane) pane.scrollTo(...scroll);
    if (focus) document.getElementById(focus)?.focus({preventScroll:true});
    const info = root.querySelector('.mx-info'), hint = info.textContent;
    const headers = root.querySelectorAll('.mx-ch');
    let current, column = [];
    function inspect(target) {
      let cell = target?.closest('td,th');
      if (!cell || !pane?.contains(cell) || cell.colSpan > 1 || cell.closest('thead tr:first-child')) cell = null;
      if (current === cell) return;
      current?.parentElement.classList.remove('mx-row');
      column.forEach(el => el.classList.remove('mx-col'));
      current = cell;
      column = [];
      info.textContent = hint;
      if (!cell) return;
      const row = cell.parentElement, index = cell.cellIndex;
      if (row.closest('tbody')) row.classList.add('mx-row');
      if (index) {
        column = [headers[index-1], ...Array.from(pane.querySelectorAll('tbody tr'), tr => tr.cells[index])]
          .filter(el => el && el.colSpan === 1);
        column.forEach(el => el.classList.add('mx-col'));
      }
      if (cell.tagName === 'TD') {
        const source = headers[index-1]?.title;
        info.textContent = (source ? source+' → ' : '')+row.cells[0].title+
          (cell.textContent==='·'?' · Нет назначения':' · '+cell.textContent);
      }
    }
    root.onpointermove = e => {
      pointer = [e.clientX,e.clientY];
      inspect(e.target);
    };
    root.onpointerleave = () => { pointer = null; inspect(null); };
    if (pointer) inspect(document.elementFromPoint(...pointer));
    if (pane) pane.onscroll = () => { if (pointer) inspect(document.elementFromPoint(...pointer)); };
    root.onclick = e => {
      const button = e.target.closest('button');
      if (!button) return inspect(e.target);
      const mode = button.id === 'mx-all' || button.id === 'mx-active';
      if (mode) all = button.id === 'mx-all';
      else if (button.classList.contains('mx-toggle')) {
        expanded.set(button.id.slice(3),button.getAttribute('aria-expanded') !== 'true');
      } else {
        root.querySelectorAll('.mx-toggle').forEach(b => expanded.set(b.id.slice(3),button.id==='mx-expand'));
      }
      const html = window.routingMatrix(latest);
      if (mode || button.id==='mx-collapse') scroll = [0,0];
      root.outerHTML = html;
      window.restoreMatrix();
    };
  };
})();
