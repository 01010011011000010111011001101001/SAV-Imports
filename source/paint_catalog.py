"""Ready car selector mounted inside the ordinary Paint workspace."""
from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QVBoxLayout,QLabel,QListWidget,QListWidgetItem,QPushButton
import finished_catalog as catalog

def entries():
    from starter_gallery import catalogue
    rows=[dict(kind="starter",key=("starter",r["id"]),name=r["name"],row=r) for r in catalogue()]
    rows.extend(dict(kind="download",key=("download",r["id"],r["version"]),name=r["name"],row=r,folder=folder) for r,folder in catalog.local_catalog())
    return rows

def install_selector(studio,fit,selected):
    stage=fit.showroom_stage;card=stage.cards.get("catalog") or stage.card("catalog")
    if card.layout() is None:
        layout=QVBoxLayout(card);layout.setContentsMargins(12,10,12,10);layout.setSpacing(6)
        title=QLabel("SAV CATALOG");title.setObjectName("showroomEyebrow");layout.addWidget(title)
        chooser=QListWidget();chooser.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);chooser.setWordWrap(True);chooser.setFixedHeight(155);layout.addWidget(chooser);card.chooser=chooser
        for text,handler in (("Available vehicle updates",studio.show_catalog_updates),("Vehicle releases",lambda:QDesktopServices.openUrl(QUrl(catalog.VEHICLE_RELEASES))),("My Installed Vehicles",studio.show_installed_cars)):
            button=QPushButton(text);button.setObjectName("stepButton");button.clicked.connect(handler);layout.addWidget(button)
        def change(index):
            if 0<=index<len(card.catalog_rows):
                row=card.catalog_rows[index]
                if row["key"]!=getattr(studio,"_catalog_selected",None):QTimer.singleShot(0,lambda:studio.open_catalog_selection(row))
        chooser.currentRowChanged.connect(change)
    rows=entries();card.catalog_rows=rows;chooser=card.chooser;chooser.blockSignals(True);chooser.clear()
    for e in rows:
        kind="Built-in" if e["kind"]=="starter" else "Downloaded v"+e["row"]["version"]
        item=QListWidgetItem(e["name"]+"\n"+kind);chooser.addItem(item)
    chooser.setCurrentRow(next((i for i,e in enumerate(rows) if e["key"]==selected),-1));chooser.blockSignals(False)
    card.show();stage.cards["title"].hide();stage.layout_cards()
