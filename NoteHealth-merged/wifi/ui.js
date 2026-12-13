'use strict'
const $=id=>document.getElementById(id),show=(id,on)=>$(id).hidden=!on,txt=(id,v)=>$(id).textContent=v
const desktop=location.port==='8766',key=new URLSearchParams(location.search).get('key')
const angles=[
['lid','Верхняя крышка','Закройте ноутбук и снимите крышку целиком сверху.'],
['open','Открытый ноутбук','Включите в кадр экран, клавиатуру и края корпуса.'],
['screen_off','Выключенный экран','Погасите дисплей. Снимите поверхность под небольшим углом.'],
['screen_on','Включённый экран','Откройте светлый однотонный фон. Избегайте бликов.'],
['keyboard','Клавиатура','Снимите все ряды клавиш сверху.'],
['touchpad','Тачпад','Покажите поверхность и зазоры по краям.'],
['left','Левая грань','Снимите разъёмы крупно, от переднего края до петли.'],
['right','Правая грань','Покажите все порты правой стороны.'],
['front','Передняя грань','Закройте крышку и покажите стык по всей длине.'],
['rear','Задняя грань','Снимите задние порты и решётки охлаждения.'],
['bottom','Нижняя крышка','Покажите винты и ножки. Прикройте серийный номер.'],
['hinges','Петли','Снимите крепления слева и справа. Можно сделать два кадра.'],
['charger','Зарядное устройство','Покажите адаптер, провод и штекер.'],
['scratches','Царапины и потёртости','Используйте боковой свет. Если следов нет, пропустите шаг.'],
['damage','Другие повреждения','Покажите сколы, трещины или вмятины крупно. Если их нет, пропустите шаг.'],
['other','Дополнительные фото','Добавьте другие полезные ракурсы или завершите проверку.']]
let current=0,s={},token=sessionStorage.nhToken||'',stream,busy=false,previous='',online=false
const note=m=>txt('notice',m),err=e=>note(e.message)
document.documentElement.classList.toggle('dark',localStorage.theme?localStorage.theme==='dark':matchMedia('(prefers-color-scheme:dark)').matches)
$('theme').onclick=()=>localStorage.theme=document.documentElement.classList.toggle('dark')?'dark':'light'
async function api(path,body,blob=false){
 const headers=token?{Authorization:'Bearer '+token}:{}
 if(body && !(body instanceof FormData)){headers['Content-Type']='application/json';body=JSON.stringify(body)}
 const r=await fetch(path,{method:body?'POST':'GET',headers,body,signal:AbortSignal.timeout?.(90000)})
 if(!r.ok){const e=new Error((await r.json().catch(()=>({}))).detail||'Ошибка передачи');e.status=r.status;throw e}
 return blob?r.blob():r.json()
}
function step(i){
 current=Math.max(0,Math.min(15,i))
 txt('step',current===15?'Дополнительно':'Ракурс '+(current+1)+' из 15')
 txt('angle',angles[current][1]);txt('hint',angles[current][2])
 $('prev').disabled=!current;$('next').disabled=current===15
 Array.from($('steps').children).forEach((b,j)=>b.classList.toggle('current',!desktop&&j===current))
}
$('prev').onclick=()=>step(current-1);$('next').onclick=()=>step(current+1)
function render(d){
 show('results',true);txt('name',d.name)
 const list=d.items,done=new Set(list.map(x=>x.angle)),n=angles.slice(0,15).filter(x=>done.has(x[0])).length
 txt('count',list.length+' фото · '+n+' из 15 ракурсов');$('bar').value=n
 txt('coverage',desktop?'Вся карточка. Зелёным отмечены полученные ракурсы.':'Текущая съёмка. Нажмите на ракурс, чтобы вернуться к нему.')
 $('steps').replaceChildren(...angles.map(([id,label],i)=>{let b=document.createElement('button');b.textContent=(done.has(id)?'✓ ':'')+label;b.className=done.has(id)?'done':'';b.onclick=()=>{if(!desktop){step(i);$('shoot').scrollIntoView()}};return b}))
 step(current)
 const hash=JSON.stringify(list)
 if(hash===previous)return
 previous=hash
 const gallery=$('gallery')
 for(const old of gallery.querySelectorAll('img'))if(old.src.startsWith('blob:'))URL.revokeObjectURL(old.src)
 gallery.replaceChildren()
 for(const x of list){
  const f=document.createElement('figure'),im=document.createElement('img'),c=document.createElement('figcaption')
  c.textContent=(angles.find(a=>a[0]===x.angle)?.[1]||x.angle)+' · '+x.width+'×'+x.height+' '+x.warning
  f.append(im,c);gallery.append(f)
  const path='/preview?digest='+x.digest
  if(desktop)im.src=path+'&key='+encodeURIComponent(key)
  else api(path,null,true).then(b=>{if(im.isConnected)im.src=URL.createObjectURL(b)}).catch(e=>{previous='';err(e)})
 }
}
function desktopState(d){
 s=d;render(d);show('pairing',true)
 const p=d.phase
 txt('status',({idle:'Телефон не подключён',invite:'Ожидание сканирования',pending:'Сверьте код на обоих экранах',live:d.online?'● Телефон подключён':'Телефон не отвечает · ожидаем связь',busy:'Открыта сессия другой карточки'})[p])
 show('startBox',p==='idle');show('invite',p==='invite');show('approve',p==='pending');show('stop',!['idle','busy'].includes(p))
 if(!$('ip').options.length)for(const ip of d.addresses)$('ip').add(new Option(ip,ip))
 if(p==='invite'){txt('url',d.url);txt('code',d.code);const src='/qr?v='+d.sid;if($('qr').getAttribute('src')!==src)$('qr').src=src}
 txt('device',d.device?d.device+' · Код '+d.pair:'')
 txt('traffic',d.progress?'Приём фотографии · '+d.progress+'%':'')
}
async function control(action){note('');desktopState(await api('/control',{key,action,ip:$('ip').value,sid:s.sid}))}
for(const id of ['start','approve','stop'])$(id).onclick=()=>control(id).catch(err)
function connect(){
 const ws=new WebSocket('ws://'+location.host+'/events?key='+encodeURIComponent(key))
 ws.onmessage=e=>{const d=JSON.parse(e.data);if(d)desktopState(d)}
 ws.onclose=()=>{txt('status','Восстанавливаем связь с приложением…');setTimeout(connect,1800)}
}
const openDB=()=>new Promise((ok,no)=>{
 const req=indexedDB.open('NoteHealthQueue',1)
 req.onupgradeneeded=()=>req.result.createObjectStore('shots',{keyPath:'id',autoIncrement:true})
 req.onsuccess=()=>ok(req.result);req.onerror=()=>no(req.error)
})
let db
async function store(method,arg){
 db??=await openDB()
 return new Promise((ok,no)=>{const tx=db.transaction('shots','readwrite'),r=tx.objectStore('shots')[method](arg);tx.oncomplete=()=>ok(r.result);tx.onabort=()=>no(tx.error)})
}
function button(text,fn){const b=document.createElement('button');b.className='alt';b.textContent=text;b.onclick=()=>fn().catch(err);return b}
async function pump(){
 if(busy||s.phase!=='live')return
 busy=true
 try{
  const all=await store('getAll'),items=all.filter(x=>x.key===s.key)
  txt('queue','В очереди для этой карточки · '+items.length+(all.length>items.length?' · Для других карточек осталось '+(all.length-items.length):''))
  $('finish').disabled=items.length>0
  $('pending').replaceChildren()
  for(const x of items){
   if(x.sid!==s.sid||x.error){
    const p=document.createElement('p');p.textContent=angles.find(a=>a[0]===x.angle)[1]+' · '+(x.error||'Из прошлой сессии')
    $('pending').append(p,button('Отправить в '+s.name,async()=>{x.sid=s.sid;x.error='';await store('put',x);await pump()}),button('Убрать из очереди',async()=>{if(confirm('Удалить неотправленный снимок?'))await store('delete',x.id)}))
   }
  }
  const x=items.find(v=>v.sid===s.sid&&!v.error)
  if(!x||!online)return
  const fd=new FormData()
  fd.append('photo',x.file,'photo');fd.append('angle',x.angle);fd.append('created',x.created);fd.append('train',x.train?'yes':'no')
  txt('queue','Отправка · осталось '+items.length)
  try{
   const r=await api('/upload',fd)
   await store('delete',x.id);note(r.message)
   if(!r.duplicate&&!r.warning&&angles[current][0]===x.angle)step(current+1)
  }catch(e){
   if([400,409,413,422].includes(e.status)){x.error=e.message;await store('put',x)}
   note(e.message+' · Снимок остаётся в очереди')
  }
 }finally{busy=false}
}
async function enqueue(files){
 const angle=angles[current][0],sid=s.sid,key=s.key,train=$('train').checked
 for(const file of files){
  if(file.size>24*1024*1024){note('Файл больше 24 МиБ. Выберите меньший снимок.');continue}
  await store('add',{file,angle,sid,key,train,created:new Date(file.lastModified||Date.now()).toISOString()})
  const im=$('local');if(im.src)URL.revokeObjectURL(im.src)
  im.src=URL.createObjectURL(file);im.onerror=()=>show('local',false);show('local',true)
  note('В очереди · '+angles.find(a=>a[0]===angle)[1]);$('finish').disabled=true
 }
 await pump()
}
for(const id of ['camera','files'])$(id).onchange=e=>{const files=Array.from(e.target.files);e.target.value='';enqueue(files).catch(e=>note('Не удалось поставить фото в очередь. Сохраните оригинал. '+e.message))}
function stopVideo(){stream?.getTracks().forEach(t=>t.stop());stream=null;show('video',false);txt('live','Открыть видоискатель')}
$('live').onclick=async()=>{try{
 if(!stream){stream=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'},width:{ideal:1920}}});$('video').srcObject=stream;show('video',true);txt('live','Снять кадр');return}
 const v=$('video'),c=document.createElement('canvas');c.width=v.videoWidth;c.height=v.videoHeight;c.getContext('2d').drawImage(v,0,0)
 c.toBlob(b=>enqueue([b]).catch(err),'image/jpeg',.94);stopVideo()
}catch(e){err(e)}}
addEventListener('pagehide',stopVideo)
function logout(){
 token='';delete sessionStorage.nhToken;s={};previous='';stopVideo()
 show('login',true);show('shoot',false);show('results',false);txt('name','Подключение');txt('status','Введите код или отсканируйте QR')
}
let checking=false
async function poll(){
 if(!token||checking)return
 checking=true
 try{
  const d=await api('/status');if(!token)return
  online=true;s=d;show('login',false);show('shoot',d.phase==='live')
  if(d.phase==='pending'){txt('status','Подтвердите на компьютере');txt('name','Код · '+d.pair);return}
  txt('status','● На связи · '+d.pair);render(d);pump().catch(err)
 }catch(e){online=false;if(e.status===403){logout();err(e)}else txt('status','Нет связи · очередь сохранена. Оставьте страницу открытой.')}
 finally{checking=false}
}
$('join').onclick=async()=>{try{
 const r=await api('/join',{code:$('pin').value.trim().toLowerCase(),device:$('deviceName').value})
 token=sessionStorage.nhToken=r.token;$('pin').value='';note('');await poll()
}catch(e){err(e)}}
$('finish').onclick=async()=>{try{if((await store('getAll')).some(x=>x.key===s.key))return note('Дождитесь отправки очереди');await api('/finish',{});logout();note('Съёмка завершена. Фото сохранены на компьютере.')}catch(e){err(e)}}
if(desktop){
 $('back').href='http://127.0.0.1:8765/?id='+encodeURIComponent(key)
 connect()
}else{
 $('deviceName').value=/iPhone|iPad|Android/.exec(navigator.userAgent)?.[0]||'Телефон'
 show('live',!!(window.isSecureContext&&navigator.mediaDevices?.getUserMedia))
 const code=location.hash.slice(1)
 if(code){history.replaceState(null,'','/');logout();$('pin').value=code;note('Проверьте имя телефона и нажмите «Подключиться».')}
 else if(!token)logout()
 poll();setInterval(poll,1800);addEventListener('online',poll)
}
