import {deck,clock,statusName,icon} from './deck.js?v=4'
let messageFloor=1,subpage=''
const expanded=new Set()
const $=s=>document.querySelector(s), body=$('#body'), dialog=$('dialog')
let sceneFloor=1,messageScene='',showUnused=false
let csrf,doc,saved,active,version,revision,screen='Обзор',show,files=[],state={},ws,timer,connected=false
const esc=x=>String(x??'').replace(/[&<>"']/g,s=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s]))
const pages=['Обзор','Сцены','Сообщения','Матрица','Файлы','Проекты','Аудио','MQTT','Диагностика','Система']
const errors={ANALYSIS_REQUIRED:'Анализ файла ещё не завершён. Дождитесь длительности в разделе «Файлы» или отключите потоковое чтение.',CONFLICT:'Черновик изменён в другом окне. Обновите страницу.',SHARED_CONFIRM:'Подтвердите изменение общего блока',ENGINE:'Нет связи с движком',VALIDATION:'Проверьте значения и привязки',DECODE:'Не удалось декодировать файл'}
function note(text){$('#toast').textContent=text;$('#toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>$('#toast').hidden=true,5500)}
window.addEventListener('unhandledrejection',e=>{e.preventDefault();note(e.reason.message)})
async function api(path,method='GET',payload){
 const headers={'X-CSRF':csrf||''}
 if(payload && !(payload instanceof FormData)){headers['Content-Type']='application/json';payload=JSON.stringify(payload)}
 const res=await fetch('/api/v1/'+path,{method,headers,body:payload,cache:'no-store'})
 const value=await res.json()
 if(!res.ok){if(res.status===401)loggedOut();throw Error(errors[value.code]||value.detail||'Ошибка запроса')}
 return value
}
const post=(path,data)=>api(path,'POST',data)
let retry,expiry
function loggedOut(){
 connected=false;clearTimeout(retry);clearTimeout(expiry)
 ws?.close();ws=null;state={}
 dialog.close();$('main').hidden=true;$('#login').hidden=false;csrf=null
}
async function openPanel(auth){
 csrf=auth.csrf
 const d=await api('draft');active=await api('installation');files=await api('files')
 sceneFloor=d.nextSceneId??65536;messageFloor=d.nextMessageId??65536
 version=d.version;revision=d.activeRevision;doc=d.document;saved=structuredClone(doc);show=Object.keys(doc.shows)[0]
 $('#login').hidden=true;$('main').hidden=false;connected=true
 render();listen()
}
function listen(){
 if(!connected)return
 const socket=ws=new WebSocket('wss://'+location.host+'/ws/v1')
 socket.onopen=()=>socket.send(JSON.stringify({action:'subscribe',channels:['player','meters','health']}))
 socket.onmessage=e=>{
  if(socket!==ws)return
  state=JSON.parse(e.data)
  clearTimeout(expiry)
  // A valid Runtime snapshot includes the continuously advancing frame counter.
  if(!state.error)expiry=setTimeout(()=>{state={stale:true};update()},3000)
  update()
 }
 socket.onclose=e=>{
  if(socket!==ws)return
  clearTimeout(expiry)
  if(e.code===4401||e.code===4403)return loggedOut()
  state={offline:true};update()
  if(connected)retry=setTimeout(listen,1500)
 }
}
const signals=[...document.querySelectorAll('[data-signal]')]
for(const b of signals){
 b.append(document.createElement('small'))
 b.onclick=()=>{navigate('Диагностика');$('[data-detail="'+b.dataset.signal+'"]').focus()}
}
function signal(key,tone,label,detail){
 const b=signals.find(x=>x.dataset.signal===key)
 if(b.dataset.tone!==tone)b.dataset.tone=tone
 if(b.lastChild.textContent!==label)b.lastChild.textContent=label
 if(b.title!==detail)b.title=detail
 if(screen!=='Диагностика')return
 const card=$('[data-detail="'+key+'"]')
 if(card.dataset.tone!==tone)card.dataset.tone=tone
 if(card.lastChild.textContent!==detail)card.lastChild.textContent=detail
}
function updateHealth(){
 const status=$('#health'),local=state.ptp==='disabled',locked=state.ptp==='locked'
 const missing=state.offline?'Нет связи с панелью':state.stale?'Данные устарели':state.error?'Нет данных движка':!state.engine?'Подключение…':''
 let text=missing
 if(missing){
  signal('engine',state.engine||state.error||state.offline?'bad':state.stale?'warn':'idle',state.stale?'Устарело':state.error||state.offline?'Нет связи':'Ожидание',missing)
  signal('rtp','idle','Нет данных',missing)
  signal('ptp','idle','Нет данных',missing)
 }else{
  const warning=state.xruns||state.drops||state.fallback||state.degraded||state.checkpointError
  signal('engine',warning?'warn':'ok',warning?'Проверить':'На связи',
   'Редакция '+state.revision+' · XRUN '+state.xruns+' · Потери '+state.drops+
   (state.checkpointError?' · Ошибка сохранения позиции':'')+(state.degraded?' · Неполная конфигурация':'')+(state.fallback?' · Резервная конфигурация':''))
  signal('rtp','idle',local?'Выкл.':'Нет данных',local?'Выбран локальный выход.':'Передача RTP и приём не проверены. Синхронизация PTP не подтверждает доставку звука.')
  signal('ptp',local?'idle':locked?'ok':'warn',local?'Выкл.':locked?'Синхронно':'Проверить',
   local?'Для локального выхода PTP отключён.':locked?'Синхронизация подтверждена движком.':'Синхронизация не подтверждена.')
  text=state.configSource==='diagnostic'?'Только диагностика · нет конфигурации USB':!state.ready?'Выход не готов':local?'Локальный выход':'Выход готов'
  if(state.configSource==='internal-backup')text+=' · внутренняя копия, только чтение'
  if(state.configSource==='usb')text+=' · конфигурация USB'
 }
 status.classList.toggle('ok',!missing&&state.ready&&!state.fallback)
 if(status.textContent!==text)status.textContent=text
}
function update(){
 updateHealth()
 $('#endtest').hidden=!state.generator
 $('#endtest').textContent='Стоп тест CH'+state.generator
 $('#endtest').onclick=()=>post('generator/stop')
 document.querySelectorAll('.meter').forEach((el,i)=>{
  const row=state.outputs?.[i],x=row?.post.peak||0
  el.querySelector('meter').value=Math.max(0,80+20*Math.log10(x))
  el.querySelector('small').textContent=x?(20*Math.log10(x)).toFixed(1)+' дБ':'−∞ дБ'
 })
 document.querySelectorAll('.deck').forEach(el=>el.refreshDeck?.(state))
 document.querySelectorAll('[data-block-key]').forEach(el=>{
  const s=state.blocks?.[el.dataset.blockKey]
  el.textContent=s?statusName(s.status)+(s.status==='error'?'':' · '+clock(s.position)+' / '+clock(s.duration)):'Вне эфира'
  el.classList.toggle('live',s?.status==='playing')
 })
}

function refresh(){
 const dirty=JSON.stringify(doc)!==JSON.stringify(saved)
 $('#revision').textContent='В работе · '+[...new Set(Object.values(active.active).map(k=>active.shows[k].name))].join(', ')+' / № '+revision+'   ·   Черновик '+version+(dirty?' · Не сохранено':JSON.stringify(doc)!==JSON.stringify(active)?' · Не применён':' · Применён')
 $('#save').disabled=!dirty;$('#cancel').disabled=!dirty
}
async function save(){
 const d=await api('draft?version='+version,'PUT',doc)
 sceneFloor=d.nextSceneId??65536;messageFloor=d.nextMessageId??65536
 version=d.version;saved=structuredClone(d.document);doc=d.document;refresh()
}
$('#cancel').onclick=()=>{doc=structuredClone(saved);render()}
$('#save').onclick=async()=>{await save();render();note('Черновик сохранён. Чтобы изменить звук, нажмите «Применить».')}
$('#apply').onclick=async()=>{
 const groups=Object.values(doc.shows).flatMap(s=>Object.keys(s.blocks).map(k=>[s.blocks[k].name,Object.keys(s.assignments).filter(i=>Object.values(s.assignments[i]).includes(k))])).filter(([,users])=>users.length>1)
 const text=groups.map(([k,users])=>k+' · '+users.map(i=>doc.scenes[i]).join(', ')).join('\n')
 if(!confirm('Применить настройки?\n'+(text?'Общие блоки\n'+text:'')))return
 if(!$('#save').disabled){await save();render()}
 const d=await post('apply?version='+version+'&confirm=true');revision=d.revision;active=await api('installation');render();note('Применено')
}
$('#login').onsubmit=async e=>{e.preventDefault();const password=e.target.password.value;e.target.reset();await openPanel(await post('auth/login',{password}))}
$('#exit').onclick=async()=>{await post('auth/logout');loggedOut()}
$('#panic').onclick=()=>post('stopAll')
$('#dismiss').onclick=()=>dialog.close()
dialog.addEventListener('close',()=>{if(!dialog.open){dialog.querySelectorAll('audio').forEach(a=>a.pause());$('#fields').replaceChildren();$('#editor').onsubmit=null}})
function invalid(text){
 const error=$('#formError');error.textContent=text;error.hidden=false
 error.scrollIntoView({block:'nearest'});return false
}
function form(title,fields,done,submitLabel='Готово'){
 const submit=$('#editor .play')
 submit.classList.remove('destructive')
 submit.textContent=submitLabel;submit.disabled=false
 $('#formError').hidden=true
 dialog.querySelector('h2').textContent=title
 $('#fields').innerHTML=Object.entries(fields).map(([name,[label,val,type='text',min,max]])=>{
  const attrs=' name="'+name+'" '
  const field=typeof type==='object'?'<select'+attrs+'>'+Object.entries(type).map(([id,t])=>'<option value="'+esc(id)+'" '+(String(val)===id?'selected':'')+'>'+esc(t)+'</option>').join('')+'</select>':
   '<input'+attrs+'type="'+type+'" '+(type==='checkbox'?val?'checked':'':'required value="'+esc(val)+'"')+(type==='number'?' min="'+min+'" max="'+max+'" step="any"':'')+'>'
  return '<label>'+esc(label)+field+'</label>'
 }).join('')
 $('#editor').onsubmit=async e=>{
  e.preventDefault();const values={}
  for(const [key,item] of Object.entries(fields)){
   const v=e.target.elements.namedItem(key)
   if(v.disabled)continue
   if(v.type==='number'&&['id','messageId'].includes(key)&&!Number.isInteger(v.valueAsNumber))return invalid('ID должен быть целым числом.')
   if(['name','messageName'].includes(key)&&(!v.value.trim()||v.value.trim().length>128))return invalid('Введите название от 1 до 128 символов.')
   values[key]=item[2]==='checkbox'?v.checked:item[2]==='number'?v.valueAsNumber:v.value
  }
  submit.disabled=true
  try{
   if(await done(values)===false)return
   dialog.close();render()
  }catch(error){invalid(error.message)}
  finally{submit.disabled=false}
 }
 dialog.showModal();dialog.scrollTop=0
}
const gain=(val,max=12)=>['Уровень, дБ',val??0,'number',-80,max]
const mute=val=>['Отключить звук',val,'checkbox']
const button=(label,action,cls='')=>{const b=document.createElement('button');b.textContent=label;b.className=cls;b.onclick=action;return b}
const add=(root,tag='div',cls='',text='')=>{const el=document.createElement(tag);el.className=cls;el.textContent=text;root.append(el);return el}
function route(k,c){
 const links=doc.routes[show]??[],r=links.find(r=>r.block===k&&r.output===c),blocks=doc.shows[show].blocks
 const fields={enabled:['Подключено',!r,'checkbox'],gainDb:gain(r?.gainDb),mute:mute(r?.mute)}
 if(r)fields.enabled[1]=true
 if(blocks[k].kind==='music'){
  Object.assign(fields,{effect:['Эффект',r?.effect||'OFF',{OFF:'Выкл.',DUCK:'Приглушение',MUTE:'Тишина'}],depthDb:['Глубина, дБ',r?.depthDb??-20,'number',-80,0],trigger:['Триггеры',r?.trigger||'AUTO',{AUTO:'На этом выходе',MANUAL:'Выбранные блоки'}],before:['Сначала приглушить',r?.before??true,'checkbox']})
  Object.assign(fields,{attackMs:['Атака, мс',r?.attackMs??200,'number',0,60000],holdMs:['Удержание, мс',r?.holdMs??300,'number',0,60000],releaseMs:['Восстановление, мс',r?.releaseMs??1500,'number',0,60000]})
  for(const [id,b] of Object.entries(blocks))if(b.kind==='messages')fields['src_'+id]=[b.name,r?.sources?.includes(id),'checkbox']
 }
 form(blocks[k].name+' → '+doc.outputs[c-1].name,fields,v=>{
  doc.routes[show]=links.filter(x=>x!==r)
  const sources=Object.keys(v).filter(key=>key.startsWith('src_')&&v[key]).map(s=>s.slice(4))
  for(const key of Object.keys(v))if(key.startsWith('src_'))delete v[key]
  if(v.enabled){delete v.enabled;doc.routes[show].push({...r,...v,block:k,output:c,sources})}
 })
 sharedNotice(k)
 const controls=$('#editor').elements
 const refreshFields=()=>{
  for(const key of Object.keys(fields)){
   if(key==='enabled')continue
   let hidden=!controls.enabled.checked
   if(!['gainDb','mute','effect'].includes(key))hidden||=controls.effect?.value==='OFF'
   if(key==='depthDb')hidden||=controls.effect.value!=='DUCK'
   if(key.startsWith('src_'))hidden||=controls.trigger.value!=='MANUAL'
   controls[key].parentElement.hidden=hidden
  }
 }
 for(const key of ['enabled','effect','trigger'])if(controls[key])controls[key].onchange=refreshFields
 refreshFields()
}
function blockScenes(key){
 return entries(doc.shows[show].assignments).filter(([,a])=>a.music===key||a.messages===key).map(([id])=>id)
}
function navigate(page){
 subpage='';screen=page;render();window.scrollTo(0,0)
}
function messagesPage(){
 const s=doc.shows[show],scenes=entries(doc.scenes)
 const tools=add(body,'div','line')
 add(tools,'strong','','Сцена')
 const select=add(tools,'select')
 select.ariaLabel='Сцена для назначения сообщений'
 for(const [id,name] of scenes)select.add(new Option(name+' · ID '+id,id))
 if(doc.scenes[messageScene])select.value=messageScene
 else select.value=scenes.find(([id])=>doc.active[id]===show)?.[0]||scenes[0]?.[0]||''
 messageScene=select.value
 select.onchange=()=>{messageScene=select.value;render()}
 const key=s.assignments[messageScene]?.messages,block=s.blocks[key]
 if(!messageScene){
  select.hidden=true
  tools.append(button('Перейти к созданию сцены',()=>navigate('Сцены')))
 }else{
  tools.append(button('+ Добавить сообщение',()=>trackForm(messageScene,'messages',!!block,'new'),'play'))
  if(doc.active[messageScene]!==show)add(body,'p','warning','Выбранное шоу сейчас не используется этой сценой.')
 }
 tools.append(button('Добавить только название',createDefinition))
 const count=Object.keys(doc.messages).length
 add(body,'h2','message-heading','Все сообщения · '+count)
 add(body,'p','muted','Названия и ID общие для всех шоу. Файл и уровень зависят от блока. В матрице выход выбирается для всего блока.')
 if(block){
  const names=blockScenes(key).map(id=>doc.scenes[id])
  const routes=(doc.routes[show]||[]).filter(r=>r.block===key)
  const bar=add(body,'div','line message-info')
  add(bar,'strong','',block.name)
  add(bar,'span',routes.length?'':'warning',routes.map(r=>doc.outputs[r.output-1].name+(r.mute?' (звук отключён)':'')).join(', ')||'Нет подключённых выходов')
  bar.append(button('Настроить выходы',()=>navigate('Матрица')))
  if(names.length>1)add(body,'p','warning','Изменения общего блока затронут сцены — '+names.join(', '))
 }else if(messageScene)add(body,'p','warning','У сцены ещё нет блока сообщений. Первое назначение файла создаст его.')
 if(!count)add(body,'p','muted','Справочник пока пуст.')
 const search=add(body,'input')
 search.type='search';search.placeholder='Название или ID';search.ariaLabel='Найти сообщение'
 const list=add(body,'div','messages-list')
 const usageIndex=messageUsage()
 const assigned=new Map(block?.tracks.map(t=>[String(t.id),t]))
 search.oninput=()=>{for(const row of list.children)row.hidden=!row.dataset.query.includes(search.value.trim().toLowerCase())}
 for(const [id,name] of entries(doc.messages)){
  const item=add(list,'article','message-row')
  item.dataset.messageId=id;item.dataset.query=(id+' '+name).toLowerCase()
  const heading=add(item,'div')
  add(heading,'small','','ID '+id)
  add(heading,'h3','',name)
  const assignment=add(item,'div','message-file')
  const t=assigned.get(id)
  if(t){
   const file=files.find(f=>f.file===t.file&&f.storage===t.storage)
   add(assignment,'strong',file?'':'warning',file?.name||'Файл недоступен')
   add(assignment,'small','',block.name+' · '+(t.gainDb??0)+' дБ')
  }else add(assignment,'strong','warning',messageScene?'Не назначено в этой сцене':'Нет сцены')
  const uses=usageIndex.get(id)||[]
  for(const usage of uses)add(assignment,'small','',usage)
  const actions=add(item,'div','line')
  if(t)actions.append(button('Файл и уровень',()=>editAssignment(key,id)))
  else if(messageScene)actions.append(button('Назначить файл',()=>trackForm(messageScene,'messages',!!block,id),'on'))
  actions.append(button('Переименовать',()=>form('Переименовать во всех шоу · ID '+id,{name:['Название сообщения',name]},v=>{doc.messages[id]=v.name.trim()},'Переименовать')))
  actions.append(button('Удалить из справочника',()=>{
   if(uses.length)return note('Сначала снимите назначения во всех шоу. Связи перечислены у сообщения.')
   if(confirm('Удалить «'+name+'» (ID '+id+') из общего справочника?')){delete doc.messages[id];render()}
  },'remove'))

 }
}
function unusedSources(unused){
 if(!unused.length)return
 const panel=add(body,'details','dictionary')
 add(panel,'summary','','Без сцены · '+unused.length)
 add(panel,'p','muted','Эти блоки не звучат. Их файлы и маршруты сохранены. Чтобы вернуть блок, откройте «Сцены» и выберите существующий блок.')
 for(const key of unused){
  const b=doc.shows[show].blocks[key]
  const channels=(doc.routes[show]||[]).filter(r=>r.block===key).map(r=>doc.outputs[r.output-1].name)
  add(panel,'p','',b.name+' · '+(channels.join(', ')||'Нет выходов'))
 }
 panel.append(button('Инспектор блоков',()=>{screen='Сцены';subpage='Инспектор блоков';render();window.scrollTo(0,0)}))
}
function matrix(){
 const s=doc.shows[show],all=Object.keys(s.blocks)
 const unused=all.filter(k=>!blockScenes(k).length)
 const keys=showUnused?all:all.filter(k=>!unused.includes(k))
 const links=(doc.routes[show]||[]).filter(r=>keys.includes(r.block))
 if(unused.length){
  const bar=add(body,'div','line source-note')
  add(bar,'small','',showUnused?'Видны блоки без сцены. Они не звучат.':'Без сцены · '+unused.map(k=>s.blocks[k].name).join(', ')+' · не звучат')
  bar.append(button(showUnused?'Скрыть неназначенные':'Показать неназначенные',()=>{showUnused=!showUnused;render()}))
 }
 if(!keys.length){
  add(body,'p','muted','Для подключения выхода создайте блок музыки или сообщений в карточке сцены.')
  if(!unused.length)body.append(button('Перейти к сценам',()=>navigate('Сцены')))
  return unusedSources(unused)
 }
 const layout=add(body,'div','layout'),table=add(add(layout,'div','scroll'),'table'),row=add(add(table,'thead'),'tr')
 add(row,'th','','Выходы ↓')
 keys.forEach(k=>{
  const names=blockScenes(k).map(id=>doc.scenes[id])
  const label=add(add(row,'th'),'span',names.length?'':'warning',(names.length?'':'Без сцены · ')+s.blocks[k].name)
  label.title=s.blocks[k].name+' · '+(names.join(', ')||'Без сцены')
 })
 const t=add(table,'tbody')
 doc.outputs.forEach((o,i)=>{
  const tr=add(t,'tr');add(tr,'th','',o.name)
  keys.forEach((k,j)=>{
   const r=links.find(r=>r.block===k&&r.output===i+1),duck=r?.effect==='DUCK'
   const td=add(tr,'td'),b=button(!r?'·':r.mute?'×':duck?'D':r.effect==='MUTE'?'M':'✓',()=>route(k,i+1),r?'on'+(duck?' duck':''):'')
   b.title=b.ariaLabel=s.blocks[k].name+' → '+o.name;td.append(b)
   td.onmouseenter=()=>{for(const line of table.rows)line.cells[j+1].classList.add('focus')}
   td.onmouseleave=()=>{for(const line of table.rows)line.cells[j+1].classList.remove('focus')}
  })
 })
 const info=add(layout,'article');add(info,'h2','','Маршруты · '+links.length)
 const list=add(info,'div','meters')
 doc.outputs.forEach((o,i)=>{
 const targets=links.filter(r=>r.output===i+1)
 const group=add(list,'div','group')
 add(group,'strong','',o.name)
 if(!targets.length)add(group,'small','','Нет источников')
 for(const r of targets)group.append(button((unused.includes(r.block)?'Без сцены · ':'')+s.blocks[r.block].name+' · '+(r.mute?'Выкл.':(r.gainDb||0)+' дБ'),()=>route(r.block,i+1)))
 })
 add(body,'p','muted','· Выберите ячейку для подключения　 ✓ Подключено　 D Приглушение　 M Тишина при речи　 × Отключён звук')
 unusedSources(unused)
}
function entries(obj){return Object.entries(obj)}
const uid=prefix=>prefix+Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('')
function nextId(obj){
 const n=Math.max(0,...Object.keys(obj).map(Number))+1
 return n<=65535?n:''
}
function revealScene(scene,kind){
 requestAnimationFrame(()=>{
  const card=document.querySelector('[data-scene-id="'+scene+'"]')
  const target=kind?card?.querySelector('[data-slot="'+kind+'"]'):card
  target?.scrollIntoView({block:'start'})
 })
}
function editScene(scene){
 const creating=scene===undefined
 const proposal=Math.max(sceneFloor,nextId(doc.scenes)||65536)
 const fields=creating?{id:['Номер сцены (ID)',proposal<=65535?proposal:'','number',1,65535]}:{}
 fields.name=['Название сцены',doc.scenes[scene]||'']
 form(creating?'Новая сцена':'Переименовать сцену',fields,v=>{
  if(creating){
   if(doc.scenes[v.id])return invalid('Этот номер уже занят. Укажите другой ID.')
   if(v.id<sceneFloor&&!confirm('Этот ID мог использоваться раньше. Существующие команды и токены с таким ID получат доступ к новой сцене. Продолжить?'))return false
   scene=v.id
   revealScene(scene)
   doc.shows[show].assignments[scene]={}
   doc.active[scene]=show
  }
  doc.scenes[scene]=v.name.trim()
  if(creating)note('Сцена добавлена в черновик. Создайте блок или выберите существующий.')
 },creating?'Создать сцену':'Переименовать')
}
function subnav(first,second){
 const group=add(body,'div','tabs')
 for(const title of [first,second]){
  const selected=title===(subpage||first)
  const b=button(title,()=>{subpage=title;render()},selected?'on':'')
  b.setAttribute('aria-pressed',String(selected));group.append(b)
 }
 return subpage===second
}
function mediaName(t){
 return files.find(f=>f.file===t.file&&f.storage===t.storage)?.name
}
function dependencies(project,key){
 const s=doc.shows[project],routes=doc.routes[project]||[]
 const scenes=entries(s.assignments).filter(([,a])=>a[s.blocks[key].kind]===key).map(([id])=>id)
 const outs=routes.filter(r=>r.block===key).map(r=>doc.outputs[r.output-1].name)
 const triggers=routes.filter(r=>r.sources?.includes(key)).map(r=>s.blocks[r.block].name+' → '+doc.outputs[r.output-1].name)
 return {scenes,outs,triggers}
}
function impact(dep){
 return [dep.outs.length?'Выходы '+dep.outs.join(', '):'',dep.triggers.length?'Триггер для '+dep.triggers.join(', '):''].filter(Boolean).join(' · ')
}
function dropBlock(project,key){
 const s=doc.shows[project]
 const b=s.blocks[key]
 for(const a of Object.values(s.assignments))if(a[b.kind]===key)a[b.kind]=null
 doc.routes[project]=(doc.routes[project]||[]).filter(r=>r.block!==key)
 for(const r of doc.routes[project])if(r.sources)r.sources=r.sources.filter(k=>k!==key)
 delete s.blocks[key]
}
function removeScene(id){
 const fields={},eligible=[],keep=[]
 for(const [project,s] of entries(doc.shows)){
  const a=s.assignments[id]
  if(!a)continue
  for(const key of Object.values(a).filter(Boolean)){
   const b=s.blocks[key],dep=dependencies(project,key)
   const other=dep.scenes.filter(i=>i!==id)
   const caption=s.name+' / '+b.name
   if(other.length)keep.push(caption+' — '+other.map(i=>doc.scenes[i]).join(', '))
   else{
    const name='drop_'+eligible.length
    eligible.push({project,key,name})
    fields[name]=[[caption,impact(dep)].filter(Boolean).join(' · '),true,'checkbox']
   }
  }
 }
 form('Удалить сцену «'+doc.scenes[id]+'» из всех шоу?',fields,v=>{
  for(const x of eligible)if(v[x.name])dropBlock(x.project,x.key)
  for(const s of Object.values(doc.shows))delete s.assignments[id]
  delete doc.scenes[id];delete doc.active[id]
  note('Сцена удалена из черновика. До сохранения действие можно отменить.')
 },'Удалить сцену')
 const root=$('#fields')
 if(eligible.length)root.prepend(Object.assign(document.createElement('p'),{textContent:'Удалить также отмеченные блоки и их маршруты. Снимите отметку, чтобы оставить блок в инспекторе.'}))
 if(keep.length){
  add(root,'strong','','Общие блоки сохранятся')
  for(const line of keep)add(root,'p','muted',line)
 }
 add(root,'p','warning','Файлы и справочник сохранятся. После применения команды к этой сцене перестанут работать.')
 $('#editor .play').classList.add('destructive')
}
function settings(b,key){
 const music=b.kind==='music'
 const fields={name:['Название блока',b.name],gainDb:gain(b.gainDb),mute:mute(b.mute),normalize:['Нормализация',b.normalize,'checkbox']}
 if(music)Object.assign(fields,{loop:['Повторять плейлист',b.loop,'checkbox'],startup:['После запуска',b.startup||'stop',{stop:'Остановлен',always:'Запускать всегда',restore:'Восстановить состояние',random:'Возобновить со случайной позиции'}]})
 fields.inMs=['Плавное начало, мс',b.inMs??(music?2000:10),'number',0,60000]
 fields.outMs=['Затухание, мс',b.outMs??(music?3000:100),'number',0,60000]
 form('Настройки блока',fields,v=>Object.assign(b,v),'Изменить блок')
 sharedNotice(key)
}
function sharedNotice(key){
 const names=blockScenes(key).map(i=>doc.scenes[i])
 if(names.length>1)$('#fields').prepend(Object.assign(document.createElement('p'),{className:'warning',textContent:'Общий блок · '+names.join(', ')}))
}
function inspector(){
 const s=doc.shows[show],blocks=entries(s.blocks)
 const tools=add(body,'div','line toolbar')
 const filter=add(tools,'input')
 filter.type='search';filter.placeholder='Найти блок или сцену';filter.ariaLabel=filter.placeholder
 const unused=add(tools,'label','check')
 const toggle=add(unused,'input');toggle.type='checkbox'
 unused.append('Только без сцены')
 tools.append(button('Создать блок сообщений',newMessageBlock))
 const list=add(body,'div','inspect-list')
 const empty=add(body,'p','muted','Нет подходящих блоков')
 function draw(){
  for(const item of list.children)item.hidden=(toggle.checked&&item.dataset.free!=='yes')||!item.dataset.query.includes(filter.value.trim().toLowerCase())
  empty.hidden=!!list.querySelector('details:not([hidden])')
 }
 filter.oninput=toggle.onchange=draw
 for(const [key,b] of blocks){
  const dep=dependencies(show,key),music=b.kind==='music'
  const names=dep.scenes.map(i=>doc.scenes[i])
  const item=add(list,'details','inspector')
  item.dataset.free=names.length?'no':'yes'
  item.dataset.query=[b.name,...names].join(' ').toLowerCase()
  item.open=expanded.has(show+':'+key)
  item.ontoggle=()=>{if(item.isConnected)expanded[item.open?'add':'delete'](show+':'+key)}
  const summary=add(item,'summary')
  const title=add(summary,'div')
  add(title,'small','eyebrow',(music?'Музыка':'Сообщения')+' · '+b.tracks.length)
  add(title,'strong','',b.name)
  const where=add(summary,'div')
  add(where,'span',names.length?'':'warning',names.join(', ')||'Без сцены')
  add(where,'small','',dep.outs.join(', ')||'Без выходов')
  const status=add(summary,'small','badge')
  status.dataset.blockKey=show+':'+key
  const section=add(item,'div','inspect-content')
  const actions=add(section,'div','line')
  actions.append(button('Настройки блока',()=>settings(b,key)),button('Дублировать',()=>{
   const copy=uid('b')
   s.blocks[copy]={...structuredClone(b),name:b.name.slice(0,118)+' · копия'}
   expanded.add(show+':'+copy);render();note('Копия создана без сцен и выходов.')
  }))
  const choices=entries(doc.scenes).filter(([id])=>!dep.scenes.includes(id))
  if(choices.length)actions.append(button('Назначить сцене',()=>form('Назначить «'+b.name+'»',{scene:['Сцена',choices[0][0],Object.fromEntries(choices)]},v=>{
   const a=s.assignments[v.scene]??={}
   if(a[b.kind]&&!confirm('Заменить «'+s.blocks[a[b.kind]].name+'» в сцене «'+doc.scenes[v.scene]+'»? Прежний блок останется в шоу.'))return false
   a[b.kind]=key
   if(!doc.active[v.scene])doc.active[v.scene]=show
  },'Назначить')))
  actions.append(button('Удалить блок',()=>{
   if(confirm(['Удалить «'+b.name+'» из шоу «'+s.name+'»?',names.length?'Будет отвязан от сцен — '+names.join(', '):'Без сцены',impact(dep),'Связи и маршруты будут удалены. Файлы и справочник сохранятся.'].filter(Boolean).join('\n'))){dropBlock(show,key);render()}
  },'remove'))
  add(section,'small','',[(b.gainDb??0)+' дБ',b.mute?'Звук выключен':'',b.loop?'Повтор':'',b.normalize?'Нормализация':''].filter(Boolean).join(' · '))
  const tracks=add(section,'div','tracklist')
  for(const [i,t] of b.tracks.entries()){
   const row=add(tracks,'div','line track')
   const f=mediaName(t)
   add(row,'span',f?'':'warning',(music?(i+1)+'. ':'#'+t.id+' '+doc.messages[t.id]+' · ')+(f||'Файл недоступен')+' · '+(t.gainDb??0)+' дБ')
   row.append(button('Изменить запись',()=>editAssignment(key,t.id)))
   if(i)row.append(button('Выше',()=>{b.tracks.splice(i-1,0,...b.tracks.splice(i,1));render()}))
  }
  if(!b.tracks.length)add(tracks,'small','warning','Файлы не назначены')
  section.append(button(music?'Добавить трек':'Добавить сообщение',()=>trackForm(null,b.kind,true,undefined,key)))
  add(section,'strong','','Выходы и приглушение')
  const links=add(section,'div','line channels')
  doc.outputs.forEach((o,i)=>{
   const r=doc.routes[show]?.find(r=>r.block===key&&r.output===i+1)
   links.append(button(o.name+(r?' · '+(r.mute?'Выкл.':(r.gainDb??0)+' дБ')+(r.effect==='DUCK'?' · DUCK '+(r.depthDb??-20)+' дБ':r.effect==='MUTE'?' · Тишина':''):''),()=>route(key,i+1),r?'on':''))
  })
  if(dep.triggers.length)add(section,'small','',impact(dep))
 }
 draw()
}
function newMessageBlock(){
 const s=doc.shows[show]
 form('Новый блок сообщений',{name:['Название блока','Сообщения'],scene:['Сцена','',{'':'Назначить позже',...doc.scenes}],output:['Выход','',{'':'Выбрать позже',...Object.fromEntries(doc.outputs.map((o,i)=>[i+1,o.name]))}]},v=>{
  const old=s.assignments[v.scene]?.messages
  if(old&&!confirm('В сцене будет заменён блок «'+s.blocks[old].name+'». Сам блок сохранится.'))return false
  const k=uid('b')
  s.blocks[k]={name:v.name.trim(),kind:'messages',tracks:[]}
  if(v.scene){
   const a=s.assignments[v.scene]??={}
   a.messages=k
   if(!doc.active[v.scene])doc.active[v.scene]=show
  }
  if(v.output)(doc.routes[show]??=[]).push({block:k,output:Number(v.output)})
  note('Блок создан. Назначьте файл в матрице назначений.')
 },'Создать блок')
}
function messageUsage(){
 const uses=new Map()
 for(const s of Object.values(doc.shows))for(const [key,b] of entries(s.blocks)){
  if(b.kind!=='messages')continue
  const names=entries(s.assignments).filter(([,a])=>a.messages===key).map(([i])=>doc.scenes[i])
  const label=s.name+' / '+b.name+' · '+(names.join(', ')||'Без сцены')
  for(const t of b.tracks){
   const id=String(t.id)
   if(!uses.has(id))uses.set(id,[])
   uses.get(id).push(label)
  }
 }
 return uses
}
function editAssignment(key,id){
 const b=doc.shows[show].blocks[key],t=b.tracks.find(t=>t.id===Number(id))
 const options=fileOptions(),initial=t?t.file+'@'+t.storage:Object.keys(options)[0]||''
 if(t&&!options[initial])options[initial]='Файл недоступен'
 if(!initial)options['']='Загрузите файл ниже'
 const title=b.kind==='music'?'Трек '+(b.tracks.indexOf(t)+1):doc.messages[id]+' · ID '+id
 form(title,{file:['Аудиофайл',initial,options],gainDb:gain(t?.gainDb)},v=>{
  if(!v.file)return invalid('Выберите файл')
  const [file,storage]=v.file.split('@')
  if(t)Object.assign(t,{file,storage,gainDb:v.gainDb})
  else{
   if(b.tracks.length>=4096)return invalid('В блоке уже 4096 записей.')
   b.tracks.push({id:Number(id),file,storage,gainDb:v.gainDb})
  }
 },t?'Изменить назначение':'Назначить файл')
 const fields=$('#fields')
 fields.prepend(Object.assign(document.createElement('p'),{textContent:b.name}))
 sharedNotice(key)
 const preview=add(fields,'audio')
 preview.controls=true;preview.preload='none'
 add(fields,'small','','Прослушивание только в этом браузере, без передачи в AES67.')
 const selector=$('#editor').elements.file
 const sync=()=>{
  const [file,storage]=selector.value.split('@')
  preview.pause();preview.hidden=!file
  if(file)preview.src='/api/v1/files/'+file+'?storage='+storage
 }
 addUpload(selector,sync)
 selector.addEventListener('change',sync);sync()
 if(t&&(b.kind!=='music'||b.tracks.length>1)){
  const remove=button('Снять назначение',()=>{
   if(!confirm('Убрать запись из блока «'+b.name+'»? Файл и справочник сохранятся.'))return
   b.tracks.splice(b.tracks.indexOf(t),1)
   dialog.close();render()
  },'remove')
  remove.type='button';fields.append(remove)
 }
}
function assignmentMatrix(){
 const blocks=entries(doc.shows[show].blocks).filter(([,b])=>b.kind==='messages')
 const tools=add(body,'div','line toolbar')
 tools.append(button('Создать блок сообщений',newMessageBlock,'play'),button('Добавить название',createDefinition))
 const filter=add(tools,'input')
 filter.type='search';filter.placeholder='Название или ID';filter.ariaLabel=filter.placeholder
 add(body,'p','muted','Строка — сообщение из общего справочника. Столбец — блок выбранного шоу. Нажмите ячейку, чтобы выбрать файл, настроить уровень или прослушать.')
 if(!blocks.length||!entries(doc.messages).length)return add(body,'p','warning',!blocks.length?'Создайте блок сообщений.':'Добавьте название в справочник.')
 const wrap=add(body,'div','scroll assignments'),table=add(wrap,'table')
 const header=add(add(table,'thead'),'tr')
 add(header,'th','','Сообщение')
 for(const [key,b] of blocks){
  const th=add(header,'th')
  add(th,'strong','',b.name)
  const names=blockScenes(key).map(i=>doc.scenes[i])
  add(th,'small',names.length?'':'warning',names.join(', ')||'Без сцены')
 }
 const rows=add(table,'tbody')
 const lookup=blocks.map(([,b])=>new Map(b.tracks.map(t=>[String(t.id),t])))
 for(const [id,name] of entries(doc.messages)){
  const row=add(rows,'tr'),th=add(row,'th')
  add(th,'small','','#'+id);add(th,'strong','',name)
  blocks.forEach(([key,b],i)=>{
   const t=lookup[i].get(id),td=add(row,'td')
   const cell=button('',()=>editAssignment(key,id),t?'on':'')
   cell.ariaLabel=name+' · ID '+id+' → '+b.name
   if(t){
    const f=mediaName(t)
    add(cell,'strong',f?'':'warning',f||'Файл недоступен')
    add(cell,'small','',(t.gainDb??0)+' дБ')
   }else cell.textContent='＋ Назначить'
   td.append(cell)
  })
 }
 filter.oninput=()=>{for(const row of rows.rows)row.hidden=!row.cells[0].textContent.toLowerCase().includes(filter.value.trim().toLowerCase())}
}
function createDefinition(){
 form('Новое название в справочнике',{id:['Номер сообщения (ID)',suggestedMessage(),'number',1,65535],name:['Название','']},v=>{
  if(!checkMessageId(v.id))return false
  doc.messages[v.id]=v.name.trim()
  note('Название добавлено. Назначьте файлы по блокам.')
 },'Добавить название')
}
function suggestedMessage(){
 const n=Math.max(messageFloor,nextId(doc.messages)||65536)
 return n<=65535?n:''
}
function checkMessageId(id){
 if(doc.messages[id])return invalid('Номер занят. Выберите существующее сообщение или укажите другой ID.')
 return id>=messageFloor||confirm('Этот ID мог использоваться ранее. Проверьте команды внешнего пульта. Продолжить?')
}
const fileOptions=()=>Object.fromEntries(files.map(f=>[f.file+'@'+f.storage,f.name+' · '+({media:'Диск',usb:'USB',ram:'RAM'}[f.storage]||f.storage)]))
function trackForm(scene,kind,append,selected,blockKey){
 const s=doc.shows[show],a=s.assignments[scene]||{},k=blockKey||a[kind],current=s.blocks[k],music=kind==='music'
 const label=music?'Музыка':'Сообщения'
 const fields={}
 if(!append)fields.name=['Название блока',(label+' · '+doc.scenes[scene]).slice(0,128)]
 const used=new Set(append?current.tracks.map(t=>String(t.id)):[])
 const available=entries(doc.messages).filter(([id])=>!used.has(id))
 if(!music){
  fields.message=['Сообщение из справочника',available[0]?.[0]||'new',{...Object.fromEntries(available.map(([id,name])=>[id,name+' · ID '+id])),new:'＋ Новое сообщение'}]
  if(selected)fields.message=['Сообщение',selected,{[selected]:selected==='new'?'Новое сообщение':doc.messages[selected]+' · ID '+selected}]
  fields.messageName=['Название нового сообщения','']
  fields.messageId=['Номер сообщения (ID)',suggestedMessage(),'number',1,65535]
 }
 const options=fileOptions()
 fields.file=['Аудиофайл',Object.keys(options)[0]||'',Object.keys(options).length?options:{'':'Загрузите файл ниже'}]
 if(!append)fields.output=['Выход для этого блока','',{'':'Выбрать позже в матрице',...Object.fromEntries(doc.outputs.map((o,i)=>[i+1,o.name]))}]
 Object.assign(fields,{gainDb:['Уровень записи, дБ',0,'number',-80,12],stream:['Потоковое чтение длинного файла',music,'checkbox'],mode:['Сведение каналов','mix',{mix:'Моно',left:'Левый',right:'Правый',equal:'Равная мощность'}]})
 const title=append?(music?'Добавить трек':'Добавить сообщение'):(music?'Создать блок музыки':'Создать блок сообщений')
 form(title,fields,v=>{
  if(!v.file)return invalid('Выберите файл из списка или загрузите новый.')
  const key=append?k:uid('b')
  const target=append?current:{kind,tracks:[],name:v.name.trim()}
  const id=music?nextId(Object.fromEntries(target.tracks.map(t=>[t.id,true]))):Number(v.message==='new'?v.messageId:v.message)
  if(!music&&v.message==='new'&&!checkMessageId(id))return false
  if(!id||target.tracks.length>=4096)return invalid('Достигнут предел списка записей.')
  if(!append&&current&&!confirm('Назначить новый блок вместо «'+current.name+'»? Старый блок останется в шоу.'))return false
  if(!music&&v.message==='new')doc.messages[id]=v.messageName.trim()
  const [file,storage]=v.file.split('@')
  target.tracks.push({id,file,storage,gainDb:v.gainDb,mode:v.mode,stream:v.stream})
  s.blocks[key]=target
  if(!blockKey){a[kind]=key;s.assignments[scene]=a}
  if(v.output)(doc.routes[show]??=[]).push({block:key,output:Number(v.output)})
  if(!blockKey&&screen==='Сцены')revealScene(scene,kind)
  note(append?'Запись добавлена в черновик. Нажмите «Применить».':v.output?'Блок подключён в черновике. Нажмите «Применить», затем откройте «Обзор».':'Блок создан. Выберите выход на карточке или в матрице, затем нажмите «Применить».')
 },title)
 const elements=$('#editor').elements
 if(!music){
  const sync=()=>{for(const input of [elements.messageName,elements.messageId]){
   input.disabled=elements.message.value!=='new'
   input.parentElement.hidden=input.disabled
  }}
  elements.message.onchange=sync;sync()
 }
 addUpload(elements.file)
 if(append)sharedNotice(k)
 const details=add($('#fields'),'details')
 add(details,'summary','','Уровень и чтение файла')
 for(const key of ['gainDb','stream','mode'])details.append(elements[key].parentElement)
}
function addUpload(selector,changed=()=>{}){
 selector.required=true
 const picker=document.createElement('input')
 picker.type='file';picker.accept='audio/*,.wav,.flac,.ogg,.aac,.m4a,.opus,.aiff'
 const area=document.createElement('div')
 selector.parentElement.after(area)
 const upload=button('Загрузить с устройства',()=>picker.click())
 upload.type='button';picker.hidden=true;area.append(upload,picker)
 const submit=$('#editor .play')
 const update=()=>{submit.disabled=!selector.value||upload.disabled}
 selector.onchange=update;update()
 picker.onchange=async()=>{
  const f=picker.files[0];if(!f)return
  const data=new FormData();data.append('file',f)
  upload.disabled=true;upload.textContent='Загрузка…';update()
  try{
   const result=await post('files?storage=media',data)
   files=await api('files')
   if(!area.isConnected||!dialog.open)return
   selector.replaceChildren(...entries(fileOptions()).map(([key,name])=>new Option(name,key)))
   selector.value=result.file+'@'+result.storage;changed()
   $('#formError').hidden=true
  }catch(e){if(area.isConnected)invalid(e.message)}
  finally{picker.value='';upload.disabled=false;upload.textContent='Загрузить с устройства';if(area.isConnected)update()}
 }
}
function scenePage(){
 const s=doc.shows[show],tools=add(body,'div','line')
 tools.append(button('+ Добавить сцену',()=>editScene(),'play'),button('Все сообщения · '+Object.keys(doc.messages).length,()=>navigate('Сообщения')))
 const guide=add(body,'p','muted','В сцене можно назначить один блок музыки и один блок сообщений. Выберите файл и выход, нажмите «Применить». Запуск и остановка доступны в «Обзоре».')
 if(!Object.keys(doc.scenes).length)guide.textContent='Пока нет сцен. Добавьте сцену, затем выберите для неё музыку или сообщения.'
 const grid=add(body,'div','grid scenes')
 for(const [scene,name] of entries(doc.scenes)){
  const card=add(grid,'article'),a=s.assignments[scene]||{}
  card.dataset.sceneId=scene
  const head=add(card,'div','line')
  add(head,'h2','',scene+' · '+name)
  head.append(button('Переименовать',()=>editScene(scene)),button('Удалить сцену',()=>removeScene(scene),'remove'))
  if(doc.active[scene]!==show)add(card,'small','warning','Для этой сцены выбрано другое шоу. Сменить шоу можно в разделе «Проекты».')
  for(const [kind,label] of [['music','Музыка'],['messages','Сообщения']]){
   const k=a[kind],block=s.blocks[k],music=kind==='music'
   const section=add(card,'section','slot')
   section.dataset.slot=kind
   add(section,'h3','',label)
   const available=entries(s.blocks).filter(([id,b])=>b.kind===kind&&id!==k)
   const line=add(section,'div','line')
   const create=button(music?'Создать блок музыки':'Создать блок сообщений',()=>trackForm(scene,kind,false),block?'':'play')
   const pick=button('Выбрать существующий блок',()=>form('Выбрать блок для сцены «'+name+'»',{key:['Общий блок',available[0][0],Object.fromEntries(available.map(([id,b])=>[id,b.name]))]},v=>{
    a[kind]=v.key;s.assignments[scene]=a
    note('Блок назначен. Связанные сцены управляют одним воспроизведением.')
   },'Назначить блок'))
   if(!block){
    line.append(create)
    if(available.length)line.append(pick)
    add(section,'small','',music?'Плейлист для фонового воспроизведения.':'Каждое сообщение запускается отдельно по имени или ID.')
    continue
   }
   add(line,'strong','',block.name)
   const users=entries(s.assignments).filter(([,v])=>v[kind]===k).map(([i])=>doc.scenes[i])
   if(users.length>1)add(section,'small','warning','Общий блок. Изменения затронут сцены — '+users.join(', '))
   const buttons=add(section,'div','line')
   buttons.append(button(music?'Добавить трек':'Добавить сообщение',()=>trackForm(scene,kind,true),'play'),
    button('Настройки блока',()=>settings(block,k)))
   block.tracks.forEach((t,i)=>{
    const row=add(section,'div','line track')
    const f=files.find(f=>f.file===t.file&&f.storage===t.storage)
    add(row,'small','',(music?(i+1)+'. ':doc.messages[t.id]+' · ID '+t.id+' · ')+(f?.name||'Файл недоступен'))
    row.append(button('Файл и уровень',()=>editAssignment(k,t.id)))
    if(i)row.append(button('Выше',()=>{block.tracks.splice(i-1,0,...block.tracks.splice(i,1));render()}))
    if(!music||block.tracks.length>1)row.append(button('Убрать из блока',()=>{
     if(confirm('Убрать запись из блока «'+block.name+'»? Файл сохранится.')){block.tracks.splice(i,1);render()}
    },'remove'))
   })
   const routes=doc.routes[show]?.filter(r=>r.block===k)||[]
   add(section,'small',routes.length?'':'warning',routes.length?'Выходы блока · нажмите для настройки':'Нет выхода. Выберите канал, чтобы направить на него звук.')
   const links=add(section,'div','line channels')
   doc.outputs.forEach((o,i)=>{
    const r=routes.find(r=>r.output===i+1)
    const b=button((r?(r.mute?'× ':'✓ '):'')+o.name,()=>route(k,i+1),r?'on':'')
    b.setAttribute('aria-pressed',String(!!r));links.append(b)
   })
   const details=add(section,'details')
   add(details,'summary','','Сменить или отвязать блок')
   const actions=add(details,'div','line')
   if(available.length)actions.append(pick)
   actions.append(create,button('Создать независимую копию',()=>{
    const id=uid('b');s.blocks[id]={...structuredClone(block),name:block.name.slice(0,118)+' · копия'};a[kind]=id
    render();note('Копия назначена. Выберите выход для нового блока.')
   }),button('Отвязать от сцены',()=>{a[kind]=null;render();note('Блок и файлы сохранены в шоу.')}))
  }
 }

}

async function filePage(){
 const tools=add(body,'div','line toolbar')
 const upload=add(add(tools,'label','','Загрузить файлы'),'input');upload.type='file';upload.multiple=true
 const storage=add(add(tools,'label','','Хранилище для загрузки'),'select');storage.ariaLabel='Хранилище'
 storage.add(new Option('Внутренний диск','media'))
 api('storage').then(list=>list.filter(x=>x.available&&x.storage!=='media').forEach(x=>storage.add(new Option(x.temporary?'RAM · временно':'USB',x.storage))))
 const search=add(add(tools,'label','','Поиск'),'input');search.type='search';search.placeholder='Поиск файла'
 const grid=add(body,'div','grid')
 async function send(list){
  for(const f of list){const data=new FormData();data.append('file',f);await post('files?storage='+storage.value,data)}
  files=await api('files');render();note('Файлы загружены')
 }
 upload.onchange=()=>send(upload.files)
 body.ondragover=e=>e.preventDefault()
 body.ondrop=e=>{e.preventDefault();send(e.dataTransfer.files)}
 function transfer(f,move){
  const options=Object.fromEntries(Array.from(storage.options).filter(o=>o.value!==f.storage).map(o=>[o.value,o.text]))
  if(!Object.keys(options).length)return note('Нет другого доступного хранилища')
  form(move?'Перенести файл и ссылки':'Копировать запись',{target:['Назначение',Object.keys(options)[0],options]},async v=>{
   if(move&&!confirm('Изменить ссылки в черновике всех шоу? Оригинал останется до отдельного удаления после применения.'))return
   const params=new URLSearchParams({storage:f.storage,target:v.target,name:f.name})
   const copy=await post('files/'+f.file+'/copy?'+params)
   if(copy.file!==f.file)throw Error('Контрольная сумма исходного файла изменилась')
   if(move){
    for(const item of Object.values(doc.shows))for(const b of Object.values(item.blocks))for(const t of b.tracks){
     if(t.file===f.file&&t.storage===f.storage)t.storage=v.target
    }
   }
   files=await api('files');render();note(move?'Ссылки перенесены. Сохраните и примените черновик.':'Копия проверена')
  })
 }
 function draw(){
  grid.replaceChildren()
  for(const f of files.filter(f=>f.name.toLowerCase().includes(search.value.toLowerCase()))){
   const card=add(grid,'article')
   add(card,'h2','',f.name)
   add(card,'small','',[{ram:'RAM · временно',usb:'USB',media:'Диск'}[f.storage],(f.size/1048576).toFixed(2)+' МиБ',f.analysis.frames?Math.round(f.analysis.frames/48000)+' с':'Анализ…',f.analysis.lufs?f.analysis.lufs.toFixed(1)+' LUFS':'',...f.used].filter(Boolean).join(' · '))
   const preview=add(card,'audio');preview.controls=true;preview.preload='none';preview.src='/api/v1/files/'+f.file+'?storage='+f.storage
   const row=add(card,'div','line'),link=add(row,'a','','Скачать');link.href=preview.src;link.download=f.name
   row.append(button('Копировать',()=>transfer(f,false)),button('Перенести',()=>transfer(f,true)))
   row.append(button('Переименовать',()=>form('Переименовать файл',{name:['Имя файла',f.name]},async v=>{
    await post('files/'+f.file+'/rename?storage='+f.storage+'&name='+encodeURIComponent(v.name))
    files=await api('files')
   },'Переименовать')),button('Удалить',async()=>{if(confirm('Удалить файл '+f.name+'?')){await post('files/'+f.file+'/delete?storage='+f.storage);files=await api('files');render()}},'remove'))
  }
 }
 search.oninput=draw;draw()
}
function overview(){
 const layout=add(body,'div','overview')
 const grid=add(layout,'div','scene-decks')
 if(!Object.keys(active.active).length)grid.append(button('Перейти к созданию сцен',()=>navigate('Сцены')))
 for(const [id,k] of entries(active.active)){
  const card=add(grid,'article','console-card')
  const head=add(card,'div','line')
  const title=add(head,'div')
  add(title,'small','eyebrow',active.shows[k].name+' · ID '+id)
  add(title,'h2','',active.scenes[id])
  const edit=button('Настроить сцену',()=>{
   if(!doc.scenes[id]||!doc.shows[k])return note('Эта сцена или шоу отсутствует в черновике.')
   show=k;subpage='';screen='Сцены';render();revealScene(id)
  },'edit')
  edit.prepend(icon('edit'));head.append(edit)
  const a=active.shows[k].assignments[id]
  if(!a.music&&!a.messages)add(card,'p','muted','В этой сцене пока нет блоков.')
  for(const kind of ['music','messages']){
   const block=active.shows[k].blocks[a[kind]]
   if(!block)continue
   const users=entries(active.active).filter(([i,s])=>s===k&&active.shows[k].assignments[i][kind]===a[kind]).map(([i])=>active.scenes[i])
   const outputs=(active.routes[k]||[]).filter(r=>r.block===a[kind]).map(r=>active.outputs[r.output-1].name+(r.mute?' (выкл.)':''))
   deck(card,{add,id,kind,block,files,labels:active.messages,post,users,outputs})
  }
 }
 const outputs=add(layout,'article','output-panel')
 add(outputs,'h2','','Выходы · дБFS')
 const meters=add(outputs,'div','meters')
 active.outputs.forEach((o,i)=>{
  const meter=add(meters,'div','meter');add(meter,'span','',o.name)
  const bar=add(meter,'meter');bar.min=0;bar.max=80;bar.value=0;bar.ariaLabel=o.name
  add(meter,'small','','−∞ дБ')
 })
 outputs.append(button('Открыть матрицу',()=>navigate('Матрица')))
}
function projects(){
 const panel=add(body,'article')
 add(panel,'strong','','Экспорт и импорт шоу')
 const downloads=add(panel,'div','line')
 for(const [title,url] of [['Скачать шоу без файлов','?show='+show],['Шоу с файлами','?show='+show+'&media=true'],['Все проекты и файлы','?media=true']]){
   add(downloads,'a','',title).href='/api/v1/packages'+url
 }
 const upload=add(add(panel,'label','','Импортировать ZIP в черновик'),'input');upload.type='file';upload.accept='.zip';upload.ariaLabel='Импорт ZIP'
 upload.onchange=async()=>{
  if(!upload.files.length)return
  if(!$('#save').disabled)return note('Сначала сохраните черновик')
  const data=new FormData();data.append('file',upload.files[0])
  let path='packages?version='+version
  let info=await post(path,data)
  if(info.conflicts.includes('SHOW')){
   const id=prompt('Задайте новый ID для копии шоу')
   if(!id)return
   path+='&as_name='+encodeURIComponent(id)
   info=await post(path,data)
  }
  if(info.missing.length||info.conflicts.length)return note('Недоступно файлов '+info.missing.length+'. Конфликты '+info.conflicts.join(', '))
  if(!confirm('Импортировать в черновик? Файлов в пакете '+info.files))return
  await post(path+'&confirm=true&background=true',data)
  note('Импорт запущен. Результат появится в разделе «Проекты».')
  render()
 }

 const row=add(body,'div','line toolbar')
 row.append(button('Переименовать шоу',()=>form('Название шоу',{name:['Название',doc.shows[show].name]},v=>{doc.shows[show].name=v.name.trim()},'Переименовать')))
 for(const copy of [false,true])row.append(button(copy?'Дублировать':'Новое шоу',()=>form('Шоу',{name:['Название','']},v=>{
  const key=uid('s')
  doc.shows[key]=copy?{...structuredClone(doc.shows[show]),name:v.name}:{name:v.name,assignments:Object.fromEntries(Object.keys(doc.scenes).map(k=>[k,{}])),blocks:{}}
  doc.routes[key]=copy?structuredClone(doc.routes[show]||[]):[];show=key
 })))
 for(const [id,name] of entries(doc.scenes)){
  const row=add(body,'article')
  add(row,'strong','',name);add(row,'small','','В работе · '+(active.shows[active.active[id]]?.name||'—')+' / В черновике · '+(doc.shows[doc.active[id]]?.name||'—'))
  row.append(button('Назначить «'+doc.shows[show].name+'»',async()=>{
   if(JSON.stringify(doc)!==JSON.stringify(active))return note('Сначала примените черновик')
   if(!confirm('Сменить шоу сцены '+name+'?'))return
   await post('showfiles/'+show+'/activate?scene='+id+'&version='+version+'&confirm=true')
   location.reload()
  }))
 }
}
function render(){
 if(!doc.shows[show])show=Object.keys(doc.shows)[0]
 $('nav').replaceChildren(...pages.map(p=>button(p,()=>{showUnused=false;navigate(p)},p===screen?'on':'')))
 body.querySelectorAll('audio').forEach(a=>a.pause())
 body.replaceChildren();body.ondrop=body.ondragover=null
 body.dataset.screen=screen
 const title=add(body,'div','line page-title');add(title,'h1','',screen)
 $('.bar').hidden=['Обзор','Диагностика','MQTT'].includes(screen)&&JSON.stringify(doc)===JSON.stringify(active)
 if(['Сцены','Сообщения','Матрица','Проекты'].includes(screen)){
  const selector=add(title,'select');selector.ariaLabel='Редактируемое шоу'
  for(const [k,v] of entries(doc.shows))selector.add(new Option(v.name,k,false,k===show))
  selector.onchange=()=>{show=selector.value;render()}
 }
 if(screen==='Обзор')overview()
 if(screen==='Матрица')matrix()
 if(screen==='Сцены')subnav('Карточки сцен','Инспектор блоков')?inspector():scenePage()
 if(screen==='Сообщения')subnav('Справочник','Матрица назначений')?assignmentMatrix():messagesPage()
 if(screen==='Проекты'){
  projects()
  const jobs=add(body,'div','grid')
  const poll=async()=>{
   if(!jobs.isConnected||!connected)return
   const tasks=Object.values(await api('jobs')).filter(j=>j.kind==='import')
   jobs.replaceChildren()
   for(const t of tasks.slice(-5)){
    const card=add(jobs,'article')
    add(card,'p','',t.status==='completed'?'Импорт в черновик '+t.version:t.status==='failed'?'Ошибка импорта · '+t.code:'Выполняется импорт…')
    if(t.version>version)card.append(button('Обновить черновик',()=>{if($('#save').disabled||confirm('Отменить несохранённые изменения?'))location.reload()}))
   }
   if(tasks.some(t=>['queued','running'].includes(t.status)))setTimeout(poll,1000)
  }
  poll()
 }
 if(screen==='Файлы')filePage()
 if(screen==='Аудио'){
  const options=Object.fromEntries(doc.outputs.map((o,i)=>[i+1,o.name]))
  body.append(button('Проверка выхода',()=>form('Тестовый сигнал',{channel:['Выход',1,options],kind:['Сигнал',0,{0:'Синус',1:'Белый шум',2:'Розовый шум'}],hz:['Частота, Гц',400,'number',20,20000],gainDb:['Уровень, дБ',-30,'number',-80,-12],seconds:['Длительность, с',5,'number',1,60]},v=>{
   if(confirm('Подать тестовый сигнал на '+options[v.channel]+'? Проверьте изоляцию приёмника.'))post('generator?confirm=true&'+new URLSearchParams(v))
  })))
  const grid=add(body,'div','grid')
  add(title,'small','','Тестовый сигнал подаётся на физический выход после подтверждения.')
  doc.outputs.forEach((o,i)=>{
   const card=add(grid,'article')
   add(card,'small','eyebrow','Выход '+(i+1))
   add(card,'h2','',o.name)
   add(card,'span',o.mute?'warning':'',o.gainDb+' дБ · '+(o.mute?'Звук выключен':'Звук включён'))
   add(card,'small',o.bypass?'warning':'',o.bypass?'Лимитер отключён':'Лимитер · '+o.ceiling+' дБFS')
   card.append(button('Настроить выход',()=>form('Выход '+(i+1),{name:['Имя',o.name],gainDb:gain(o.gainDb,0),mute:mute(o.mute),bypass:['Обойти лимитер',o.bypass,'checkbox'],ceiling:['Потолок, дБFS',o.ceiling,'number',-24,0]},v=>Object.assign(o,v),'Изменить выход')))
  })
 }
 if(screen==='Диагностика'){
  const summary=add(body,'div','grid toolbar')
  for(const b of signals){
   const card=add(summary,'article')
   card.tabIndex=-1;card.dataset.detail=b.dataset.signal
   add(card,'h2','',b.firstChild.textContent);add(card,'div')
  }
  const row=add(body,'div','line')
  row.append(button('Проверить готовность',async()=>{
   const report=await post('preflight')
   const labels={engine:'Движок',revision:'Редакция',ptp:'PTP',media:'Файлы',routes:'Маршруты',rtp:'RTP',receiver:'Приёмник'}
   checks.replaceChildren()
   for(const [key,ok] of entries(report.checks))add(checks,'div',ok?'badge live':'badge warning',labels[key]+' · '+(ok===null?'Нет данных':ok?'Готово':'Проверить'))
  }))
  add(row,'a','','Экспорт ZIP').href='/api/v1/diagnostics/export'
  const checks=add(body,'div','line toolbar')
  const list=add(body,'div','grid')
  api('diagnostics').then(d=>{
   if(!d.issues.length)add(list,'article','','Нет зарегистрированных неисправностей')
   for(const i of d.issues){
    const card=add(list,'article')
    add(card,'h2','',i.code+' · '+(i.active?'Активна':'Устранена'))
    add(card,'small','',i.last+' · '+i.count)
    if(!i.ack)card.append(button('Квитировать',async()=>{await post('diagnostics/'+i.code+'/ack');render()}))
   }
   if(d.last)add(list,'article','','Рендер '+d.last.renderUs+' мкс · Пробуждение '+d.last.wakeUs+' мкс · XRUN '+d.last.xruns)
  })
 }
 if(screen==='MQTT')mqttPanel()
 if(screen==='Система'){
  add(body,'h2','','Доступ и активные сессии')
  securityPanel()
  add(body,'h3','','Конфигурация и восстановление')
  const row=add(body,'div','line toolbar')
  const danger=add(body,'details')
  add(danger,'summary','warning','Сброс инсталляции')
  add(danger,'p','','Остановит звук, удалит проекты и отзовёт токены.')
  danger.append(button('Сбросить инсталляцию',()=>{
   const shows=Object.values(active.shows).map(s=>s.name).join(', ')
   if(!$('#save').disabled)return note('Сохраните изменения или отмените черновик')
   if(!confirm('Остановить воспроизведение и сбросить сцены, маршруты и шоу '+shows+'? Токены будут отозваны. Файлы, параметры устройства и MQTT сохранятся.'))return
   form('Сброс инсталляции',{password:['Пароль администратора','','password']},async credentials=>{
    await post('installation/reset?confirm=true&version='+version+'&revision='+revision,credentials)
    location.reload()
   },'Сбросить инсталляцию')
  },'remove'))
  row.append(button('Вернуть редакцию',async()=>{
   const versions=await api('revisions')
   const choices=Object.fromEntries(versions.filter(x=>x!==revision).map(x=>[x,'Редакция '+x]))
   if(!Object.keys(choices).length)return note('Нет предыдущих редакций')
   form('Восстановить в черновик',{id:['Редакция',versions.find(x=>x!==revision),choices]},async v=>{
    if(!confirm('Заменить текущий черновик? Звук изменится только после применения.'))return
    await post('revisions/'+v.id+'/restore?version='+version)
    location.reload()
   })
  }))
  add(row,'a','','Скачать конфигурацию').href='/api/v1/backup'
  add(row,'a','','OpenAPI').href='/openapi.json'
  const advanced=add(body,'details')
  add(advanced,'summary','','Расширенные настройки · JSON')
  body.append(danger)
  const edit=add(advanced,'textarea');edit.value=JSON.stringify(doc,null,2);edit.ariaLabel='Документ установки'
  advanced.append(button('Проверить и сохранить JSON',async()=>{
   const result=await api('draft?version='+version,'PUT',JSON.parse(edit.value))
   sceneFloor=result.nextSceneId??65536;messageFloor=result.nextMessageId??65536;version=result.version;doc=result.document;saved=structuredClone(doc);render();note('Проверено и сохранено')
  }))
 }
 update();refresh()
}
api('auth/session').then(openPanel).catch(loggedOut)


function connection(c={}){
 const fields={client:['Client ID',c.client||'player1'],host:['Адрес',c.host||''],port:['Порт',c.port||8883,'number',1,65535],prefix:['Префикс',c.prefix||'aes67'],username:['Пользователь',c.username||''],password:['Пароль брокера','','password'],tls:['TLS',c.tls??true,'checkbox'],commands:['Приём команд',!!c.commands,'checkbox'],states:['Состояния',c.states??true,'checkbox'],events:['События',c.events??true,'checkbox'],wb:['Wiren Board',!!c.wb,'checkbox'],ha:['Home Assistant',!!c.ha,'checkbox'],scenes:['Номера сцен через запятую или * для всех',c.scenes?.join(',')??'*'],admin:['Подтвердите паролем администратора','','password']}
 form('Подключение MQTT',fields,async v=>{
  if(c.client&&c.client!==v.client)throw Error('Для смены Client ID создайте отдельное подключение')
  const {admin,...config}=v
  config.scenes=v.scenes==='*'?null:v.scenes.split(',').map(Number)
  config.bind=c.bind||''
  if(!confirm('Подключиться к '+v.host+' и применить настройки MQTT?'))return
  await api('mqtt/'+encodeURIComponent(v.client),'PUT',{credentials:{password:admin},config})
  render()
 })
}
function mqttPanel(){
 body.append(button('Добавить брокер',()=>connection(),'play'))
 const grid=add(body,'div','grid')
 api('mqtt').then(list=>{
  if(!list.length)add(grid,'p','muted','Нет подключений')
  for(const c of list){
   const card=add(grid,'article')
   add(card,'h2','',c.client+' · '+(c.online?'Подключён':'Нет связи'))
   add(card,'p','',c.host+' · '+c.port+' · '+c.prefix+' · '+(c.tls?'TLS':'Без TLS'))
   if(c.error)add(card,'p','',c.error)
   card.append(button('Настроить',()=>connection(c)),button('Удалить',()=>form('Удалить '+c.client,{password:['Пароль администратора','','password']},async credentials=>{
    await api('mqtt/'+encodeURIComponent(c.client),'PUT',{credentials,config:null});render()
   })))
  }
 })
}
function securityPanel(){
 const row=add(body,'div','line')
 row.append(button('Сменить пароль',()=>form('Смена пароля',{old:['Действующий пароль','','password'],next:['Новый пароль, от 12 символов','','password'],repeat:['Повторите пароль','','password']},async v=>{
  if(v.next!==v.repeat)throw Error('Пароли не совпадают')
  await post('auth/password',{old:{password:v.old},new:{password:v.next}});loggedOut()
 })))
 row.append(button('Создать токен',()=>{
  const fields={name:['Имя',''],control:['Управление',false,'checkbox'],expires:['Срок в днях, 0 без ограничения',1,'number',0,365],nets:['Подсети через запятую или *','*']}
  for(const [id,name] of Object.entries(active.scenes))fields['s_'+id]=[id+' · '+name,false,'checkbox']
  form('Доступ к сценам',fields,async v=>{
   const scenes=Object.keys(v).filter(k=>k.startsWith('s_')&&v[k]).map(k=>Number(k.slice(2)))
   if(!scenes.length)throw Error('Выберите сцену')
   const result=await post('auth/tokens',{name:v.name,control:v.control,expires:v.expires?v.expires*86400:null,networks:v.nets==='*'?[]:v.nets.split(',').map(x=>x.trim()),scenes})
   prompt('Скопируйте токен. Повторный просмотр недоступен',result.secret);render()
  })
 }))
 const list=add(body,'div','grid')
 api('auth/sessions').then(sessions=>{
  for(const s of sessions){
   const card=add(list,'article')
   add(card,'h2','',s.current?'Текущая сессия':'Сессия')
   add(card,'p','',s.ip+' · '+s.idle+' с без действий')
   add(card,'small','',s.client)
   if(!s.current)card.append(button('Завершить',async()=>{await api('auth/sessions/'+s.id,'DELETE');render()}))
  }
 })
 api('auth/tokens').then(tokens=>{
  for(const t of tokens){
   const card=add(list,'article')
   add(card,'h2','',t.name)
   add(card,'p','',(t.control?'Управление':'Чтение')+' · сцены '+t.scenes.join(', '))
   add(card,'small','',t.until?new Date(t.until*1000).toLocaleString():'Без ограничения срока')
   card.append(button('Отозвать',async()=>{await api('auth/tokens/'+t.id,'DELETE');render()}))
  }
 })
}
