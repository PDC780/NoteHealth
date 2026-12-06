"""Local catalog, runnable independently of the prediction service."""
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import parse_qs,urlsplit,quote
from html import escape
import statistics,webbrowser
import base64
import json
import os
from contextlib import closing
import catalog
from catalog import *

def e(x): return escape(str(x or ''),quote=True)
def page(q):
    with closing(connect()) as db:
        return render_page(q, db)

def render_page(q, db):
    items=rows(db,'laptops')
    photos=rows(db,'photos')
    selected=next((r for r in items if r['laptop_id']==q.get('id')),None)
    s="""<!doctype html><html lang=ru><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>NoteHealth · Каталог</title>
<style>body{font:16px/1.55 system-ui;margin:4% auto;max-width:1100px;padding:16px;background:#f3f7fa;color:#143149}a{color:#006d72}article,form{background:white;padding:18px;border-radius:14px;margin:12px 0}input,button{padding:9px;border:1px solid #adbec7;border-radius:7px;max-width:95%}button{background:#006d72;color:white}label{display:inline-grid;width:245px;margin:6px}img{width:210px;vertical-align:top}small{color:#52677a}</style>
<a href="/app">NoteHealth · Проверка и отчёт</a>　<a href="/">Каталог</a>　<a href="/?new=1">Добавить устройство</a><h1>Каталог ноутбуков</h1>
    <form>Поиск по модели, городу или характеристикам """+f'<input name=q value="{e(q.get("q"))}"> Баллы <input name=band placeholder="85–94" value="{e(q.get("band"))}"> <button>Найти</button></form>'
    if selected or 'new' in q:
        r=selected or {}
        s+='<details open><summary>Оценить состояние и изменить карточку</summary><p>Внесите оценку внешнего вида от 0 до 100 в score100, обоснование в score_basis. Технические замечания сохраните в technical. После проверки измените review на verified.</p><form method=post>'+''.join('<label>'+k+'<input name="'+k+'" value="'+e(r.get(k))+'" '+('readonly' if selected and k=='laptop_id' else '')+'></label>' for k in FIELDS['laptops'])+'<button>Сохранить</button></form></details>'
        if selected:
            k=r['laptop_id']
            s=s.replace('<details open>',f'<article><a href="http://127.0.0.1:8766/?key={k}">📷 Подключить телефон и открыть галерею</a></article><details>')
            for d in [x for x in rows(db,'defects') if x['laptop_id']==k]+[{'laptop_id':k}]:
                s+='<form method=post>Дефект <input type=hidden name=table value=defects>'+''.join('<label>'+f+'<input name="'+f+'" value="'+e(d.get(f))+'"></label>' for f in FIELDS['defects'])+'<button>Записать дефект</button></form>'
            for p in photos:
                if p['laptop_id']==k and p['digest']:
                    s+=f'<form method=post><img src="/{p["path"]}"><input type=hidden name=table value=photos><input type=hidden name=laptop_id value="{k}"><input type=hidden name=digest value="{p["digest"]}"> Ракурс <input name=view value="{e(p["view"])}"> Проверка <input name=review value="{e(p["review"])}"> {e(p["quality"])} <button>Сохранить</button></form>'
            def match(x):
                return sum(w for k,w in [('model',6),('brand',2),('cpu',2),('ram_gb',1),('storage_gb',1),('gpu',2)] if r[k] and r[k].casefold()==x[k].casefold())
            similar=sorted([x for x in items if x!=r and match(x)],key=match,reverse=True)[:8]
            items=[r]+similar
            prices=[int(x['price_rub']) for x in similar if x['price_rub'] and r['model'] and (x['brand'],x['model'])==(r['brand'],r['model'])]
            s+='<h2>Устройство и похожие предложения</h2>Медиана исторических цен той же модели среди показанных аналогов — '+(str(statistics.median(prices))+' ₽, предложений '+str(len(prices)) if prices else 'нет данных')
    for r in items:
        if q.get('q','').lower() not in str(r).lower() or (q.get('band') and q['band']!=band(r['score100'])): continue
        k=r['laptop_id']
        s+=f'<article><a href="/?id={k}"><b>{e(r["brand"])} {e(r["model"])} · {k}</b></a>　{e(r["city"])}　{e(r["price_rub"])+" ₽" if r["price_rub"] else "Цена неизвестна"}<br>{e(r["summary"])}<br><small>{band(r["score100"])} · {e(r["review"])} · {e(r["origin"])}</small> '
        s+='<p>'+e(r.get('platform'))+' · '+e(r.get('listing_status'))+' · '+(e(r['score100'])+'/100' if r['score100'] else 'Без оценки')+' · '+e(r.get('confidence'))+'</p>'
        for field,title in [('source','Объявление'),('evidence','Публикация')]:
            if (r[field] or '').startswith(('https://','http://')): s+=f'<a href="{e(r[field])}">{title}</a> '
        for p in photos:
            if p['laptop_id']==k and (p['url'] or '').startswith('https://'): s+='<a href="'+e(p['url'])+'" target="_blank" rel="noreferrer">Фото ↗</a> '
            if p['laptop_id']==k and p['path']: s+='<img src="/'+quote(p['path'])+'" alt="'+e(p['view'])+'">'
        s+='</article>'
    return s
class Handler(BaseHTTPRequestHandler):
    def reply(self,b,m='text/html; charset=utf-8',status=200,*,no_store=False):
        self.send_response(status)
        self.send_header('Content-Type',m)
        self.send_header('Content-Length',str(len(b)))
        if no_store:
            self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(b)
    def do_GET(self):
        if self.headers.get('Host')!='127.0.0.1:8765':return self.send_error(403)
        u=urlsplit(self.path)
        ui_files={'/app':'index.html','/app/':'index.html','/app/app.js':'app.js','/app/style.css':'style.css'}
        if u.path in ui_files:
            path=catalog.ROOT/'ui'/ui_files[u.path]
            if not path.is_file():return self.send_error(404)
            mime='text/javascript; charset=utf-8' if path.suffix=='.js' else 'text/css; charset=utf-8' if path.suffix=='.css' else 'text/html; charset=utf-8'
            return self.reply(path.read_bytes(),mime,no_store=True)
        if re.fullmatch('/photos/[A-Za-z0-9_-]+/(?:[a-z_]+/)?[a-f0-9]{64}[.]png',u.path):
            path=catalog.ROOT/'data'/u.path[1:]
            if not path.is_file():return self.send_error(404)
            return self.reply(path.read_bytes(),'image/png')
        self.reply(page(dict((k,v[0]) for k,v in parse_qs(u.query).items())).encode())
    def do_POST(self):
        if self.headers.get('Origin')!='http://127.0.0.1:8765': return self.send_error(403)
        if urlsplit(self.path).path == '/app/photo-analysis':
            return self.analyze_photos()
        try:
            r={k:v[0] for k,v in parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode()).items()}
            with closing(connect()) as db:
                with db:
                    if r.get('table')=='photos':
                        if r['view'] not in VIEWS: raise ValueError('Неизвестный ракурс')
                        db.execute('update photos set view=?,review=? where laptop_id=? and digest=?',(r['view'],r['review'],r['laptop_id'],r['digest']))
                    elif r.get('table')=='defects':
                        if not r.get('kind'): raise ValueError('Укажите вид дефекта')
                        put(db,'defects',r)
                    else: put(db,'laptops',r)
                export(db)
        except Exception as exc: return self.reply(e(exc).encode())
        self.send_response(303)
        self.send_header('Location','/?id='+r['laptop_id'])
        self.end_headers()

    def analyze_photos(self):
        status = 200
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 81_000_000:
                raise ValueError('Превышен допустимый размер фотографий')
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError('Некорректный запрос анализа')
            photos, views = data.get('photos'), data.get('views')
            if (not isinstance(photos, list) or not isinstance(views, list)
                    or not 1 <= len(photos) == len(views) <= 6
                    or any(not isinstance(value, str) for value in photos + views)):
                raise ValueError('Передайте от 1 до 6 фотографий с ракурсами')
            images = [base64.b64decode(photo, validate=True) for photo in photos]
            if any(not 0 < len(image) <= 10_000_000 for image in images):
                raise ValueError('Размер каждого изображения должен быть от 1 байта до 10 МБ')
            if os.environ.get("NOTEHEALTH_VISION") == "1":
                from photo_vision import assess
                result = assess(images, views)
            else:
                from app import predict
                result = predict(images, views)
        except ImportError:
            status = 503
            result = {'detail': 'Установите зависимости анализа из requirements.txt в окружение NoteHealth.'}
        except RuntimeError as exc:
            status = 503
            result = {'detail': str(exc)}
        except (ValueError, OSError) as exc:
            status = 400
            result = {'detail': str(exc)}
        self.reply(json.dumps(result, ensure_ascii=False).encode(), 'application/json; charset=utf-8', status, no_store=True)
if __name__=='__main__':
    server=HTTPServer(('127.0.0.1',8765),Handler)
    from transfer import serve
    serve()
    start_url = 'http://127.0.0.1:8765/app'
    if os.environ.get("NOTEHEALTH_VISION") == "1":
        start_url += '#1'
    webbrowser.open(start_url)
    server.serve_forever()
