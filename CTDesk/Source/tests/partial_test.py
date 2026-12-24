"""Actual loopback DIMSE: advertise 12, send 11, report success on those 11."""
from pathlib import Path
import sys
import socket
import tempfile
from pydicom import dcmread
from pynetdicom import AE,evt, build_context
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pacs import Endpoint, FIND,MOVE,retrieve,search
from media import open_disc,index_disc
from ct import pixels, CLASSES

p=Path(__file__).resolve().parents[1]/'demo'/'DICOMDIR'


def run():
    original=open_disc(p,index_disc(p)[0])
    datasets=[dcmread(f.path) for f in original.stacks[0]]
    assert len(datasets)==12 and original.patient_id=='DEMO-CT-01'
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]

    def query(event):
        q=event.identifier
        from pydicom import Dataset
        d=datasets[0]
        out=Dataset()
        out.QueryRetrieveLevel=q.QueryRetrieveLevel
        out.StudyInstanceUID=d.StudyInstanceUID
        out.SeriesInstanceUID=d.SeriesInstanceUID
        if q.QueryRetrieveLevel=='STUDY':
            out.PatientID=d.PatientID
            out.ModalitiesInStudy='CT'
            yield 0xFF00,out
        elif q.QueryRetrieveLevel=='SERIES':
            out.Modality='CT'
            out.NumberOfSeriesRelatedInstances=12
            yield 0xFF00,out
        else:
            for obj in datasets:
                out.SOPInstanceUID=obj.SOPInstanceUID
                yield 0xFF00,out

    def move(event):
        yield '127.0.0.1',port,{'contexts':[build_context(CLASSES[0])]}
        yield 11
        for obj in datasets[:11]:
            yield 0xFF00,obj

    ae=AE(ae_title='PARTIAL')
    ae.add_supported_context(FIND)
    ae.add_supported_context(MOVE)
    srv=ae.start_server(('127.0.0.1',0),block=False,evt_handlers=[(evt.EVT_C_FIND,query),(evt.EVT_C_MOVE,move)])
    try:
        cfg=Endpoint(port=srv.server_address[1],remote='PARTIAL',listen=port)
        with tempfile.TemporaryDirectory() as tmp:
            row=search(cfg)[0]
            s=retrieve(cfg,row.StudyInstanceUID,tmp)
            print(s.log,s.issues)
            print('Missing UIDs',s.expected-s.received)
            assert any('0x0000' in line for line in s.log)
            assert len(s.expected)==12 and len(s.received)==11 and not s.complete
            assert s.missing==1 and s.expected-s.received=={datasets[11].SOPInstanceUID}
            assert all(pixels(f).shape==(512,512) for f in s.frames)
            print('PASS: C-MOVE final success, missing 1 of 12, marked partial, all 11 readable')
    finally:
        srv.shutdown()
        srv.server_close()


if __name__=='__main__':
    run()
