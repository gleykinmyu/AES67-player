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
function loggedOut(){connected=false;ws?.close();dialog.close();$('main').hidden=true;$('#login').hidden=false;csrf=null}
async function openPanel(auth){
 csrf=auth.csrf
 const d=await api('draft');active=await api('installation');files=await api('files')
 sceneFloor=d.nextSceneId??65536
 version=d.version;revision=d.activeRevision;doc=d.document;saved=structuredClone(doc);show=Object.keys(doc.shows)[0]
 $('#login').hidden=true;$('main').hidden=false;connected=true
 render();listen()
}
function listen(){
 if(!connected)return
 ws=new WebSocket('wss://'+location.host+'/ws/v1')
 ws.onopen=()=>ws.send(JSON.stringify({action:'subscribe',channels:['player','meters','health']}))
 ws.onmessage=e=>{state=JSON.parse(e.data);update()}
 ws.onclose=e=>{if(e.code===4401||e.code===4403)return loggedOut();$('#health').textContent='Нет связи';if(connected)setTimeout(listen,1500)}
}
function update(){
 const status=$('#health')
 $('#endtest').hidden=!state.generator
 $('#endtest').textContent='Стоп тест CH'+state.generator
 $('#endtest').onclick=()=>post('generator/stop')
 status.className=state.ready?'ok':''
 status.textContent=state.error?'Нет связи с движком':state.ptp==='disabled'?'Локальный выход · PTP выкл.':state.ready?'PTP синхронизирован':'Выход не готов'
 if(state.configSource==='diagnostic') status.textContent='Только диагностика · нет конфигурации USB'
 if(state.configSource==='internal-backup') status.textContent+=' · внутренняя копия, только чтение'
 if(state.configSource==='usb') status.textContent+=' · конфигурация USB'
 if(state.fallback) status.className=''
 document.querySelectorAll('.meter').forEach((el,i)=>{
  const row=state.outputs?.[i],x=row?.post.peak||0
  el.querySelector('meter').value=Math.max(0,80+20*Math.log10(x))
  el.querySelector('small').textContent=x?(20*Math.log10(x)).toFixed(1)+' дБ':'−∞ дБ'
 })
 document.querySelectorAll('[data-scene]').forEach(el=>{
  const s=state.scenes?.[el.dataset.scene]?.[el.dataset.kind]
  el.textContent=s?({playing:'Играет',paused:'Пауза',stopped:'Стоп'}[s.status]+' · '+Math.floor(s.position)+' / '+Math.ceil(s.duration)+' с'):'Не назначено'
 })
}
function refresh(){
 const dirty=JSON.stringify(doc)!==JSON.stringify(saved)
 $('#revision').textContent='В работе · '+[...new Set(Object.values(active.active).map(k=>active.shows[k].name))].join(', ')+' / № '+revision+'   ·   Черновик '+version+(dirty?' *':'')
 $('#save').disabled=!dirty;$('#cancel').disabled=!dirty
}
async function save(){
 const d=await api('draft?version='+version,'PUT',doc)
 sceneFloor=d.nextSceneId??65536
 version=d.version;saved=structuredClone(d.document);doc=d.document;refresh()
}
$('#cancel').onclick=()=>{doc=structuredClone(saved);render()}
$('#save').onclick=async()=>{await save();render();note('Черновик сохранён. Чтобы изменить звук, нажмите «Применить».')}
$('#apply').onclick=async()=>{
 const groups=Object.values(doc.shows).flatMap(s=>Object.keys(s.blocks).map(k=>[s.blocks[k].name,Object.keys(s.assignments).filter(i=>Object.values(s.assignments[i]).includes(k))])).filter(([,users])=>users.length>1)
 const text=groups.map(([k,users])=>k+' · '+users.map(i=>doc.scenes[i]).join(', ')).join('\n')
 if(!confirm('Применить настройки?\n'+(text?'Общие блоки\n'+text:'')))return
 if(!$('#save').disabled)await save()
 const d=await post('apply?version='+version+'&confirm=true');revision=d.revision;active=await api('installation');render();note('Применено')
}
$('#login').onsubmit=async e=>{e.preventDefault();const password=e.target.password.value;e.target.reset();await openPanel(await post('auth/login',{password}))}
$('#exit').onclick=async()=>{await post('auth/logout');loggedOut()}
$('#panic').onclick=()=>post('stopAll')
$('#dismiss').onclick=()=>dialog.close()
dialog.addEventListener('close',()=>{if(!dialog.open){$('#fields').replaceChildren();$('#editor').onsubmit=null}})
function invalid(text){
 const error=$('#formError');error.textContent=text;error.hidden=false
 error.scrollIntoView({block:'nearest'});return false
}
function form(title,fields,done,submitLabel='Готово'){
 const submit=$('#editor .play')
 submit.textContent=submitLabel;submit.disabled=false
 $('#formError').hidden=true
 dialog.querySelector('h2').textContent=title
 $('#fields').innerHTML=Object.entries(fields).map(([name,[label,val,type='text',min,max]])=>{
  const attrs=' name="'+name+'" '
  const field=typeof type==='object'?'<select'+attrs+'>'+Object.entries(type).map(([id,t])=>'<option value="'+esc(id)+'" '+(String(val)===id?'selected':'')+'>'+esc(t)+'</option>').join('')+'</select>':
   '<input'+attrs+'type="'+type+'" '+(type==='checkbox'?val?'checked':'':'required value="'+esc(val)+'"')+(type==='number'?' min="'+min+'" max="'+max+'" step="any"':'')+'>'
  return '<label>'+esc(label)+field+'</label>'
 }).join('')
 $('#editor').onsubmit=e=>{
  e.preventDefault();const values={}
  for(const [key,item] of Object.entries(fields)){
   const v=e.target.elements.namedItem(key)
   if(v.disabled)continue
   if(v.type==='number'&&['id','messageId'].includes(key)&&!Number.isInteger(v.valueAsNumber))return invalid('ID должен быть целым числом.')
   if(['name','messageName'].includes(key)&&(!v.value.trim()||v.value.trim().length>128))return invalid('Введите название от 1 до 128 символов.')
   values[key]=item[2]==='checkbox'?v.checked:item[2]==='number'?v.valueAsNumber:v.value
  }
  if(done(values)===false)return
  dialog.close();render()
 }
 dialog.showModal()
}
const gain=(val,max=12)=>['Уровень, дБ',val??0,'number',-80,max]
const mute=val=>['Отключить звук',val,'checkbox']
const button=(label,action,cls='')=>{const b=document.createElement('button');b.textContent=label;b.className=cls;b.onclick=action;return b}
const add=(root,tag='div',cls='',text='')=>{const el=document.createElement(tag);el.className=cls;el.textContent=text;root.append(el);return el}
function route(k,c){
 const links=doc.routes[show]??=[],r=links.find(r=>r.block===k&&r.output===c),blocks=doc.shows[show].blocks
 const fields={enabled:['Подключено',!r,'checkbox'],gainDb:gain(r?.gainDb),mute:mute(r?.mute)}
 if(r)fields.enabled[1]=true
 if(blocks[k].kind==='music'){
  Object.assign(fields,{effect:['Эффект',r?.effect||'OFF',{OFF:'Выкл.',DUCK:'Приглушение',MUTE:'Тишина'}],depthDb:['Глубина, дБ',r?.depthDb??-20,'number',-80,0],trigger:['Триггеры',r?.trigger||'AUTO',{AUTO:'На этом выходе',MANUAL:'Выбранные блоки'}],before:['Сначала приглушить',r?.before??true,'checkbox']})
  for(const [id,b] of Object.entries(blocks))if(b.kind==='messages')fields['src_'+id]=[b.name,r?.sources?.includes(id),'checkbox']
 }
 form(blocks[k].name+' → '+doc.outputs[c-1].name,fields,v=>{
  doc.routes[show]=links.filter(x=>x!==r)
  const sources=Object.keys(v).filter(key=>key.startsWith('src_')&&v[key]).map(s=>s.slice(4))
  for(const key of Object.keys(v))if(key.startsWith('src_'))delete v[key]
  if(v.enabled){delete v.enabled;doc.routes[show].push({...r,...v,block:k,output:c,sources})}
 })
}
function blockScenes(key){
 return entries(doc.shows[show].assignments).filter(([,a])=>a.music===key||a.messages===key).map(([id])=>id)
}
function navigate(page){
 screen=page;render();window.scrollTo(0,0)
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
 tools.append(button('Добавить только название',()=>form('Новое название в справочнике',{id:['Номер сообщения (ID)',nextId(doc.messages),'number',1,65535],name:['Название','']},v=>{
  if(doc.messages[v.id])return invalid('ID уже занят')
  doc.messages[v.id]=v.name.trim()
  note('Название добавлено. Выберите «Назначить файл» в списке сообщений.')
 },'Добавить название')))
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
 const list=add(body,'div','messages-list')
 for(const [id,name] of entries(doc.messages)){
  const item=add(list,'article','message-row')
  item.dataset.messageId=id
  const heading=add(item,'div')
  add(heading,'small','','ID '+id)
  add(heading,'h3','',name)
  const assignment=add(item,'div','message-file')
  const t=block?.tracks.find(t=>String(t.id)===id)
  if(t){
   const file=files.find(f=>f.file===t.file&&f.storage===t.storage)
   add(assignment,'strong',file?'':'warning',file?.name||'Файл недоступен')
   add(assignment,'small','',block.name+' · '+(t.gainDb??0)+' дБ')
  }else add(assignment,'strong','warning',messageScene?'Не назначено в этой сцене':'Нет сцены')
  const others=entries(s.blocks).filter(([k,b])=>k!==key&&b.kind==='messages'&&b.tracks.some(t=>String(t.id)===id))
  for(const [k,b] of others)add(assignment,'small','',b.name+' · '+(blockScenes(k).map(i=>doc.scenes[i]).join(', ')||'Без сцены'))
  const actions=add(item,'div','line')
  if(t)actions.append(button('Файл и уровень',()=>form('Сообщение «'+name+'»',{file:['Аудиофайл',t.file+'@'+t.storage,{...(!files.some(f=>f.file===t.file&&f.storage===t.storage)?{[t.file+'@'+t.storage]:'Файл недоступен'}:{}),...fileOptions()}],gainDb:gain(t.gainDb)},v=>{
   const [file,storage]=v.file.split('@');Object.assign(t,{file,storage,gainDb:v.gainDb})
  },'Изменить назначение')))
  else if(messageScene)actions.append(button('Назначить файл',()=>trackForm(messageScene,'messages',!!block,id),'on'))
  actions.append(button('Переименовать',()=>form('Переименовать во всех шоу · ID '+id,{name:['Название сообщения',name]},v=>{doc.messages[id]=v.name.trim()},'Переименовать')))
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
 panel.append(button('Перейти к сценам',()=>navigate('Сцены')))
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
function removeScene(id){
 const usage=Object.values(doc.shows).filter(s=>s.assignments[id]).map(s=>s.name)
 const warning='Удалить сцену «'+doc.scenes[id]+'» (ID '+id+') из всех шоу?'+
  (usage.length?'\nЗатронутые шоу — '+usage.join(', '):'')+
  '\nБлоки и файлы сохранятся. После применения блоки без других активных сцен остановятся. Команды на эту сцену перестанут работать.'
 if(!confirm(warning))return
 delete doc.scenes[id]
 delete doc.active[id]
 for(const s of Object.values(doc.shows))delete s.assignments[id]
 note('Сцена удалена из черновика. До сохранения её можно вернуть кнопкой «Отменить изменения».')
 render()
}
const fileOptions=()=>Object.fromEntries(files.map(f=>[f.file+'@'+f.storage,f.name+' · '+({media:'Диск',usb:'USB',ram:'RAM'}[f.storage]||f.storage)]))
function trackForm(scene,kind,append,selected){
 const s=doc.shows[show],a=s.assignments[scene]||{},k=a[kind],current=s.blocks[k],music=kind==='music'
 const label=music?'Музыка':'Сообщения'
 const fields={}
 if(!append)fields.name=['Название блока',(label+' · '+doc.scenes[scene]).slice(0,128)]
 const used=new Set(append?current.tracks.map(t=>String(t.id)):[])
 const available=entries(doc.messages).filter(([id])=>!used.has(id))
 if(!music){
  fields.message=['Сообщение из справочника',available[0]?.[0]||'new',{...Object.fromEntries(available.map(([id,name])=>[id,name+' · ID '+id])),new:'＋ Новое сообщение'}]
  if(selected)fields.message=['Сообщение',selected,{[selected]:selected==='new'?'Новое сообщение':doc.messages[selected]+' · ID '+selected}]
  fields.messageName=['Название нового сообщения','']
  fields.messageId=['Номер сообщения (ID)',nextId(doc.messages),'number',1,65535]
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
  if(!music&&v.message==='new'&&doc.messages[id])return invalid('Этот номер уже есть в справочнике. Выберите существующее сообщение или другой ID.')
  if(!id||target.tracks.length>=4096)return invalid('Достигнут предел списка записей.')
  if(!append&&current&&!confirm('Назначить новый блок вместо «'+current.name+'»? Старый блок останется в шоу.'))return false
  if(!music&&v.message==='new')doc.messages[id]=v.messageName.trim()
  const [file,storage]=v.file.split('@')
  target.tracks.push({id,file,storage,gainDb:v.gainDb,mode:v.mode,stream:v.stream})
  s.blocks[key]=target
  a[kind]=key
  s.assignments[scene]=a
  if(v.output)(doc.routes[show]??=[]).push({block:key,output:Number(v.output)})
  revealScene(scene,kind)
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
 const selector=elements.file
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
   selector.value=result.file+'@'+result.storage
   $('#formError').hidden=true
  }catch(e){if(area.isConnected)invalid(e.message)}
  finally{picker.value='';upload.disabled=false;upload.textContent='Загрузить с устройства';if(area.isConnected)update()}
 }
 const details=add($('#fields'),'details')
 add(details,'summary','','Уровень и чтение файла')
 for(const key of ['gainDb','stream','mode'])details.append(elements[key].parentElement)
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
    button('Настройки блока',()=>form(block.name,{name:['Название блока',block.name],gainDb:gain(block.gainDb),mute:mute(block.mute),normalize:['Нормализация',block.normalize,'checkbox'],...(music?{loop:['Повторять плейлист',block.loop,'checkbox']}:{})},v=>Object.assign(block,v))))
   block.tracks.forEach((t,i)=>{
    const row=add(section,'div','line track')
    const f=files.find(f=>f.file===t.file&&f.storage===t.storage)
    add(row,'small','',(music?(i+1)+'. ':doc.messages[t.id]+' · ID '+t.id+' · ')+(f?.name||'Файл недоступен'))
    if(files.length)row.append(button('Заменить файл',()=>form('Замена со следующего запуска',{file:['Аудиофайл',t.file+'@'+t.storage,fileOptions()]},v=>{
     const [file,storage]=v.file.split('@');Object.assign(t,{file,storage})
    },'Заменить файл')))
    if(i)row.append(button('Выше',()=>{block.tracks.splice(i-1,0,...block.tracks.splice(i,1));render()}))
    if(block.tracks.length>1)row.append(button('Убрать из блока',()=>{block.tracks.splice(i,1);render()}))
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
 const upload=add(body,'input');upload.type='file';upload.multiple=true
 const storage=add(body,'select');storage.ariaLabel='Хранилище'
 storage.add(new Option('Внутренний диск','media'))
 api('storage').then(list=>list.filter(x=>x.available&&x.storage!=='media').forEach(x=>storage.add(new Option(x.temporary?'RAM · временно':'USB',x.storage))))
 const search=add(body,'input');search.placeholder='Поиск файла'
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
   row.append(button('Имя',async()=>{const n=prompt('Имя файла',f.name);if(n){await post('files/'+f.file+'/rename?storage='+f.storage+'&name='+encodeURIComponent(n));files=await api('files');render()}}),button('Удалить',async()=>{if(confirm('Удалить файл '+f.name+'?')){await post('files/'+f.file+'/delete?storage='+f.storage);files=await api('files');render()}}))
  }
 }
 search.oninput=draw;draw()
}
function overview(){
 if(!Object.keys(active.active).length)body.append(button('Перейти к созданию сцен',()=>{screen='Сцены';render()}))
 const grid=add(body,'div','grid'),outputs=add(grid,'article')
 add(outputs,'h2','','Выходы · дБFS')
 const meters=add(outputs,'div','meters')
 active.outputs.forEach((o,i)=>{
  const meter=add(meters,'div','meter');add(meter,'span','',o.name)
  const bar=add(meter,'meter');bar.min=0;bar.max=80;bar.value=0;bar.ariaLabel=o.name
  add(meter,'small','','−∞ дБ')
 })
 for(const [id,k] of entries(active.active)){
  const card=add(grid,'article')
  add(card,'h2','',active.scenes[id]);add(card,'small','',active.shows[k].name)
  const a=active.shows[k].assignments[id]
  if(!a.music&&!a.messages)add(card,'p','muted','В этой сцене пока нет блоков.')
  card.append(button('Настроить сцену',()=>{
   if(!doc.scenes[id]||!doc.shows[k])return note('Эта сцена или шоу отсутствует в черновике.')
   show=k;screen='Сцены';render()
   document.querySelector('[data-scene-id="'+id+'"]')?.scrollIntoView({block:'start'})
  }))
  for(const kind of ['music','messages']){
   const block=active.shows[k].blocks[a[kind]]
   if(!block)continue
   add(card,'strong','',block.name);Object.assign(add(card,'small').dataset,{scene:id,kind})
   const row=add(card,'div','line'),path='scenes/'+id+'/'+kind+'/'
   if(kind==='messages')for(const t of block.tracks)row.append(button(active.messages[t.id],()=>post(path+t.id+'/play'),'play'))
   else for(const [op,title] of entries({play:'Играть',pause:'Пауза',resume:'Продолжить',random:'Старт со случайного места',restart:'С начала',reshuffle:'Перейти в случайное место'}))row.append(button(title,()=>post(path+op),op==='play'?'play':''))
   row.append(button('Стоп',()=>post(path+'stop')))
  }
 }
}
function projects(){
 const downloads=add(body,'div','line')
 for(const [title,url] of [['Шоу','?show='+show],['Шоу с файлами','?show='+show+'&media=true'],['Все проекты и файлы','?media=true']]){
   add(downloads,'a','',title).href='/api/v1/packages'+url
 }
 const upload=add(downloads,'input');upload.type='file';upload.accept='.zip';upload.ariaLabel='Импорт ZIP'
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

 const row=add(body,'div','line')
 for(const copy of [false,true])row.append(button(copy?'Дублировать':'Новое шоу',()=>form('Шоу',{name:['Название','']},v=>{
  const key=uid('s')
  doc.shows[key]=copy?{...structuredClone(doc.shows[show]),name:v.name}:{name:v.name,assignments:Object.fromEntries(Object.keys(doc.scenes).map(k=>[k,{}])),blocks:{}}
  doc.routes[key]=copy?structuredClone(doc.routes[show]||[]):[];show=key
 })))
 for(const [id,name] of entries(doc.scenes)){
  const row=add(body,'article')
  add(row,'strong','',name);add(row,'small','','Сейчас · '+(doc.shows[doc.active[id]]?.name||'—'))
  row.append(button('Назначить «'+doc.shows[show].name+'»',async()=>{
   if(!$('#save').disabled)return note('Сначала примените черновик')
   if(!confirm('Сменить шоу сцены '+name+'?'))return
   await post('showfiles/'+show+'/activate?scene='+id+'&version='+version+'&confirm=true')
   location.reload()
  }))
 }
}
function render(){
 if(!doc.shows[show])show=Object.keys(doc.shows)[0]
 $('nav').replaceChildren(...pages.map(p=>button(p,()=>{showUnused=false;navigate(p)},p===screen?'on':'')))
 body.replaceChildren();body.ondrop=body.ondragover=null
 const title=add(body,'div','line');add(title,'h1','',screen)
 if(['Сцены','Сообщения','Матрица','Проекты'].includes(screen)){
  const selector=add(title,'select');selector.ariaLabel='Редактируемое шоу'
  for(const [k,v] of entries(doc.shows))selector.add(new Option(v.name,k,false,k===show))
  selector.onchange=()=>{show=selector.value;render()}
 }
 if(screen==='Обзор')overview()
 if(screen==='Матрица')matrix()
 if(screen==='Сцены')scenePage()
 if(screen==='Сообщения')messagesPage()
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
  doc.outputs.forEach((o,i)=>grid.append(button(o.name+' · '+o.gainDb+' дБ',()=>form('Выход '+(i+1),{name:['Имя',o.name],gainDb:gain(o.gainDb,0),mute:mute(o.mute),bypass:['Обойти лимитер',o.bypass,'checkbox'],ceiling:['Потолок, дБFS',o.ceiling,'number',-24,0]},v=>Object.assign(o,v)))))
 }
 if(screen==='Диагностика'){
  const row=add(body,'div','line')
  row.append(button('Проверить готовность',async()=>{
   const report=await post('preflight')
   const labels={engine:'Движок',revision:'Редакция',ptp:'PTP',media:'Файлы',routes:'Маршруты',rtp:'RTP',receiver:'Приёмник'}
   checks.replaceChildren()
   for(const [key,ok] of entries(report.checks))add(checks,'div','',labels[key]+' · '+(ok===null?'Нет данных':ok?'Готово':'Проверить'))
  }))
  add(row,'a','','Экспорт ZIP').href='/api/v1/diagnostics/export'
  const checks=add(body,'div','line')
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
  securityPanel()
  const row=add(body,'div','line')
  row.append(button('Сбросить инсталляцию',()=>{
   const shows=Object.values(active.shows).map(s=>s.name).join(', ')
   if(!$('#save').disabled)return note('Сохраните изменения или отмените черновик')
   if(!confirm('Остановить воспроизведение и сбросить сцены, маршруты и шоу '+shows+'? Токены будут отозваны. Файлы, параметры устройства и MQTT сохранятся.'))return
   form('Сброс инсталляции',{password:['Пароль администратора','','password']},async credentials=>{
    await post('installation/reset?confirm=true&version='+version+'&revision='+revision,credentials)
    location.reload()
   })
  }))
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
  const edit=add(body,'textarea');edit.value=JSON.stringify(doc,null,2);edit.ariaLabel='Документ установки'
  body.append(button('Проверить и сохранить JSON',async()=>{
   const result=await api('draft?version='+version,'PUT',JSON.parse(edit.value))
   sceneFloor=result.nextSceneId??65536;version=result.version;doc=result.document;saved=structuredClone(doc);render();note('Проверено и сохранено')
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
 body.append(button('Добавить брокер',()=>connection()))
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
