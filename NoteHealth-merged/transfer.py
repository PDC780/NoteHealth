"""Two independent HTTP surfaces. Only the phone API listens on the LAN."""
import asyncio, contextlib, io, ipaddress, json, os, secrets, socket, threading, time
from datetime import datetime,timezone
from pathlib import Path
import psutil,qrcode,uvicorn
from fastapi import FastAPI,Request,HTTPException,WebSocket,WebSocketDisconnect
from fastapi.responses import Response,FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from PIL import Image,ImageOps,ImageStat,ImageFilter
from pillow_heif import register_heif_opener
import catalog
register_heif_opener(thumbnails=False)
WEB=Path(__file__).parent/'wifi'
ADMIN='http://127.0.0.1:8766'
LIMIT=24*1024*1024
ANGLES='lid open screen_off screen_on keyboard touchpad left right front rear bottom hinges charger scratches damage other'.split()
VIEWS='lid other screen screen keyboard other ports ports ports ports bottom other other damage damage other'.split()
lock=threading.RLock()
state={}
addresses=['127.0.0.1']
scheme='http'
desktop,phone=[FastAPI(docs_url=None,redoc_url=None,openapi_url=None) for _ in range(2)]
desktop.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1'])

def fail(msg='Нет доступа',code=403):
    raise HTTPException(code,msg)

def active():
    if time.monotonic()>state.get('until',0):state.clear()
    return state.get('phase','idle')

def auth(token):
    if active()!='live' or not secrets.compare_digest(token.encode(),state['token'].encode()):fail('Подключитесь заново')
    state['seen']=time.monotonic()

def bearer(req):
    return req.headers.get('authorization','').removeprefix('Bearer ')

def admin(req):
    if req.headers.get('origin')!=ADMIN:fail()

def database():
    db=catalog.connect()
    db.execute('''create table if not exists captures(
      digest text primary key, laptop_id text references laptops, angle text, created text,
      received text, width integer,height integer,bytes integer,status text, warning text)''')
    return db

def card(key):
    with contextlib.closing(database()) as db:
        row=db.execute('select brand,model from laptops where laptop_id=?',(key,)).fetchone()
        if not row:fail('Карточка не найдена',404)
        return ' '.join(filter(None,[*row,key]))

def gallery(key,remote=False):
    with contextlib.closing(database()) as db:
        items=[dict(r) for r in db.execute('select digest,angle,warning,received,width,height from captures where laptop_id=? order by received desc',(key,))]
    return [r for r in items if not remote or r['digest'] in state['sent']]

def snapshot(key):
    with lock:
        phase=active()
        if state.get('key')!=key:phase='busy' if phase!='idle' else 'idle'
        data=dict(phase=phase,addresses=addresses,items=gallery(key),name=card(key))
        if phase in ('pending','live','invite'):
            data.update(device=state.get('device',''),pair=state.get('pair',''),online=time.monotonic()-state.get('seen',-100)<10,progress=state.get('progress',0),sid=state['sid'])
            if phase=='invite':data.update(url=state['url'],code=state['code'])
        return data

for app in (desktop,phone):
    @app.middleware('http')
    async def headers(req,call_next):
        if req.app is phone and req.client and not ipaddress.ip_address(req.client.host).is_private:
            return Response(status_code=403)
        res=await call_next(req)
        res.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; connect-src 'self' ws://127.0.0.1:8766; frame-ancestors 'none'; base-uri 'none'"})
        return res
    @app.get('/manifest.webmanifest')
    def manifest():return FileResponse(WEB/'manifest.webmanifest',media_type='application/manifest+json')
    @app.get('/icon.png')
    def icon():return FileResponse(WEB/'icon.png')
    @app.get('/ui.css')
    def css():return FileResponse(WEB/'ui.css')
    @app.get('/ui.js')
    def js():return FileResponse(WEB/'ui.js',media_type='text/javascript')
    @app.get('/')
    def home():return FileResponse(WEB/'index.html')

@desktop.get('/state')
def status(key:str):return snapshot(key)

@desktop.websocket('/events')
async def events(ws:WebSocket,key:str):
    if ws.headers.get('origin')!=ADMIN:return await ws.close()
    await ws.accept()
    last=None
    try:
        while True:
            current=await asyncio.to_thread(snapshot,key)
            if current!=last:await ws.send_json(current)
            else:await ws.send_json(None)
            last=current
            await asyncio.sleep(1)
    except (WebSocketDisconnect,RuntimeError,OSError):pass

@desktop.post('/control')
async def control(req:Request):
    admin(req)
    d=await req.json()
    key=d['key']
    with lock:
        phase=active()
        if d['action']=='start':
            if phase!='idle':fail('Сначала завершите текущую сессию',409)
            card(key)
            if d['ip'] not in addresses:fail()
            state.update(key=key,sid=secrets.token_hex(12),phase='invite',code=secrets.token_hex(8),url=scheme+'://'+d['ip']+':8767/',until=time.monotonic()+300,sent=set())
        elif key!=state.get('key') or d.get('sid')!=state.get('sid'):fail()
        elif d['action']=='approve' and phase=='pending':
            state.update(phase='live',until=time.monotonic()+7200)
        elif d['action']=='stop':state.clear()
        else:fail()
    return snapshot(key)

@desktop.get('/qr')
def qr():
    with lock:
        if active()!='invite':fail()
        b=io.BytesIO()
        qrcode.make(state['url']+'#'+state['code']).save(b,format='PNG')
        return Response(b.getvalue(),media_type='image/png')

@phone.post('/join')
async def join(req:Request):
    if req.headers.get('content-type')!='application/json' or not 0<int(req.headers.get('content-length','0'))<1024:fail()
    d=await req.json()
    with lock:
        if active()!='invite' or not secrets.compare_digest(str(d.get('code','')).encode(),state['code'].encode()):fail('Код истёк или уже использован')
        state.update(phase='pending',token=secrets.token_urlsafe(32),pair=secrets.token_hex(3),device=str(d.get('device','Телефон'))[:50],seen=time.monotonic(),until=time.monotonic()+180)
        del state['code']
        return dict(token=state['token'])

@phone.get('/status')
def mobile(req:Request):
    with lock:
        if active() not in ('pending','live') or bearer(req)!=state['token']:fail('Сессия закрыта. Отсканируйте новый QR-код.')
        state['seen']=time.monotonic()
        result=dict(phase=state['phase'],pair=state['pair'])
        if state['phase']=='live':
            key=state['key']
            result.update(key=key,name=card(key),items=gallery(key,True),sid=state['sid'])
        return result

@phone.post('/finish')
def finish(req:Request):
    with lock:
        auth(bearer(req))
        state.clear()
    return {'ok':True}

def thumb(key,digest):
    with contextlib.closing(database()) as db:
        row=db.execute('select path from photos where digest=? and laptop_id=?',(digest,key)).fetchone()
    if not row:fail()
    with Image.open(catalog.ROOT/'data'/row[0]) as im:
        im.thumbnail((640,480))
        b=io.BytesIO()
        im.convert('RGB').save(b,'JPEG',quality=82)
        return Response(b.getvalue(),media_type='image/jpeg')

@desktop.get('/preview')
def preview(key:str,digest:str):return thumb(key,digest)

@phone.get('/preview')
def remote_preview(req:Request,digest:str):
    with lock:
        auth(bearer(req))
        if digest not in state['sent']:fail()
        key=state['key']
    return thumb(key,digest)

def decode(raw):
    try:
        with Image.open(io.BytesIO(raw)) as src:
            if src.format not in ('JPEG','PNG','WEBP','HEIF') or src.width*src.height>52000000:fail('Формат или разрешение не поддерживается',422)
            taken=src.getexif().get_ifd(34665).get(36867) or src.getexif().get(306)
            im=ImageOps.exif_transpose(src).convert('RGB')
            im.info.clear()
    except (OSError,ValueError,TypeError,Image.DecompressionBombError):fail('Не удалось прочитать изображение. Попробуйте JPEG.',422)
    try:taken=datetime.strptime(str(taken),'%Y:%m:%d %H:%M:%S').isoformat()
    except ValueError:taken=None
    gray=im.convert('L')
    gray.thumbnail((512,512))
    issues=[]
    if min(im.size)<480:issues.append('Низкое разрешение')
    mean=ImageStat.Stat(gray).mean[0]
    if mean<38:issues.append('Мало света')
    if mean>225:issues.append('Возможен пересвет')
    if min(gray.size)>5 and ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES).crop((2,2,gray.width-2,gray.height-2))).var[0]<45:issues.append('Мало деталей или смаз')
    digest=catalog.hashlib.sha256(str(im.size).encode()+im.tobytes()).hexdigest()
    return im,taken,digest,' · '.join(issues)

def save(token,raw,angle,created,train):
    if angle not in ANGLES:fail('Неизвестный ракурс',422)
    im,taken,digest,warning=decode(raw)
    with lock,contextlib.closing(database()) as db:
        auth(token)
        key=state['key']
        old=db.execute('select laptop_id from photos where digest=?',(digest,)).fetchone()
        if old:
            if old[0]!=key:fail('Фото уже есть в другой карточке',409)
            state['sent'].add(digest)
            return dict(message='Этот снимок уже сохранён',digest=digest,duplicate=True,warning='')
        path=Path('photos')/key/angle/(digest+'.png')
        dest=catalog.ROOT/'data'/path
        dest.parent.mkdir(exist_ok=True,parents=True)
        tmp=dest.with_suffix('.part')
        try:
            im.save(tmp,'PNG',compress_level=2)
            os.replace(tmp,dest)
            with db:
                db.execute('insert into photos(laptop_id,path,view,rights,permission,review,quality,digest) values(?,?,?,?,?,?,?,?)',
                    (key,path.as_posix(),VIEWS[ANGLES.index(angle)],'train' if train else 'store','Выбор на телефоне','pending','review' if warning else 'ok',digest))
                db.execute('insert into captures values(?,?,?,?,?,?,?,?,?,?)',(digest,key,angle,taken or created,datetime.now(timezone.utc).isoformat(),im.width,im.height,dest.stat().st_size,'saved',warning))
        except Exception:
            tmp.unlink(missing_ok=True)
            dest.unlink(missing_ok=True)
            raise
        state['sent'].add(digest)
        state['progress']=0
        catalog.export(db)
        records=db.execute('select * from captures')
        catalog.write('database/captures.csv',[c[0] for c in records.description],[dict(r) for r in records])
        return dict(message=('Сохранено. '+warning).strip(),digest=digest,duplicate=False,warning=warning)

@phone.post('/upload')
async def upload(req:Request):
    token=bearer(req)
    with lock:auth(token)
    size=int(req.headers.get('content-length','0'))
    if not 0<size<=LIMIT+65536 or req.headers.get('transfer-encoding'):fail('Максимум 24 МиБ',413)
    from starlette.formparsers import MultiPartParser
    async def chunks():
        count=0
        async for chunk in req.stream():
            count+=len(chunk)
            if count>size:fail('Слишком большой файл',413)
            with lock:
                auth(token)
                state['progress']=int(100*count/size)
            yield chunk
    try:form=await MultiPartParser(req.headers,chunks(),max_files=1,max_fields=4).parse()
    except HTTPException:raise
    except Exception:fail('Некорректная форма',400)
    try:
        f=form.get('photo')
        if not hasattr(f,'read'):fail('Выберите фото',422)
        raw=await f.read(LIMIT+1)
        if len(raw)>LIMIT:fail('Максимум 24 МиБ',413)
        created=str(form.get('created',''))[:40]
        return await asyncio.to_thread(save,token,raw,str(form.get('angle','')),created,form.get('train')=='yes')
    finally:
        await form.close()
        with lock:
            if state.get('token')==token:state['progress']=0

def serve():
    global addresses,scheme
    addresses=list(dict.fromkeys(a.address for net in psutil.net_if_addrs().values() for a in net if a.family==socket.AF_INET and ipaddress.ip_address(a.address).is_private and not ipaddress.ip_address(a.address).is_loopback)) or ['127.0.0.1']
    tls={}
    if os.getenv('NOTEHEALTH_CERT') and os.getenv('NOTEHEALTH_KEY'):
        scheme='https'
        tls=dict(ssl_certfile=os.environ['NOTEHEALTH_CERT'],ssl_keyfile=os.environ['NOTEHEALTH_KEY'])
    def announce():
        from zeroconf import Zeroconf,ServiceInfo
        z=Zeroconf()
        service='_'+scheme+'._tcp.local.'
        z.register_service(ServiceInfo(service,'NoteHealth.'+service,addresses=[socket.inet_aton(ip) for ip in addresses],port=8767,server='notehealth-'+secrets.token_hex(3)+'.local.'))
        threading.Event().wait()
    threading.Thread(target=announce,daemon=True).start()
    for app,host,port,opts in [(desktop,'127.0.0.1',8766,{}),(phone,'0.0.0.0',8767,tls)]:
        threading.Thread(target=uvicorn.run,args=(app,),kwargs=dict(host=host,port=port,access_log=False,proxy_headers=False,**opts),daemon=True).start()
