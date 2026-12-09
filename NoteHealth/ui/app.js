const state={device:null,photos:Array(6).fill(null),inspection:null,listings:[],price:null,draft:''};
let timer=null,step=0,page=0;
const names=['Проверка устройства','Внешний осмотр','Отчёт','Оценка стоимости','Объявление'];
const angles=['Верхняя крышка','Нижняя крышка','Экран','Клавиатура','Левая сторона','Правая сторона'];
const photoViews = ['lid', 'bottom', 'screen', 'keyboard', 'ports', 'ports'];
let photoAnalysis = null;
let photoRequest = null;
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const button=(text,action)=>`<button onclick="${action}">${text}</button>`;
const message=t=>document.getElementById('message').textContent=t;
function save(name,text,type='text/plain'){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text],{type}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
function report(){const d=state.device||{},blocks=[];if(d.battery_wear_pct!=null)blocks.push(['Аккумулятор',d.battery_wear_pct<=10?25:d.battery_wear_pct<=20?20:d.battery_wear_pct<=35?15:d.battery_wear_pct<=50?8:0,25]);if(d.smart)blocks.push(['Накопитель',d.smart==='bad'?0:d.smart==='warning'?12:Math.round(30*d.disk_health_pct/100),30]);if(d.load)blocks.push(['Нагрузка',({normal:25,brief:18,sustained:12,shutdown:0})[d.load],25]);if(state.inspection)blocks.push(['Корпус',Math.max(0,20-state.inspection.penalty),20]);const max=blocks.reduce((s,b)=>s+b[2],0);return {source:d.demo?'demo':'import/manual',blocks,score:max?Math.round(100*blocks.reduce((s,b)=>s+b[1],0)/max):null,coverage:blocks.length+'/4',device:d,inspection:state.inspection}}
function invalidate(){state.price=null;state.draft=''}
function resetPhotoAnalysis() {
    photoRequest?.abort();
    photoRequest = null;
    photoAnalysis = null;
}

function showPhotoAnalysis() {
    const output = document.getElementById('photo-analysis');
    if (!output) return;
    document.getElementById('analyze-photos').disabled = !!photoRequest || !state.photos.some(Boolean);
    output.textContent = photoRequest ? 'Анализируем фотографии…' : (photoAnalysis || '');
}

async function analyzePhotos() {
    const photos = [];
    const views = [];
    state.photos.forEach((url, index) => {
        if (!url) return;
        photos.push(url.slice(url.indexOf(',') + 1));
        views.push(photoViews[index]);
    });
    if (!photos.length || photoRequest) return;
    const request = new AbortController();
    photoRequest = request;
    showPhotoAnalysis();
    try {
        const response = await fetch('/app/photo-analysis', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({photos, views}),
            signal: request.signal
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail);
        if (photoRequest !== request) return;
        const score = result.score == null
            ? 'Оценка внешнего вида недоступна.'
            : `Предварительная оценка внешнего вида — ${result.score} из 5.`;
        const defects = (result.visible_defects || []).map(defect =>
            `• ${defect.kind} — ${defect.part} (фото ${defect.photo})`);
        photoAnalysis = [score, ...result.warnings, result.defect_note,
            defects.length && 'Дефекты, отмеченные ИИ:', ...defects,
            result.model && `ИИ-модель: ${result.model}.`, result.model && result.note]
            .filter(Boolean).join('\n');
    } catch (error) {
        if (photoRequest === request) photoAnalysis = 'Анализ недоступен. ' + error.message;
    } finally {
        if (photoRequest === request) {
            photoRequest = null;
            showPhotoAnalysis();
        }
    }
}
async function importJSON(file){try{if(!file||file.size>1000000)throw Error('Выберите JSON до 1 МБ');const d=JSON.parse(await file.text());if(!d||typeof d!=='object'||!d.device||typeof d.device.model!=='string'||typeof d.device.cpu!=='string'||!Number.isFinite(d.device.ram_gib)||d.device.ram_gib<=0)throw Error('Нужны device.model, device.cpu и положительное device.ram_gib');for(const k of ['battery_wear_pct','disk_health_pct'])if(d[k]!=null&&(!Number.isFinite(d[k])||d[k]<0||d[k]>100))throw Error(k+' должен быть от 0 до 100');if(d.smart&&(!['good','warning','bad'].includes(d.smart)||!Number.isFinite(d.disk_health_pct)))throw Error('Для SMART нужны good/warning/bad и disk_health_pct');if(d.load&&!['normal','brief','sustained','shutdown'].includes(d.load))throw Error('Неизвестный результат нагрузки');stop();state.device=d;state.inspection=null;state.photos.fill(null);resetPhotoAnalysis();invalidate();render();message('Диагностика загружена из файла')}catch(e){message(e.message)}}
function start(){stop();step=0;message('Проверка доступности данных браузера');timer=setInterval(()=>{step+=25;const p=document.querySelector('progress');if(p)p.value=step;if(step===100){stop();message('Браузер доступен. CPU, SMART и батарею загрузите из JSON. Аппаратные тесты не выполнялись.')}},350)}
function stop(){clearInterval(timer);timer=null}
async function photo(i,file){try{if(!file||!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>10000000)throw Error('Нужен JPG, PNG или WebP до 10 МБ');const url=await new Promise((ok,no)=>{const r=new FileReader();r.onload=()=>ok(r.result);r.onerror=no;r.readAsDataURL(file)});await new Promise((ok,no)=>{const im=new Image();im.onload=ok;im.onerror=()=>no(Error('Изображение повреждено'));im.src=url});state.photos[i]=url;resetPhotoAnalysis();state.inspection=null;invalidate();render()}catch(e){message(e.message)}}
function csv(text){const rows=[];let row=[],cell='',quote=false;for(let i=0;i<text.length;i++){const c=text[i];if(c==='"'){if(quote&&text[i+1]==='"'){cell+='"';i++}else quote=!quote}else if(!quote&&(c===','||c==='\n')){row.push(cell.replace(/\r$/,''));cell='';if(c==='\n'){rows.push(row);row=[]}}else cell+=c}if(quote)throw Error('Незакрытые кавычки CSV');row.push(cell.replace(/\r$/,''));if(row.some(Boolean))rows.push(row);return rows}
async function importCSV(file){try{if(!file||file.size>5000000)throw Error('Выберите CSV до 5 МБ');const rows=csv((await file.text()).replace(/^\uFEFF/,''));const head=rows.shift()||[];const fields=['id','model','cpu','ram_gib','region','price_rub','url'];if(fields.some(k=>!head.includes(k)))throw Error('Поля CSV: '+fields.join(', '));const data=rows.filter(r=>r.some(Boolean)).map((r,i)=>{const o=Object.fromEntries(head.map((k,n)=>[k,r[n]]));if(r.length!==head.length||!o.id||!o.region||!o.model||!o.cpu||!Number.isFinite(+o.price_rub)||+o.price_rub<=0||!Number.isFinite(+o.ram_gib)||+o.ram_gib<=0||!/^https?:\/\//.test(o.url))throw Error('Ошибка строки '+(i+2));return o});state.listings=data;invalidate();render();message('Загружено объявлений: '+data.length)}catch(e){message(e.message)}}
function price(){const d=state.device?.device;if(!d)return message('Загрузите диагностику');const region=document.getElementById('region').value;const seen=new Set();const matches=state.listings.filter(r=>r.region===region&&r.model.trim().toLowerCase()===d.model.trim().toLowerCase()&&r.cpu.trim().toLowerCase()===d.cpu.trim().toLowerCase()&&Math.abs(+r.ram_gib-d.ram_gib)<=.5&&!seen.has(r.id)&&seen.add(r.id));if(matches.length<3){state.price=null;return message('Найдено '+matches.length+' аналогов. Нужно минимум 3.')}const prices=matches.map(r=>+r.price_rub).sort((a,b)=>a-b),mid=Math.floor(prices.length/2);state.price={value:prices.length%2?prices[mid]:(prices[mid-1]+prices[mid])/2,matches};state.draft='';render();message('Медиана цен предложений. Поправка на состояние аналогов пока отсутствует.')}
function draft(){const d=state.device?.device;if(!d)return message('Загрузите диагностику');state.draft=`Продам ${d.model}.\nПроцессор ${d.cpu}. ОЗУ ${d.ram_gib} ГиБ.\n${state.inspection?.notes||'Внешний осмотр не заполнен.'}\n${state.device.battery_wear_pct!=null?'Износ батареи '+state.device.battery_wear_pct+'%.':''}\n${state.price?'Цена '+state.price.value+' руб.':''}`;render()}
function render(){document.getElementById('tabs').innerHTML=names.map((n,i)=>`<a href="#${i}" ${i===page?'aria-current="page"':''}>${n}</a>`).join('');let html='';if(page===0)html=`<input type="file" accept=".json" onchange="importJSON(this.files[0])"><p>Источник: ${state.device?(state.device.demo?'демонстрация':'JSON-файл'):'нет данных'}</p><pre>${esc(JSON.stringify(state.device?.device||{},null,2))}</pre>${button('Начать диагностику','start()')}${button('Повторить проверку','start()')}${button('Остановить',"stop();message('Проверка остановлена')")}<progress max="100" value="${step}"></progress>`;
if(page===1)html=`<div class="grid">${angles.map((a,i)=>`<section><h2>${a}</h2>${state.photos[i]?`<img style="width:100%;height:160px;object-fit:contain" src="${state.photos[i]}">`:'<p>Нет фотографии</p>'}<label>Вставить фото<input type="file" accept="image/jpeg,image/png,image/webp" onchange="photo(${i},this.files[0])"></label>${button('Удалить',`state.photos[${i}]=null;resetPhotoAnalysis();state.inspection=null;invalidate();render()`)}</section>`).join('')}</div><p>Загружено ${state.photos.filter(Boolean).length} из 6.</p><button id="analyze-photos" onclick="analyzePhotos()">Проанализировать фотографии</button><p id="photo-analysis" role="status"></p><h2>Ручной осмотр</h2><label>Косметические замечания<input id="cosmetic" type="number" min="0" max="100" value="0"></label><label>Серьёзные повреждения (штраф 8 баллов за каждое)<input id="damage" type="number" min="0" max="100" value="0"></label><label>Описание замечаний<textarea id="notes">${esc(state.inspection?.notes||'')}</textarea></label>${button('Сохранить ручной осмотр','inspect()')}`;
if(page===2){const r=report();html=`<h2>${r.score??'—'} / 100</h2><p>Полнота данных ${r.coverage}. Источник ${esc(r.source)}.</p>${r.blocks.map(b=>`<section><h2>${b[0]} ${b[1]} / ${b[2]}</h2><details><summary>Что это значит?</summary>Баллы по правилам ПР6. Отсутствующие блоки исключаются из расчёта.</details></section>`).join('')}<p>Клавиатура, камера и порты не проверялись. Полнота данных не подтверждает точность измерений.</p>${button('Сохранить отчёт',"save('report.json',JSON.stringify(report(),null,2),'application/json')")}${button('Экспорт в PDF','window.print()')}`}
if(page===3)html=`<p><a href="http://127.0.0.1:8000/valuation">Открыть оценку с проверкой дат, состояния и источников</a> (запустите Start-Assessment.cmd).</p><p>Ниже — прежний ручной калькулятор медианы. Он не проверяет актуальность объявлений и не рассчитывает поправки на состояние; его результат не является текущей рыночной оценкой.</p><p>CSV в рублях: id,model,cpu,ram_gib,region,price_rub,url</p><input type="file" accept=".csv" onchange="importCSV(this.files[0])"><select id="region">${[...new Set(state.listings.map(r=>r.region))].map(r=>`<option>${esc(r)}</option>`).join('')}</select>${button('Рассчитать стоимость','price()')}${button('Обновить данные','price()')}<h2>${state.price?state.price.value+' ₽':'Цена не рассчитана'}</h2>${state.price?.matches.map(r=>`<p><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.model)} — ${esc(r.price_rub)} ₽</a></p>`).join('')||''}`;
if(page===4)html=`${button('Сформировать объявление','draft()')}<textarea id="draft" rows="12" oninput="state.draft=this.value">${esc(state.draft)}</textarea><div class="grid">${state.photos.filter(Boolean).map(p=>`<img src="${p}" style="max-width:100%;height:130px;object-fit:contain">`).join('')}</div>${button('Скопировать текст','copyDraft()')}${button('Сохранить',"save('advertisement.txt',state.draft)")}<a href="https://www.avito.ru/additem" target="_blank" rel="noopener">Открыть Авито</a>`;
document.getElementById('screen').innerHTML=`<h1>${names[page]}</h1><p id="message" role="status"></p><section>${html}</section>`;showPhotoAnalysis()}
function inspect(){const a=+document.getElementById('cosmetic').value,b=+document.getElementById('damage').value;if(!Number.isInteger(a)||!Number.isInteger(b)||a<0||b<0||a>100||b>100)return message('Количество должно быть целым от 0 до 100');state.inspection={penalty:a*3+b*8,notes:document.getElementById('notes').value};invalidate();message('Ручной осмотр сохранён')}
async function copyDraft(){try{await navigator.clipboard.writeText(state.draft);message('Текст скопирован')}catch{document.getElementById('draft').select();message('Нажмите Ctrl+C для копирования выделенного текста')}}
function renderCurrentTab() {
    const index = Number(location.hash.slice(1));
    page = Number.isInteger(index) && index >= 0 && index < names.length ? index : 0;
    render();
}
window.addEventListener('hashchange', renderCurrentTab);
renderCurrentTab();
