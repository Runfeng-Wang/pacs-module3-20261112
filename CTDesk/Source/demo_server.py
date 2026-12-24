"""Isolated loopback DIMSE peer for live classroom demos; no real inputs."""
from pathlib import Path
from pydicom import dcmread, Dataset
from pynetdicom import AE,evt,build_context
from ct import CLASSES
from pacs import FIND,MOVE,Endpoint


def launch():
    import socket
    datasets=[dcmread(p) for p in (Path(__file__).parent/'demo'/'PT000000').rglob('IM*') if p.is_file()]
    if len(datasets)!=13 or any(d.PatientID!='DEMO-CT-01' for d in datasets):
        raise ValueError('请检查软件随附的教学样本')
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        listen=s.getsockname()[1]

    def query(event):
        from fnmatch import fnmatchcase
        q=event.identifier
        seen=set()
        level=q.QueryRetrieveLevel
        for d in datasets:
            if any(q.get(k) and not fnmatchcase(str(d.get(k,'')),str(q.get(k))) for k in (
                   'StudyInstanceUID','SeriesInstanceUID','PatientID','PatientName','AccessionNumber','StudyDate')):
                continue
            key=d.get({'STUDY':'StudyInstanceUID','SERIES':'SeriesInstanceUID','IMAGE':'SOPInstanceUID'}[level])
            if key in seen:
                continue
            seen.add(key)
            out=Dataset()
            for elem in q:
                if elem.keyword in d:
                    out.add(d[elem.tag])
            out.QueryRetrieveLevel=level
            if level=='STUDY':
                out.ModalitiesInStudy='CT'
                out.NumberOfStudyRelatedInstances=len(datasets)
            if level=='SERIES':
                out.NumberOfSeriesRelatedInstances=sum(x.SeriesInstanceUID==key for x in datasets)
            yield 0xFF00,out

    def move(event):
        q=event.identifier
        if event.move_destination!='CTDESK':
            yield None,None
            return
        yield '127.0.0.1',listen,{'contexts':[build_context(c) for c in CLASSES]}
        selected=[d for d in datasets if d.StudyInstanceUID==q.StudyInstanceUID and
                  d.SeriesInstanceUID==q.SeriesInstanceUID]
        yield len(selected)
        for d in selected:
            yield 0xFF00,d

    ae=AE(ae_title='TRAINING')
    ae.require_called_aet=True
    ae.require_calling_aet=['CTDESK']
    ae.add_supported_context(FIND)
    ae.add_supported_context(MOVE)
    srv=ae.start_server(('127.0.0.1',0),block=False,evt_handlers=[(evt.EVT_C_FIND,query),(evt.EVT_C_MOVE,move)])
    return srv,Endpoint(port=srv.server_address[1],remote='TRAINING',listen=listen)
