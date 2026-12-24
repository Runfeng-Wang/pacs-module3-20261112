from pathlib import Path
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QPushButton,
                               QTreeWidget,QTreeWidgetItem,QHeaderView,QAbstractItemView,QMessageBox)
from PySide6.QtCore import Qt
import pacs
import media


def button(name,callback,style=''):
    b=QPushButton(name)
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    b.clicked.connect(callback)
    return b


def label(text,style=''):
    l=QLabel(text)
    l.setTextFormat(Qt.PlainText)
    l.setObjectName(style)
    return l


def layout(box,outer=None,gap=8):
    box.setContentsMargins(0,0,0,0)
    box.setSpacing(gap)
    if outer is not None:
        outer.addLayout(box)
    return box


def tree(headers):
    t=QTreeWidget()
    t.setHeaderLabels(headers)
    t.header().setSectionResizeMode(QHeaderView.ResizeToContents)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setUniformRowHeights(True)
    return t


class Disc(QDialog):
    def __init__(self,parent,path,studies):
        super().__init__(parent)
        self.setWindowTitle('光盘目录')
        self.resize(780,510)
        col=QVBoxLayout(self)
        col.setContentsMargins(22,20,22,22)
        col.addWidget(label('选择外院检查','title'))
        col.addWidget(label(Path(path).as_posix(),'sub'))
        t=tree(['患者 / 检查 / 序列','对象数','UID'])
        col.addWidget(t)
        roots={}
        for study in studies:
            if study.patient not in roots:
                roots[study.patient]=QTreeWidgetItem(t,[study.patient])
            it=QTreeWidgetItem(roots[study.patient],[study.text or '检查',str(len(study.entries)),study.uid])
            it.data_obj=study
            groups={}
            for sid,r in study.entries:
                groups.setdefault(sid,[]).append(r)
            for i,(sid,entries) in enumerate(groups.items()):
                child=QTreeWidgetItem(it,['序列 '+str(i+1),str(len(entries)),sid])
                for r in entries:
                    QTreeWidgetItem(child,[r.DirectoryRecordType,'1',str(r.get('ReferencedSOPInstanceUIDInFile',''))])
        t.expandToDepth(0)
        if studies:
            t.setCurrentItem(t.topLevelItem(0).child(0))
        row=layout(QHBoxLayout(),col)
        row.addWidget(label('展开目录，选中检查后打开其所有 CT 序列。','sub'))
        row.addStretch()
        def choose():
            item=t.currentItem()
            while item and not hasattr(item,'data_obj'):
                item=item.parent()
            if not item:
                QMessageBox.information(self,'光盘','请先选中一项检查')
                return
            study=item.data_obj
            self.accept()
            parent.job(lambda progress:media.open_disc(path,study,progress),parent.install)
        row.addWidget(button('打开所选检查',choose,'primary'))


def table_rows(t,items,fields):
    t.clear()
    for ds in items:
        item=QTreeWidgetItem(t,[str(ds.get(k,'') or '') for k in fields])
        item.data_obj=ds


class Query(QDialog):
    def __init__(self,parent,cfg,demo=False):
        super().__init__(parent)
        self.owner=parent
        self.cfg=cfg
        self.demo=demo
        self.setWindowTitle('PACS · Study Root')
        self.resize(1040,700)
        col=QVBoxLayout(self)
        col.setContentsMargins(20,18,20,20)
        col.setSpacing(12)
        col.addWidget(label('教学 PACS  /  本机回环' if demo else 'PACS 调阅','title'))
        row=layout(QHBoxLayout(),col)
        self.entries=[]
        for name,attr in zip(['PACS 地址','端口','远端 AE','本机 AE','本机监听 IP','接收端口','回传 AE（可空）'],
                             ['host','port','remote','local','bind','listen','store_ae']):
            group=layout(QVBoxLayout())
            row.addLayout(group,2 if attr in ('host','bind','store_ae') else 1)
            group.addWidget(label(name,'sub'))
            edit=QLineEdit(str(getattr(cfg,attr)))
            edit.setReadOnly(demo)
            group.addWidget(edit)
            self.entries.append(edit)
        row=layout(QHBoxLayout(),col)
        self.filters=[]
        for name in ['患者 ID','患者姓名，可用 *','检查日期 YYYYMMDD','检查号']:
            edit=QLineEdit()
            edit.setPlaceholderText(name)
            row.addWidget(edit)
            self.filters.append(edit)
        self.query_btn=button('查询检查',self.query,'primary')
        row.addWidget(self.query_btn)
        self.studies=tree(['姓名','ID','日期','检查描述','模态','检查号','实例','Study UID'])
        self.studies.setRootIsDecorated(False)
        self.studies.setSelectionMode(QAbstractItemView.SingleSelection)
        col.addWidget(self.studies,3)
        row=layout(QHBoxLayout(),col)
        self.series_btn=button('查看 CT 序列',self.list_series)
        row.addWidget(self.series_btn)
        row.addWidget(label('可按 Ctrl 多选序列。整项调阅会获取所选检查的全部 CT 序列。','sub'))
        row.addStretch()
        self.series=tree(['序列号','部位','序列描述','模态','实例','Series UID'])
        self.series.setRootIsDecorated(False)
        self.series.setSelectionMode(QAbstractItemView.ExtendedSelection)
        col.addWidget(self.series,2)
        self.studies.itemSelectionChanged.connect(self.series.clear)
        self.studies.itemDoubleClicked.connect(lambda *_:self.list_series())
        row=layout(QHBoxLayout(),col)
        self.note=label('PACS 需预先登记本机 AE 与回传地址。','sub')
        row.addWidget(self.note,1)
        self.part=button('调阅所选序列',lambda:self.fetch(True))
        self.full=button('调阅整个检查',lambda:self.fetch(False),'primary')
        row.addWidget(self.part)
        row.addWidget(self.full)
        self.controls=[self.query_btn,self.series_btn,self.part,self.full,self.studies,self.series]+self.entries
        if demo:
            self.query()

    def busy(self,state):
        for widget in self.controls:
            widget.setEnabled(not state)
        if state:
            self.note.setText('正在查询…')
        else:
            self.note.setText(f'{self.studies.topLevelItemCount()} 项检查  ·  {self.series.topLevelItemCount()} 个已列出的序列')

    def run(self,work,done):
        self.busy(True)
        self.owner.job(work,done,lambda:self.busy(False))

    def query(self):
        self.studies.clear()
        self.series.clear()
        try:
            args=[x.text().strip() for x in self.entries]
            for i in (1,5):
                args[i]=int(args[i])
                if not 1<=args[i]<=65535:
                    raise ValueError
            self.cfg=pacs.Endpoint(*args)
            if not self.demo:
                self.owner.endpoint=self.cfg
        except ValueError:
            self.note.setText('端口应为 1 至 65535')
            return
        filters=[x.text().strip() for x in self.filters]
        def done(rows):
            table_rows(self.studies,rows,['PatientName','PatientID','StudyDate','StudyDescription',
                       'ModalitiesInStudy','AccessionNumber','NumberOfStudyRelatedInstances','StudyInstanceUID'])
            if rows:
                self.studies.setCurrentItem(self.studies.topLevelItem(0))
        self.run(lambda p:pacs.search(self.cfg,*filters),done)

    def study(self):
        rows=self.studies.selectedItems()
        if not rows:
            self.note.setText('请先查询并选择检查')
            return None
        return rows[0].data_obj.StudyInstanceUID

    def list_series(self):
        uid=self.study()
        if not uid:
            return
        self.series.clear()
        self.run(lambda p:pacs.series_list(self.cfg,uid),lambda rows:table_rows(self.series,rows,
                 ['SeriesNumber','BodyPartExamined','SeriesDescription','Modality','NumberOfSeriesRelatedInstances','SeriesInstanceUID']))

    def fetch(self,part):
        uid=self.study()
        if not uid:
            return
        selected=[r.data_obj for r in self.series.selectedItems()] if part else None
        if part and not selected:
            self.note.setText('请先查看并选择 CT 序列')
            return
        self.accept()
        self.owner.job(lambda p:pacs.retrieve(self.cfg,uid,self.owner.cache,selected,p),self.owner.install)

    def reject(self):
        if self.query_btn.isEnabled():
            super().reject()
