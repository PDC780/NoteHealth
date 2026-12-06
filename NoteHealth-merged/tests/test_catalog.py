import unittest,tempfile,random,csv
from pathlib import Path
from unittest.mock import patch
from PIL import Image
import catalog as c
import viewer

class Catalog(unittest.TestCase):
 def setUp(self):
    tmp=tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.root=Path(tmp.name)
    p=patch.object(c,'ROOT',self.root)
    p.start()
    self.addCleanup(p.stop)
    self.db=c.connect()
    self.addCleanup(self.db.close)
 def add(self,i,rights='train',review='verified'):
    key='L'+str(i)
    c.put(self.db,'laptops',dict(laptop_id=key,score100='0',review=review,model='Test'))
    for j in range(2):
        Image.frombytes('L',(180,180),random.Random(2*i+j).randbytes(180**2)).save(self.root/'x.png')
        c.put(self.db,'photos',dict(laptop_id=key,path='x.png',rights=rights,permission='test',review='verified',view='lid'),self.root)
 def test_split_and_permissions(self):
    for i in range(10): self.add(i)
    self.add(10,'store')
    self.add(11,review='pending')
    c.export(self.db)
    groups=[]
    for name in ['train','validation','test']:
        with (self.root/'datasets'/(name+'.csv')).open(encoding='utf-8-sig') as f: rows=list(csv.DictReader(f))
        self.assertTrue(all(r['score']=='1' for r in rows))
        groups.append(set(r['laptop_id'] for r in rows))
    self.assertEqual(list(map(len,groups)),[8,1,1])
    self.assertEqual(set.union(*groups),{'L'+str(i) for i in range(10)})
 def test_duplicates(self):
    self.add(1)
    c.put(self.db,'laptops',dict(laptop_id='X'))
    with self.assertRaises(ValueError): c.put(self.db,'photos',dict(laptop_id='X',path='x.png',rights='train',permission='test'),self.root)
 def test_import_and_view(self):
    c.write('laptops.csv',c.FIELDS['laptops'],[dict(laptop_id='A',model='<test>')])
    for _ in range(2): c.ingest(self.db,self.root)
    self.assertEqual(len(c.rows(self.db,'laptops')),1)
    self.assertIn('&lt;test&gt;',viewer.page({'id':'A'}))
    self.assertNotIn('id=A',viewer.page({'q':'missing'}))
