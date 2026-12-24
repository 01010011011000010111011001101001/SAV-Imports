"""Easy-mode Fit task hub. Existing fit controls and live GL viewport stay authoritative."""
from PySide6.QtCore import Qt, QVariantAnimation, QEasingCurve
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QStackedWidget, QSizePolicy, QScrollArea, QFrame

CARD_STYLE = """QPushButton{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #2c203b,stop:1 #201728);border:1px solid transparent;border-radius:11px;padding:10px 12px;text-align:left;font-size:14px;font-weight:600;color:#f6e6ff;} QPushButton:hover{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #4a3265,stop:1 #322344);border-color:#754c88;} QPushButton:disabled{background:#211a2b;color:#94839f;}"""

class FitTaskHub(QWidget):
    """Presentation-only overview; execution remains in explicitly pressed controls."""
    def __init__(self, owner):
        super().__init__(owner)
        self.owner=owner
        self.task=None
        self.active=False
        self._changing=False
        self._target_width=0
        self.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Expanding)
        self.setFixedWidth(0)
        self.anim=QVariantAnimation(self)
        self.anim.setDuration(230)
        self.anim.setEasingCurve(QEasingCurve.InOutCubic)
        self.anim.valueChanged.connect(lambda value:self.setFixedWidth(int(value)))
        self.anim.finished.connect(self._animation_done)
        outer=QVBoxLayout(self);outer.setContentsMargins(0,0,8,0);outer.setSpacing(0)
        self.stack=QStackedWidget();self.stack.setMinimumWidth(0);outer.addWidget(self.stack)
        sc=QScrollArea();sc.setWidgetResizable(True);sc.setFrameShape(QFrame.NoFrame);sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        overview=QWidget();ol=QVBoxLayout(overview);ol.setContentsMargins(12,12,12,12);ol.setSpacing(9)
        self._heading(ol,"Fit your car","Check wheel contact first, then compare donors without moving the ground.")
        self.cards={}
        for key,title in (("wheels","Check wheels and floor"),("donor","Choose / compare donor"),("align","Adjust car position"),("finish","Confirm and paint")):
            b=QPushButton(title);b.setAccessibleName(title);b.setMinimumHeight(72);b.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);b.setStyleSheet(CARD_STYLE)
            b.clicked.connect(lambda _,k=key:self.open_task(k));ol.addWidget(b);self.cards[key]=b
        ol.addStretch(1)
        sc.setWidget(overview);self.stack.addWidget(sc)
        self.detail=QWidget();dl=QVBoxLayout(self.detail);dl.setContentsMargins(9,12,7,9);dl.setSpacing(8)
        self.back=QPushButton("< Back to fit tasks");self.back.setObjectName("stepButton");self.back.clicked.connect(self.return_overview);dl.addWidget(self.back)
        self.detail_title=QLabel();self.detail_title.setObjectName("showroomHeading");dl.addWidget(self.detail_title)
        self.detail_hint=QLabel();self.detail_hint.setWordWrap(True);self.detail_hint.setObjectName("stepHint");dl.addWidget(self.detail_hint)
        self.wheel_actions=QWidget();wl=QHBoxLayout(self.wheel_actions);wl.setContentsMargins(0,0,0,0)
        self.wheel_fit=QPushButton("Wheel fit");self.wheel_fit.setObjectName("stepButton");self.wheel_fit.clicked.connect(lambda:self.owner.select_fit_island_tab(1));wl.addWidget(self.wheel_fit)
        dl.addWidget(self.wheel_actions)
        self.controls_host=QWidget();self.controls_layout=QVBoxLayout(self.controls_host);self.controls_layout.setContentsMargins(0,0,0,0);dl.addWidget(self.controls_host,1)
        self.finish_summary=QLabel();self.finish_summary.setWordWrap(True);dl.addWidget(self.finish_summary)
        self.confirm=QPushButton("Confirm & Paint");self.confirm.setObjectName("primary");self.confirm.setMinimumHeight(44);self.confirm.clicked.connect(self._confirm_fit);dl.addWidget(self.confirm)
        self.stack.addWidget(self.detail)
        self.hide()
    @staticmethod
    def _heading(layout,title,hint):
        for text,name in ((title,"showroomHeading"),(hint,"stepHint")):
            label=QLabel(text);label.setObjectName(name);label.setWordWrap(True);layout.addWidget(label)
    def _animation_done(self):
        if not self.active:self.hide()
    def _width(self,value,animate=True):
        self.anim.stop();self._target_width=value
        if value:self.show()
        if not animate or self.width()==value:
            self.setFixedWidth(value)
            if not value:self.hide()
            return
        self.anim.setStartValue(self.width());self.anim.setEndValue(value);self.anim.start()
    def refresh_summary(self,*_):
        o=self.owner
        data=o.donor.currentData() or {}
        name=data.get("name","Choose a compatible donor")
        floor="Automatic floor lock" if o.source_wheels is not None else "Check tyre contact"
        wheel_status="4 wheels detected" if o.source_wheels is not None else "Review wheel detection"
        self.cards["wheels"].setText("Check wheels and floor\n"+wheel_status+" · "+floor)
        self.cards["donor"].setText("Choose / compare donor\n"+name)
        self.cards["align"].setText("Adjust car position\n"+("Reference found · inspect alignment" if o.source_confirmed else "Confirm imported steering marker"))
        self.cards["finish"].setText("Confirm and paint\n"+("Ready for your inspection" if o.ready and o.source_confirmed else "Complete the fit first"))
        self.finish_summary.setText("Donor: "+name+"\n"+wheel_status+" · "+floor+"\nInspect the live view before confirming. No fit changes are applied by opening this task.")
        if self.active and self.task=="finish" and not o.source_confirmed:self.confirm.setText("Confirm steering reference first >")
        else:self.confirm.setText("Confirm & Paint")
    def _clear_catalogue(self):
        o=self.owner
        if o.vehicle_button.isChecked():
            self._changing=True
            try:o.vehicle_button.setChecked(False)
            finally:self._changing=False
        o.catalogue_panel.hide()
    def return_overview(self):
        if not self.active:return
        self._clear_catalogue()
        self.task=None;self.owner.fit_scroll.hide()
        self.stack.setCurrentIndex(0);self.refresh_summary();self._width(295)
    def open_task(self,key):
        if not self.active or key not in self.cards:return
        o=self.owner
        self._clear_catalogue()
        self.task=key;self.stack.setCurrentIndex(1);self._width(395)
        titles={"wheels":("Check wheels and floor","Inspect tyre contact and wheel dimensions."),
                "donor":("Choose / compare donor","Compare compatible donors or use Best fit. Wheel settings stay in place."),
                "align":("Adjust car position","Auto-align, move the body or adjust wheel size and position."),
                "finish":("Confirm and paint","Check final stance and tyre style before entering Paint.")}
        title,hint=titles[key];self.detail_title.setText(title);self.detail_hint.setText(hint)
        self.wheel_actions.setVisible(key=="wheels")
        self.finish_summary.setVisible(key=="finish");self.confirm.setVisible(key=="finish")
        self.controls_host.setVisible(True)
        o.fit_scroll.setVisible(key in ("wheels","align","finish"))
        if key=="wheels":o.select_fit_island_tab(1)
        elif key=="align":o.select_fit_island_tab(0)
        elif key=="finish":o.select_fit_island_tab(2);o.sync_tyre_style()
        elif key=="donor":
            self._changing=True
            try:
                # Preserve established floor/wheel adjustments while browsing.
                o.vehicle_button.setChecked(True)
            finally:self._changing=False
            o.catalogue_panel.show()
        self.refresh_summary()
    def _confirm_fit(self):
        if not self.owner.ready or not self.owner.source_confirmed:
            self.open_task("align")
        self.owner.easy_finish_fit()
    def catalogue_toggled(self,opening):
        """True if Easy consumed the legacy toggle. Never invoke ranking implicitly."""
        if not self.active:return False
        if self._changing:return True
        if opening:self.open_task("donor")
        elif self.task=="donor":self.return_overview()
        return True
    def activate(self):
        if self.active:return
        o=self.owner;self.active=True
        self._changing=True
        try:
            o.vehicle_button.setChecked(False)
            o.catalogue_panel.hide();o.fit_scroll.hide()
            # Reparent only the control widgets, not the GL viewport or splitter.
            self.controls_layout.addWidget(o.catalogue_panel);self.controls_layout.addWidget(o.fit_scroll)
            o.catalogue_panel.setMinimumWidth(0);o.fit_scroll.setMinimumWidth(0)
        finally:self._changing=False
        self.return_overview()
    def deactivate(self):
        if not self.active:return
        o=self.owner;self._clear_catalogue();self.active=False;self.task=None
        o.fit_scroll.hide();o.catalogue_panel.hide()
        o.fit_split.insertWidget(0,o.catalogue_panel);o.fit_split.addWidget(o.fit_scroll)
        o.fit_split.setCollapsible(0,False);o.fit_split.setStretchFactor(0,0);o.fit_split.setStretchFactor(1,1);o.fit_split.setStretchFactor(2,0)
        o.catalogue_panel.setMinimumWidth(245)
        self._width(0,False)
    def sync(self):
        o=self.owner
        easy=o.control_mode!="complete" and not o.paint_mode
        o.easy_fit_checklist.hide();o.fit_next_card.hide();o.showroom_stage.set_fit_island(False)
        if easy:
            self.activate();o.fit_scroll.setStyleSheet("");o.fit_scroll.setMinimumWidth(0);o.donor_label.hide()
            self.refresh_summary()
        else:
            was_active=self.active;self.deactivate()
            o.fit_scroll.setMinimumWidth(285 if o.paint_mode else 355);o.fit_scroll.setStyleSheet("")
            o.fit_scroll.setVisible(not o.paint_mode or o.control_mode=="complete")
            if was_active:
                total=max(500,o.fit_split.width())
                width=330 if o.paint_mode else 400
                o.fit_split.setSizes([0,max(270,total-width),width])
def install_fit_task_hub(owner,layout):
    """Wrap existing splitter once; retain every existing control and native view."""
    hub=FitTaskHub(owner)
    pos=layout.indexOf(owner.fit_split);layout.removeWidget(owner.fit_split)
    body=QWidget(owner);row=QHBoxLayout(body);row.setContentsMargins(0,0,0,0);row.setSpacing(0)
    row.addWidget(hub);row.addWidget(owner.fit_split,1);layout.insertWidget(pos,body,1)
    owner.fit_task_body=body;owner.fit_task_hub=hub
    owner.donor.currentIndexChanged.connect(hub.refresh_summary)
    owner.keep_floor.toggled.connect(hub.refresh_summary)
    return hub