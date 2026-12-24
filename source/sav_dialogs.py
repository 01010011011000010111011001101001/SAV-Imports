"""App-owned modal chrome. OS file selectors/security prompts remain native."""
from PySide6.QtCore import Qt,QObject,QEvent,QRectF
from PySide6.QtGui import QPixmap,QColor,QPainterPath,QRegion
from PySide6.QtWidgets import (QWidget,QFrame,QDialog,QLabel,QToolButton,QVBoxLayout,QHBoxLayout,QDialogButtonBox,QMessageBox,QColorDialog,QPlainTextEdit)
from pathlib import Path
BRAND=Path(__file__).resolve().parent/"assets"/"branding"/"sav-imports.png"
class _RoundedWindowMask(QObject):
    """Logical-pixel rounded outer window; clear on maximize/fullscreen."""
    def __init__(self,window,radius=12):
        super().__init__(window);self.window=window;self.radius=radius
    def update(self):
        w=self.window
        if w.isMaximized() or w.isFullScreen():
            w.clearMask();_native_corner_preference(w,False);return
        _native_corner_preference(w,True)
        rect=w.rect()
        if rect.width()<=0 or rect.height()<=0:return
        r=min(self.radius,rect.width()//4,rect.height()//4)
        path=QPainterPath();path.addRoundedRect(QRectF(rect),r,r)
        w.setMask(QRegion(path.toFillPolygon().toPolygon()))
    def eventFilter(self,obj,event):
        if event.type() in (QEvent.Resize,QEvent.WindowStateChange,QEvent.Show):self.update()
        return False

def apply_rounded_window(window):
    """Native corner preference plus a small app-local visual outline."""
    import sys
    if window.windowFlags()&Qt.FramelessWindowHint:
        mask=getattr(window,"_sav_rounded_mask",None)
        if mask is None:
            mask=_RoundedWindowMask(window);window._sav_rounded_mask=mask;window.installEventFilter(mask)
        mask.update()
    return _native_corner_preference(window,not (window.isMaximized() or window.isFullScreen()))

def _native_corner_preference(window,rounded):
    import sys
    if sys.platform!="win32":return False
    try:
        import ctypes
        from ctypes import wintypes
        hwnd=wintypes.HWND(int(window.winId()));corner=ctypes.c_int(2 if rounded else 1)
        fn=ctypes.windll.dwmapi.DwmSetWindowAttribute
        fn.argtypes=(wintypes.HWND,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD)
        fn.restype=ctypes.c_long
        return fn(hwnd,33,ctypes.byref(corner),ctypes.sizeof(corner))==0
    except (AttributeError,OSError,RuntimeError,TypeError,ValueError):return False
STYLE="""
QDialog {background:#191520;color:#f3ebf7;border:1px solid #594566;}
QWidget {color:#e9e0f2;font: 11pt 'Segoe UI';}
QFrame#dialogChrome {background:#201829;border:0;border-radius:5px;}
QLabel {background:transparent;} QLabel#dialogHeading {font-size:16px;font-weight:700;color:#f7ecff;}
QToolButton#dialogClose {background:transparent;border:0;border-radius:5px;font-size:22px;color:#f3eaf7;}
QToolButton#dialogClose:hover {background:#b82e48;}
QPushButton {background:#2d233b;color:#f4e9ff;border:1px solid #574265;border-radius:6px;padding:8px 17px;}
QPushButton:hover {background:#50356a;} QPushButton:default {background:#7939b0;border-color:#ab70d6;}
QLineEdit,QSpinBox,QPlainTextEdit {background:#17131d;border:1px solid #59466a;border-radius:3px;color:#f3ebf7;}
"""
class DialogDrag(QWidget):
    def __init__(self,dialog):super().__init__(dialog);self.dialog=dialog;self.origin=None
    def mousePressEvent(self,e):
        if e.button()!=Qt.LeftButton:return super().mousePressEvent(e)
        h=self.dialog.windowHandle();self.origin=None
        if h is not None and h.startSystemMove():e.accept();return
        self.origin=e.globalPosition().toPoint()-self.dialog.frameGeometry().topLeft();e.accept()
    def mouseMoveEvent(self,e):
        if self.origin is not None and e.buttons()&Qt.LeftButton:
            self.dialog.move(e.globalPosition().toPoint()-self.origin);e.accept();return
        super().mouseMoveEvent(e)
    def mouseReleaseEvent(self,e):self.origin=None;super().mouseReleaseEvent(e)

def title_row(dialog,title):
    frame=QFrame(dialog);frame.setObjectName("dialogChrome");l=QHBoxLayout(frame);l.setContentsMargins(8,4,4,4);l.setSpacing(7)
    drag=DialogDrag(dialog);row=QHBoxLayout(drag);row.setContentsMargins(0,0,0,0);row.setSpacing(8)
    pm=QPixmap(str(BRAND))
    if not pm.isNull():
        icon=QLabel();icon.setPixmap(pm.scaled(30,30,Qt.KeepAspectRatio,Qt.SmoothTransformation));icon.setAttribute(Qt.WA_TransparentForMouseEvents);row.addWidget(icon)
    text=QLabel(title);text.setObjectName("dialogHeading");text.setAttribute(Qt.WA_TransparentForMouseEvents);row.addWidget(text,1)
    l.addWidget(drag,1);close=QToolButton();close.setObjectName("dialogClose");close.setText("\u00d7");close.setFixedSize(34,30);close.setToolTip("Close dialog");close.setAccessibleName("Close dialog");close.clicked.connect(dialog.reject);l.addWidget(close)
    return frame

def message(parent,title,text,kind="information"):
    """Use real dialog buttons; closing confirmation never authorizes an action."""
    dialog=QDialog(parent);dialog.setWindowTitle(str(title));dialog.setWindowFlags(Qt.Dialog|Qt.FramelessWindowHint);dialog.setWindowModality(Qt.ApplicationModal);dialog.setStyleSheet(STYLE)
    dialog.setMinimumWidth(460);dialog.setMaximumWidth(690)
    layout=QVBoxLayout(dialog);layout.setContentsMargins(12,10,12,13);layout.setSpacing(14);layout.addWidget(title_row(dialog,str(title)))
    text=str(text)
    if len(text)>600:
        body=QPlainTextEdit();body.setReadOnly(True);body.setPlainText(text);body.setMinimumHeight(170);body.setMaximumHeight(300)
    else:
        body=QLabel(text);body.setTextFormat(Qt.PlainText);body.setWordWrap(True);body.setTextInteractionFlags(Qt.TextSelectableByMouse);body.setMinimumWidth(430)
    layout.addWidget(body)
    confirm=kind=="question"
    box=QDialogButtonBox(QDialogButtonBox.Yes|QDialogButtonBox.No if confirm else QDialogButtonBox.Ok)
    box.accepted.connect(dialog.accept);box.rejected.connect(dialog.reject);layout.addWidget(box)
    button=box.button(QDialogButtonBox.No if confirm else QDialogButtonBox.Ok)
    if button is not None:button.setDefault(True);button.setFocus()
    apply_rounded_window(dialog)
    result=dialog.exec()
    if confirm:return QMessageBox.Yes if result==QDialog.Accepted else QMessageBox.No
    return QMessageBox.Ok

def choose_colour(initial,parent,title):
    """Qt's actual color picker, not a fabricated preview; cancel is invalid."""
    dialog=QColorDialog(initial,parent);dialog.setWindowTitle(title)
    dialog.setOption(QColorDialog.DontUseNativeDialog,True);layout=dialog.layout()
    if layout is not None and hasattr(layout,"insertWidget"):
        dialog.setWindowFlags(Qt.Dialog|Qt.FramelessWindowHint)
        layout.insertWidget(0,title_row(dialog,title));dialog.setStyleSheet(STYLE)
    dialog.setWindowModality(Qt.ApplicationModal)
    apply_rounded_window(dialog)
    return dialog.selectedColor() if dialog.exec()==QDialog.Accepted else QColor()
