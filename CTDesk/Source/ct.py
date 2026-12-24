"""Shared, read-only ViewerSession for both DICOM entry points."""
import io
import json
import math
import audit
from dataclasses import dataclass, field
from pathlib import Path
from collections import defaultdict
from functools import lru_cache

import numpy as np
from pydicom import dcmread
from pydicom.uid import (CTImageStorage, EnhancedCTImageStorage, ExplicitVRLittleEndian,
                         ImplicitVRLittleEndian, RLELossless, UID)

from pydicom.uid import (JPEG2000Lossless,JPEG2000,JPEGLSLossless,JPEGLSNearLossless,
                         JPEGLossless,JPEGLosslessSV1,JPEGBaseline8Bit,JPEGExtended12Bit)
from integrity import digest, check, KEYS

CLASSES = (CTImageStorage, EnhancedCTImageStorage)
LOSSY=(JPEG2000,JPEGLSNearLossless,JPEGBaseline8Bit,JPEGExtended12Bit)
SYNTAX = (ExplicitVRLittleEndian, ImplicitVRLittleEndian, RLELossless, JPEG2000Lossless,
          JPEGLSLossless, JPEGLossless, JPEGLosslessSV1, *LOSSY)


@dataclass
class Frame:
    path: Path
    sha256: str
    study: str
    series: str
    sop: str
    number: int
    instance: int
    label: str
    position: tuple | None
    orientation: tuple | None
    z: float | None
    spacing: tuple | None
    slope: float | None
    intercept: float | None
    unit: str
    padding: tuple | None
    photo: str
    stack: tuple
    window: tuple | None
    verdict: str = '未验证'
    detail: str = ''
    scheme: str = ''
    transfer: str = ''
    lossy: bool = False

    @property
    def key(self):
        return (self.sop, self.number)

    @property
    def hu_ok(self):
        return not self.lossy and self.unit == 'HU' and self.slope not in (None,0) and self.intercept is not None


@dataclass
class ViewerSession:
    source: str
    study: str
    patient_id: str = ''
    patient_name: str = ''
    date: str = ''
    description: str = ''
    stacks: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    expected: set = field(default_factory=set)
    log: list = field(default_factory=list)
    missing: int = 0
    skipped: int = 0
    marks: dict = field(default_factory=dict)

    @property
    def frames(self):
        return [f for s in self.stacks for f in s]

    @property
    def received(self):
        return {f.sop for f in self.frames}

    @property
    def complete(self):
        return bool(self.stacks) and not self.issues and self.expected == self.received


@dataclass(frozen=True)
class Reference:
    path: Path
    series: str
    sop: str
    cls: str = ''


def vector(v, n):
    try:
        a = tuple(map(float, v))
        if len(a) == n and all(map(math.isfinite, a)):
            return a
    except (TypeError,ValueError):
        pass
    return None


def scalar(v):
    try:
        x = float(v if isinstance(v,(float,int,str)) else v[0])
        return x if math.isfinite(x) else None
    except (ValueError,TypeError,IndexError):
        return None


def first(seq):
    return seq[0] if seq else None


def describe(ds, ref, sha, i):
    shared = first(ds.get('SharedFunctionalGroupsSequence'))
    per = ds.PerFrameFunctionalGroupsSequence[i] if 'PerFrameFunctionalGroupsSequence' in ds else None

    def attr(seq, key, fallback=None):
        for item in (per, shared):
            if item:
                group = first(item.get(seq))
                if group and key in group:
                    return group.get(key)
        return ds.get(key, fallback)

    pos = vector(attr('PlanePositionSequence','ImagePositionPatient'),3)
    ori = vector(attr('PlaneOrientationSequence','ImageOrientationPatient'),6)
    sp = vector(attr('PixelMeasuresSequence','PixelSpacing'),2)
    if sp and min(sp)<=0:
        sp = None
    z = None
    if pos and ori:
        normal = np.cross(ori[:3],ori[3:])
        if abs(np.linalg.norm(normal)-1)<0.001:
            z = float(np.dot(pos,normal))
    slope = scalar(attr('PixelValueTransformationSequence','RescaleSlope'))
    intercept = scalar(attr('PixelValueTransformationSequence','RescaleIntercept'))
    unit = str(attr('PixelValueTransformationSequence','RescaleType','')).upper().strip()
    typ = attr('CTImageFrameTypeSequence','FrameType',ds.get('ImageType',[]))
    multi = ds.get('MultienergyCTAcquisition','NO') == 'YES'
    if not unit and len(typ)>=3 and typ[0]=='ORIGINAL' and typ[2]!='LOCALIZER' and not multi:
        unit = 'HU'
    pad = ds.get('PixelPaddingValue')
    padding = tuple(sorted((int(pad),int(ds.get('PixelPaddingRangeLimit',pad))))) if pad is not None else None
    w = scalar(attr('FrameVOILUTSequence','WindowWidth'))
    c = scalar(attr('FrameVOILUTSequence','WindowCenter'))
    window = (w,c) if w and w>=1 and c is not None else None
    # Only collapse recognized spatial dimensions, never temporal/energy indices.
    dims = attr('FrameContentSequence','DimensionIndexValues',[])
    dims = [dims] if isinstance(dims,int) else list(dims or [])
    pointers = ds.get('DimensionIndexSequence',[])
    extra = tuple(int(v) for k,v in enumerate(dims)
                  if k>=len(pointers) or int(pointers[k].DimensionIndexPointer) not in (0x00209057,0x00200032))
    stack = (ref.series, str(ds.get('FrameOfReferenceUID','')), ori, sp, ds.Rows, ds.Columns,
             str(attr('FrameContentSequence','StackID','')),
             str(attr('FrameContentSequence','TemporalPositionIndex',ds.get('TemporalPositionIdentifier',''))),
             str(attr('CTXRayDetailsSequence','KVP','')), str(typ), extra, z is None,
             (ref.sop, i) if multi and not extra else None)
    return Frame(ref.path,sha,str(ds.StudyInstanceUID),ref.series,ref.sop,i+1,
                 int(ds.get('InstanceNumber') or 0),
                 f"{ds.get('SeriesNumber','–')}  {ds.get('SeriesDescription') or 'CT'}",
                 pos,ori,z,sp,slope,intercept,unit,padding,ds.PhotometricInterpretation,stack,window)


def decoded(ds):
    if ds.file_meta.TransferSyntaxUID not in SYNTAX:
        raise ValueError('不支持传输语法 '+str(ds.file_meta.TransferSyntaxUID))
    if ds.get('PhotometricInterpretation') not in ('MONOCHROME1','MONOCHROME2') or ds.SamplesPerPixel!=1:
        raise ValueError('仅支持单通道灰度 CT')
    count = int(ds.get('NumberOfFrames',1))
    if count<1 or int(ds.Rows)*int(ds.Columns)*count>268435456:
        raise ValueError('帧数无效或单实例过大')
    a = ds.pixel_array.reshape(count,ds.Rows,ds.Columns)
    a.flags.writeable = False
    return a


def prefetched(refs):
    """Open a bounded queue of handles. Read just one object into memory at a time."""
    from concurrent.futures import ThreadPoolExecutor
    from collections import deque
    if len(refs)<16:
        for ref in refs:
            yield ref,None
        return
    todo=iter(refs)
    queue=deque()
    with ThreadPoolExecutor(max_workers=6,thread_name_prefix='dicom-read') as pool:
        def fill():
            for _ in range(8-len(queue)):
                ref=next(todo,None)
                if ref is None:
                    break
                queue.append((ref,pool.submit(ref.path.open,'rb')))
        try:
            fill()
            while queue:
                ref,handle=queue.popleft()
                try:
                    yield ref,handle
                finally:
                    if handle.exception() is None:
                        handle.result().close()
                fill()
        finally:
            for _,fut in queue:
                if not fut.cancel() and fut.exception() is None:
                    fut.result().close()


def build(source, study, refs, expected, progress=lambda _:None):
    session = ViewerSession(source,study,expected=set(expected))
    stacks = defaultdict(list)
    seen = {}
    try:
        keys = json.loads(KEYS.read_text('utf-8'))
    except (OSError,ValueError):
        keys = {}
        session.log.append('公钥配置不可读，无法确认签名')
    for i,(r,handle) in enumerate(prefetched(refs)):
        progress(f'读取与验签  {i+1} / {len(refs)}')
        try:
            if handle is None:
                data=r.path.read_bytes()
            else:
                with handle.result() as stream:
                    data=stream.read()
            sha = digest(data)
            ds = dcmread(io.BytesIO(data))
            if ds.SOPClassUID not in CLASSES or ds.get('Modality')!='CT':
                raise ValueError('非支持的 CT 对象')
            if not all(UID(x).is_valid for x in (r.series,study,r.sop)):
                raise ValueError('UID 无效')
            if (ds.StudyInstanceUID,ds.SeriesInstanceUID,ds.SOPInstanceUID)!=(study,r.series,r.sop) or (
                    r.cls and ds.SOPClassUID!=r.cls):
                raise ValueError('索引与实际对象身份不符')
            if r.sop in seen:
                if seen[r.sop]!=sha:
                    raise ValueError('相同 SOP UID 内容冲突')
                continue
            if seen and session.patient_id!=str(ds.get('PatientID','')):
                raise ValueError('同一检查内患者 ID 冲突')
            a = decoded(ds)
            frames = []
            for j,p in enumerate(a):
                f = describe(ds,r,sha,j)
                f.transfer=str(ds.file_meta.TransferSyntaxUID)
                f.lossy=ds.file_meta.TransferSyntaxUID in LOSSY or ds.get('LossyImageCompression')=='01'
                f.verdict,f.detail = check(ds,f,p,keys)
                frames.append(f)
            if not seen:
                session.patient_name = str(ds.get('PatientName',''))
                session.patient_id = str(ds.get('PatientID',''))
                session.date = str(ds.get('StudyDate',''))
                session.description = str(ds.get('StudyDescription',''))
            seen[r.sop]=sha
            for f in frames:
                stacks[f.stack].append(f)
        except FileNotFoundError:
            session.missing+=1
            session.issues.append(f'{r.sop} 文件缺失')
        except Exception as e:
            session.skipped+=1
            session.issues.append(f'{r.sop} {e}')
    for stack in stacks.values():
        stack.sort(key=lambda f:(f.z if f.z is not None else f.instance,f.instance,f.sop,f.number))
        if stack[0].z is None:
            session.log.append(stack[0].label+' 缺有效几何，按实例号和帧号排序')
        # Repeated positions may be different phases without usable labels.
        if len(stack)>1 and stack[0].z is not None and len({round(f.z,5) for f in stack})<len(stack):
            session.log.append(stack[0].label+' 存在重复层位，保守分开展示')
            session.stacks.extend([[f] for f in stack])
        else:
            session.stacks.append(stack)
    session.stacks.sort(key=lambda s:s[0].label)
    stats=[f.verdict for f in session.frames]
    audit.log('VERIFY','STOP',frames=len(stats),passed=stats.count('通过'),failed=stats.count('失败'),
              unknown=sum(x not in ('通过','失败') for x in stats))
    return session


@lru_cache(maxsize=3)
def _load(path, sha, stamp):
    data = path.read_bytes()
    if digest(data)!=sha:
        raise ValueError('源文件已变更，请重新调阅并验签')
    return decoded(dcmread(io.BytesIO(data)))


def pixels(f):
    stat = f.path.stat()
    return _load(f.path,f.sha256,(stat.st_mtime_ns,stat.st_size,stat.st_ino))[f.number-1]


def values(f, raw):
    a = raw.astype('float64')
    if f.slope not in (0,None) and f.intercept is not None:
        a = a*f.slope + f.intercept
    if f.padding:
        lo,hi = f.padding
        a[(raw>=lo)&(raw<=hi)] = np.nan
    return a


def linear(a, width, center, photo='MONOCHROME2'):
    if width<1:
        raise ValueError('窗宽必须 ≥ 1')
    if width==1:
        g = (a>center-0.5)*255.
    else:
        g = np.clip((a-center+0.5)*(255/(width-1))+127.5,0,255)
    if photo=='MONOCHROME1':
        g = 255-g
    return np.where(np.isfinite(a), np.rint(g), 0).astype('uint8')


def length(f, p, q):
    if not f.spacing:
        raise ValueError('缺少有效 Pixel Spacing，无法测量毫米')
    row,col = f.spacing
    return math.hypot((p[0]-q[0])*col,(p[1]-q[1])*row)


def roi(f, a, p, q, shape='椭圆'):
    if not f.hu_ok:
        raise ValueError('HU 参数缺失或单位不确定')
    x0,x1=sorted((p[0],q[0]))
    y0,y1=sorted((p[1],q[1]))
    if shape=='圆形':
        if not f.spacing:
            raise ValueError('圆形 ROI 需要有效像素间距')
        r=length(f,p,q)
        if r<=0:
            raise ValueError('请从圆心向外拖动')
        sy,sx=f.spacing
        yy,xx=np.ogrid[:a.shape[0],:a.shape[1]]
        mask=((xx-p[0])*sx)**2+((yy-p[1])*sy)**2<=r*r+1e-9
        v=a[mask & np.isfinite(a)]
    elif shape=='矩形':
        v=a[y0:y1+1,x0:x1+1]
        v=v[np.isfinite(v)]
    elif shape!='椭圆':
        raise ValueError('未知 ROI 形状')
    elif x1==x0 or y1==y0:
        raise ValueError('请拖出椭圆区域')
    else:
        yy,xx=np.ogrid[:a.shape[0],:a.shape[1]]
        mask=((2*xx-x0-x1)/(x1-x0))**2+((2*yy-y0-y1)/(y1-y0))**2<=1
        v=a[mask & np.isfinite(a)]
    if not len(v):
        raise ValueError('区域内无有效像素')
    return len(v),float(v.mean()),float(v.std())
