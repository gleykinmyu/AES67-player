// Live transport widgets. No draft writes from this module.
const paths={
 play:'M7 4v16l13-8z',pause:'M6 4h4v16H6zM14 4h4v16h-4z',stop:'M5 5h14v14H5z',
 restart:'M5 5v14M19 5L8 12l11 7z',
 shuffle:'M3 6h3c5 0 7 12 12 12h3m-3-3 3 3-3 3M3 18h3c2 0 3-1 4-3m4-6c1-2 2-3 4-3h3m-3-3 3 3-3 3',
 sound:'M3 9h4l5-4v14l-5-4H3zM16 9q3 3 0 6m3-9q6 6 0 12',
 mute:'M3 9h4l5-4v14l-5-4H3zM16 9l6 6m0-6-6 6',
 edit:'M4 16L16 4l4 4L8 20H4zM13 7l4 4'
}
export function icon(name){
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
 svg.setAttribute('viewBox','0 0 24 24')
 svg.setAttribute('aria-hidden','true')
 svg.innerHTML='<path d="'+paths[name]+'" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="'+(['play','pause','stop'].includes(name)?'currentColor':'none')+'"/>'
 return svg
}
export function clock(value){
 const s=Math.floor(Math.max(0,value||0))
 const pad=n=>String(n).padStart(2,'0')
 return (s>=3600?Math.floor(s/3600)+':':'')+pad(Math.floor(s/60)%60)+':'+pad(s%60)
}
export const statusName=s=>({playing:'Играет',paused:'Пауза',stopped:'Стоп',error:'Ошибка файла'}[s]||'Нет данных')
function control(name,title,fn,cls=''){
 const b=document.createElement('button')
 b.type='button';b.className='control '+cls;b.onclick=fn
 b.title=title;b.setAttribute('aria-label',title)
 b.append(icon(name))
 return b
}
function slider(root,title,min,max,step,commit){
 const el=document.createElement('input')
 el.type='range';el.min=min;el.max=max;el.step=step;el.ariaLabel=title
 el.oninput=()=>{el.busy=true;el.style.setProperty('--pct',100*(el.valueAsNumber-min)/(el.max-min)+'%')}
 el.onchange=async()=>{try{await commit(el.valueAsNumber)}finally{el.busy=false}}
 el.onpointercancel=el.onblur=()=>el.busy=false
 el.sync=(v,limit=max)=>{
  if(el.busy||el.matches(':active'))return
  el.max=limit;el.value=v
  el.style.setProperty('--pct',100*(el.valueAsNumber-min)/(limit-min||1)+'%')
 }
 root.append(el);return el
}
export function deck(card,{add,id,kind,block,files,labels,post,users,outputs}){
 const music=kind==='music'
 const path='scenes/'+id+'/'+kind+'/'
 const send=(command,value)=>post(path+command+(value===undefined?'':'?value='+value))
 const box=add(card,'section','deck')
 const header=add(box,'div','line')
 add(header,'span','eyebrow',music?'Музыка':'Сообщения')
 const badge=add(header,'small','badge')
 add(box,'h3','',block.name)
 if(users.length>1)add(box,'small','warning','Общее управление · '+users.join(', '))
 add(box,'small',outputs.length?'':'warning',outputs.join('  ·  ')||'Нет подключённых выходов')
 if(!block.tracks.length){badge.textContent='Без записей';add(box,'p','muted','Назначьте файл в разделе «Сообщения».');return}
 const track=add(box,'div','now-track')
 const timeline=add(box,'div','timeline')
 const elapsed=add(timeline,'span')
 const seek=slider(timeline,'Позиция плейлиста',0,1,.01,v=>send('seek',v))
 seek.disabled=true
 if(!music)seek.ariaLabel='Позиция сообщения'
 const total=add(timeline,'span')
 seek.addEventListener('input',()=>elapsed.textContent=clock(seek.valueAsNumber))
 const row=add(box,'div','transport')
 let current
 const cues=[]
 if(music){
  const restart=control('restart','С начала',()=>send('restart'))
  const primary=control('play','Играть',()=>send(current?.status==='playing'?'pause':current?.status==='paused'?'resume':'play'),'primary')
  const stop=control('stop','Стоп',()=>send('stop'),'stop')
  const shuffle=control('shuffle','Случайная позиция',()=>send(current?.status==='playing'?'reshuffle':'random'))
  row.append(restart,primary,stop,shuffle)
  box.syncControls=s=>{
   const title=s?.status==='playing'?'Пауза':s?.status==='paused'?'Продолжить':'Играть'
   if(primary.title!==title){
    primary.title=title;primary.ariaLabel=title
    primary.replaceChildren(icon(title==='Пауза'?'pause':'play'))
   }
   stop.disabled=!s||s.status==='stopped'
   shuffle.title=shuffle.ariaLabel=s?.status==='playing'?'Перейти в случайное место':'Начать со случайного места'
  }
 }else{
  const grid=add(row,'div','cue-pad')
  for(const t of block.tracks){
   const b=control('play',labels[t.id]+' · ID '+t.id,()=>send(t.id+'/play'),'cue')
   add(b,'span','',labels[t.id]);add(b,'small','','#'+t.id)
   grid.append(b);cues.push([t.id,b])
  }
  const stop=control('stop','Остановить сообщение',()=>send('stop'),'stop')
  stop.append('Стоп');row.append(stop)
 }
 const volume=add(box,'div','volume')
 const mute=control('sound','Отключить звук',()=>send('mute',current?.mute?0:1))
 volume.append(mute)
 const gain=slider(volume,'Уровень блока в децибелах',-80,12,1,v=>send('gainDb',v))
 const db=add(volume,'output')
 gain.addEventListener('input',()=>db.textContent=gain.value+' дБ')
 box.refreshDeck=state=>{
  const s=state.scenes?.[id]?.[kind]
  current=s
  badge.textContent=statusName(s?.status)
  badge.classList.toggle('live',s?.status==='playing')
  const t=block.tracks.find(x=>x.id===s?.track)||block.tracks[0]
  const f=files.find(x=>x.file===t.file&&x.storage===t.storage)
  track.textContent=music?(f?.name||'Файл недоступен'):(s?.track?labels[s.track]:'Выберите сообщение')
  const position=(music?s?.playlistPosition:s?.position)||0
  const duration=(music?s?.playlistDuration:s?.duration)||0
  if(!seek.busy)elapsed.textContent=clock(position)
  total.textContent=clock(duration)
  seek.sync(position,Math.max(.01,duration-.01))
  seek.disabled=!music||s?.status!=='playing'||!duration
  box.syncControls?.(s)
  for(const [key,b] of cues)b.classList.toggle('on',s?.track===key&&s?.status==='playing')
  if(!gain.busy){
   const level=Number.isFinite(s?.gainDb)?s.gainDb:block.gainDb
   gain.sync(level);db.textContent=Math.round(level)+' дБ'
  }
  if(mute.getAttribute('aria-pressed')!==String(!!s?.mute)){
   mute.setAttribute('aria-pressed',String(!!s?.mute))
   mute.title=mute.ariaLabel=s?.mute?'Включить звук':'Отключить звук'
   mute.replaceChildren(icon(s?.mute?'mute':'sound'))
  }
 }
}
