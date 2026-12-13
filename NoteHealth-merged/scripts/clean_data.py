import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from catalog import *
db=connect()
for r in rows(db,'photos'):
    if r['path'] and not (ROOT/'data'/r['path']).is_file(): print('Нет файла',r['path'])
    if r['quality']!='ok': print('Проверить',r['laptop_id'],r['quality'])
print(export(db))
