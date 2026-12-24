"""Local interoperability test using an independent Orthanc binary and synthetic files only."""
import json
import subprocess
import sys
import tempfile
import time
import socket
from pathlib import Path
from pydicom import dcmread
from pynetdicom import AE
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ct import CLASSES, pixels
from pacs import Endpoint, search, retrieve, series_list
from media import index_disc, open_disc

BASE=Path(__file__).resolve().parents[1]


def freeport():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        return s.getsockname()[1]


def run(binary,compressed=False):
    cfg=Endpoint(port=freeport(),listen=freeport())
    with tempfile.TemporaryDirectory() as tmp:
        f=Path(tmp)/'orthanc.json'
        config={'StorageDirectory':str(Path(tmp)/'db'),'DicomPort':cfg.port,
                'DicomAet':cfg.remote,'HttpServerEnabled':False,'DicomCheckCalledAet':True,
                'DicomCheckModalityHost':True,'DicomAlwaysAllowStore':False,
                'DicomAlwaysAllowEcho':False,'DicomAlwaysAllowFind':False,'DicomAlwaysAllowMove':False,
                'DicomModalities':{'viewer':[cfg.local,'127.0.0.1',cfg.listen]}}
        f.write_text(json.dumps(config))
        exe=subprocess.Popen([str(Path(binary).resolve()),str(f)],cwd=tmp,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            ae=AE(ae_title=cfg.local)
            for cls in CLASSES:
                ae.add_requested_context(cls)
                if compressed:
                    from ct import JPEGLSLossless,JPEG2000Lossless,RLELossless
                    for ts in (JPEGLSLossless,JPEG2000Lossless,RLELossless):
                        ae.add_requested_context(cls,[ts])
            for _ in range(40):
                time.sleep(.25)
                assert exe.poll() is None,'Orthanc failed'
                assoc=ae.associate(cfg.host,cfg.port,ae_title=cfg.remote)
                if assoc.is_established:
                    break
            assert assoc.is_established
            disc=BASE/('interop' if compressed else 'demo')/'DICOMDIR'
            sample_id='COMPAT-02' if compressed else 'DEMO-CT-01'
            sample=open_disc(disc,index_disc(disc)[0])
            assert sample.complete and sample.patient_id==sample_id
            for p in sorted({f.path for f in sample.frames}):
                assert assoc.send_c_store(dcmread(p)).Status==0
            assoc.release()
            rows=search(cfg,sample_id)
            assert len(rows)==1 and not search(cfg,'NO-SUCH-ID')
            d=rows[0]
            print('STUDY',d.StudyDescription,d.StudyDate,d.NumberOfStudyRelatedInstances)
            selected=series_list(cfg,d.StudyInstanceUID)
            print('SERIES',[(s.SeriesDescription,s.BodyPartExamined,s.NumberOfSeriesRelatedInstances) for s in selected])
            session=retrieve(cfg,d.StudyInstanceUID,tmp,selected,print)
            print(session.log,session.issues)
            print('SOP',len(session.received),'frames',len(session.frames))
            assert session.complete and session.received==sample.received
            assert len(session.frames)==len(sample.frames)==(9 if compressed else 18)
            for f,g in zip(session.frames,sample.frames):
                assert (f.key,f.verdict)==(g.key,g.verdict)
                assert f.path.exists() and (pixels(f)==pixels(g)).all()
            print('Received transfer syntaxes:', sorted({f.transfer for f in session.frames}))
            print('PASS: Orthanc / two sources / all UIDs, pixels and verdicts match')
            if '--log' in sys.argv:
                import audit
                print(audit.journal.export(sys.argv[sys.argv.index('--log')+1]))
        finally:
            exe.terminate()
            exe.wait()


if __name__=='__main__':
    run(sys.argv[1],'--compressed' in sys.argv)
