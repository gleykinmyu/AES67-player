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
  const style = `<style>
  #matrix{grid-column:1/-1;min-width:0;--row:clamp(156px,24vw,296px)}
  #matrix .mx-mode{display:flex;gap:4px;background:#0b1219;padding:4px;border-radius:10px}
  #matrix button{border:none;padding:7px 12px;border-radius:7px;font-size:13px}
  #matrix button[aria-pressed=true]{background:#193837;color:var(--a)}
  #matrix .mx-scroll{overflow:auto;max-height:68vh;overscroll-behavior:contain;scrollbar-color:#567083 #101821}
  #matrix table{border-collapse:separate;border-spacing:0;width:max-content;min-width:100%;font-size:12px}
  #matrix :is(th,td){padding:0;border:0;border-bottom:1px solid var(--line);border-right:1px solid var(--line);height:36px;text-align:center;font-size:12px}
  #matrix th{position:sticky;z-index:1;background:#131f2a;color:#c0cfd9}
  #matrix thead th{top:0;z-index:2;background:#162430}
  #matrix thead tr+tr th{top:36px;background:#101a24}
  #matrix tr>:first-child{left:0;text-align:left;padding:0 12px;width:var(--row);min-width:var(--row);max-width:var(--row);text-overflow:ellipsis;overflow:hidden}
  #matrix thead tr>:first-child{z-index:3;background:#192b36}
  #matrix .mx-head{position:sticky;left:var(--row);display:block;width:0;min-width:min(100%,calc(94vw - var(--row) - 12px));overflow:hidden;text-overflow:ellipsis;padding:0 7px;font-weight:600}
  #matrix .mx-ch{width:68px;min-width:68px;height:118px;vertical-align:bottom;padding-bottom:7px}
  #matrix .mx-ch span{writing-mode:vertical-rl;transform:rotate(180deg);overflow:hidden;white-space:nowrap;text-overflow:ellipsis;max-height:82px;display:inline-block}
  #matrix .mx-ch b{display:block;font:600 12px Consolas,monospace;color:#eef4fa}
  #matrix .mx-rx{height:49px;color:#eff6fc}
  #matrix .mx-rx small{display:block;font-size:11px;text-overflow:ellipsis;overflow:hidden}
  #matrix .mx-rx b{font:500 12px Consolas,monospace;color:var(--a)}
  #matrix td{color:#304251;cursor:help;font-size:17px}
  #matrix td.mx-on{color:var(--a);background:#123738}
  #matrix td.mx-sap{color:var(--b);background:#1f304a}
  #matrix td.mx-warn{color:var(--warn);background:#3e3125}
  #matrix tr:hover th.mx-rx,#matrix td:hover{background:#254052}
  #matrix .mx-legend{display:flex;gap:8px 18px;flex-wrap:wrap;padding:12px 18px;font-size:12px;color:var(--muted)}
  #matrix .mx-info{padding:0 18px 12px;overflow-wrap:anywhere;font-size:13px}
  #matrix .mx-muted{color:var(--muted)}
  @media(max-width:600px){#matrix .mx-ch{width:45px;min-width:45px}#matrix tr>:first-child{padding:0 7px}}
  </style>`;

  function prepare(s) {
    const groups = [], rows = [], used = new Set();
    for (const d of list(s.devices)) {
      if (d.stale) continue;
      const cols = list(d.tx_channels).map(c => ({
        key:txKey(d.device,c.number), number:c.number, title:label(c), offline:d.online === false
      }));
      if (cols.length) groups.push({name:name(d), cols, type:'Dante'});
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
        rows.push({device:name(d), c, key, status, warning, flow:slot?.flow, assigned:!!input});
      }
    }
    for (const a of list(s.sessions)) {
      const cols = Array.from({length:a.channel_count || 0}, (_, i) =>
        ({key:sapKey(a.sap,i+1), number:i+1, title:'Канал ' + (i+1)}));
      groups.push({name:a.name || 'AES67 №'+a.sap, type:'AES67', cols});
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
    const cols = groups.flatMap(g => g.cols.map(c => ({...c, type:g.type, full:
      g.name+' · '+(g.type==='AES67'?'AES67 ':'TX ')+c.number+(c.title?' · '+c.title:'')})));
    const keys = new Set(cols.map(c=>c.key));
    const headers = groups.map(g => '<th scope="colgroup" colspan="'+g.cols.length+'" title="'+esc(g.name)+' · '+g.type+'"><span class="mx-head '+(g.type==='AES67'?'blue':'ok')+'">'+esc(g.name)+' · '+g.type+'</span></th>').join('');
    const channels = cols.map(c => '<th scope="col" class="mx-ch" title="'+esc(c.full)+'"><span>'+esc(c.title || 'TX')+'</span><b>'+esc(c.number)+'</b></th>').join('');
    const body = rows.map(r => {
      const missing = r.assigned && !keys.has(r.key);
      const source = missing ? [r.c.tx_device_name,r.c.tx_channel_name].filter(Boolean).join(' · ') : '';
      const detail = r.device+' · '+r.status+(missing?' · Не подтверждён':'')+(source?' · '+source:'')+(r.flow?' · Поток '+r.flow:'');
      const full = 'RX '+r.c.number+' · '+(r.c.name || 'Без имени')+' · '+detail;
      const head = '<th scope="row" class="mx-rx" title="'+esc(full)+'"><b>RX '+esc(r.c.number)+'</b> '+esc(r.c.name)+'<small class="'+(r.warning || missing?'warn':'')+'">'+esc(detail)+'</small></th>';
      const cells = cols.map(c => {
        if (r.key !== c.key) return '<td>·</td>';
        if (r.warning || c.offline) return '<td class="mx-warn">!</td>';
        return '<td class="'+(c.type==='AES67'?'mx-sap':'mx-on')+'">✓</td>';
      }).join('');
      return '<tr>'+head+(cells || '<td class="mx-muted">—</td>')+'</tr>';
    }).join('');
    const count = cols.length+' TX · '+rows.length+' RX';
    const table = '<div class="mx-scroll" id="mx-surface" tabindex="0" aria-label="Матрица маршрутов"><table><thead><tr><th>Передатчики →</th>'+(headers || '<th>Нет источников</th>')+'</tr><tr><th>Приёмники ↓<br><small>'+count+'</small></th>'+(channels || '<th>—</th>')+'</tr></thead><tbody>'+body+'</tbody></table></div>';
    const stale = list(s.devices).filter(d => d.stale).length;
    return '<section class="full" id="matrix">'+style+
      '<div class="title"><h2>Матрица маршрутов</h2><div class="mx-mode"><button id="mx-active" aria-pressed="'+!all+'">С назначениями</button><button id="mx-all" aria-pressed="'+all+'">Все каналы</button></div></div>'+
      (rows.length ? table : '<div class="empty">'+(all?'Нет приёмных каналов':'Нет назначений. Выберите «Все каналы».')+'</div>')+
      '<div class="mx-legend"><span class="ok">✓ Dante</span><span class="blue">✓ AES67</span><span class="warn">! Требует проверки</span><span>· Нет назначения</span><span>Только чтение</span>'+(stale?'<span class="warn">Исключены устаревшие узлы: '+stale+'</span>':'')+'</div>'+
      '<div class="mx-info">Наведите указатель или коснитесь ячейки для просмотра маршрута</div></section>';
  };

  window.restoreMatrix = () => {
    const root = document.querySelector('#matrix');
    if (!root) return;
    const pane = root.querySelector('.mx-scroll');
    if (pane) pane.scrollTo(...scroll);
    if (focus) document.getElementById(focus)?.focus({preventScroll:true});
    root.querySelector('.mx-mode').onclick = e => {
      if (e.target.tagName !== 'BUTTON') return;
      all = e.target.id === 'mx-all';
      const html = window.routingMatrix(latest);
      scroll = [0,0];
      root.outerHTML = html;
      window.restoreMatrix();
    };
    const inspect = e => {
      const cell = e.target.closest('td');
      if (!cell) return;
      const source = root.querySelectorAll('.mx-ch')[cell.cellIndex-1]?.title;
      const target = cell.parentElement.cells[0].title;
      root.querySelector('.mx-info').textContent = (source ? source+' → ' : '')+target+(cell.textContent==='·'?' · Нет назначения':'');
    };
    root.onpointerover = root.onclick = inspect;
  };
})();
