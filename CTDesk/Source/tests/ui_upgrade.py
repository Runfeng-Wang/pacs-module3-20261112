"""Exercise new controls, including layer isolation and exported data, on a hidden window."""
import sys
import zipfile
import time
import tempfile
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import Qt,QPoint
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import BASE,Desk,DISC,COMPAT
import media,ct
from extras import Tone,Planes,Logs,volume
import numpy as np


def run():
    app=QApplication([])
    app.setStyle('Fusion')
    app.setStyleSheet((BASE/'style.qss').read_text('utf-8'))
    w=Desk(False)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    w.install(media.open_disc(DISC,media.index_disc(DISC)[0]))
    app.processEvents()
    w.series.setCurrentRow(1)
    v=w.view
    for shape in ('矩形','圆形','椭圆'):
        w.shapes.setCurrentText(shape)
        app.processEvents()
        p=v.project((128,128)).toPoint()
        q=v.project((210,174)).toPoint()
        QTest.mousePress(v,Qt.LeftButton,pos=p)
        QTest.mouseMove(v,q)
        QTest.mouseRelease(v,Qt.LeftButton,pos=q)
        assert v.marks[-1].shape==shape and 'HU' in v.marks[-1].text
        assert not v.grab().isNull()
    w.show_layer(2)
    assert not v.marks
    w.show_layer(1)
    assert len(v.marks)==3
    print('PASS: mouse ROI x 3 on anisotropic frame, marks isolated/restored')
    w.set_mode(0)
    w.play.click()
    t=time.monotonic()
    while w.index==0 and time.monotonic()-t<3:
        QTest.qWait(25)
    w.play.click()
    assert not w.cine.isActive() and w.index!=0
    raw=v.a.copy()
    tone=Tone(w)
    tone.controls[1].setValue(152)
    tone.accept()
    assert v.lut[128]==152
    np.testing.assert_equal(raw,v.a)
    w.reset()
    assert v.lut is None
    print('PASS: timed playback and pause, curve changes display only')
    w.series.setCurrentRow(0)
    m=Planes(w,volume(w.group,w.session.complete),0)
    m.setAttribute(Qt.WA_DontShowOnScreen)
    m.show()
    app.processEvents()
    m.grab()
    coronal=m.panes[1]
    QTest.mouseClick(coronal,Qt.LeftButton,pos=coronal.box.center().toPoint())
    assert 4<=m.index<=7
    if len(sys.argv)>1:
        m.grab().save(str(Path(sys.argv[1])/'mpr.png'))
    m.close()
    print('PASS: orthogonal MPR linked click maps back to source layer',m.index+1)
    w.install(media.open_disc(COMPAT,media.index_disc(COMPAT)[0]))
    w.show_layer(2)
    assert '左上' in w.reason.text()
    if len(sys.argv)>1:
        w.grab().save(str(Path(sys.argv[1])/'compression.png'))
    box=Logs(w)
    with tempfile.TemporaryDirectory() as tmp:
        out=Path(tmp)/'events.zip'
        with patch('extras.QFileDialog.getSaveFileName',return_value=(str(out),'ZIP')):
            box.save()
        with zipfile.ZipFile(out) as z:
            assert z.testzip() is None
            assert b'COMPAT-02' not in z.read('events.log')
    print('PASS: compressed case warning and ZIP export')
    box.close()
    w.close()


if __name__=='__main__':
    run()
