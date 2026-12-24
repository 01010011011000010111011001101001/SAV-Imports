"""Compact gradient controls for the existing Paint layer inspector."""
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHBoxLayout,QVBoxLayout,QFrame,QLabel,QPushButton,QDoubleSpinBox,QButtonGroup

class GradientControlsMixin:
    def add_gradient_ui(self,colour_column,paint_card):
        self.gradient_selection={"primary":0,"secondary":0};self.gradient_stash={}
        self.paint_mode_chips={};pmode=QHBoxLayout();pmode.setSpacing(4);colour_column.addLayout(pmode)
        self.paint_type_group=QButtonGroup(self);self.paint_type_group.setExclusive(True)
        for key,title in (("solid","Solid"),("gradient","Gradient")):
            b=QPushButton(title);b.setObjectName("finishChip");b.setCheckable(True);self.paint_type_group.addButton(b);pmode.addWidget(b);self.paint_mode_chips[key]=b
            b.clicked.connect(lambda _,v=key:self.change_gradient_mode(v=="gradient"))
        self.paint_mode_chips["solid"].setChecked(True)
        self.gradient_panel=QFrame();self.gradient_panel.setObjectName("gradientPanel");self.gradient_panel.setStyleSheet("QFrame#gradientPanel{background:transparent;border-top:1px solid #51435f;}");self.gradient_panel.hide()
        self._gradient_card_layout=paint_card
        gl=QVBoxLayout(self.gradient_panel);gl.setContentsMargins(0,6,0,0);gl.setSpacing(5)
        labels=QHBoxLayout();front=QLabel("Front 0%");rear=QLabel("Rear 100%");front.setObjectName("stepHint");rear.setObjectName("stepHint")
        labels.addWidget(front);labels.addStretch();labels.addWidget(rear);gl.addLayout(labels)
        self.gradient_strip=QFrame();self.gradient_strip.setFixedHeight(19);gl.addWidget(self.gradient_strip)
        row=QHBoxLayout();row.setSpacing(4);gl.addLayout(row);self.gradient_stop_buttons=[]
        for i in range(8):
            b=QPushButton(str(i+1));b.setFixedSize(29,29);b.setCheckable(True);b.clicked.connect(lambda _,index=i:self.select_gradient_stop(index));row.addWidget(b);self.gradient_stop_buttons.append(b)
        row.addStretch(1);self.gradient_add=QPushButton("+");self.gradient_add.setFixedSize(29,29);self.gradient_add.setAccessibleName("Add gradient colour stop");self.gradient_add.setToolTip("Add colour stop (maximum eight)");self.gradient_add.clicked.connect(self.add_gradient_stop);row.addWidget(self.gradient_add)
        self.gradient_remove=QPushButton("\u2212");self.gradient_remove.setFixedSize(29,29);self.gradient_remove.setAccessibleName("Remove selected gradient stop");self.gradient_remove.setToolTip("Remove selected stop (minimum two)");self.gradient_remove.clicked.connect(self.remove_gradient_stop);row.addWidget(self.gradient_remove)
        for button in (self.gradient_add,self.gradient_remove):button.setStyleSheet("QPushButton {padding:0;font-size:20px;font-weight:600;} QPushButton:disabled {color:#6f6378;}")
        gr=QHBoxLayout();gr.setSpacing(5);gl.addLayout(gr);self.gradient_stop_label=QLabel("Stop 1");gr.addWidget(self.gradient_stop_label)
        self.gradient_position=QDoubleSpinBox();self.gradient_position.setDecimals(1);self.gradient_position.setSingleStep(1.);self.gradient_position.setSuffix(" %");self.gradient_position.setRange(0,100);self.gradient_position.setToolTip("Position from front to rear");self.gradient_position.valueChanged.connect(self.change_gradient_position);gr.addWidget(self.gradient_position)
        self.gradient_colour_button=QPushButton("Stop colour");self.gradient_colour_button.setObjectName("stepButton");self.gradient_colour_button.clicked.connect(self.choose_paint);gr.addWidget(self.gradient_colour_button,1)
        self.gradient_refresh_timer=QTimer(self);self.gradient_refresh_timer.setSingleShot(True);self.gradient_refresh_timer.setInterval(150);self.gradient_refresh_timer.timeout.connect(self.refresh)
    def _gradient_stops(self):
        return [dict(stop) for stop in (self._paint_layer_values().get("gradient") or [])]
    def _sync_gradient_controls(self,record):
        allowed=self.paint_layer in ("primary","secondary") and bool(record["materials"])
        stops=record.get("gradient") or [];active=bool(stops) and allowed
        self.paint_mode_chips["gradient"].setEnabled(allowed)
        self.paint_mode_chips["gradient"].setToolTip("Front-to-rear colour gradient" if allowed else "Gradient is available for assigned exterior paint layers only")
        self.paint_type_group.setExclusive(False)
        self.paint_mode_chips["solid"].setChecked(not active);self.paint_mode_chips["gradient"].setChecked(active)
        self.paint_type_group.setExclusive(True)
        self.gradient_panel.setVisible(active)
        if active:
            idx=min(max(self.gradient_selection.get(self.paint_layer,0),0),len(stops)-1);self.gradient_selection[self.paint_layer]=idx
            entries=list(stops)
            if entries[0]["position"]>0:entries.insert(0,dict(entries[0],position=0.))
            if entries[-1]["position"]<1:entries.append(dict(entries[-1],position=1.))
            qss=",".join(f"stop:{stop['position']:.5f} {stop['colour']}" for stop in entries)
            self.gradient_strip.setStyleSheet("QFrame {border-radius:5px;border:1px solid #725c80;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"+qss+");}")
            for i,b in enumerate(self.gradient_stop_buttons):
                b.setVisible(i<len(stops))
                if i>=len(stops):continue
                c=QColor(stops[i]["colour"]);text="#11111a" if c.lightness()>130 else "#ffffff"
                b.setChecked(i==idx);b.setToolTip(f"Stop {i+1}: {100*stops[i]['position']:.1f}% | {c.name().upper()}")
                b.setStyleSheet(f"background:{c.name()};color:{text};border:{'2px solid #efe0ff' if i==idx else '1px solid #756681'};border-radius:5px;padding:0;")
            self.gradient_add.setEnabled(len(stops)<8);self.gradient_remove.setEnabled(len(stops)>2)
            lo=0. if idx==0 else stops[idx-1]["position"]*100+.1;hi=100. if idx==len(stops)-1 else stops[idx+1]["position"]*100-.1
            self.gradient_position.blockSignals(True);self.gradient_position.setRange(min(lo,stops[idx]["position"]*100),max(hi,stops[idx]["position"]*100));self.gradient_position.setValue(stops[idx]["position"]*100);self.gradient_position.blockSignals(False)
            self.gradient_stop_label.setText(f"Stop {idx+1}")
        if self.paint_mode:self.showroom_stage.layout_cards()
    def change_gradient_mode(self,on):
        row=self._paint_layer_values();stops=self._gradient_stops()
        if on:
            if self.paint_layer not in ("primary","secondary") or not row["materials"]:return
            if stops:return
            stops=self.gradient_stash.get(self.paint_layer) or [{"position":0.,"colour":row.get("colour") or "#ff349d"},{"position":1.,"colour":"#8638bd"}]
            self.gradient_selection[self.paint_layer]=0;self._change_layer_values(gradient=[dict(stop) for stop in stops],colour=None)
        else:
            if not stops:return
            self.gradient_stash[self.paint_layer]=[dict(stop) for stop in stops]
            idx=min(self.gradient_selection.get(self.paint_layer,0),len(stops)-1);self._change_layer_values(gradient=None,colour=stops[idx]["colour"])
        self._sync_paint_layer_controls();self.refresh()
    def select_gradient_stop(self,index):
        stops=self._gradient_stops()
        if 0<=index<len(stops):self.gradient_selection[self.paint_layer]=index;self._sync_paint_layer_controls()
    def _set_gradient_stops(self,stops,selected,debounce=False):
        self.gradient_selection[self.paint_layer]=selected
        self._change_layer_values(gradient=stops,colour=None);self._sync_paint_layer_controls()
        if debounce:self.gradient_refresh_timer.start()
        else:self.gradient_refresh_timer.stop();self.refresh()
    def add_gradient_stop(self):
        stops=self._gradient_stops()
        if len(stops)<2 or len(stops)>=8:return
        edges=[dict(stops[0],position=0.)]+stops+[dict(stops[-1],position=1.)]
        a,b=max(zip(edges,edges[1:]),key=lambda pair:pair[1]["position"]-pair[0]["position"])
        position=round((a["position"]+b["position"])*.5,3)
        if any(abs(position-v["position"])<.0005 for v in stops):return
        ca,cb=QColor(a["colour"]),QColor(b["colour"]);c=QColor(round((ca.red()+cb.red())/2),round((ca.green()+cb.green())/2),round((ca.blue()+cb.blue())/2))
        stops.append({"position":position,"colour":c.name()});stops.sort(key=lambda stop:stop["position"])
        idx=next(i for i,stop in enumerate(stops) if stop["position"]==position);self._set_gradient_stops(stops,idx)
    def remove_gradient_stop(self):
        stops=self._gradient_stops()
        if len(stops)<=2:return
        idx=min(self.gradient_selection.get(self.paint_layer,0),len(stops)-1);stops.pop(idx);self._set_gradient_stops(stops,min(idx,len(stops)-1))
    def change_gradient_position(self,value):
        stops=self._gradient_stops()
        if not stops:return
        idx=min(self.gradient_selection.get(self.paint_layer,0),len(stops)-1);position=round(float(value)/100.,3)
        lo=0. if idx==0 else stops[idx-1]["position"]+.001;hi=1. if idx==len(stops)-1 else stops[idx+1]["position"]-.001
        if lo-1e-8<=position<=hi+1e-8:
            stops[idx]["position"]=position;self._set_gradient_stops(stops,idx,True)
