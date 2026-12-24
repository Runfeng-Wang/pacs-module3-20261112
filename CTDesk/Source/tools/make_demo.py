"""Regenerate a synthetic teaching file-set in a NEW directory. Key stays in memory."""
import base64
import sys
from pathlib import Path
import numpy as np
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.fileset import FileSet
from pydicom.uid import ExplicitVRLittleEndian, generate_uid
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import ct
from integrity import evidence, canonical, CREATOR


def block(**kwargs):
    d=Dataset()
    for k,v in kwargs.items():
        setattr(d,k,v)
    return [d]


def phantom(i, size=512):
    rng=np.random.default_rng(121+i)
    y,x=np.mgrid[:size,:size].astype(float)*512/size-256
    k=1-.004*(i-6)**2
    a=np.full(x.shape,-1000.)
    def oval(cx,cy,rx,ry,val,rot=0):
        u=(x-cx)*np.cos(rot)+(y-cy)*np.sin(rot)
        v=(y-cy)*np.cos(rot)-(x-cx)*np.sin(rot)
        mask=(u/rx)**2+(v/ry)**2<=1
        a[mask]=val
    oval(0,0,235,191,-90)
    oval(0,0,219,176,38)
    for side in (-1,1):
        oval(side*107,-9,91*k,141*k,-810,side*.21)
        for b in range(7):
            ang=-1.23+b*.41
            cx=side*210*np.cos(ang)
            cy=164*np.sin(ang)
            oval(cx,cy,17,7,730,side*(ang+1.57))
            oval(cx,cy,13,4,165,side*(ang+1.57))
        for j in range(32):
            ang=j*2.4
            d=0.89*np.sqrt(j/32)
            cx=side*(104+78*d*k*np.cos(ang))
            cy=-12+116*d*k*np.sin(ang)
            oval(cx,cy,2+(j%4==0)*3,2+(j%5==0)*4,-60,ang)
        for j in [-1,1]:
            oval(side*75,12+45*j,54,3,-145,j*side*.92)
            oval(side*52,-7+11*j,11,8,36)
            oval(side*52,-7+11*j,8,5,-960)
    oval(13,-47,59,68,72,-.5)
    oval(-9,-41,35,42,35,-.5)
    oval(24,59,18,18,82)
    oval(0,123,40,27,815)
    oval(0,123,35,22,229)
    oval(0,151,14,19,647)
    oval(0,145,10,10,40)
    oval(-130,13,10+i%4,10+i%4,106)
    a+=rng.normal(0,14,x.shape)
    a[0:6,0:6]=-2048
    mid=size//2
    a[mid-4:mid+5,mid-4:mid+5]=40
    return np.rint((a+1024)/2).astype('<i2')


def sample(study,series,space,n,enhanced=False,size=512,count=6):
    d=Dataset()
    d.SOPClassUID=ct.CLASSES[int(enhanced)]
    d.StudyInstanceUID=study
    d.SeriesInstanceUID=series
    d.SOPInstanceUID=generate_uid()
    d.FrameOfReferenceUID=space
    d.file_meta=FileMetaDataset()
    d.file_meta.TransferSyntaxUID=ExplicitVRLittleEndian
    d.file_meta.MediaStorageSOPClassUID=d.SOPClassUID
    d.file_meta.MediaStorageSOPInstanceUID=d.SOPInstanceUID
    d.Modality='CT'
    d.PatientID='DEMO-CT-01'
    d.PatientName='PHANTOM^01'
    d.PatientBirthDate=''
    d.PatientSex='O'
    d.StudyID='CT001'
    d.StudyDate=d.ContentDate='20260118'
    d.StudyTime=d.ContentTime='120000'
    d.AccessionNumber='CT00001'
    d.StudyDescription='CHEST PHANTOM'
    d.BodyPartExamined='CHEST'
    d.SeriesNumber=2 if enhanced else 1
    d.SeriesDescription='Enhanced CT' if enhanced else 'Axial CT'
    d.InstanceNumber=n
    d.ImageType=['ORIGINAL','PRIMARY','AXIAL','NONE']
    d.Rows=d.Columns=size
    d.PhotometricInterpretation='MONOCHROME2'
    d.SamplesPerPixel=1
    d.BitsAllocated=d.BitsStored=16
    d.HighBit=15
    d.PixelRepresentation=1
    d.PixelPaddingValue=-512
    d.WindowCenter=-400
    d.WindowWidth=1500
    d.Manufacturer='CTDESK SYNTHETIC'
    ori=[1,0,0,0,1,0]
    if enhanced:
        d.NumberOfFrames=count
        d.SharedFunctionalGroupsSequence=block(
            PixelMeasuresSequence=block(PixelSpacing=[0.8,0.5],SliceThickness=2),
            PlaneOrientationSequence=block(ImageOrientationPatient=ori))
        d.PerFrameFunctionalGroupsSequence=[]
        for j in range(count):
            d.PerFrameFunctionalGroupsSequence+=block(
                FrameContentSequence=block(StackID='1',InStackPositionNumber=count-j),
                PlanePositionSequence=block(ImagePositionPatient=[0,0,2*(count-j)]),
                PixelValueTransformationSequence=block(RescaleType='HU',RescaleSlope=2,RescaleIntercept=-1024+j))
        d.PixelData=b''.join(phantom(i,size).tobytes() for i in range(count))
    else:
        d.ImagePositionPatient=[0,0,n*2]
        d.ImageOrientationPatient=ori
        d.PixelSpacing=[0.7,0.7]
        d.SliceThickness=2
        d.RescaleSlope=2
        d.RescaleIntercept=-1024
        d.RescaleType='HU'
        d.PixelData=phantom(n,size).tobytes()
    return d


def sign(d, private, kid):
    items=[]
    ref=ct.Reference(Path('.'),d.SeriesInstanceUID,d.SOPInstanceUID)
    for i,p in enumerate(ct.decoded(d)):
        body=dict(profile='CT4/v1',kid=kid,**evidence(d,ct.describe(d,ref,'',i),p))
        signature=base64.b64encode(private.sign(canonical(body))).decode()
        items.append(dict(body=body,signature=signature))
    d.add_new(0x00110010,'LO',CREATOR)
    d.add_new(0x00111001,'OB',canonical(items))


def make(folder):
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=False)
    fs=FileSet()
    key=Ed25519PrivateKey.generate()
    study,space=generate_uid(),generate_uid()
    for enhanced in (False,True):
        series=generate_uid()
        for n in ([1] if enhanced else range(12,0,-1)):
            d=sample(study,series,space,n,enhanced)
            if n!=5:
                sign(d,key,'unknown' if n==6 else 'demo-v1')
            if n==3:
                p=bytearray(d.PixelData)
                p[(270*512+365)*2]^=64
                d.PixelData=bytes(p)
            if n==4:
                d.AccessionNumber='CHANGED'
            fs.add(d)
    fs.write(folder)
    (folder/'trusted.json').write_bytes(canonical({'demo-v1':base64.b64encode(
        key.public_key().public_bytes_raw()).decode()}))


if __name__=='__main__':
    make(sys.argv[1])
