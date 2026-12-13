from contextlib import closing
import io,json,socket,threading,time,tempfile,unittest,sqlite3
from pathlib import Path
from unittest.mock import patch
import httpx,uvicorn
from websockets.sync.client import connect
from PIL import Image
import catalog,transfer as w

class Transfer(unittest.TestCase):
 def setUp(self):
    tmp=tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.root=Path(tmp.name)
    p=patch.object(catalog,'ROOT',self.root)
    p.start()
    self.addCleanup(p.stop)
    w.state.clear()
    with closing(w.database()) as db, db:
        for key in ['A','B']:catalog.put(db,'laptops',dict(laptop_id=key,model='Test'))
    db.close()
    self.pc=self.server(w.desktop)
    self.pc.headers['Origin']=w.ADMIN
    self.phone=self.server(w.phone)
 def server(self,app):
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',ws='websockets-sansio'))
    t=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True)
    t.start()
    self.addCleanup(lambda:(setattr(server,'should_exit',True),t.join(3),sock.close()))
    for _ in range(100):
        if server.started:break
        time.sleep(.02)
    c=httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=8)
    self.addCleanup(c.close)
    return c
 def control(self,action):
    return self.pc.post('/control',json=dict(action=action,key='A',ip='127.0.0.1',sid=w.state.get('sid')))
 def pair(self):
    invite=self.control('start').raise_for_status().json()
    self.assertEqual(Image.open(io.BytesIO(self.pc.get('/qr').content)).format,'PNG')
    data=dict(code=invite['code'],device='Test')
    self.phone.headers['Authorization']='Bearer '+self.phone.post('/join',json=data).raise_for_status().json()['token']
    self.assertEqual(self.phone.post('/join',json=data).status_code,403)
    self.assertEqual(self.phone.get('/status').json()['pair'],self.pc.get('/state?key=A').json()['pair'])
    self.assertEqual(self.send(b'bad').status_code,403)
    self.control('approve').raise_for_status()
 def send(self,raw):
    return self.phone.post('/upload',files={'photo':('../../bad.jpg',raw)},data=dict(angle='screen_off',key='B',created='2026-12-06T00:00:00Z'))
 def test_network(self):
    self.pair()
    for path in ['/state?key=A','/hardware','/docs','/qr','/openapi.json']:
        self.assertEqual(self.phone.get(path).status_code,404)
    self.assertEqual(self.send(b'bad').status_code,422)
    exif=Image.Exif();exif[274]=6;exif[315]='private'
    b=io.BytesIO();Image.new('RGB',(640,480)).save(b,'JPEG',exif=exif)
    with connect(str(self.pc.base_url).replace('http:','ws:').rstrip('/')+'/events?key=A',origin=w.ADMIN,proxy=None) as ws:
        self.assertFalse(json.loads(ws.recv(timeout=4))['items'])
        r=self.send(b.getvalue()).raise_for_status().json()
        self.assertIn('света',r['message'])
        self.assertTrue(self.send(b.getvalue()).json()['duplicate'])
        for _ in range(6):
            d=json.loads(ws.recv(timeout=4))
            if d and d['items']:break
        self.assertEqual(len(d['items']),1)
    path='/preview?digest='+r['digest']
    self.assertEqual(self.phone.get(path).status_code,200)
    self.phone.post('/finish').raise_for_status()
    self.assertEqual(self.phone.get(path).status_code,403)
    self.pair()
    self.assertEqual(self.phone.get(path).status_code,403)
    w.state.clear()
    self.assertEqual(len(self.pc.get('/state?key=A').json()['items']),1)
    with closing(w.database()) as db, db:
        row=db.execute('select * from photos').fetchone()
        self.assertEqual((row['laptop_id'],row['rights'],row['review']),('A','store','pending'))
        with Image.open(self.root/'data'/row['path']) as im:
            self.assertEqual(im.size,(480,640))
            self.assertFalse(im.getexif())
        self.assertFalse(w.gallery('B'))
 def test_formats_and_expiry(self):
    self.pair()
    for i,fmt in enumerate(['HEIF','WEBP','PNG']):
        b=io.BytesIO();Image.new('RGB',(600+i,500),'white').save(b,fmt)
        self.assertIn('пересвет',self.send(b.getvalue()).raise_for_status().json()['message'])
    w.state['until']=0
    self.assertEqual(self.phone.get('/status').status_code,403)
