"""Embedded VISE preflight; no repair without an explicitly verified provider."""
from pathlib import Path
import re
from PySide6.QtCore import Qt,QEvent
from PySide6.QtGui import QShortcut,QKeySequence
from PySide6.QtWidgets import QWidget,QFrame,QVBoxLayout,QHBoxLayout,QLabel,QPushButton

def assess(exe):
    """Structural check for existing runtime; provider adds version/hash verification."""
    from runner_install import RUNNER,_REQUIRED_VISE,config_ok,under
    exe=Path(exe)
    if not exe.is_file() or not re.fullmatch(RUNNER,exe.name,re.I):
        return dict(status="unsupported",details="Choose a compatible Windows runner executable.",repair_available=False)
    try:
        import sav_vise_repair as provider
    except ImportError:provider=None
    if provider is not None:
        try:
            result=provider.assess(exe)
            if not isinstance(result,dict) or result.get("status") not in ("healthy","missing","broken","unsupported"):
                raise ValueError("Unknown VISE assessment")
            return result
        except (OSError,ValueError) as exc:
            return dict(status="unsupported",details=str(exc),repair_available=False)
    try:
        root=exe.resolve().parent
        missing=[];empty=[]
        for rel in _REQUIRED_VISE:
            p=under(root,rel)
            if not p.is_file():missing.append(rel)
            elif not p.stat().st_size:empty.append(rel)
        invalid_config=not config_ok(under(root,"vise-vfs.ini"))
        duplicate=under(root,"plugins/vise-vfs.ini").exists()
        if not missing and not empty and not invalid_config and not duplicate:
            return dict(status="healthy",details="Existing required runtime files and VFS configuration present.",repair_available=False)
        status="missing" if len(missing)==len(_REQUIRED_VISE) else "broken"
        details=[]
        if missing:details.append("Missing: "+", ".join(missing))
        if empty:details.append("Empty: "+", ".join(empty))
        if invalid_config:details.append("Expected VFS mount configuration is absent or invalid.")
        if duplicate:details.append("Duplicate VFS configuration.")
        return dict(status=status,details="\n".join(details),repair_available=False)
    except (OSError,ValueError,UnicodeError) as exc:
        return dict(status="unsupported",details=str(exc),repair_available=False)

def display_details(result):
    details=result.get("details","")
    return "\n".join(str(x) for x in details) if isinstance(details,(list,tuple)) else str(details)

def apply_verified(exe,result):
    if result.get("repair_available") is not True or result.get("status") not in ("missing","broken"):
        raise ValueError("No verified compatible VISE bundle is available.")
    from sav_vise_repair import apply_verified as apply
    return apply(Path(exe),result,confirmed=True)

class RuntimePrompt(QWidget):
    def __init__(self,host,result,proceed,cancel):
        super().__init__(host);self.host=host;self.cancel_requested=cancel
        self.setAttribute(Qt.WA_StyledBackground,True);self.setObjectName("runtimeBackdrop")
        self.setStyleSheet("QWidget#runtimeBackdrop{background:rgba(10,8,16,180);} QFrame#runtimeCard{background:#251c31;border:0;border-radius:16px;}")
        outer=QVBoxLayout(self);outer.setContentsMargins(20,20,20,20);outer.setAlignment(Qt.AlignCenter)
        card=QFrame();card.setObjectName("runtimeCard");card.setMaximumWidth(420);outer.addWidget(card)
        box=QVBoxLayout(card);box.setContentsMargins(20,18,20,18);box.setSpacing(10)
        missing=result.get("status")=="missing"
        title=QLabel("VISE not detected" if missing else "VISE needs repair");title.setObjectName("showroomHeading");box.addWidget(title)
        text=QLabel("A compatible VISE runtime is required for this runner. Your fitted GLB has already been saved.");text.setWordWrap(True);box.addWidget(text)
        reason=QLabel(display_details(result)[:500]);reason.setWordWrap(True);reason.setObjectName("stepHint");box.addWidget(reason)
        available=result.get("repair_available") is True
        if available:
            info=QLabel("Official verified VISE v0.9.0. Only the listed safe runtime changes are applied; existing files and other configurations are preserved.");info.setWordWrap(True);box.addWidget(info)
        else:
            info=QLabel("No verified compatible runtime bundle is available yet. Nothing will be changed.");info.setWordWrap(True);box.addWidget(info)
        buttons=QHBoxLayout();box.addLayout(buttons)
        back=QPushButton("Cancel");back.clicked.connect(cancel);buttons.addWidget(back)
        self.apply_button=QPushButton("Install VISE" if missing else "Repair VISE");self.apply_button.setObjectName("primary");self.apply_button.setEnabled(available);self.apply_button.clicked.connect(proceed);buttons.addWidget(self.apply_button,1)
        self.esc=QShortcut(QKeySequence("Esc"),self);self.esc.setContext(Qt.WidgetWithChildrenShortcut);self.esc.activated.connect(cancel)
        host.installEventFilter(self);self.setGeometry(host.rect());self.show();self.raise_();back.setFocus()
    def eventFilter(self,obj,event):
        if obj is self.host and event.type()==QEvent.Resize:self.setGeometry(self.host.rect())
        return super().eventFilter(obj,event)
    def dismiss(self):
        self.host.removeEventFilter(self);self.hide();self.deleteLater()
