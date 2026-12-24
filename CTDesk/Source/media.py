"""Follow directory record offsets without probing any referenced path at indexing time."""
from dataclasses import dataclass, field
from pathlib import Path
import audit
import re

from pydicom import dcmread
from pydicom.uid import MediaStorageDirectoryStorage

from ct import Reference, CLASSES, build


@dataclass
class Study:
    patient: str
    uid: str
    text: str
    entries: list = field(default_factory=list)


def index_disc(path):
    path = Path(path).resolve(strict=True)
    if path.name.upper()!='DICOMDIR':
        raise ValueError('请选取光盘根目录的 DICOMDIR')
    d = dcmread(path)
    if d.file_meta.MediaStorageSOPClassUID!=MediaStorageDirectoryStorage:
        raise ValueError('非 DICOM 文件集目录')
    records = {r.seq_item_tell:r for r in d.DirectoryRecordSequence}
    studies,seen = [],set()

    def walk(offset, patient='', study=None, series='', level=0):
        while offset:
            if offset in seen or offset not in records or level>16:
                raise ValueError('目录偏移损坏或存在循环')
            seen.add(offset)
            r = records[offset]
            kind = r.DirectoryRecordType
            p,s,t = patient,study,series
            if kind=='PATIENT':
                p=f"{r.get('PatientName','未知')}  ·  {r.get('PatientID','')}"
                s,t=None,''
            elif kind=='STUDY':
                s=Study(p,str(r.StudyInstanceUID),
                        f"{r.get('StudyDate','')}  {r.get('StudyDescription','')}")
                studies.append(s)
                t=''
            elif kind=='SERIES':
                t=str(r.SeriesInstanceUID)
            if s and 'ReferencedFileID' in r:
                s.entries.append((t,r))
            walk(r.get('OffsetOfReferencedLowerLevelDirectoryEntity',0),p,s,t,level+1)
            offset = r.get('OffsetOfTheNextDirectoryRecord',0)
    walk(d.OffsetOfTheFirstDirectoryRecordOfTheRootDirectoryEntity)
    return studies


def safe_path(root, file_id):
    parts = [file_id] if isinstance(file_id,str) else list(file_id or [])
    if not 1<=len(parts)<=8 or any(not re.fullmatch(r'[A-Za-z0-9_]{1,8}',v)
                                   or re.fullmatch(r'(?i:CON|AUX|NUL|PRN|COM[0-9]|LPT[0-9])',v) for v in parts):
        raise ValueError('拒绝越界或非法 File ID')
    root=Path(root).resolve(strict=True)
    p=root
    for part in parts:
        p=p/part
        if p.is_symlink() or p.is_junction():
            raise ValueError('拒绝链接引用')
    if not p.resolve().is_relative_to(root):
        raise ValueError('拒绝越界引用')
    return p


@audit.tracked
def open_disc(path, study, progress=lambda _:None):
    root=Path(path).resolve(strict=True).parent
    refs,errors,expected=[],[],set()
    skip=0
    for series,r in study.entries:
        cls=str(r.get('ReferencedSOPClassUIDInFile',''))
        if cls not in CLASSES:
            skip+=1
            continue
        sop=str(r.get('ReferencedSOPInstanceUIDInFile',''))
        expected.add(sop)
        try:
            refs.append(Reference(safe_path(root,r.ReferencedFileID),series,sop,cls))
        except (ValueError,OSError,TypeError) as e:
            errors.append(str(e))
    s=build('DICOMDIR',study.uid,refs,expected,progress)
    s.issues.extend(errors)
    s.skipped+=skip+len(errors)
    s.log.append(f'目录引用 {len(study.entries)} · 不支持的对象 {skip} · 拒绝引用 {len(errors)}')
    audit.log('DISC','COMPLETE' if s.complete else 'PARTIAL',expected=len(s.expected),received=len(s.received),
              missing=s.missing,skipped=s.skipped,frames=len(s.frames))
    return s
