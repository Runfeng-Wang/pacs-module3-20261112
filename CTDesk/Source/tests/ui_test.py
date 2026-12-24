"""Simulate the actual Qt controls in a hidden window. Run on Windows."""
import sys
from pathlib import Path
import time
import numpy as np
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import Desk,BASE,DISC,Query,Disc
import media
import ct
from integrity import digest

def run():
    app=QApplication([])
    app.setStyle('Fusion')
    app.setStyleSheet((BASE/'style.qss').read_text('utf-8'))
    w=Desk(False)
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    s=media.open_disc(DISC,media.index_disc(DISC)[0])
    w.install(s)
    app.processEvents()
    v=w.view
    def draw(tool,p,q):
        w.modes.button(tool).click()
        a,b=v.project(p).toPoint(),v.project(q).toPoint()
        QTest.mousePress(v,Qt.LeftButton,pos=a)
        QTest.mouseMove(v,b)
        QTest.mouseRelease(v,Qt.LeftButton,pos=b)
        app.processEvents()

    for j,g in enumerate(s.stacks):
        w.series.setCurrentRow(j)
        for i in list(range(1,len(g)+1))+list(range(len(g),0,-1)):
            w.slider.setValue(i)
            assert w.number.value()==i and v.frame.key==g[i-1].key
    w.series.setCurrentRow(0)
    draw(4,(100,220),(200,220))
    assert abs(float(v.marks[0].text.split()[0])-70)<1
    draw(5,(256,256),(256,256))
    assert v.marks[-1].text=='40.0 HU'
    draw(6,(270,160),(360,250))
    assert '均值' in v.marks[-1].text
    draw(7,(100,120),(135,155))
    assert len(v.marks)==4
    w.step(1)
    assert not v.marks
    w.step(-1)
    assert len(v.marks)==4
    w.undo.click()
    assert len(v.marks)==3
    orig=v.a.copy()
    w.presets['骨窗'].click()
    assert (v.w,v.c)==(2000,500)
    np.testing.assert_array_equal(orig,v.a)
    w.reset()
    assert (v.w,v.c)==(1500,-400)
    print('PASS: 18 frames both ways; mm / HU / ROI / arrow; undo, overlay isolation, WW/WL reset')
    for f in s.frames:
        assert digest(f.path.read_bytes())==f.sha256
    if len(sys.argv)>1:
        w.grab().save(sys.argv[1])
    from unittest.mock import patch
    from PySide6.QtGui import QImage
    from tempfile import TemporaryDirectory
    with patch('canvas.QInputDialog.getText',return_value=('中文标注', True)):
        draw(8,(160,180),(160,180))
        assert v.marks[-1].text=='中文标注'
    with TemporaryDirectory() as tmp:
        png=Path(tmp)/'view.png'
        with patch('app.QFileDialog.getSaveFileName',return_value=(str(png),'PNG')):
            w.shot()
        img=QImage(str(png))
        assert not img.isNull() and img.size()==v.grab().size()
        assert all(digest(f.path.read_bytes())==f.sha256 for f in s.frames)
    print('PASS: text annotation, PNG viewport dimensions, all source SHA-256 unchanged')
    w.session.marks.clear()
    disc=Disc(w,DISC,media.index_disc(DISC))
    assert disc.windowTitle()
    disc.close()
    import demo_server
    w.server,w.training_endpoint=demo_server.launch()
    def idle():
        end=time.monotonic()+25
        while w.task is not None and time.monotonic()<end:
            app.processEvents()
            time.sleep(.01)
        assert w.task is None
    d=Query(w,w.training_endpoint,True)
    idle()
    assert d.studies.topLevelItemCount()==1
    d.list_series()
    idle()
    assert d.series.topLevelItemCount()==2
    d.fetch(False)
    idle()
    assert w.session.source=='PACS' and w.session.complete
    print('PASS: Qt query / list series / C-MOVE / C-STORE / ViewerSession')
    times=[]
    for i in range(105):
        t=time.perf_counter()
        w.show_layer(1+i%2)
        v.repaint()
        app.processEvents()
        times.append(1000*(time.perf_counter()-t))
    print('Hidden Qt 512x512 warm, two layers, 100 switches p95 %.2f ms'%np.percentile(times[5:],95))
    w.close()


if __name__=='__main__':
    run()
