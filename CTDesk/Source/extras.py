"""Optional Qt views for communication evidence, tone curves and orthogonal planes."""
from types import SimpleNamespace
from pathlib import Path
from datetime import datetime
import numpy as np
from PySide6.QtCore import Qt,QPointF,QRectF
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QSlider,QPlainTextEdit,
                               QFileDialog,QMessageBox,QStackedWidget)
from PySide6.QtGui import QPainter,QImage,QColor,QPen,QFont
import audit
import ct
import mpr
import tonecurve
from sources import button,label,layout


class Logs(QDialog):
    def __init__(self,owner):
        super().__init__(owner)
        self.setWindowTitle('CTDesk  /  通信日志')
        self.resize(980,580)
        col=QVBoxLayout(self)
        col.setContentsMargins(22,22,22,22)
        self.head=label('','title')
        col.addWidget(self.head)
        col.addWidget(label('记录本次启动期间的操作、状态码与计数。关闭后清除，导出前请核对范围。','sub'))
        self.box=QPlainTextEdit()
        self.box.setReadOnly(True)
        self.box.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.box.setStyleSheet('font-family: Consolas; font-size: 13px; padding: 14px')
        col.addWidget(self.box,1)
        row=layout(QHBoxLayout(),col)
        row.addWidget(label('UTC 时间    /    批次    /    操作    /    阶段    /    状态    /    计数','sub'))
        row.addStretch()
        row.addWidget(button('刷新',self.reload))
        row.addWidget(button('导出日志 ZIP',self.save,'primary'))
        self.reload()

    def reload(self):
        data,dropped=audit.journal.snapshot()
        self.head.setText(f'通信与读取记录    {len(data)} 条    ·    丢失 {dropped} 条')
        self.box.setPlainText('\n'.join(audit.journal.lines(data)))
        self.box.verticalScrollBar().setValue(self.box.verticalScrollBar().maximum())

    def save(self):
        name='CTDesk-log-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'.zip'
        path,_=QFileDialog.getSaveFileName(self,'保存到新 ZIP 文件',name,'ZIP (*.zip)')
        if not path:
            return
        try:
            meta=audit.journal.export(path if path.lower().endswith('.zip') else path+'.zip')
            self.head.setText(f"已导出 {meta['events']} 条记录   ·   丢失 {meta['dropped']} 条")
        except FileExistsError:
            QMessageBox.warning(self,'文件已存在','请另选一个新文件名')
        except OSError:
            QMessageBox.warning(self,'写入失败','请检查保存位置和磁盘空间')


class Chart(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(260,260)
        self.lut=None

    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#07121b'))
        p.setPen(QColor('#243848'))
        for i in (65,130,195):
            p.drawLine(i,0,i,260)
            p.drawLine(0,i,260,i)
        p.drawLine(2,257,257,2)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#62e3cf'),2))
        ys=self.lut if self.lut is not None else range(256)
        for i in range(1,256):
            p.drawLine(i+1,257-int(ys[i-1]),i+2,257-int(ys[i]))
        p.end()


class Tone(QDialog):
    def __init__(self,owner):
        super().__init__(owner)
        self.setWindowTitle('灰度曲线')
        self.canvas=owner.view
        self.original=self.canvas.lut
        self.controls=[]
        col=QVBoxLayout(self)
        col.setContentsMargins(18,18,18,18)
        col.addWidget(label('灰度曲线','title'))
        col.addWidget(label('横轴为输入灰度，纵轴为显示灰度。HU 保持不变。','sub'))
        self.chart=Chart()
        col.addWidget(self.chart,0,Qt.AlignHCenter)
        for title,k in zip(['暗部','中间调','亮部'],[64,128,192]):
            row=layout(QHBoxLayout(),col)
            row.addWidget(label(title))
            s=QSlider(Qt.Horizontal)
            s.setRange(k-31,k+31)
            s.setValue(int(self.original[k]) if self.original is not None else k)
            row.addWidget(s,1)
            self.controls.append(s)
            s.valueChanged.connect(self.preview)
        row=layout(QHBoxLayout(),col)
        row.addWidget(button('线性',self.identity))
        row.addWidget(button('取消',self.reject))
        row.addWidget(button('应用',self.accept,'primary'))
        self.preview()

    def identity(self):
        for s,x in zip(self.controls,(64,128,192)):
            s.setValue(x)

    def preview(self):
        ys=[s.value() for s in self.controls]
        pts=[(0,0)]+[(k/255,y/255) for k,y in zip((64,128,192),ys)]+[(1,1)]
        self.chart.lut=None if ys==[64,128,192] else tonecurve.build_lut(pts)
        self.chart.update()
        self.canvas.lut=self.chart.lut
        self.canvas.window(self.canvas.w,self.canvas.c)

    def reject(self):
        self.canvas.lut=self.original
        self.canvas.window(self.canvas.w,self.canvas.c)
        super().reject()


def volume(group,complete,progress=lambda _:None):
    refs=[SimpleNamespace(frame_of_reference_uid=f.stack[1],image_orientation=f.orientation,
          pixel_spacing=f.spacing,image_position=f.position,rows=f.stack[4],columns=f.stack[5],source=f)
          for f in group]

    def read(ref):
        f=ref.source
        progress('MPR 读取源帧 '+str(f.number))
        return SimpleNamespace(hu=f.hu_ok,spacing=f.spacing,inverse=f.photo=='MONOCHROME1',
                               values=ct.values(f,ct.pixels(f)))
    return mpr.reconstruct(SimpleNamespace(frames=refs),SimpleNamespace(read=read),complete=complete)


class Plane(QWidget):
    def __init__(self,host,axis):
        super().__init__()
        self.host=host
        self.axis=axis
        self.setMinimumSize(230,220)
        self.setCursor(Qt.CrossCursor)
        self.box=QRectF()

    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#030609'))
        v=self.host.vol
        a,sp,xy=v.section(self.axis,self.host.point)
        raw=ct.linear(a,*self.host.wc,'MONOCHROME1' if v.inverse else 'MONOCHROME2')
        data=np.ascontiguousarray(raw if self.host.lut is None else self.host.lut[raw])
        h,w=data.shape
        self.wh=(w,h)
        k=min((self.width()-12)/(w*sp[1]),(self.height()-75)/(h*sp[0]))
        rect=self.box=QRectF(0,0,w*sp[1]*k,h*sp[0]*k)
        rect.moveCenter(QPointF(self.width()/2,self.height()/2))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(rect,QImage(data.data,w,h,w,QImage.Format_Grayscale8))
        p.setPen(QPen(QColor('#55e4cc'),1))
        x=rect.x()+(xy[0]+.5)*rect.width()/w
        y=rect.y()+(xy[1]+.5)*rect.height()/h
        p.drawLine(QPointF(x,rect.y()),QPointF(x,rect.bottom()))
        p.drawLine(QPointF(rect.x(),y),QPointF(rect.right(),y))
        i=mpr.NORMALS[self.axis]
        p.drawText(14,25,f'{mpr.PLANES[self.axis]}   {self.host.point[i]+1} / {v.xyz.shape[i]}')
        p.end()

    def locate(self,e):
        pt=e.position()
        if self.box.contains(pt):
            uv=[(p-start)*n/length-.5 for p,start,n,length in (
                (pt.x(),self.box.x(),self.wh[0],self.box.width()),(pt.y(),self.box.y(),self.wh[1],self.box.height()))]
            self.host.setpoint(self.host.vol.locate(self.axis,self.host.point,*uv))

    def mousePressEvent(self,e):
        self.locate(e)

    def mouseMoveEvent(self,e):
        if e.buttons() & Qt.LeftButton:
            self.locate(e)

    def wheelEvent(self,e):
        point=list(self.host.point)
        i=mpr.NORMALS[self.axis]
        point[i]=min(self.host.vol.xyz.shape[i]-1,max(0,point[i]+(1 if e.angleDelta().y()<0 else -1)))
        self.host.setpoint(tuple(point))


class Planes(QDialog):
    def __init__(self,owner,v,index):
        super().__init__(owner)
        self.vol=v
        self.wc=owner.view.w,owner.view.c
        self.lut=owner.view.lut
        self.setWindowTitle('CTDesk  /  三平面重建')
        self.resize(1120,550)
        col=QVBoxLayout(self)
        col.addWidget(label('三平面联动    /    仅供教学','title'))
        col.addWidget(label('单击定位，滚轮翻层。重建视图没有独立签名，测量与标注请返回源层。','sub'))
        row=layout(QHBoxLayout(),col)
        self.panes=[Plane(self,i) for i in range(3)]
        for pane in self.panes:
            row.addWidget(pane,1)
        col.setStretch(2,1)
        row=layout(QHBoxLayout(),col)
        self.loc=label('','accent')
        row.addWidget(self.loc)
        row.addStretch()
        row.addWidget(button('关闭',self.reject))
        row.addWidget(button('定位到源层',self.accept,'primary'))
        self.setpoint(v.initial_point(index))

    def setpoint(self,point):
        self.point=point
        for pane in self.panes:
            pane.update()
        self.index=self.vol.source_index(point)
        self.loc.setText(f'源层 {self.index+1}    ·    X {point[0]}    Y {point[1]}    Z {point[2]}')
