"""Paint-only A/D rotation, including focused viewport and non-editable controls."""
from PySide6.QtCore import QObject,QEvent,Qt
from PySide6.QtWidgets import (QApplication,QWidget,QLineEdit,QTextEdit,QPlainTextEdit,QAbstractSpinBox,QFontComboBox,QComboBox)

def typing_focus(widget):
    while isinstance(widget,QWidget):
        if isinstance(widget,(QLineEdit,QTextEdit,QPlainTextEdit,QAbstractSpinBox,QFontComboBox)):return True
        if isinstance(widget,QComboBox) and widget.isEditable():return True
        widget=widget.parentWidget()
    return False

class PaintRotationKeys(QObject):
    def __init__(self,page,enabled,rotate,step=3.):
        super().__init__(page);self.page=page;self.enabled=enabled;self.rotate=rotate;self.step=float(step)
        QApplication.instance().installEventFilter(self)
    def eventFilter(self,watched,event):
        if event.type() not in (QEvent.ShortcutOverride,QEvent.KeyPress,QEvent.KeyRelease):return False
        if event.key() not in (Qt.Key_A,Qt.Key_D) or event.modifiers()!=Qt.NoModifier:return False
        if not isinstance(watched,QWidget) or not self.page.isVisible() or watched.window() is not self.page.window():return False
        if not self.enabled() or typing_focus(QApplication.focusWidget()) or typing_focus(watched):return False
        if event.type()==QEvent.KeyPress:self.rotate(-self.step if event.key()==Qt.Key_A else self.step)
        event.accept();return True
