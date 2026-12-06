import sys
from pathlib import Path
from html import escape
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from catalog import ROOT,connect,rows
db=connect()
pics=rows(db,'photos')
def e(x): return escape(x or '')
def link(url,title):
    return f'<a target="_blank" rel="noreferrer" href="{e(url)}">{title}</a> ' if (url or '').startswith(('https://','http://')) else ''
s="""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>NoteHealth · Каталог</title>
<style>body{max-width:920px;margin:auto;padding:24px;background:#edf3f6;color:#18384b;font:16px/1.5 system-ui}article{background:white;border-radius:14px;padding:20px;margin:16px 0}input{padding:14px;width:90%;font:inherit}a{color:#00696b;margin-right:8px}h2{margin:6px 0}small{color:#506677}</style>
<h1>NoteHealth · Каталог</h1><p>Цены и дефекты указаны по публикациям. Баллы отражают предварительную оценку внешнего вида по тексту. Доступность предложений неизвестна. Для открытия ссылок нужен интернет.</p>
<input placeholder="Найти модель, город, площадку или дефект" oninput="for(const a of document.querySelectorAll('article'))a.hidden=!a.textContent.toLowerCase().includes(this.value.toLowerCase())">"""
for r in sorted(rows(db,'laptops'),key=lambda x:bool(x['score100']),reverse=True):
    k=r['laptop_id']
    s+=f'<article><small>{e(r["platform"])} · {e(r["city"])} · {e(r["listing_status"])} · {e(k)}</small><h2>{e(r["brand"])} {e(r["model"])}</h2>'
    s+=e(r['price_rub']+' ₽' if r['price_rub'] else 'Цена неизвестна')+' · '+e(r['score100']+'/100 по описанию' if r['score100'] else 'Без оценки')+'<p>'+e(r['summary'])+'</p>'+link(r['source'],'Объявление')
    if r['evidence']!=r['source']: s+=link(r['evidence'],'Источник')
    for i,p in enumerate([p for p in pics if p['laptop_id']==k],1):s+=link(p['url'],'Фото '+str(i))
    s+='</article>'
(ROOT/'Catalog.html').write_text(s,encoding='utf8')
