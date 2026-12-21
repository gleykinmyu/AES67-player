const $=s=>document.querySelector(s), body=$('#body'), dialog=$('dialog')
let csrf,doc,saved,active,version,revision,screen='Обзор',show,files=[],state={},ws,timer,connected=false
const esc=x=>String(x??'').replace(/[&<>"']/g,s=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s]))
const pages=['Обзор','Сцены','Матрица','Файлы','Проекты','Аудио','MQTT','Диагностика','Система']
const errors={CONFLICT:'Черновик изменён в другом окне. Обновите страницу.',SHARED_CONFIRM:'Подтвердите изменение общего блока',ENGINE:'Нет связи с движком',VALIDATION:'Проверьте значения и привязки',DECODE:'Не удалось декодировать файл'}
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
 version=d.version;saved=structuredClone(d.document);doc=d.document;refresh()
}
$('#cancel').onclick=()=>{doc=structuredClone(saved);render()}
$('#save').onclick=async()=>{await save();note('Черновик сохранён')}
$('#apply').onclick=async()=>{
 const groups=Object.values(doc.shows).flatMap(s=>Object.keys(s.blocks).map(k=>[k,Object.keys(s.assignments).filter(i=>Object.values(s.assignments[i]).includes(k))])).filter(([,users])=>users.length>1)
 const text=groups.map(([k,users])=>k+' · '+users.map(i=>doc.scenes[i]).join(', ')).join('\n')
 if(!confirm('Применить настройки?\n'+(text?'Общие блоки\n'+text:'')))return
 if(!$('#save').disabled)await save()
 const d=await post('apply?version='+version+'&confirm=true');revision=d.revision;active=await api('installation');render();note('Применено')
}
$('#login').onsubmit=async e=>{e.preventDefault();const password=e.target.password.value;e.target.reset();await openPanel(await post('auth/login',{password}))}
$('#exit').onclick=async()=>{await post('auth/logout');loggedOut()}
$('#panic').onclick=()=>post('stopAll')
$('#dismiss').onclick=()=>dialog.close()
dialog.addEventListener('close',()=>{for(const p of dialog.querySelectorAll('input[type=password]'))p.value=''})
function form(title,fields,done){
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
   values[key]=item[2]==='checkbox'?v.checked:item[2]==='number'?v.valueAsNumber:v.value
  }
  done(values);dialog.close();render()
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
function matrix(){
 const s=doc.shows[show],keys=Object.keys(s.blocks),links=doc.routes[show]||[]
 if(!keys.length)return add(body,'p','muted','Добавьте источник в карточке сцены.')
 const layout=add(body,'div','layout'),table=add(add(layout,'div','scroll'),'table'),row=add(add(table,'thead'),'tr')
 add(row,'th','','Выходы ↓')
 keys.forEach(k=>{const label=add(add(row,'th'),'span','',s.blocks[k].name);label.title=s.blocks[k].name})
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
 for(const r of targets)group.append(button(s.blocks[r.block].name+' · '+(r.mute?'Выкл.':(r.gainDb||0)+' дБ'),()=>route(r.block,i+1)))
 })
 add(body,'p','muted','✓ Подключено　 D Приглушение　 M Тишина при речи　 × Отключён звук')
}
function entries(obj){return Object.entries(obj)}
function nextId(obj){return Math.max(0,...Object.keys(obj).map(Number))+1}
function scenePage(){
 const s=doc.shows[show],tools=add(body,'div','line')
 for(const [field,title] of [['scenes','Сцена'],['messages','Сообщение']])tools.append(button('+ '+title,()=>form(title,{id:['ID',nextId(doc[field]),'number',1,65535],name:['Название','']},v=>{
  if(doc[field][v.id])return note('ID уже занят')
  doc[field][v.id]=v.name
  if(field==='scenes'){s.assignments[v.id]={};doc.active[v.id]=show}
 })))
 const grid=add(body,'div','grid')
 for(const [scene,name] of entries(doc.scenes)){
  const card=add(grid,'article'),a=s.assignments[scene]||{}
  add(card,'h2','',scene+' · '+name)
  for(const [kind,label] of [['music','Музыка'],['messages','Сообщения']]){
   const k=a[kind],block=s.blocks[k]
   const line=add(card,'div','line');add(line,'strong','',label)
   line.append(button(block?.name||'Назначить',()=>form('Назначить блок',{key:['Блок',k||'',{'':'Не назначен',...Object.fromEntries(entries(s.blocks).filter(([,b])=>b.kind===kind).map(([k,b])=>[k,b.name]))}]},v=>{
    a[kind]=v.key||null;s.assignments[scene]=a
   })))
   function track(existing){
    if(!files.length)return note('Сначала загрузите файл')
    const fields={file:['Файл',files[0].file+'@'+files[0].storage,Object.fromEntries(files.map(f=>[f.file+'@'+f.storage,f.name+' · '+f.storage]))],gainDb:gain(0),stream:['Потоковое чтение',kind==='music','checkbox'],mode:['Каналы','mix',{mix:'Моно',left:'Левый',right:'Правый',equal:'Равная мощность'}]}
    if(!existing)fields.name=['Название',label+' · '+name]
    if(kind==='messages')fields.id=['Назначение','',doc.messages]
    form(existing?'Добавить запись':'Создать блок',fields,v=>{
     const key=existing?k:'b'+crypto.randomUUID().replaceAll('-','')
     const target=existing?block:{kind,tracks:[],name:v.name}
     const id=kind==='messages'?Number(v.id):1+Math.max(0,...target.tracks.map(t=>t.id))
     const {gainDb,mode,stream}=v;const [file,storage]=v.file.split("@")
     target.tracks=target.tracks.filter(t=>t.id!==id);target.tracks.push({id,file,gainDb,mode,stream,storage})
     s.blocks[key]=target;a[kind]=key;s.assignments[scene]=a
    })
   }
   line.append(button('+ Создать',()=>track(false)))
   if(!block)continue
   const users=entries(s.assignments).filter(([,v])=>v[kind]===k).map(([i])=>doc.scenes[i])
   add(card,'small','',users.join(' · '))
   const buttons=add(card,'div','line')
   buttons.append(button('Настроить',()=>form(block.name,{name:['Имя',block.name],gainDb:gain(block.gainDb),mute:mute(block.mute),normalize:['Нормализация',block.normalize,'checkbox'],...(kind==='music'?{loop:['Цикл',block.loop,'checkbox']}:{})},v=>Object.assign(block,v))),button('+ Файл',()=>track(true)),button('Копия',()=>{
    const id='b'+crypto.randomUUID().replaceAll('-','');s.blocks[id]={...structuredClone(block),name:block.name+' · копия'};a[kind]=id
   }))
   block.tracks.forEach((t,i)=>{
    const choices=Object.fromEntries(files.map(f=>[f.file+'@'+f.storage,f.name+' · '+f.storage]))
    const row=add(card,'div','line');add(row,'small','',(kind==='messages'?doc.messages[t.id]+' · ':'')+(files.find(f=>f.file===t.file)?.name||'Недоступно'))
    if(files.length)row.append(button('Заменить',()=>form('Новая версия со следующего запуска',{file:['Файл',t.file+'@'+t.storage,choices]},v=>{
     const [file,storage]=v.file.split('@');Object.assign(t,{file,storage})
    })))
    if(i)row.append(button('↑',()=>{block.tracks.splice(i-1,0,...block.tracks.splice(i,1));render()}))
    if(block.tracks.length>1)row.append(button('×',()=>{block.tracks.splice(i,1);render()}))
   })
   const links=add(card,'div','line')
   doc.outputs.forEach((o,i)=>links.append(button(o.name,()=>route(k,i+1),doc.routes[show]?.some(r=>r.block===k&&r.output===i+1)?'on':'')))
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
  if(!a.music&&!a.messages)add(card,'p','muted','Откройте «Файлы», загрузите запись и создайте блок в разделе «Сцены». Затем выберите выход в матрице.')
  for(const kind of ['music','messages']){
   const block=active.shows[k].blocks[a[kind]]
   if(!block)continue
   add(card,'strong','',block.name);Object.assign(add(card,'small').dataset,{scene:id,kind})
   const row=add(card,'div','line'),path='scenes/'+id+'/'+kind+'/'
   if(kind==='messages')for(const t of block.tracks)row.append(button(active.messages[t.id],()=>post(path+t.id+'/play'),'play'))
   else for(const [op,title] of entries({play:'Играть',pause:'Пауза',resume:'Продолжить',random:'Случайно',restart:'С начала',reshuffle:'Сменить позицию'}))row.append(button(title,()=>post(path+op),op==='play'?'play':''))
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
  const key='s'+crypto.randomUUID().replaceAll('-','')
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
 $('nav').replaceChildren(...pages.map(p=>button(p,()=>{screen=p;render()},p===screen?'on':'')))
 body.replaceChildren();body.ondrop=body.ondragover=null
 const title=add(body,'div','line');add(title,'h1','',screen)
 if(['Сцены','Матрица','Проекты'].includes(screen)){
  const selector=add(title,'select');selector.ariaLabel='Редактируемое шоу'
  for(const [k,v] of entries(doc.shows))selector.add(new Option(v.name,k,false,k===show))
  selector.onchange=()=>{show=selector.value;render()}
 }
 if(screen==='Обзор')overview()
 if(screen==='Матрица')matrix()
 if(screen==='Сцены')scenePage()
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
   version=result.version;doc=result.document;saved=structuredClone(doc);render();note('Проверено и сохранено')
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
