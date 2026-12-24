"""Coordinate transforms and transient overlays. No writer for source CT."""
import math
from dataclasses import dataclass
import numpy as np
from PySide6.QtCore import Qt,QPointF,QRectF,Signal
from PySide6.QtGui import QPainter,QImage,QFont,QColor,QPen,QPolygonF
from PySide6.QtWidgets import QWidget,QInputDialog
import ct

MODES=['浏览','调窗','平移','缩放','长度','点值','ROI','箭头','文字']
TIPS=['滚轮翻层  ·  左键上下拖动快速浏览','左右改窗宽，上下改窗位','拖动画面移动','向上拖动放大，向下缩小',
      '拖动两点，测量平面距离','单击像素读取 HU','选择形状后拖动，统计时排除填充值','拖动从起点指向目标','单击定位并输入标注']
AQUA='#55e4cc'
GOLD='#ffd172'


@dataclass
class Mark:
    mode: str
    p: tuple
    q: tuple
    text: str
    shape: str = '椭圆'


class Canvas(QWidget):
    step=Signal(int)
    tune=Signal(float,float)
    tip=Signal(str)
    changed=Signal()

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setMinimumSize(420,310)
        self.mode=MODES[0]
        self.shape='椭圆'
        self.lut=None
        self.frame=None
        self.image=None
        self.drag=None
        self.hover=''
        self.offset=QPointF()
        self.zoom=1
        self.marks=[]
        self.a=None

    def reset(self):
        self.offset=QPointF()
        self.zoom=1
        self.update()

    def show_frame(self,f,marks,w,c):
        self.drag=None
        self.hover=''
        self.frame=f
        self.marks=marks
        self.a=None
        self.image=None
        self.update()
        self.a=ct.values(f,ct.pixels(f))
        self.window(w,c)

    def window(self,w,c):
        if self.a is None:
            return
        self.w,self.c=w,c
        arr=np.ascontiguousarray(ct.linear(self.a,w,c,self.frame.photo))
        if self.lut is not None:
            arr=self.lut[arr]
        h,b=arr.shape
        self.image=QImage(arr.data,b,h,b,QImage.Format_Grayscale8).copy()
        self.update()

    def rectf(self):
        h,w=self.a.shape
        sy,sx=self.frame.spacing or (1,1)
        k=min((self.width()-8)/(sx*w),(self.height()-8)/(sy*h))*self.zoom
        r=QRectF(0,0,w*sx*k,h*sy*k)
        r.moveCenter(QPointF(self.width()/2,self.height()/2)+self.offset)
        return r

    def project(self,point):
        x,y=point
        r=self.rectf()
        h,w=self.a.shape
        return QPointF(r.x()+(x+.5)*r.width()/w,r.y()+(y+.5)*r.height()/h)

    def unproject(self,point):
        r=self.rectf()
        h,w=self.a.shape
        return (min(w-1,max(0,int((point.x()-r.x())*w/r.width()))),
                min(h-1,max(0,int((point.y()-r.y())*h/r.height()))))

    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor('#030609'))
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setFont(QFont('Microsoft YaHei UI',10))
        if self.image is None:
            p.setPen(QColor('#8799ad'))
            p.drawText(self.rect(),Qt.AlignCenter,'暂无可显示图像  ·  请检查数据来源')
            p.end()
            return
        p.drawImage(self.rectf(),self.image)
        for m in self.marks:
            self.draw_mark(p,m)
        if self.drag and self.mode in ('长度','箭头','ROI'):
            self.draw_mark(p,Mark(self.mode,self.start,self.end,'',self.shape))
        f=self.frame
        p.setPen(QColor('#b9cad6'))
        p.drawText(18,28,f'WW  {self.w:g}    WL  {self.c:g}')
        p.drawText(18,50,f'{self.zoom*100:.0f}%   ·   {self.a.shape[1]} × {self.a.shape[0]}')
        if self.lut is not None:
            p.drawText(18,72,'自定义灰度曲线')
        if f.lossy:
            p.setPen(QColor(GOLD))
            p.drawText(18,94,'有损或可能有损 · 仅供浏览')
        p.drawText(18,self.height()-18,self.hover)
        txt=f'原始帧  {f.number}'
        p.drawText(self.width()-18-p.fontMetrics().horizontalAdvance(txt),28,txt)
        pos=f'层位置  {f.z:.2f} mm' if f.z is not None else '层位置未知'
        p.drawText(self.width()-18-p.fontMetrics().horizontalAdvance(pos),self.height()-18,pos)
        if f.verdict!='通过':
            p.setPen(QColor(GOLD))
            msg='验签'+f.verdict
            p.drawText(self.width()-18-p.fontMetrics().horizontalAdvance(msg),50,msg)
        p.end()

    def draw_mark(self,p,m):
        a,b=self.project(m.p),self.project(m.q)
        p.setPen(QPen(QColor(GOLD),2))
        if m.mode=='ROI':
            if m.shape=='矩形':
                p.drawRect(QRectF(a,b).normalized())
            elif m.shape=='圆形':
                r=math.hypot(a.x()-b.x(),a.y()-b.y())
                p.drawEllipse(a,r,r)
            else:
                p.drawEllipse(QRectF(a,b).normalized())
        elif m.mode in ('长度','箭头'):
            p.drawLine(a,b)
            if m.mode=='箭头':
                theta=math.atan2(a.y()-b.y(),a.x()-b.x())
                p.setBrush(QColor(GOLD))
                p.drawPolygon(QPolygonF([b]+[b+QPointF(14*math.cos(t),14*math.sin(t)) for t in (theta-.37,theta+.37)]))
                p.setBrush(Qt.NoBrush)
            else:
                for v in (a,b):
                    p.drawEllipse(v,3,3)
        else:
            p.drawLine(a+QPointF(-6,0),a+QPointF(6,0))
            p.drawLine(a+QPointF(0,-6),a+QPointF(0,6))
        if m.text:
            width=p.fontMetrics().horizontalAdvance(m.text)+14
            x=min(max(b.x()+7,0),self.width()-width)
            y=min(max(b.y()-28,0),self.height()-26)
            p.fillRect(QRectF(x,y,width,26),QColor(15,23,32,215))
            p.drawText(QPointF(x+7,y+18),m.text)

    def wheelEvent(self,e):
        if not self.image:
            return
        delta=e.angleDelta().y()
        if e.modifiers() & Qt.ControlModifier:
            self.zoom=max(.2,min(10,self.zoom*(1.15 if delta>0 else 1/1.15)))
            self.update()
        elif delta:
            self.step.emit(-1 if delta>0 else 1)

    def mousePressEvent(self,e):
        if not self.image or e.button()!=Qt.LeftButton:
            return
        if self.mode in MODES[4:] and not self.rectf().contains(e.position()):
            return
        self.drag=e.position()
        self.start=self.end=self.unproject(e.position())
        self.orig=(self.w,self.c,self.offset,self.zoom)

    def mouseMoveEvent(self,e):
        if not self.image:
            return
        pos=e.position()
        self.end=self.unproject(pos)
        x,y=self.end
        v=self.a[y,x]
        line=f'X {x}    Y {y}    '
        self.hover=(line+(f'{v:.1f} HU' if self.frame.hu_ok and np.isfinite(v) else 'HU 不可用')) if self.rectf().contains(pos) else ''
        if self.drag:
            dx,dy=(pos-self.drag).toTuple()
            w,c,off,zoom=self.orig
            if self.mode=='浏览' and abs(dy)>=14:
                self.step.emit(int(dy/14))
                self.drag=pos if self.image else None
            elif self.mode=='调窗':
                self.tune.emit(max(1,w+dx*3),c-dy*2)
            elif self.mode=='平移':
                self.offset=off+QPointF(dx,dy)
            elif self.mode=='缩放':
                self.zoom=max(.2,min(10,zoom*math.exp(-dy/160)))
        self.update()

    def mouseReleaseEvent(self,e):
        if not self.drag or not self.image:
            return
        self.drag=None
        if self.mode in MODES[4:]:
            a,b=self.start,self.unproject(e.position())
            text=''
            try:
                if self.mode=='长度':
                    text=f'{ct.length(self.frame,a,b):.2f} mm'
                elif self.mode=='点值':
                    b=a
                    v=self.a[a[1],a[0]]
                    if not self.frame.hu_ok or not np.isfinite(v):
                        raise ValueError('填充值或 HU 参数无效')
                    text=f'{v:.1f} HU'
                elif self.mode=='ROI':
                    n,m,s=ct.roi(self.frame,self.a,a,b,self.shape)
                    text=f'{self.shape}  n={n}  均值 {m:.1f}  σ {s:.1f} HU'
                elif self.mode=='文字':
                    text,ok=QInputDialog.getText(self,'文字标注','当前帧标注（最多 28 字）')
                    if not ok or not text.strip():
                        return
                    text=text.strip()[:28]
                    b=a
                self.marks.append(Mark(self.mode,a,b,text,self.shape))
                self.changed.emit()
            except ValueError as exc:
                self.tip.emit(str(exc))
        self.update()
