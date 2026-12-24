"""Regression cases for the integrated viewer. Synthetic data by default."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch
import zipfile
import numpy as np
from pydicom import dcmread
from pydicom.uid import generate_uid,JPEG2000,JPEG2000Lossless,JPEGLSLossless,JPEGLSNearLossless,ImplicitVRLittleEndian
BASE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(BASE))
import audit,ct,media,integrity,compatibility
from tools.make_demo import sample
from extras import volume
from mpr import ReconstructionError


def disc(name):
    f=BASE/name/'DICOMDIR'
    return media.open_disc(f,media.index_disc(f)[0])


class Upgrade(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s=disc('demo')
        cls.mixed=disc('interop')

    def test_all_profiles(self):
        self.assertTrue(self.mixed.complete)
        self.assertEqual(len(self.mixed.received),9)
        self.assertEqual({f.scheme for f in self.s.frames+self.mixed.frames},
                         {'CT4/v1','CTHUB-Q4','CTWS-Q4','无课程签名'})
        for stack in self.mixed.stacks:
            self.assertEqual([f.verdict for f in stack],['通过','失败','失败'])
            self.assertIn('左上',stack[1].detail)
            self.assertIn('字段',stack[2].detail)
            self.assertEqual(ct.pixels(stack[0])[64,64],532)
            f=stack[0]
            ds=dcmread(f.path)
            with patch.object(compatibility,'anchors',return_value={}):
                self.assertEqual(integrity.check(ds,f,ct.pixels(f),{})[0],'未知密钥')
            ds.SOPInstanceUID=generate_uid()
            other=replace(f,sop=str(ds.SOPInstanceUID))
            self.assertEqual(integrity.check(ds,other,ct.pixels(f),{})[0],'失败')

    def test_duplicate_scheme(self):
        f=self.mixed.frames[0]
        ds=dcmread(f.path)
        ds.add_new(0x00110010,'LO',integrity.CREATOR)
        self.assertNotEqual(integrity.check(ds,replace(f),ct.pixels(f),{})[0],'通过')

    def test_shapes_on_non_square_pixels(self):
        f=self.s.stacks[1][0]
        a=np.arange(121,dtype=float).reshape(11,11)
        a[5,5]=np.nan
        for name in ('矩形','圆形','椭圆'):
            count,mean,sd=ct.roi(f,a,(2,2),(8,8),name)
            vals=[]
            for y,x in np.ndindex(a.shape):
                inside={'矩形':2<=x<=8 and 2<=y<=8,
                        '椭圆':(x-5)**2+(y-5)**2<=9,
                        '圆形':25*(x-2)**2+64*(y-2)**2<=36*(25+64)}[name]
                if inside and np.isfinite(a[y,x]):
                    vals.append(a[y,x])
            np.testing.assert_allclose([count,mean,sd],[len(vals),np.mean(vals),np.std(vals)])
        with self.assertRaises(ValueError):
            ct.roi(replace(f,spacing=None),a,(0,0),(1,1),'圆形')

    def test_mpr_guards(self):
        group=self.s.stacks[0]
        vol=volume(group,True)
        self.assertEqual(vol.xyz.shape,(512,512,12))
        for i,f in enumerate(group):
            pos=vol.initial_point(i)
            self.assertEqual(vol.source_index(pos),i)
            for plane in range(3):
                arr,_,(u,v)=vol.section(plane,pos)
                self.assertEqual(vol.locate(plane,pos,u,v),pos)
                self.assertEqual(arr[v,u],40)
        with self.assertRaises(ReconstructionError):
            volume(group,False)
        with self.assertRaises(ReconstructionError):
            volume(group[:2]+group[3:],True)

    def test_log_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            j=audit.Journal(Path(tmp)/'events.sqlite')
            with audit.operation():
                j.log('C-STORE','SAVED',received=1,code=0)
                j.log('C-STORE','ERROR',patient_name='private')
                j.log('RECONCILE','PARTIAL',received=1,expected=2)
            out=Path(tmp)/'a.zip'
            j.export(out)
            with self.assertRaises(FileExistsError):
                j.export(out)
            with zipfile.ZipFile(out) as z:
                meta=json.loads(z.read('manifest.json'))
                self.assertEqual((meta['events'],meta['dropped']),(2,1))
                for name,expected in meta['sha256'].items():
                    self.assertNotIn(b'private',z.read(name))
                    self.assertEqual(hashlib.sha256(z.read(name)).hexdigest(),expected)
            j.conn.close()

    def test_transfers(self):
        for syntax in (ImplicitVRLittleEndian,JPEG2000Lossless,JPEGLSLossless,JPEG2000,JPEGLSNearLossless):
            with self.subTest(syntax=syntax), tempfile.TemporaryDirectory() as tmp:
                ds=sample(generate_uid(),generate_uid(),generate_uid(),1,size=128)
                pixels=ds.pixel_array.copy()
                if syntax==ImplicitVRLittleEndian:
                    ds.file_meta.TransferSyntaxUID=syntax
                else:
                    opts=({'j2k_cr':[4]} if syntax==JPEG2000 else {'jls_error':1} if syntax==JPEGLSNearLossless else {})
                    ds.compress(syntax,generate_instance_uid=False,**opts)
                path=Path(tmp)/'sample'
                ds.save_as(path,enforce_file_format=True)
                ref=ct.Reference(path,ds.SeriesInstanceUID,ds.SOPInstanceUID)
                result=ct.build('test',ds.StudyInstanceUID,[ref],[ref.sop])
                self.assertTrue(result.complete,result.issues)
                frame=result.frames[0]
                if syntax in ct.LOSSY:
                    self.assertTrue(frame.lossy)
                    self.assertFalse(frame.hu_ok)
                    with self.assertRaises(ValueError):
                        ct.roi(frame,ct.values(frame,ct.pixels(frame)),(1,2),(4,6))
                else:
                    np.testing.assert_array_equal(ct.pixels(frame),pixels)


if __name__=='__main__':
    unittest.main(verbosity=2)
