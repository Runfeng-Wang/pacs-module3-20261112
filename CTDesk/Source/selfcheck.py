"""Release verification on synthetic records only. Activated by --smoke PATH."""
import hashlib
import json
import zipfile
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
import audit,ct,media,pacs,demo_server
from extras import volume,Planes,Tone,Logs
from canvas import Mark


def require(ok,description):
    if not ok:
        raise RuntimeError(description)


def verify(w):
    original=w.session
    local=Path(__file__).parent/'interop'/'DICOMDIR'
    cases=media.open_disc(local,media.index_disc(local)[0])
    require(cases.complete and len(cases.stacks)==3,repr(cases.issues))
    checked={}
    refs=[ct.Reference(f.path,f.series,f.sop) for f in original.frames]
    require(ct.build('read-ahead',original.study,refs,original.received).complete,'bounded read-ahead')
    for stack in cases.stacks:
        states=[f.verdict for f in stack]
        require(states==['通过','失败','失败'],repr([(f.verdict,f.detail) for f in stack]))
        require('左上' in stack[1].detail and '字段' in stack[2].detail,'expected localization')
        require(int(ct.pixels(stack[0])[64,64])==532,'compressed pixels')
        checked[str(ct.UID(stack[0].transfer).name)]=states
    w.install(cases)
    w.series.setCurrentRow(2)
    w.show_layer(2)
    require(w.view.image and w.view.frame.verdict=='失败','compressed preview')
    w.install(original)
    w.server,cfg=demo_server.launch()
    studies=pacs.search(cfg,'DEMO-CT-01')
    require(len(studies)==1 and not pacs.search(cfg,'ABSENT'),'C-FIND')
    s=pacs.retrieve(cfg,studies[0].StudyInstanceUID,w.cache)
    require(s.complete and len(s.frames)==18 and s.received==original.received,'incomplete MOVE')
    for f,g in zip(s.frames,original.frames):
        require(f.key==g.key and f.verdict==g.verdict and np.array_equal(ct.pixels(f),ct.pixels(g)),'sources differ')
    w.install(s)
    w.show_layer(4)
    w.toggle_play()
    w.advance()
    w.stop_play()
    require(w.index==4,'cine')
    w.show_layer(1)
    vol=volume(w.group,s.complete)
    dialog=Planes(w,vol,w.index)
    dialog.setAttribute(Qt.WA_DontShowOnScreen)
    dialog.show()
    QApplication.processEvents()
    require(dialog.index==0 and not dialog.grab().isNull(),'MPR')
    dialog.close()
    tone=Tone(w)
    tone.controls[1].setValue(142)
    require(w.view.lut is not None,'curve')
    tone.reject()
    require(w.view.lut is None,'curve rollback')
    for shape in ('圆形','矩形','椭圆'):
        w.shapes.setCurrentText(shape)
        n,m,sigma=ct.roi(w.view.frame,w.view.a,(254,254),(258,258),shape)
        require(n>0 and np.isfinite(m+sigma),'ROI')
    w.set_mode(0)
    out=w.cache/'events.zip'
    meta=audit.journal.export(out)
    require(meta['dropped']==0 and meta['operations']['C-STORE']==13,'event loss')
    with zipfile.ZipFile(out) as z:
        for name,hashcode in meta['sha256'].items():
            blob=z.read(name)
            require(hashlib.sha256(blob).hexdigest()==hashcode,'event checksum')
            for token in (s.patient_id,s.study,s.patient_name,str(w.cache),'127.0.0.1'):
                require(token.encode() not in blob,'unexpected identifier')
    Logs(w).close()
    w.view.marks.extend([Mark('长度',(96,218),(196,218),'70.00 mm'),
                         Mark('点值',(256,256),(256,256),'40.0 HU')])
    p,q=(282,126),(383,210)
    n,m,sigma=ct.roi(w.view.frame,w.view.a,p,q)
    w.view.marks.append(Mark('ROI',p,q,f'椭圆  n={n}  均值 {m:.1f}  σ {sigma:.1f} HU'))
    w.changed()
    QApplication.processEvents()
    return {'instances':len(s.received),'frames':len(s.frames),'sources_equal':True,
            'compressed':checked,'mpr_shape':list(vol.xyz.shape),'log':meta,'roi':3}
