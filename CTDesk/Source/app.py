"""CTDesk • single-user teaching workstation."""
import sys
import tempfile
import shutil
from pathlib import Path
from collections import Counter
import numpy as np
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QFrame,
    QListWidget,QListWidgetItem,QButtonGroup,QMessageBox,QDialog,QPlainTextEdit,QFileDialog,
    QDoubleSpinBox,QSpinBox,QSlider,QAbstractSpinBox,QSizePolicy)
from PySide6.QtCore import Qt,QThread,Signal,QSize,QTimer,QEvent
from PySide6.QtGui import QIcon,QImage,QPixmap,QPainter,QColor,QPen
import media
import ct
from pacs import Endpoint
from sources import label,layout,button,Query,Disc
from canvas import Canvas,MODES,TIPS
import demo_server
import audit
from extras import Logs, Tone, Planes, volume
from PySide6.QtWidgets import QComboBox

BASE=Path(__file__).resolve().parent
DISC=BASE/'demo'/'DICOMDIR'
COMPAT=BASE/'interop'/'DICOMDIR'
PRESETS={'肺窗':(1500,-400),'骨窗':(2000,500),'软组织':(400,40),'脑窗':(80,40)}


class Worker(QThread):
    message=Signal(str)
    def __init__(self,work):
        super().__init__()
        self.work=work
        self.error=None

    def run(self):
        try:
            self.result=self.work(self.message.emit)
        except Exception as e:
            self.error=str(e) or repr(e)


def icon():
    b=QPixmap(80,80)
    b.fill(Qt.transparent)
    p=QPainter(b)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#173b41'))
    p.drawRoundedRect(0,0,80,80,16,16)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor('#63e7d0'),6))
    p.drawArc(13,13,54,54,45*16,275*16)
    p.drawLine(29,40,66,40)
    p.end()
    return QIcon(b)


def bar(outer,name='strip',pads=(14,7,14,7),gap=6):
    w=QWidget()
    w.setObjectName(name)
    row=layout(QHBoxLayout(w),gap=gap)
    row.setContentsMargins(*pads)
    outer.addWidget(w)
    return row


def spin(lo,hi,decimals=None,width=77):
    v=QSpinBox() if decimals is None else QDoubleSpinBox()
    if decimals is not None:
        v.setDecimals(decimals)
    v.setRange(lo,hi)
    v.setButtonSymbols(QAbstractSpinBox.NoButtons)
    v.setFixedWidth(width)
    v.setKeyboardTracking(False)
    return v


def summary(frames):
    counts=Counter(f.verdict for f in frames)
    return '   '.join(f'{k} {v}' for k,v in counts.items())


class Desk(QMainWindow):
    def __init__(self,autoload=True):
        super().__init__()
        self.setWindowTitle('CTDesk 2.0   /   CT 医学图像显示工作站   ·   教学演示')
        self.setWindowIcon(icon())
        self.resize(1290,825)
        self.session=None
        self.task=None
        self.server=None
        self.endpoint=Endpoint()
        self.cache=Path(tempfile.mkdtemp(prefix='ctdesk-'))
        audit.configure(self.cache/'events.sqlite')
        self.cine=QTimer(self)
        self.cine.timeout.connect(self.advance)
        self.group=[]
        self.index=0
        self.use_native=True
        self.demo=False
        base=QWidget()
        self.setCentralWidget(base)
        col=layout(QVBoxLayout(base),gap=0)
        header=bar(col,'header',(18,11,16,11),10)
        logo=label('')
        logo.setPixmap(self.windowIcon().pixmap(32,32))
        header.addWidget(logo)
        header.addWidget(label('CTDesk','brand'))
        header.addWidget(label('2.0   /   CT 阅片工作站','heading'))
        header.addStretch()
        header.addWidget(label('教学演示  ·  禁止用于诊断  ','sub'))
        self.links=[]
        for text,callback in [('压缩与验签样本',self.compat_disc),('示例光盘',self.disc_tree),('教学 PACS',self.training),('打开 DICOMDIR',self.choose_disc),('PACS 调阅',self.query)]:
            b=button(text,callback,'primary' if text=='PACS 调阅' else '')
            self.links.append(b)
            header.addWidget(b)
        body=layout(QHBoxLayout(),col,0)
        col.setStretch(1,1)
        rail=QFrame()
        rail.setObjectName('rail')
        rail.setFixedWidth(256)
        body.addWidget(rail)
        left=layout(QVBoxLayout(rail),gap=9)
        left.setContentsMargins(16,17,16,16)
        self.source=label('当前检查','accent')
        self.patient=label('—','title')
        self.info=label('','sub')
        self.info.setWordWrap(True)
        self.count=label('','heading')
        self.receive=label('','sub')
        for el in (self.source,self.patient,self.info,self.receive):
            left.addWidget(el)
        left.addSpacing(10)
        left.addWidget(self.count)
        self.series=QListWidget()
        self.series.setIconSize(QSize(58,58))
        self.series.setMinimumHeight(84)
        self.series.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.series.currentRowChanged.connect(self.switch)
        left.addWidget(self.series,1)
        left.addWidget(label('当前帧验签','heading'))
        self.badge=label('—')
        self.reason=label('','sub')
        self.reason.setWordWrap(True)
        self.reason.setMinimumHeight(40)
        self.stats=label('','sub')
        self.stats.setWordWrap(True)
        self.stats.setMinimumHeight(40)
        for el in (self.badge,self.reason,self.stats):
            left.addWidget(el)
        left.addWidget(button('会话与验签明细',self.details))
        left.addWidget(button('通信日志与导出',self.logs))
        right=layout(QVBoxLayout(),body,0)
        body.setStretch(1,1)
        row=bar(right,pads=(12,7,12,7),gap=3)
        self.modes=QButtonGroup(self)
        for i,mode in enumerate(MODES):
            tool=button(mode,lambda checked=False,k=i:self.set_mode(k),'tool')
            tool.setCheckable(True)
            tool.setToolTip(TIPS[i])
            self.modes.addButton(tool,i)
            row.addWidget(tool)
            if i==6:
                self.shapes=QComboBox()
                self.shapes.addItems(['椭圆','圆形','矩形'])
                self.shapes.setToolTip('选择 ROI 形状。圆形从圆心向边缘拖动。')
                self.shapes.currentTextChanged.connect(self.choose_shape)
                row.addWidget(self.shapes)
        self.modes.button(0).setChecked(True)
        row.addStretch()
        self.undo=button('撤销',self.undo_mark,'tool')
        row.addWidget(self.undo)
        row.addWidget(button('复位',self.reset,'tool'))
        row.addWidget(button('截图',self.shot,'small'))
        row=bar(right,pads=(16,5,14,9),gap=7)
        self.ww=spin(1,1000000,1,82)
        self.wl=spin(-1000000,1000000,1,82)
        for name,v in [('窗宽',self.ww),('窗位',self.wl)]:
            row.addWidget(label(name,'sub'))
            row.addWidget(v)
            v.valueChanged.connect(self.manual)
            row.addSpacing(4)
        self.presets={}
        for name in ['原窗',*PRESETS]:
            b=button(name,lambda checked=False,n=name:self.preset(n),'small')
            b.setCheckable(True)
            self.presets[name]=b
            row.addWidget(b)
        row.addStretch()
        row.addWidget(button('曲线',self.tone,'small'))
        self.mpr_btn=button('三平面',self.planes,'small')
        row.addWidget(self.mpr_btn)
        self.scale_info=label('','sub')
        row.addWidget(self.scale_info)
        self.view=Canvas()
        right.addWidget(self.view,1)
        self.view.tune.connect(lambda w,c:self.set_window(w,c))
        self.view.step.connect(self.step)
        self.view.tip.connect(self.tip)
        self.view.changed.connect(self.changed)
        row=bar(right,pads=(16,10,16,10),gap=11)
        self.play=button('播放',self.toggle_play,'small')
        self.play.setCheckable(True)
        row.addWidget(self.play)
        self.speed=QComboBox()
        self.speed.addItems(['3 fps','6 fps','10 fps','15 fps'])
        self.speed.setCurrentIndex(1)
        self.speed.currentTextChanged.connect(self.speed_changed)
        row.addWidget(self.speed)
        row.addWidget(button('上一层',lambda:self.step(-1),'small'))
        self.slider=QSlider(Qt.Horizontal)
        self.slider.setRange(1,1)
        row.addWidget(self.slider,1)
        self.number=spin(1,1,None,52)
        self.total=label('/  —','heading')
        row.addWidget(self.number)
        row.addWidget(self.total)
        row.addWidget(button('下一层',lambda:self.step(1),'small'))
        self.slider.valueChanged.connect(self.show_layer)
        self.number.valueChanged.connect(self.show_layer)
        foot=bar(col,'footer',(16,4,16,5))
        self.status=label('正在读取教学样本…','muted')
        self.status.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        foot.addWidget(self.status,1)
        foot.addWidget(label('滚轮翻层     Ctrl + 滚轮缩放     ← → 切层     Ctrl + Z 撤销','sub'))
        self.timer=QTimer(self)
        self.timer.setInterval(800)
        self.timer.timeout.connect(self.check_source)
        self.timer.start()
        if autoload:
            QTimer.singleShot(0,self.demo_disc)

    def choose_shape(self,name):
        self.view.shape=name
        if self.modes.button(6).isEnabled():
            self.set_mode(6)
            self.tip('从圆心向外拖动，按实际毫米半径计算' if name=='圆形' else '沿对角线拖动，绘制'+name+' ROI')

    def speed_changed(self):
        self.cine.setInterval(round(1000/int(self.speed.currentText().split()[0])))

    def stop_play(self):
        self.cine.stop()
        self.play.setChecked(False)
        self.play.setText('播放')

    def toggle_play(self):
        if self.cine.isActive() or not self.group or not self.view.image:
            self.stop_play()
            return
        self.set_mode(0)
        self.play.setChecked(True)
        self.play.setText('暂停')
        self.speed_changed()
        self.cine.start()

    def advance(self):
        if self.view.image and self.group:
            self.show_layer((self.index+1)%len(self.group)+1)
        else:
            self.stop_play()

    def logs(self):
        self.stop_play()
        Logs(self).exec()

    def tone(self):
        self.stop_play()
        if self.view.image:
            Tone(self).exec()

    def planes(self):
        self.stop_play()
        if not self.group or not self.view.image or self.task:
            return
        group=self.group
        current=self.index
        complete=self.session.complete
        def present(v):
            if self.group is not group:
                return
            dialog=Planes(self,v,current)
            if dialog.exec()==QDialog.Accepted:
                self.show_layer(dialog.index+1)
        self.job(lambda p:volume(group,complete,p),present)

    def tip(self,text):
        self.status.setText(text)
        self.status.setToolTip(text)

    def job(self,work,done,cleanup=lambda:None):
        self.stop_play()
        if self.task is not None:
            return
        for link in self.links:
            link.setEnabled(False)
        self.tip('正在处理…')
        task=Worker(work)
        self.task=task
        task.message.connect(self.tip)
        def finish():
            self.task=None
            for link in self.links:
                link.setEnabled(True)
            try:
                if task.error:
                    raise ValueError(task.error)
                self.tip('处理完成')
                done(task.result)
            except Exception as e:
                self.tip('操作未完成，当前会话未替换')
                QMessageBox.warning(QApplication.activeWindow() or self,'操作未完成',str(e))
            finally:
                cleanup()
                task.deleteLater()
        task.finished.connect(finish)
        task.start()

    def replace_ok(self):
        self.stop_play()
        return not self.session or not any(self.session.marks.values()) or QMessageBox.question(
            self,'切换检查','切换后本次标注将被清除。继续打开其他检查？')==QMessageBox.Yes

    def compat_disc(self):
        if self.replace_ok():
            self.job(lambda p:media.open_disc(COMPAT,media.index_disc(COMPAT)[0],p),self.install)

    def demo_disc(self):
        if self.replace_ok():
            self.job(lambda p:media.open_disc(DISC,media.index_disc(DISC)[0],p),self.install)

    def disc_tree(self):
        if self.replace_ok():
            Disc(self,DISC,media.index_disc(DISC)).exec()

    def choose_disc(self):
        if not self.replace_ok():
            return
        path,_=QFileDialog.getOpenFileName(self,'选择光盘根目录的 DICOMDIR','','DICOMDIR (DICOMDIR dicomdir)')
        if path:
            def show(studies):
                if not studies:
                    raise ValueError('目录内没有检查')
                Disc(self,path,studies).exec()
            self.job(lambda p:media.index_disc(path),show)

    def query(self):
        if self.replace_ok():
            Query(self,self.endpoint).exec()

    def training(self):
        if not self.replace_ok():
            return
        try:
            if not self.server:
                self.server,self.training_endpoint=demo_server.launch()
            Query(self,self.training_endpoint,True).exec()
        except Exception as exc:
            QMessageBox.warning(self,'教学 PACS',str(exc))

    def install(self,s):
        if not s.stacks:
            raise ValueError('没有可读 CT。缺失 %s，跳过 %s\n'%(s.missing,s.skipped)+'\n'.join((s.issues+s.log)[:8]))
        self.stop_play()
        self.session=s
        self.source.setText(s.source+('    /    合成样本' if s.patient_id in ('DEMO-CT-01','COMPAT-02') else '    /    当前检查'))
        self.patient.setText((s.patient_name or '匿名').replace('^',' ')[:18])
        self.info.setText(f'{s.patient_id}   ·   {s.date}\n{s.description}'[:90])
        state='完整' if s.complete else '部分'
        self.receive.setText(f'{state}   {len(s.received)} / {len(s.expected)} 实例    ·    {len(s.frames)} 帧')
        self.receive.setStyleSheet('color:'+('#74dfca' if s.complete else '#ffb577'))
        self.count.setText(f'序列与分组    {len(s.stacks)}')
        self.series.blockSignals(True)
        self.series.clear()
        for group in s.stacks:
            f=group[len(group)//2]
            item=QListWidgetItem(f'{f.label[:16]}\n{len(group)} 层')
            item.setToolTip(f'{f.label}\n{f.series}\n{summary(group)}')
            try:
                gray=ct.linear(ct.values(f,ct.pixels(f)),*(f.window or (400,40)),f.photo)
                h,w=gray.shape
                im=QImage(gray.data,w,h,w,QImage.Format_Grayscale8)
                item.setIcon(QIcon(QPixmap.fromImage(im).scaled(58,58,Qt.KeepAspectRatio,Qt.SmoothTransformation)))
            except Exception:
                pass
            self.series.addItem(item)
        self.series.blockSignals(False)
        self.series.setCurrentRow(0)
        if not s.complete or s.skipped:
            QMessageBox.warning(self,'接收与读取统计',f'缺失 {s.missing}  ·  跳过 {s.skipped}\n'+'\n'.join(s.issues[:5]))

    def switch(self,k):
        if k<0:
            return
        self.stop_play()
        self.view.lut=None
        self.group=self.session.stacks[k]
        self.play.setEnabled(len(self.group)>1)
        self.view.reset()
        self.use_native=True
        for w in (self.number,self.slider):
            w.blockSignals(True)
            w.setMaximum(len(self.group))
            w.blockSignals(False)
        self.total.setText('/  '+str(len(self.group)))
        self.show_layer(1)

    def show_layer(self,n):
        if not self.group:
            return
        n=max(1,min(len(self.group),n))
        self.index=n-1
        f=self.group[self.index]
        for w in (self.number,self.slider):
            w.blockSignals(True)
            w.setValue(n)
            w.blockSignals(False)
        self.badge.setText(f.verdict if f.scheme=='无课程签名' else f.verdict+'   ·   '+f.scheme)
        self.shapes.setEnabled(f.hu_ok)
        self.mpr_btn.setEnabled(f.hu_ok and len(self.group)>=3 and self.session.complete)
        color={'通过':'#63e5c6','失败':'#ff9189'}.get(f.verdict,'#ffcb80')
        self.badge.setStyleSheet('color:'+color+'; font-weight:bold; font-size:16px')
        self.reason.setText(f.detail)
        self.stats.setText('本组   '+summary(self.group).replace('   无签名','\n无签名'))
        self.scale_info.setText(('%.3g × %.3g mm'%f.spacing if f.spacing else '间距未知')+('' if f.hu_ok else '  /  无 HU'))
        for i in (4,5,6):
            self.modes.button(i).setEnabled(bool(f.spacing) if i==4 else f.hu_ok)
        if not self.modes.checkedButton().isEnabled():
            self.set_mode(0)
        try:
            w,c=(f.window or (400,40)) if self.use_native else (self.ww.value(),self.wl.value())
            self.view.show_frame(f,self.session.marks.setdefault(f.key,[]),w,c)
            self.set_window(w,c,self.use_native,False)
            self.changed()
        except Exception as e:
            self.tip('源文件不可用，请重新打开  ·  '+str(e))
            self.badge.setText('源文件不可用')
            self.reason.setText('请核对介质并重新打开')
            self.undo.setEnabled(False)

    def check_source(self):
        if not self.view.image or not self.view.frame:
            return
        try:
            stat=self.view.frame.path.stat()
            signature=(self.view.frame.key,stat.st_size,stat.st_mtime_ns,stat.st_ino)
        except OSError:
            signature=None
        if signature is None or (getattr(self,'stamp',None) and self.stamp[0]==signature[0] and self.stamp!=signature):
            self.show_layer(self.index+1)
        self.stamp=signature

    def step(self,d):
        self.show_layer(self.index+1+d)

    def changed(self):
        self.undo.setEnabled(bool(self.view.marks))
        if self.view.frame:
            self.tip(f'本层标注 {len(self.view.marks)}   ·   SOP  {self.view.frame.sop}')

    def set_mode(self,i):
        if i:
            self.stop_play()
        self.view.mode=MODES[i]
        self.view.drag=None
        self.modes.button(i).setChecked(True)
        self.view.setCursor(Qt.CrossCursor if i>=4 else Qt.ArrowCursor)
        self.tip(TIPS[i])

    def set_window(self,w,c,native=False,draw=True):
        self.use_native=native
        for v,x in ((self.ww,w),(self.wl,c)):
            v.blockSignals(True)
            v.setValue(x)
            v.blockSignals(False)
        for k,b in self.presets.items():
            b.setChecked(native if k=='原窗' else (not native and PRESETS[k]==(w,c)))
        if draw:
            self.view.window(self.ww.value(),self.wl.value())

    def manual(self):
        self.set_window(self.ww.value(),self.wl.value())

    def preset(self,name):
        if self.group:
            if name=='原窗':
                self.set_window(*(self.view.frame.window or (400,40)),native=True)
            else:
                self.set_window(*PRESETS[name])

    def reset(self):
        self.stop_play()
        self.view.lut=None
        self.view.reset()
        self.preset('原窗')
        self.set_mode(0)

    def undo_mark(self):
        if self.view.image and self.view.marks:
            self.view.marks.pop()
            self.view.update()
            self.changed()

    def shot(self):
        self.stop_play()
        if not self.view.image:
            return
        path,_=QFileDialog.getSaveFileName(self,'截图仅供教学，请确认无敏感信息','CT-view.png','PNG (*.png)')
        if path:
            out=Path(path)
            if out.suffix.lower()!='.png':
                out=Path(path+'.png')
            if out.exists() or out.is_symlink():
                QMessageBox.warning(self,'截图','请使用未占用的新文件名')
                return
            self.view.hover=''
            self.tip('已保存当前视口 PNG' if self.view.grab().save(str(out),'PNG') else '截图失败')

    def details(self):
        self.stop_play()
        s=self.session
        if not s:
            return
        f=self.view.frame
        d=QDialog(self)
        d.setWindowTitle('会话与验签明细')
        d.resize(890,630)
        col=QVBoxLayout(d)
        col.addWidget(label('当前帧与接收证据','title'))
        area=QPlainTextEdit()
        area.setReadOnly(True)
        lines=[f'{s.source}  |  {s.patient_id}  |  {s.description}',f'Study  {s.study}',f'Series  {f.series}',
               f'SOP  {f.sop}   /   帧 {f.number}',str(f.path),'SHA-256  '+f.sha256,
               f'签名格式 {f.scheme}   传输语法 {ct.UID(f.transfer).name}   {f.transfer}',
               f'位置 {f.position}   行列间距 {f.spacing}   斜率 {f.slope}   截距 {f.intercept}   单位 {f.unit}',
               '',f'预计 {len(s.expected)}  可读 {len(s.received)}  缺失 {s.missing}  跳过 {s.skipped}',
               *s.log,*s.issues,'','未读 UID',*sorted(s.expected-s.received),'',
               '各签名格式只覆盖相应约定的解码像素与字段。无签名不能确认完整性。','全检查  '+summary(s.frames)]
        for group in s.stacks:
            lines.extend(['',group[0].label+'   '+summary(group)])
            for i,g in enumerate(group):
                lines.append(f'层 {i+1}   SOP …{g.sop[-14:]}  帧 {g.number}   {g.verdict}  {g.detail}')
        area.setPlainText('\n'.join(lines))
        col.addWidget(area)
        d.exec()

    def keyPressEvent(self,e):
        if e.key() in (Qt.Key_Left,Qt.Key_Right,Qt.Key_Up,Qt.Key_Down):
            self.step(1 if e.key() in (Qt.Key_Right,Qt.Key_Down) else -1)
        elif e.key()==Qt.Key_Z and e.modifiers() & Qt.ControlModifier:
            self.undo_mark()
        else:
            super().keyPressEvent(e)

    def closeEvent(self,e):
        if self.task:
            self.tip('请等待当前操作完成再关闭')
            e.ignore()
            return
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        self.stop_play()
        audit.journal.conn.close()
        ct._load.cache_clear()
        shutil.rmtree(self.cache,ignore_errors=True)
        e.accept()


def main():
    app=QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet((BASE/'style.qss').read_text('utf-8'))
    w=Desk()
    if '--smoke' in sys.argv:
        def smoke():
            if w.task:
                QTimer.singleShot(200,smoke)
                return
            ok=w.session and w.session.complete and len(w.session.frames)==18 and w.view.image
            if ok:
                import traceback,json
                result=Path(sys.argv[sys.argv.index('--smoke')+1])
                try:
                    from selfcheck import verify
                    data=verify(w)
                    result.with_suffix('.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8')
                    ok=w.grab().save(str(result))
                except Exception:
                    result.with_suffix('.txt').write_text(traceback.format_exc(),'utf-8')
                    ok=False
            w.close()
            app.exit(0 if ok else 2)
        QTimer.singleShot(1000,smoke)
        w.setAttribute(Qt.WA_DontShowOnScreen)
    else:
        screen=app.primaryScreen().availableGeometry()
        w.resize(min(1290,screen.width()-30),min(825,screen.height()-55))
    w.show()
    sys.exit(app.exec())


if __name__=='__main__':
    main()
