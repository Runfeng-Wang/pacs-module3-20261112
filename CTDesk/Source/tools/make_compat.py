"""One-use teaching keys, signed DICOMDIR examples, no private-key export."""
from pathlib import Path
import base64
import json
import sys
from tempfile import TemporaryDirectory
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydicom.uid import generate_uid, RLELossless, JPEG2000Lossless, JPEGLSLossless
from pydicom.fileset import FileSet
from pydicom import dcmread
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.make_demo import sample
from profiles.hub.signer import sign_dicom_copy
from profiles.hub.keys import ed25519_key_id
from profiles.ctws.sign import SigningTool


def b64(b):
    return base64.b64encode(b).decode('ascii')


def make(folder,hub_public=None):
    dest=Path(folder)
    dest.mkdir(parents=True,exist_ok=False)
    key1,key2=Ed25519PrivateKey.generate(),Ed25519PrivateKey.generate()
    a,b=[k.public_key().public_bytes_raw() for k in (key1,key2)]
    doc={'CTHUB-Q4':{ed25519_key_id(a):b64(a)}, 'CTWS-Q4':{'ctdesk-rotated':b64(b)}}
    if hub_public:
        raw=load_pem_public_key(Path(hub_public).read_bytes()).public_bytes_raw()
        doc['CTHUB-Q4'][ed25519_key_id(raw)]=b64(raw)
    fs=FileSet()
    study,space=generate_uid(),generate_uid()
    for n,(label,syntax) in enumerate([('CTHUB JPEG-LS',JPEGLSLossless),('CTWS JPEG2000',JPEG2000Lossless),
                                        ('CTWS RLE',RLELossless)],1):
        series=generate_uid()
        for i in range(1,4):
            d=sample(study,series,space,i,size=128)
            d.SeriesDescription=label
            d.PatientID='COMPAT-02'
            d.SeriesNumber=n
            d.StudyDescription='INTEROP PHANTOM'
            if n==1:
                with TemporaryDirectory() as tmp:
                    path=Path(tmp)/'input.dcm'
                    d.save_as(path,enforce_file_format=True)
                    signed=Path(tmp)/'copy.dcm'
                    sign_dicom_copy(path,signed,key1)
                    d=dcmread(signed)
            else:
                SigningTool(key2,'ctdesk-rotated').sign(d)
            if i==2:
                p=bytearray(d.PixelData)
                p[2*(30*128+22)]^=32
                d.PixelData=bytes(p)
            elif i==3:
                d.RescaleIntercept=-1022
            d.compress(syntax,generate_instance_uid=False)
            fs.add(d)
    fs.write(dest)
    (dest/'profiles.json').write_text(json.dumps(doc,indent=2),'utf-8')


if __name__=='__main__':
    make(*sys.argv[1:])
