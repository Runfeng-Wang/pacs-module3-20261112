"""500 independent Explicit VR LE 512x512 teaching instances, hidden Qt window."""
import tempfile
import sys
import time
from pathlib import Path
import numpy as np
from pydicom.uid import generate_uid
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.make_demo import sample
from app import Desk,BASE
import ct


def run():
    a=QApplication([])
    a.setStyle('Fusion')
    a.setStyleSheet((BASE/'style.qss').read_text('utf-8'))
    w=Desk(False)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    a.processEvents()
    study,series,space=generate_uid(),generate_uid(),generate_uid()
    with tempfile.TemporaryDirectory() as tmp:
        ds=sample(study,series,space,1)
        refs=[]
        print('Generating 500 distinct SOPs, unsigned, 512 x 512, Explicit VR Little Endian')
        for i in range(500):
            ds.SOPInstanceUID=ds.file_meta.MediaStorageSOPInstanceUID=generate_uid()
            ds.InstanceNumber=500-i
            ds.ImagePositionPatient=[0,0,(500-i)*2]
            path=Path(tmp)/str(i)
            ds.save_as(path,enforce_file_format=True)
            refs.append(ct.Reference(path,series,ds.SOPInstanceUID))
        start=time.perf_counter()
        progress=[]
        s=ct.build('benchmark',study,refs,[r.sop for r in refs],lambda _:progress.append(time.perf_counter()-start))
        assert s.complete and len(s.frames)==500 and s.frames[0].instance==1
        w.install(s)
        w.view.repaint()
        a.processEvents()
        print('First progress callback %.4f s, session build through first hidden render %.3f s'%(
              progress[0],time.perf_counter()-start))
        for i in list(range(1,501))+list(range(500,0,-1)):
            w.show_layer(i)
            assert w.view.frame.instance==w.number.value()==i
        print('PASS: 1..500..1, instance and layer match')
        for mode in ['cached pair','sequential','windowing']:
            samples=[]
            for i in range(110):
                t=time.perf_counter()
                if mode=='windowing':
                    w.set_window(1460+i,-400+i)
                else:
                    w.show_layer(i%2+1 if mode=='cached pair' else i+1)
                w.view.repaint()
                a.processEvents()
                samples.append(1000*(time.perf_counter()-t))
            print('%s: 10 warmups + 100 samples, p50 %.2f ms, p95 %.2f ms, max %.2f ms'%(
                 mode,*np.percentile(samples[10:],[50,95,100])))
        w.close()


if __name__=='__main__':
    run()
