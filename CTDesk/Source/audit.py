"""Scoped, allow-listed DIMSE event recording. No free-form patient data in logs."""
from contextlib import contextmanager
from contextvars import ContextVar
import datetime
import hashlib
import json
import sqlite3
import threading
import uuid
import zipfile
from collections import Counter
from pathlib import Path

run=ContextVar('operation',default='')
ALLOWED={'STUDY','SERIES','IMAGE','OPEN','CLOSE','ERROR','READY','START','REJECT',
         'SAVED','REPEAT','CONFLICT','COMPLETE','PARTIAL','UNREADABLE','STOP','EMPTY','QUERY'}
OPERATIONS={'ASSOC','C-FIND','C-MOVE','C-STORE','LISTEN','RECONCILE','DISC','VERIFY'}
COUNTERS={'matched','expected','received','completed','failed','warning','frames','missing','skipped',
          'duplicates','passed','unknown','errors','remaining','duration_ms'}


class Journal:
    def __init__(self,path=':memory:'):
        self.lock=threading.RLock()
        self.lost=0
        self.conn=sqlite3.connect(str(path),check_same_thread=False, isolation_level=None)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('PRAGMA synchronous=NORMAL')
        self.conn.execute('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, body TEXT NOT NULL)')

    def log(self,op,phase,*,batch='',code=None,**counts):
        try:
            if op not in OPERATIONS or phase not in ALLOWED or not set(counts)<=COUNTERS:
                raise ValueError('unsupported event field')
            token=batch or run.get()
            if token:
                token=uuid.UUID(token).hex[:12]
            row={'time':datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds'),
                 'batch':token,'operation':op,'stage':phase,
                 'status':None if code is None else f'0x{int(code):04X}',
                 **{k:int(v) for k,v in counts.items() if v is not None}}
            with self.lock:
                self.conn.execute('INSERT INTO events(body) VALUES (?)',(json.dumps(row),))
        except Exception:
            with self.lock:
                self.lost+=1

    def snapshot(self):
        with self.lock:
            return [dict(id=i,**json.loads(body)) for i,body in self.conn.execute('SELECT id,body FROM events ORDER BY id')],self.lost

    @staticmethod
    def lines(rows):
        for r in rows:
            counts='  '.join(f'{k}={v}' for k,v in r.items() if k in COUNTERS)
            yield f"{r['id']:04d}  {r['time']}  {r['batch'] or '-':12}  {r['operation']:<10}  {r['stage']:<11}  {r['status'] or '':6}  {counts}"

    def export(self,destination):
        rows,lost=self.snapshot()
        contents={'events.jsonl':''.join(json.dumps(r,sort_keys=True)+'\n' for r in rows).encode(),
                  'events.log':('\n'.join(self.lines(rows))+'\n').encode()}
        meta={'format':'CTDesk/2','events':len(rows),'dropped':lost,
              'operations':dict(Counter(r['operation'] for r in rows)),
              'sha256':{k:hashlib.sha256(v).hexdigest() for k,v in contents.items()}}
        with zipfile.ZipFile(Path(destination),'x',compression=zipfile.ZIP_DEFLATED) as z:
            for name,data in contents.items():
                z.writestr(name,data)
            z.writestr('manifest.json',json.dumps(meta,indent=2))
        return meta


journal=Journal()


def configure(path):
    global journal
    new=Journal(path)
    journal.conn.close()
    journal=new


@contextmanager
def operation():
    token=run.set(uuid.uuid4().hex)
    try:
        yield
    finally:
        run.reset(token)


def tracked(fn):
    from functools import wraps
    @wraps(fn)
    def call(*args,**kwargs):
        if run.get():
            return fn(*args,**kwargs)
        with operation():
            return fn(*args,**kwargs)
    return call


def log(op,phase,**fields):
    journal.log(op,phase,**fields)
