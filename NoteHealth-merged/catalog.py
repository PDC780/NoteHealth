"""Local catalog. CSV input, SQLite storage, reproducible training exports."""
import csv, hashlib, re, sqlite3, json, random
from collections import Counter
from pathlib import Path
from PIL import Image, ImageOps, ImageStat, ImageFilter

ROOT=Path(__file__).resolve().parent
FIELDS={
'laptops':'laptop_id brand model city price_rub source evidence collected summary origin review score100 confidence technical year cpu cores threads gpu vram_gb ram_gb ram_type ram_mhz storage storage_gb storage_health screen_inches resolution hz panel battery_wear cycles runtime repairs overheating accessories field_sources diagnostic_json',
'photos':'laptop_id path url view rights permission review quality digest',
'defects':'laptop_id kind location severity origin review note'}
FIELDS={k:v.split() for k,v in FIELDS.items()}
FIELDS['laptops'] += ['platform','listing_status','score_basis']
LABEL='laptop_id path view score defects model comment source'.split()
VIEWS='lid keyboard screen ports bottom damage other'.split()

def connect():
    for folder in ['database','data/photos','datasets','reports','models']:
        (ROOT/folder).mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(ROOT/'database/laptops.db')
    db.row_factory=sqlite3.Row
    db.execute('pragma foreign_keys=on')
    for t,cols in FIELDS.items():
        extra={'laptops':'primary key(laptop_id),unique(source)','photos':'unique(digest),unique(laptop_id,url),foreign key(laptop_id) references laptops','defects':'unique(laptop_id,kind,location),foreign key(laptop_id) references laptops'}[t]
        db.execute('create table if not exists '+t+' ('+', '.join(c+' text' for c in cols)+','+extra+')')
    existing={r[1] for r in db.execute('pragma table_info(laptops)')}
    for col in FIELDS['laptops']:
        if col not in existing: db.execute('alter table laptops add column '+col+' text')
    return db

def rows(db,t):
    return [dict(r) for r in db.execute('select * from '+t+' order by laptop_id')]

def put(db,t,r,base=None):
    d={k:str(r.get(k) or '').strip() for k in FIELDS[t]}
    key=d['laptop_id']
    if not re.fullmatch('[A-Za-z0-9_-]{1,64}',key): raise ValueError('Укажите laptop_id')
    d['review']=d['review'] or 'pending'
    if t=='laptops':
        if d['score100'] and int(d['score100']) not in range(101): raise ValueError('Балл от 0 до 100')
        if d['price_rub'] and int(d['price_rub'])<0: raise ValueError('Цена в рублях')
        d['source']=d['source'].split('?')[0].rstrip('/') or None
        if d['diagnostic_json']: json.loads(d['diagnostic_json'])
    if t=='photos':
        d['view']=d['view'] or 'other'
        if d['view'] not in VIEWS: raise ValueError('Неизвестный ракурс')
        d['url']=d['url'] or None
        d['digest']=None
        if d['path']:
            if d['rights'] not in ('store','train') or not d['permission']: raise ValueError('Укажите право хранения и основание')
            p=(base/d['path']).resolve()
            if not p.is_relative_to(base.resolve()): raise ValueError('Фото вне папки импорта')
            with Image.open(p) as im:
                if im.width*im.height>40000000: raise ValueError('Слишком большое фото')
                img=ImageOps.exif_transpose(im).convert('RGB')
            digest=hashlib.sha256(str(img.size).encode()+img.tobytes()).hexdigest()
            d['digest']=digest
            dest=ROOT/'data/photos'/key/(digest+'.png')
            d['path']=dest.relative_to(ROOT/'data').as_posix()
            thumb=img.copy()
            thumb.thumbnail((512,512))
            gray=thumb.convert('L')
            if min(img.size)<160: d['quality']='small'
            elif ImageStat.Stat(gray).stddev[0]<8: d['quality']='low_detail'
            elif ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES).crop((2,2,gray.width-2,gray.height-2))).var[0]<40: d['quality']='blur_review'
            else: d['quality']='ok'
            old=db.execute('select laptop_id from photos where digest=?',(digest,)).fetchone()
            if old and old[0]!=key: raise ValueError('Повтор фотографии другого устройства')
            dest.parent.mkdir(exist_ok=True)
            img.info.clear()
            img.save(dest)
        elif not d['url']: raise ValueError('Нужен путь или ссылка')
    conflict={'laptops':'laptop_id','photos':'digest' if d.get('digest') else 'laptop_id,url','defects':'laptop_id,kind,location'}[t]
    db.execute('insert into '+t+' values ('+','.join('?' for _ in d)+') on conflict('+conflict+') do update set '+','.join(k+'=excluded.'+k for k in d if k!='laptop_id'),tuple(d.values()))

def ingest(db,folder):
    with db:
        for t in FIELDS:
            p=folder/(t+'.csv')
            if not p.exists(): continue
            with p.open(encoding='utf-8-sig',newline='') as f:
                for n,r in enumerate(csv.DictReader(f),2):
                    try: put(db,t,r,folder)
                    except Exception as e: raise ValueError(f'{p.name}, строка {n}: {e}') from e
    export(db)

def write(p,cols,items):
    with (ROOT/p).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=cols)
        w.writeheader()
        w.writerows(items)

def band(v):
    if v in (None,''): return 'Не оценено'
    return next(s for a,s in [(95,'95–100'),(85,'85–94'),(70,'70–84'),(55,'55–69'),(40,'40–54'),(20,'20–39'),(0,'0–19')] if int(v)>=a)

def export(db):
    data={t:rows(db,t) for t in FIELDS}
    for t,items in data.items(): write('database/'+t+'.csv',FIELDS[t],items)
    laptops={r['laptop_id']:r for r in data['laptops']}
    groups={}
    for p in data['photos']:
        k=p['laptop_id']
        r=laptops[k]
        if not (p['rights']=='train' and p['permission'] and p['review']==r['review']=='verified' and p['quality']=='ok' and r['score100'] and p['path'] and (ROOT/'data'/p['path']).is_file()): continue
        defects=';'.join(x['kind']+':'+x['severity'] for x in data['defects'] if x['laptop_id']==k and x['review']=='verified' and x['origin']=='photo')
        score=1+sum(int(r['score100'])>=v for v in (40,55,70,85))
        groups.setdefault(k,[]).append(dict(laptop_id=k,path=p['path'],view=p['view'],score=score,defects=defects,model=r['model'],comment=r['score100']+'/100',source=r['source']))
    keys=sorted(groups)
    random.Random(42).shuffle(keys)
    n=len(keys)
    h=int(n*.1+.5)
    for name,ids in [('train',keys[2*h:]),('validation',keys[:h]),('test',keys[h:2*h])]:
        items=[p for k in ids for p in groups[k]]
        write('datasets/'+name+'.csv',LABEL,items)
        if name=='train': write('data/labels.csv',LABEL,items)
    stats=[['Карточки',len(laptops)],['Модели с указанным названием',len({(x['brand'].lower(),x['model'].lower()) for x in laptops.values() if x['model']})],['Локальные фото',sum(bool(x['path']) for x in data['photos'])],['Записи о дефектах',len(data['defects'])],['Допущено устройств',n],['Допущено фото',sum(map(len,groups.values()))],['Обучение / проверка / тест',f'{n-2*h} / {h} / {h}']]
    for label,values in [('Бренд',(x['brand'] or 'Не указан' for x in laptops.values())),('Состояние',(band(x['score100']) for x in laptops.values()))]:
        stats.extend([[label+' · '+k,v] for k,v in Counter(values).most_common()])
    stats.extend([['Ссылки на фото',sum(bool(x['url']) for x in data['photos'])],
                  ['Оценки внешнего вида',sum(bool(x['score100']) for x in laptops.values())]])
    stats.extend([['Площадка · '+str(k),v] for k,v in Counter(x['platform'] for x in laptops.values()).items()])
    (ROOT/'reports/summary.json').write_text(json.dumps(stats,ensure_ascii=False),encoding='utf8')
    (ROOT/'reports/collection_report.md').write_text('# NoteHealth\n\nСрез на 6 декабря 2026 года. Цены из публикаций могут устареть. Пустое поле означает отсутствие данных.\n\n## Авито\n\nПрежние карточки сохранены. Доступ ограничен HTTP 429. Записи link восстановлены по адресам.\n\n## Юла\n\nИспользованы заголовки и доступные описания. Статус продажи взят из индексированной версии. Ссылки на изображения ведут к обложкам.\n\n## Барахолки Telegram\n\nК прежним публикациям ITbarakholka и devicemoscow добавлены 100 карточек из 10 других местных групп и торговых каналов. Они отмечены префиксом G26_ и вынесены на лист «Новые 100». Город может означать регион группы. Цены относятся к датам публикаций с февраля 2023 по декабрь 2026 года. Повторные посты и неоднозначные оптовые предложения пропускались. Ссылки на изображения могут истечь.\n\n## VK Товары\n\nПубличные страницы вернули общую страницу VK без данных товара. Подтверждённых карточек нет.\n\n## Барахолки VK\n\nПроверенные ссылки на стены не дали читаемого объявления о продаже ноутбука. Карточки не добавлены.\n\n## Методика\n\nОписания сокращены и обезличены. Баллы предложены по словам продавцов без осмотра фото. Это ориентир внутри диапазона шкалы README. Разница в несколько баллов ненадёжна. Технические жалобы учитываются отдельно. Одинаковые модели могут иметь разные написания. Копирование и обучение по ссылкам не разрешены в базе до подтверждения прав.\n\n## Сводка\n\n'+'\n'.join(f'- {k} — {v}' for k,v in stats),encoding='utf8')
    return stats
