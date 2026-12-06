import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from catalog import *
db=connect()
ingest(db,Path(sys.argv[1]).resolve())
