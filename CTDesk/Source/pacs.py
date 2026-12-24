"""Study Root query/retrieve. No C-ECHO, upload or persistent listener."""
import os
import audit
import threading
from pathlib import Path
from dataclasses import dataclass
from contextlib import contextmanager
from uuid import uuid4

from pydicom import Dataset
from pydicom.uid import UID
from pynetdicom import AE, evt
from pynetdicom.sop_class import (StudyRootQueryRetrieveInformationModelFind as FIND,
                                  StudyRootQueryRetrieveInformationModelMove as MOVE)

from ct import SYNTAX, CLASSES, Reference, build


@dataclass(frozen=True)
class Endpoint:
    host: str='127.0.0.1'
    port: int=4242
    remote: str='ORTHANC'
    local: str='CTDESK'
    bind: str='127.0.0.1'
    listen: int=11112
    store_ae: str=''


@contextmanager
def association(cfg, service):
    ae=AE(ae_title=cfg.local)
    ae.add_requested_context(service)
    audit.log('ASSOC','START')
    assoc=ae.associate(cfg.host,cfg.port,ae_title=cfg.remote)
    if not assoc.is_established:
        audit.log('ASSOC','REJECT')
        raise ConnectionError('关联失败，请核对 PACS 地址、AE 与服务支持')
    try:
        audit.log('ASSOC','OPEN')
        yield assoc
    finally:
        if assoc.is_established:
            assoc.release()
        audit.log('ASSOC','CLOSE')


def find(assoc, level, **attrs):
    q=Dataset()
    q.QueryRetrieveLevel=level
    q.SpecificCharacterSet='ISO_IR 192'
    for k,v in attrs.items():
        setattr(q,k,v)
    results=[]
    audit.log('C-FIND',level)
    for status,ds in assoc.send_c_find(q,FIND):
        code=getattr(status,'Status',None)
        if code in (0xFF00,0xFF01) and ds is not None:
            results.append(ds)
        elif code==0:
            audit.log('C-FIND',level,code=code,matched=len(results))
            return results
        else:
            audit.log('C-FIND',level,code=code,matched=len(results),errors=1)
            raise ValueError(f'C-FIND {level} 失败 · {hex(code) if code else "无有效状态"}')
    raise ValueError('查询无终态')


@audit.tracked
def search(cfg, patient='', name='', date='', accession=''):
    with association(cfg,FIND) as a:
        rows=find(a,'STUDY',PatientID=patient,PatientName=name,StudyDate=date,AccessionNumber=accession,
                  StudyInstanceUID='',StudyDescription='',ModalitiesInStudy='',NumberOfStudyRelatedInstances='')
        return [d for d in rows if not d.get('ModalitiesInStudy') or 'CT' in d.ModalitiesInStudy]


@audit.tracked
def series_list(cfg, study):
    with association(cfg,FIND) as a:
        return find(a,'SERIES',StudyInstanceUID=study,Modality='CT',SeriesInstanceUID='',
                    SeriesDescription='',BodyPartExamined='',SeriesNumber='',NumberOfSeriesRelatedInstances='')


def inventory(cfg, study, selected):
    errors=[]
    index={}
    with association(cfg,FIND) as a:
        for series in selected:
            sid=str(series.SeriesInstanceUID)
            rows=find(a,'IMAGE',StudyInstanceUID=study,SeriesInstanceUID=sid,SOPInstanceUID='',SOPClassUID='')
            for row in rows:
                uid=str(row.SOPInstanceUID)
                if not UID(uid).is_valid or (uid in index and index[uid]!=sid):
                    raise ValueError('实例 UID 无效或跨序列冲突')
                index[uid]=sid
            count=series.get('NumberOfSeriesRelatedInstances')
            if not rows or (count is not None and str(count) and int(count)!=len({r.SOPInstanceUID for r in rows})):
                errors.append('序列实例清单为空或与声明数不一致 '+sid)
    return index,errors


class Receiver:
    def __init__(self, folder, study, index, progress):
        self.folder=folder
        self.study=study
        self.index=index
        self.refs={}
        self.progress=progress
        self.lock=threading.Lock()
        self.batch=audit.run.get()
        self.errors=[]

    def log(self,phase,code):
        audit.log('C-STORE',phase,batch=self.batch,code=code,received=len(self.refs))
        return code

    def store(self,event):
        with self.lock:
            try:
                ds=event.dataset
                uid=str(ds.SOPInstanceUID)
                sid=str(ds.SeriesInstanceUID)
                if (not UID(uid).is_valid or ds.StudyInstanceUID!=self.study or self.index.get(uid)!=sid
                    or uid!=event.request.AffectedSOPInstanceUID or ds.SOPClassUID!=event.request.AffectedSOPClassUID
                    or ds.SOPClassUID not in CLASSES or ds.Modality!='CT'):
                    self.errors.append('拒绝清单外或身份冲突的 C-STORE')
                    return self.log('REJECT',0xA900)
                data=event.encoded_dataset()
                path=self.folder/(uid+'.dcm')
                if uid in self.refs:
                    if path.read_bytes()==data:
                        return self.log('REPEAT',0)
                    self.errors.append('同 UID 内容冲突 '+uid)
                    return self.log('CONFLICT',0xA900)
                tmp=path.with_suffix('.part')
                with tmp.open('wb') as out:
                    out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                tmp.replace(path)
                self.refs[uid]=Reference(path,sid,uid,str(ds.SOPClassUID))
                self.progress(f'C-STORE 已落盘  {len(self.refs)} / {len(self.index)}')
                return self.log('SAVED',0)
            except Exception as e:
                self.errors.append('接收失败 '+str(e))
                return self.log('ERROR',0xA700 if isinstance(e,OSError) else 0xC210)


@audit.tracked
def retrieve(cfg, study, cache, selected=None, progress=lambda _:None):
    progress('正在获取 CT 序列与实例清单')
    if selected is None:
        selected=series_list(cfg,study)
    if not selected:
        raise ValueError('未找到 CT 序列')
    index,errors=inventory(cfg,study,selected)
    if not index:
        raise ValueError('PACS 未返回实例清单，无法核对调阅范围')
    folder=Path(cache).resolve()/uuid4().hex
    folder.mkdir(parents=True)
    sink=Receiver(folder,study,index,progress)
    ae=AE(ae_title=cfg.local)
    ae.require_called_aet=True
    ae.require_calling_aet=[cfg.store_ae or cfg.remote]
    for cls in CLASSES:
        ae.add_supported_context(cls,list(SYNTAX))
    srv=ae.start_server((cfg.bind,cfg.listen),block=False,evt_handlers=[(evt.EVT_C_STORE,sink.store)])
    audit.log('LISTEN','READY',expected=len(index))
    log=[f'IMAGE 清单 {len(index)} · C-STORE 目标 {cfg.local}']
    try:
        with association(cfg,MOVE) as a:
            for series in selected:
                q=Dataset()
                q.QueryRetrieveLevel='SERIES'
                q.StudyInstanceUID=study
                q.SeriesInstanceUID=series.SeriesInstanceUID
                final=None
                audit.log('C-MOVE','START')
                for st,_ in a.send_c_move(q,cfg.local,MOVE):
                    code=getattr(st,'Status',None)
                    if code is None or code==0xFF00:
                        continue
                    final=code
                    counts=[int(st.get('NumberOf'+k+'Suboperations') or 0)
                            for k in ('Completed','Failed','Warning')]
                    audit.log('C-MOVE','SERIES',code=code,completed=counts[0],failed=counts[1],warning=counts[2])
                    log.append(f'C-MOVE {q.SeriesInstanceUID} → 0x{code:04X} · 完成/失败/警告 {counts}')
                    expected_in_series=sum(1 for sid in index.values() if sid==str(q.SeriesInstanceUID))
                    if st.get('NumberOfCompletedSuboperations') is not None and counts[0]!=expected_in_series:
                        errors.append('C-MOVE 已完成子操作数与该序列清单不符')
                    if any(counts[1:]):
                        errors.append('存在失败或警告子操作')
                if final!=0:
                    errors.append(f'序列 {q.SeriesInstanceUID} 调阅终态非成功，核对目标 AE 映射')
    except Exception as e:
        audit.log('C-MOVE','ERROR')
        errors.append('C-MOVE 中断 '+str(e))
    finally:
        srv.shutdown()
        srv.server_close()
        audit.log('LISTEN','STOP',received=len(sink.refs))
    s=build('PACS',study,list(sink.refs.values()),index,progress)
    s.issues+=errors+sink.errors
    s.log+=log
    s.missing=len(set(index)-sink.refs.keys())
    if s.missing:
        s.issues.append(f'未收到 {s.missing} 个 SOP 实例')
    audit.log('RECONCILE','COMPLETE' if s.complete else 'PARTIAL',expected=len(index),received=len(s.received),
              missing=len(set(index)-s.received),frames=len(s.frames),errors=len(s.issues))
    return s
