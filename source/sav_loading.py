"""Branded startup splash and thread-safe, truthful loading status for SAV Imports."""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap, QLinearGradient
from PySide6.QtWidgets import QApplication, QSplashScreen, QDialog, QVBoxLayout, QHBoxLayout, QLabel, QProgressBar

from sav_dialogs import apply_rounded_window

DARK_STYLE = """
QDialog { background:#121018; color:#f5f2fb; border:1px solid #393046; }
QLabel { background:transparent; color:#d8d1e3; }
QLabel#title { color:#fff; font-size:24px; font-weight:700; }
QLabel#eyebrow { color:#d898ef; font-size:11px; font-weight:700; }
QLabel#stage { color:#f1e9f8; font-size:14px; font-weight:600; }
QLabel#muted { color:#a89bb8; font-size:11px; }
QProgressBar { background:#292333; border:0; border-radius:4px; min-height:8px; max-height:8px; }
QProgressBar::chunk { border-radius:4px; background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #793cdc,stop:1 #f16cc9); }
"""

class StartupSplash(QSplashScreen):
    """Only startup milestones actually completed are represented by the bar."""
    def __init__(self,brand):
        from pathlib import Path
        self.brand=QPixmap(str(brand));self.art=QPixmap(str(Path(brand).with_name("sav-imports-splash.png")));self.status="Starting SAV Imports";self.done=0;self.total=3
        super().__init__(self.picture(),Qt.WindowStaysOnTopHint)
    def showEvent(self,event):
        super().showEvent(event);apply_rounded_window(self)
    def picture(self):
        pm=QPixmap(1024,512);pm.fill(QColor("#15111d"))
        q=QPainter(pm);q.setRenderHint(QPainter.Antialiasing,True)
        if not self.art.isNull() and self.art.size()==pm.size():
            q.drawPixmap(0,0,self.art)
        else:
            bg=QLinearGradient(0,0,1024,0);bg.setColorAt(0,QColor("#1d142d"));bg.setColorAt(1,QColor("#0e0c15"));q.fillRect(pm.rect(),bg)
            q.fillRect(0,0,1024,3,QColor("#a855dc"))
            if not self.brand.isNull():
                im=self.brand.scaled(112,112,Qt.KeepAspectRatio,Qt.SmoothTransformation);q.drawPixmap(52,62,im)
            q.fillRect(54,187,76,4,QColor("#ed55bc"))
            q.setPen(QColor("#f7f2fd"));q.setFont(QFont("Segoe UI",34,QFont.Bold));q.drawText(QRectF(50,194,530,61),Qt.AlignLeft|Qt.AlignVCenter,"SAV IMPORTS")
            q.setPen(QColor("#e6c3f5"));q.setFont(QFont("Segoe UI",16,QFont.DemiBold));q.drawText(QRectF(54,258,550,35),Qt.AlignLeft|Qt.AlignVCenter,"Your models. Your cars.")
            q.setPen(QColor("#b8a0ce"));q.setFont(QFont("Segoe UI",10,QFont.DemiBold));q.drawText(QRectF(55,301,550,24),Qt.AlignLeft|Qt.AlignVCenter,"VEHICLE IMPORT STUDIO")
            q.setPen(Qt.NoPen);q.setBrush(QColor("#30213b"));q.drawRoundedRect(QRectF(52,464,920,14),5,5)
        q.setPen(QColor("#f0e7f8"));q.setFont(QFont("Segoe UI",15,QFont.DemiBold));q.drawText(QRectF(52,393,920,31),Qt.AlignLeft|Qt.AlignVCenter,self.status)
        q.setPen(QColor("#b8a6ca"));q.setFont(QFont("Segoe UI",10));q.drawText(QRectF(53,428,920,26),Qt.AlignLeft|Qt.AlignVCenter,f"{self.done} of {self.total} startup stages complete")
        if self.done:q.fillRect(QRectF(52,464,920*self.done/self.total,14),QColor("#a855dc"))
        q.end();return pm
    def stage(self,done,label):
        self.done=max(0,min(self.total,int(done)));self.status=str(label)
        self.setPixmap(self.picture());self.repaint();QApplication.processEvents()

class LoadingPanel(QDialog):
    """Stage counts are factual, not an estimate of remaining time."""
    def __init__(self,parent,brand,label,title="Loading"):
        super().__init__(parent)
        self.setWindowTitle("SAV Imports | "+title)
        self.setWindowFlags(Qt.Dialog|Qt.FramelessWindowHint)
        self.setWindowModality(Qt.ApplicationModal);self.setMinimumWidth(470);self.setStyleSheet(DARK_STYLE)
        layout=QVBoxLayout(self);layout.setContentsMargins(25,23,25,23);layout.setSpacing(13)
        header=QHBoxLayout();mark=QLabel();image=QPixmap(str(brand))
        if not image.isNull():mark.setPixmap(image.scaled(53,53,Qt.KeepAspectRatio,Qt.SmoothTransformation));header.addWidget(mark)
        text=QVBoxLayout();e=QLabel("SAV IMPORTS  /  VEHICLE IMPORT STUDIO");e.setObjectName("eyebrow");text.addWidget(e)
        t=QLabel(title);t.setObjectName("title");text.addWidget(t);header.addLayout(text,1);layout.addLayout(header)
        desc=QLabel(label);desc.setWordWrap(True);layout.addWidget(desc)
        self.current=QLabel("Preparing...");self.current.setObjectName("stage");self.current.setWordWrap(True);layout.addWidget(self.current)
        self.bar=QProgressBar();self.bar.setRange(0,0);self.bar.setTextVisible(False);layout.addWidget(self.bar)
        self.note=QLabel("Starting background work");self.note.setObjectName("muted");layout.addWidget(self.note)
        self.completed=None;self.total=None
    def showEvent(self,event):
        super().showEvent(event);apply_rounded_window(self)
    def reject(self):
        # No pretend cancel: active file installation/build/geometry work is atomic.
        pass
    def progress(self,completed,total,label):
        self.completed,self.total=int(completed),int(total)
        self.bar.setRange(0,max(1,self.total));self.bar.setValue(max(0,min(self.total,self.completed)))
        self.current.setText(str(label))
    def elapsed(self,seconds):
        count=f"{self.completed} of {self.total} stages complete  |  " if self.total is not None else ""
        self.note.setText(f"{count}{seconds:.1f} s elapsed")
