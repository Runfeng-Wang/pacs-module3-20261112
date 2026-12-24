import tempfile
from pathlib import Path
import unittest
from types import SimpleNamespace
import json
import time
import sys
from dataclasses import replace
import numpy as np
from pydicom import dcmread
from pydicom.uid import RLELossless, generate_uid
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import ct
import media
import pacs
import demo_server
import integrity
from tools.make_demo import sample

DISC=Path(__file__).resolve().parents[1]/'demo'/'DICOMDIR'


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.study=media.index_disc(DISC)[0]
        cls.s=media.open_disc(DISC,cls.study)

    def test_01_disc_sorting(self):
        self.assertTrue(self.s.complete)
        self.assertEqual(len(self.s.received),13)
        self.assertEqual([len(g) for g in self.s.stacks],[12,6])
        self.assertEqual([f.number for f in self.s.stacks[1]],[6,5,4,3,2,1])
        for group in self.s.stacks:
            for f in group+group[::-1]:
                self.assertEqual(ct.pixels(f).shape,(512,512))
                self.assertFalse(ct.pixels(f).flags.writeable)
                self.assertEqual(f.sha256,integrity.digest(f.path.read_bytes()))

    def test_02_quantity(self):
        f=self.s.stacks[1][0]
        self.assertAlmostEqual(ct.length(f,(11,11),(17,16)),5)
        self.assertEqual(ct.pixels(f)[256,256],532)
        self.assertEqual(ct.values(f,ct.pixels(f))[256,256],45)
        self.assertEqual(ct.values(self.s.frames[0],ct.pixels(self.s.frames[0]))[256,256],40)
        a=ct.values(f,np.array([[4,1,6],[2,-512,3],[7,4,8]]))
        n,m,std=ct.roi(f,a,(0,0),(2,2))
        self.assertEqual(n,4)
        self.assertAlmostEqual(m,-1014)
        self.assertAlmostEqual(std,5**.5)
        with self.assertRaises(ValueError):
            ct.length(replace(f,spacing=None),(0,0),(1,1))
        with self.assertRaises(ValueError):
            ct.roi(replace(f,slope=None),a,(0,0),(2,2))

    def test_03_voilut(self):
        a=np.array([-101,-100,-.5,99,100,np.nan])
        np.testing.assert_array_equal(ct.linear(a,200,0),[0,0,128,255,255,0])
        np.testing.assert_array_equal(ct.linear(a,1,0,'MONOCHROME1'),[255,255,255,0,0,0])
        with self.assertRaises(ValueError):
            ct.linear(a,0,0)

    def test_04_signatures(self):
        self.assertEqual([f.verdict for f in self.s.frames[:6]],['通过','通过','失败','失败','无签名','未知密钥'])
        self.assertIn('右下',self.s.frames[2].detail)
        self.assertIn('检查字段',self.s.frames[3].detail)
        f=self.s.frames[0]
        ds=dcmread(f.path)
        keys=json.loads(integrity.KEYS.read_text())
        self.assertEqual(integrity.check(ds,replace(f,number=2),ct.pixels(f),keys)[0],'结构损坏')
        self.assertEqual(integrity.check(ds,replace(f,study='1.2.3'),ct.pixels(f),keys)[0],'失败')
        for i,(y,x) in enumerate([(10,10),(10,300),(300,10),(300,300)]):
            a=ct.pixels(f).copy()
            a[y,x]+=1
            self.assertIn(integrity.ZONE[i],integrity.check(ds,f,a,keys)[1])
        ds[0x00111001].value=b'broken'
        self.assertEqual(integrity.check(ds,f,ct.pixels(f),keys)[0],'结构损坏')

    def test_05_paths_and_missing(self):
        for x in (['..','PRIVATE'],['C:','a'],['NUL'],['/abs'],['a/b'],['a.b']):
            with self.assertRaises(ValueError):
                media.safe_path(DISC.parent,x)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'DICOMDIR'
            p.write_bytes(DISC.read_bytes())
            s=media.open_disc(p,media.index_disc(p)[0])
            self.assertFalse(s.complete)
            self.assertEqual((len(s.frames),s.missing),(0,13))
            a=self.s.frames[0]
            dst=Path(tmp)/a.path.relative_to(DISC.parent)
            dst.parent.mkdir(parents=True)
            dst.write_bytes(a.path.read_bytes())
            s=media.open_disc(p,media.index_disc(p)[0])
            self.assertFalse(s.complete)
            self.assertEqual((len(s.frames),s.missing),(1,12))
            ct.pixels(s.frames[0])
            dst.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                ct.pixels(s.frames[0])

    def test_06_loopback(self):
        srv,cfg=demo_server.launch()
        try:
            rows=pacs.search(cfg)
            self.assertEqual(len(rows),1)
            self.assertEqual(pacs.search(cfg,'NONE'),[])
            with tempfile.TemporaryDirectory() as tmp:
                s=pacs.retrieve(cfg,rows[0].StudyInstanceUID,tmp)
                self.assertTrue(s.complete,s.issues)
                self.assertEqual(s.received,self.s.received)
                self.assertEqual([f.key for f in s.frames],[f.key for f in self.s.frames])
                for f,g in zip(s.frames,self.s.frames):
                    np.testing.assert_array_equal(ct.pixels(f),ct.pixels(g))
                series=pacs.series_list(cfg,s.study)
                part=pacs.retrieve(cfg,s.study,tmp,[next(r for r in series if int(r.SeriesNumber)==2)])
                self.assertTrue(part.complete)
                self.assertEqual((len(part.received),len(part.frames)),(1,6))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_07_receiver(self):
        f=self.s.frames[0]
        ds=dcmread(f.path)
        with tempfile.TemporaryDirectory() as tmp:
            sink=pacs.Receiver(Path(tmp),f.study,{f.sop:f.series},lambda _:None)
            ev=SimpleNamespace(dataset=ds,encoded_dataset=f.path.read_bytes,request=SimpleNamespace(
                AffectedSOPInstanceUID=f.sop,AffectedSOPClassUID=ds.SOPClassUID))
            self.assertEqual(sink.store(ev),0)
            self.assertEqual(sink.store(ev),0)
            self.assertEqual(len(sink.refs),1)
            ev.encoded_dataset=lambda:b'conflict'
            self.assertEqual(sink.store(ev),0xA900)
            ev.request.AffectedSOPInstanceUID='1.2.3'
            self.assertEqual(sink.store(ev),0xA900)
            self.assertEqual(sink.refs[f.sop].path.read_bytes(),f.path.read_bytes())

    def test_08_500_and_RLE(self):
        with tempfile.TemporaryDirectory() as tmp:
            ds=sample(generate_uid(),generate_uid(),generate_uid(),1,True,16,500)
            p=Path(tmp)/'test.dcm'
            ds.save_as(p,enforce_file_format=True)
            ref=ct.Reference(p,ds.SeriesInstanceUID,ds.SOPInstanceUID)
            s=ct.build('test',ds.StudyInstanceUID,[ref],[ref.sop])
            self.assertEqual(len(s.stacks[0]),500)
            for i,f in enumerate(s.frames):
                self.assertEqual(f.number,500-i)
                self.assertEqual(ct.values(f,ct.pixels(f))[8,8],40+499-i)
            ds=sample(generate_uid(),generate_uid(),generate_uid(),1,False,32)
            a=ds.pixel_array.copy()
            ds.compress(RLELossless,generate_instance_uid=False)
            ds.save_as(p,enforce_file_format=True)
            np.testing.assert_array_equal(ct.decoded(dcmread(p))[0],a)

    def test_09_time_and_oblique(self):
        with tempfile.TemporaryDirectory() as tmp:
            ds=sample(generate_uid(),generate_uid(),generate_uid(),1,True,32,4)
            ds.SharedFunctionalGroupsSequence[0].PlaneOrientationSequence[0].ImageOrientationPatient=[0,1,0,0,0,1]
            for i,g in enumerate(ds.PerFrameFunctionalGroupsSequence):
                g.FrameContentSequence[0].TemporalPositionIndex=i%2+1
                g.PlanePositionSequence[0].ImagePositionPatient=[10-i,1,0]
            p=Path(tmp)/'test'
            ds.save_as(p,enforce_file_format=True)
            ref=ct.Reference(p,ds.SeriesInstanceUID,ds.SOPInstanceUID)
            s=ct.build('test',ds.StudyInstanceUID,[ref],[ref.sop])
            self.assertEqual(sorted([[f.z for f in g] for g in s.stacks]),[[7,9],[8,10]])


if __name__=='__main__':
    unittest.main(verbosity=2)
