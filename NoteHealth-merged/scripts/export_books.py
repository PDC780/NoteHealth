import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from catalog import *
db=connect()
summary={'Сводка':[['Показатель','Значение']]+export(db)+[['Источник','Авито, Юла, Telegram'],['Статус','Актуальность не проверена'],['Пустая ячейка','Нет данных'],['Цена','Историческая, в рублях']]}
photos=rows(db,'photos')
defects=rows(db,'defects')
main=[['ID','Площадка','Бренд','Модель','Город','Цена, ₽','Внешний вид, ориентир / 100','Описание продавца в пересказе','Заявленные дефекты','Статус в источнике','Объявление','Первое фото','Ссылок на фото','Основание оценки']]
for r in sorted(rows(db,'laptops'),key=lambda x:(x['platform'] or '',x['brand'] or ''),reverse=True):
    k=r['laptop_id']
    pics=[x['url'] for x in photos if x['laptop_id']==k and x['url']]
    issues=[x['kind']+' ('+x['location']+')' for x in defects if x['laptop_id']==k]
    main.append([k,r['platform'],r['brand'],r['model'],r['city'],int(r['price_rub']) if r['price_rub'] else None,int(r['score100']) if r['score100'] else None,r['summary'],' • '.join(issues),r['listing_status'],r['source'],next(iter(pics),None),len(pics),r['score_basis']])
fresh=[r for r in main[1:] if r[0].startswith('G26_')]
groups=Counter(r[10].split('/')[3] for r in fresh)
summary['Сводка'].extend([['Новые · '+k,v] for k,v in groups.most_common()])
tabs={'Каталог':main,'Новые 100':[main[0]+['Канал']]+[r+[r[10].split('/')[3]] for r in fresh],**summary}
for t,title in zip(FIELDS,['Ноутбуки','Фото','Дефекты']):
    cols=FIELDS[t]
    def val(k,v):
        return int(v) if v and v.isdigit() and k in 'price_rub year cores threads ram_gb storage_gb hz score100 cycles ram_mhz'.split() else v or None
    tabs[title]=[cols]+[[val(k,r[k]) for k in cols] for r in rows(db,t)]
Path(sys.argv[1]).write_text(json.dumps({'database/laptops.xlsx':tabs,'reports/statistics.xlsx':summary},ensure_ascii=False),encoding='utf8')
