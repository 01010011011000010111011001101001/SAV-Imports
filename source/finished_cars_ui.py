"""Finished Cars is separate from Paint: manual catalog, data import, local build."""
from pathlib import Path
import subprocess,time
from PySide6.QtCore import Qt,QUrl,QSize,QTimer
from PySide6.QtGui import QPixmap,QIcon,QDesktopServices
from PySide6.QtWidgets import (QVBoxLayout,QHBoxLayout,QPushButton,QLabel,
    QListWidget,QListWidgetItem,QTabWidget,QWidget,QLineEdit,QComboBox,QFileDialog,QMessageBox,QFrame,QSizePolicy)
import finished_catalog as catalog

PAGE_SIZE=12

def open_finished_cars(studio,opened=None,updates=False):
    # Never fetch anything when the app starts, when Paint is opened, or when
    # opening this dialog. The online action requires the dedicated button.
    from studio import load_with_progress
    from sav_dialogs import message
    from portable_runtime import data_root,worker_args
    from portable_user_resources import donor_entries
    from runner_install import discover,install
    # One permanent launcher surface. A previous hidden library must not pile
    # up or retain stale selected version/runner state after navigation.
    pages=studio.pages
    old=getattr(studio,"_my_vehicles_page",None)
    if old is not None and pages.currentWidget() is old and opened is None:
        return old
    prior=pages.currentWidget();prior_step=getattr(studio,"step",0)
    if old is not None:
        prior=getattr(old,"return_page",prior) if prior is old else prior
        prior_step=getattr(old,"return_step",prior_step)
        if pages.indexOf(old)>=0:pages.removeWidget(old)
        old.deleteLater();studio._my_vehicles_page=None
    dialog=QWidget(pages);dialog.setObjectName("myVehiclesPage")
    dialog.setStyleSheet("""
      QFrame#vehiclePreviewCard {background:#21192d;border:1px solid transparent;border-radius:14px;}
      QListWidget#vehicleCards {background:#17121f;border:0;border-radius:12px;padding:4px;outline:0;}
      QListWidget#vehicleCards::item {background:#251b32;border:1px solid transparent;border-radius:10px;padding:8px;margin:3px;color:#ede2f5;}
      QListWidget#vehicleCards::item:hover {background:#3b254e;border-color:#a873d3;}
      QListWidget#vehicleCards::item:selected {background:#543071;border:2px solid #cc8cf3;color:white;}
      QLabel#vehiclePreview {background:#181320;border:1px solid transparent;border-radius:9px;padding:8px;color:#cbb8dc;}
    """)
    dialog.return_page=prior;dialog.return_step=prior_step
    studio._my_vehicles_page=dialog
    disposed=False
    def dispose(*_):
        nonlocal disposed
        if disposed or pages.currentWidget() is dialog:return
        disposed=True
        try:pages.currentChanged.disconnect(dispose)
        except (RuntimeError,TypeError):pass
        if getattr(studio,"_my_vehicles_page",None) is dialog:studio._my_vehicles_page=None
        if pages.indexOf(dialog)>=0:pages.removeWidget(dialog)
        dialog.deleteLater()
    def leave_page():
        if disposed:return
        try:target=prior if prior is not None and pages.indexOf(prior)>=0 else studio.import_page
        except RuntimeError:target=studio.import_page
        pages.setCurrentWidget(target)
        studio.set_step(prior_step if target is prior else 0)
        dispose()
    layout=QVBoxLayout(dialog);layout.setContentsMargins(20,12,20,14);layout.setSpacing(10)
    head=QHBoxLayout();layout.addLayout(head)
    back=QPushButton("< Back");back.setObjectName("stepButton");back.clicked.connect(leave_page);head.addWidget(back)
    heading=QLabel("SAV Catalog");heading.setObjectName("showroomHeading");head.addWidget(heading,1)
    help_=QLabel("Browse fitted vehicles, preview them in the workshop, and check for new versions when you want.")
    help_.setWordWrap(True);layout.addWidget(help_)
    top=QHBoxLayout();layout.addLayout(top)
    check=QPushButton("Check for vehicle updates");check.setObjectName("primary");top.addWidget(check,1)
    from program_updater_ui import show_program_updates
    releases=QPushButton("Program updates");top.addWidget(releases)
    releases.clicked.connect(lambda:show_program_updates(studio))
    browse_releases=QPushButton("Vehicle release page");top.addWidget(browse_releases)
    browse_releases.clicked.connect(lambda:QDesktopServices.openUrl(QUrl(catalog.VEHICLE_RELEASES)))
    tabs=QTabWidget();layout.addWidget(tabs,1)
    remote_tab=QWidget();remote_box=QVBoxLayout(remote_tab);tabs.addTab(remote_tab,"Available updates")
    remote_content=QHBoxLayout();remote_content.setSpacing(12);remote_box.addLayout(remote_content,1)
    remote=QListWidget();remote.setObjectName("vehicleCards");remote.setIconSize(QSize(176,99));remote.setWordWrap(True);remote.setSpacing(3);remote.setMaximumWidth(385);remote_content.addWidget(remote,0)
    def preview_card(parent_layout,title):
        card=QFrame();card.setObjectName("vehiclePreviewCard");card.setMinimumWidth(260)
        box=QVBoxLayout(card);box.setContentsMargins(16,16,16,16);box.setSpacing(10)
        label=QLabel(title);label.setObjectName("showroomEyebrow");box.addWidget(label)
        preview=QLabel("Select a vehicle.");preview.setObjectName("vehiclePreview");preview.setWordWrap(True);preview.setAlignment(Qt.AlignCenter)
        preview.setMinimumHeight(150);preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding);box.addWidget(preview,1)
        parent_layout.addWidget(card,1);return preview
    preview=preview_card(remote_content,"CATALOG PREVIEW")
    paging=QHBoxLayout();remote_box.addLayout(paging)
    prev=QPushButton("Previous");next_=QPushButton("Next");page_label=QLabel("Not checked")
    paging.addWidget(prev);paging.addWidget(page_label,1);paging.addWidget(next_)
    import_btn=QPushButton("Import checked versions");import_btn.setObjectName("primary");remote_box.addWidget(import_btn)
    local_tab=QWidget();local_box=QVBoxLayout(local_tab);tabs.insertTab(0,local_tab,"Your collection")
    local_note=QLabel("Select a car to paint, edit or install. Built-in cars open in the existing Paint garage; imported versions stay in this collection.")
    local_note.setWordWrap(True);local_box.addWidget(local_note)
    local_content=QHBoxLayout();local_content.setSpacing(12);local_box.addLayout(local_content,1)
    local=QListWidget();local.setObjectName("vehicleCards");local.setIconSize(QSize(112,63));local.setSpacing(3);local.setWordWrap(True);local.setMaximumWidth(320);local_content.addWidget(local,0)
    local_preview=preview_card(local_content,"YOUR SELECTED VEHICLE")
    preview_box=local_preview.parentWidget().layout()
    starter_open=QPushButton("Open in Paint garage");starter_open.setObjectName("primary");local_box.addWidget(starter_open)
    installed_options=QWidget();installed_box=QVBoxLayout(installed_options);installed_box.setContentsMargins(0,0,0,0);local_box.addWidget(installed_options)
    runner_row=QHBoxLayout();installed_box.addLayout(runner_row);runner_row.addWidget(QLabel("Runner"))
    runners=QComboBox();runners.setEditable(True);runner_row.addWidget(runners,1)
    for exe in discover():runners.addItem(str(exe))
    browse=QPushButton("Browse");runner_row.addWidget(browse)
    def browse_runner():
        p,_=QFileDialog.getOpenFileName(dialog,"Choose compatible closed runner",str(Path.home()),"Windows executable (*.exe)")
        if p:runners.setCurrentText(p)
    browse.clicked.connect(browse_runner)
    nickname=QLineEdit();nickname.setMaxLength(48);nickname.setPlaceholderText("In-game nickname")
    installed_box.addWidget(nickname)
    actions=QHBoxLayout();installed_box.addLayout(actions)
    edit=QPushButton("Edit selected finished GLB");actions.addWidget(edit,1)
    build=QPushButton("Build selected version");build.setObjectName("primary");actions.addWidget(build,1)
    install_btn=QPushButton("Install built package");install_btn.setObjectName("primary");actions.addWidget(install_btn,1)
    status=QLabel("Offline collection. Check for vehicle updates whenever you want.")
    status.setWordWrap(True);layout.addWidget(status)
    path_label=QLabel("Downloaded vehicles stay beside your portable EXE in SAV Imports Vehicles.");path_label.setWordWrap(True);path_label.setObjectName("stepHint");layout.addWidget(path_label)
    path_label.setToolTip(str(catalog.collection_root())+" — created only on first import. Older collections are not moved automatically.")

    online=[];local_rows=[];checked=set();thumbs={};page=0;changing=False;built=None;local_keys=set()
    # Read only small bundled catalogue metadata. No model loading, rendering,
    # network request or gallery initialization until the owner opens a car.
    try:
        from starter_gallery import catalogue as starter_catalogue
        starter_rows=starter_catalogue()
    except (ValueError,OSError,ImportError) as exc:
        starter_rows=[];status.setText("Built-in collection unavailable: "+str(exc))
    def starter_thumbnail(row):
        # Optional baked thumbnails are adjacent to the exact preview GLB.
        # Never fetch or render a heavyweight model merely to browse this screen.
        p=Path(row["preview_path"]).with_name("thumbnail.jpg")
        try:
            if p.is_file() and p.stat().st_size<=catalog.LIMITS["thumbnail"]:
                return catalog._thumb(p.read_bytes())
        except (OSError,ValueError):pass
        return None
    def local_thumb(row,folder):
        if row.get("_starter"):return starter_thumbnail(row["_starter"])
        if row.get("_opened"):return None
        try:return catalog.local_thumbnail(folder,row)
        except (OSError,ValueError):return None

    def identity(row):return row["id"],row["version"]
    def count_selection():
        selected=[row for row in online if identity(row) in checked]
        size=sum(f["bytes"] for row in selected for f in row["files"].values())
        import_btn.setText(f"Import checked versions ({len(selected)}, {size/1024**2:.1f} MiB)")
        import_btn.setEnabled(bool(selected))
    def set_thumb(widget,raw):
        pix=QPixmap()
        if raw is not None and pix.loadFromData(raw,"PNG"):
            widget.setPixmap(pix.scaled(max(220,widget.width()-18),max(130,widget.height()-18),Qt.KeepAspectRatio,Qt.SmoothTransformation))
        else:widget.setText("No verified preview available.")
    def icon(raw):
        p=QPixmap()
        return QIcon(p) if raw is None or not p.loadFromData(raw,"PNG") else QIcon(p)
    def reload_local():
        nonlocal local_rows,local_keys
        local.clear()
        try:local_rows=catalog.local_catalog()
        except (ValueError,OSError) as exc:local_rows=[];status.setText(str(exc))
        if opened is not None:local_rows.insert(0,({"name":opened["name"],"id":"opened-finished-glb","version":"local","_opened":True},opened["folder"]))
        # Built-in rows use a separate kind and never shadow downloaded versions.
        local_rows[:0]=[({"name":r["name"],"id":r["id"],"version":"Built-in","_starter":r},None) for r in starter_rows]
        local_keys={identity(r) for r,_ in local_rows if not r.get("_starter") and not r.get("_opened")}
        for row,folder in local_rows:
            kind="Built-in   |   "+row["_starter"].get("status","Ready for Paint") if row.get("_starter") else "Opened locally" if row.get("_opened") else "Downloaded   |   v"+row["version"]
            item=QListWidgetItem(row["name"]+"\n"+kind)
            item.setIcon(icon(local_thumb(row,folder)))
            item.setToolTip(kind if row.get("_starter") else f"{row['id']} / {row['version']}  |  reverified before build")
            local.addItem(item)
        if local_rows:local.setCurrentRow(len(starter_rows) if opened is not None else 0)
        refresh_local_selection()
    def refresh_local_selection(*_):
        nonlocal built
        built=None;install_btn.setEnabled(False)
        index=local.currentRow();valid=0<=index<len(local_rows);row,folder=local_rows[index] if valid else ({},None)
        starter=bool(row.get("_starter"))
        editable=valid and (starter or row.get("_opened") or ("fitted" in row.get("files",{}) and "project" not in row.get("files",{})))
        starter_open.setVisible(editable);starter_open.setEnabled(editable)
        installed_options.setVisible(valid and not starter)
        build.setEnabled(valid and not starter)
        edit.setEnabled(valid and not starter and (row.get("_opened") or "project" not in row.get("files",{})))
        if valid:
            nickname.setText(row["name"][:48])
            raw=local_thumb(row,folder)
            if raw:set_thumb(local_preview,raw)
            else:local_preview.setText(row["name"]+"  |  "+("Preview in Paint garage" if starter else "No verified preview available"))
        else:local_preview.setText("Your collection is empty. Check for vehicle updates to add cars.")
    def valid_editable(row):
        return bool(row.get("_opened") or ("fitted" in row.get("files",{}) and "project" not in row.get("files",{})))
    def open_starter():
        index=local.currentRow()
        if not 0<=index<len(local_rows):return
        row,_=local_rows[index];record=row.get("_starter")
        if record is None:
            if not valid_editable(row):return
            folder=local_rows[index][1]
            try:
                if row.get("_opened"):result=opened
                else:
                    from finished_glb import extract
                    def restore():
                        catalog.verify_saved(folder,row,deep=True)
                        return extract(folder/catalog.NAMES["fitted"],data_root()/"exports")
                    result=load_with_progress(dialog,"Restoring the verified editable source and saved fit for Paint...",restore)
                leave_page()
                def paint_restored():
                    studio.restore_finished_project(result)
                    if getattr(studio,"source",None)!=result["source"]:return
                    studio.fit_donor()
                    fit=getattr(studio,"fit_dialog",None)
                    if fit is not None and fit.ready and fit.source_confirmed:studio.show_paint()
                    else:studio.step_note.setText("Saved fit needs confirmation before Paint. Original fitted download remains unchanged.")
                QTimer.singleShot(0,paint_restored)
            except Exception as exc:status.setText(str(exc))
            return
        chosen=next((i for i,r in enumerate(starter_rows) if r["id"]==record["id"]),None)
        if chosen is None:return
        leave_page()
        if hasattr(studio,"open_catalog_selection"):
            QTimer.singleShot(0,lambda:studio.open_catalog_selection(dict(kind="starter",key=("starter",record["id"]),name=record["name"],row=record)));return
        def show():
            studio.show_starter_gallery()
            gallery=getattr(studio,"starter_gallery",None)
            if gallery is not None and chosen<gallery.list.count():gallery.list.setCurrentRow(chosen)
        QTimer.singleShot(0,show)
    def show_page(*_,download=False):
        nonlocal changing
        start=page*PAGE_SIZE;rows=online[start:start+PAGE_SIZE]
        if download:
            missing=[r for r in rows if identity(r) not in thumbs]
            if missing:
                def work():
                    from concurrent.futures import ThreadPoolExecutor
                    def thumb(row):
                        try:return identity(row),catalog.fetch_thumbnail(row)
                        except Exception:return identity(row),None
                    with ThreadPoolExecutor(max_workers=4) as pool:return list(pool.map(thumb,missing))
                try:thumbs.update(load_with_progress(dialog,"Fetching small vehicle previews (no GLB downloads)...",work))
                except Exception as exc:status.setText(str(exc))
        changing=True;remote.clear()
        for row in rows:
            key=identity(row);size=sum(v["bytes"] for v in row["files"].values())/1024**2
            saved=key in local_keys
            item=QListWidgetItem(f"{row['name']}  |  v{row['version']}  |  {size:.1f} MiB"+("  |  Saved" if saved else ""))
            item.setIcon(icon(thumbs.get(key)));item.setData(Qt.UserRole,key)
            if not saved:
                item.setFlags(item.flags()|Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Checked if key in checked else Qt.Unchecked)
            remote.addItem(item)
        changing=False
        if rows:remote.setCurrentRow(0)
        else:preview.setText("No vehicles published in this catalog yet." if online==[] else "No further entries.")
        page_label.setText(f"Page {page+1}/{max(1,(len(online)+PAGE_SIZE-1)//PAGE_SIZE)}  |  {len(online)} versions")
        prev.setEnabled(page>0);next_.setEnabled(start+PAGE_SIZE<len(online));count_selection()
    def checked_changed(item):
        if changing:return
        key=tuple(item.data(Qt.UserRole))
        if item.checkState()==Qt.Checked and key not in local_keys:checked.add(key)
        else:checked.discard(key)
        count_selection()
    def preview_selected(item,_old):
        if item is None:preview.setText("Select a vehicle to preview.");return
        raw=thumbs.get(tuple(item.data(Qt.UserRole)));set_thumb(preview,raw)
    def change_page(delta):
        nonlocal page
        candidate=page+delta
        if 0<=candidate*PAGE_SIZE<len(online):
            page=candidate;show_page(download=True)
    def check_updates():
        nonlocal online,page
        try:online=load_with_progress(dialog,"Checking the official Finished Cars catalog...",catalog.fetch_catalog)
        except Exception as exc:
            status.setText(str(exc));return
        page=0;checked.clear();thumbs.clear();tabs.setCurrentWidget(remote_tab)
        show_page(download=True)
        status.setText(f"Catalog checked: {len(online)} vehicle versions." if online else "The official collection is empty; no downloads are available yet.")
    def import_checked():
        wanted=[r for r in online if identity(r) in checked and identity(r) not in local_keys]
        if not wanted:return
        try:
            results=load_with_progress(dialog,"Downloading only your checked versions and verifying all hashes...",lambda:catalog.import_selected(wanted))
            failures=[f"{row['name']} v{row['version']}: {why}" for row,_,why in results if why]
            ok=sum(folder is not None for _,folder,_ in results)
            for row,folder,_ in results:
                if folder is not None:checked.discard(identity(row))
            reload_local();show_page();tabs.setCurrentWidget(local_tab)
            status.setText(f"Imported {ok}/{len(results)} selected versions. Saved in the vehicle folder shown below; no game files changed."+("\n"+"\n".join(failures) if failures else ""))
        except Exception as exc:status.setText(str(exc))
    def worker(args):
        result=subprocess.run(args,cwd=studio.HOME if hasattr(studio,"HOME") else str(Path(__file__).resolve().parent),
            capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if result.returncode:raise ValueError((result.stderr or result.stdout)[-6000:])
    def build_selected():
        nonlocal built
        i=local.currentRow()
        if not 0<=i<len(local_rows):return
        row,folder=local_rows[i]
        if row.get("_starter"):return
        runner=Path(runners.currentText())
        if not runner.is_file():status.setText("Select a compatible runner executable first.");return
        if not studio.ensure_resources("donor_models","phoenix_reference","forge","stock_meta","meta_tools"):return
        try:
            from portable_native import carrier_path
            try:carrier_path(runner)
            except (ValueError,OSError):
                studio.show_local_resources();carrier_path(runner)
            exports=data_root()/"exports"
            donors={d["id"] for d in donor_entries()}
            def job():
                if row.get("_opened"):
                    from finished_glb import sha_file
                    target=opened["fitted"];fit=opened["fit"]
                    if sha_file(target)!=opened["fitted_sha256"] or catalog.validate_pair(target,opened["fit_manifest"])!=fit:
                        raise ValueError("Extracted finished GLB changed. Reopen the finished file.")
                else:target,fit=catalog.stage_for_build(row,folder,exports)
                if fit["donor"] not in donors:raise ValueError("The matching verified donor is not configured in Local resources: "+fit["donor"])
                if fit.get("native_gradient_supported") is False:raise ValueError("This fitted paint layout is not supported by the native compiler.")
                native=exports/f"native-collection-{time.time_ns()}"
                package=exports/f"test-package-collection-{time.time_ns()}"
                worker(worker_args("native_fit_export",str(target),str(native),"--runner",str(runner)))
                if not (native/"props"/"report.json").is_file():raise ValueError("Native worker did not produce a verified report.")
                worker(worker_args("overlay_package",str(native),str(package)))
                if not (package/"binding-manifest.json").is_file():raise ValueError("Package worker did not produce a binding manifest.")
                return package
            built=None;install_btn.setEnabled(False)
            build.setEnabled(False)
            try:package=load_with_progress(dialog,"Verifying fitted model, building native props and creating package...",job)
            finally:build.setEnabled(True)
            built=(identity(row),runner,package);install_btn.setEnabled(True)
            status.setText("Verified playable package ready. Install is separate, and requires the selected runner to be closed.")
        except Exception as exc:built=None;install_btn.setEnabled(False);status.setText(str(exc))
    def install_selected():
        if built is None:return
        key,runner,package=built
        if not (0<=local.currentRow()<len(local_rows) and identity(local_rows[local.currentRow()][0])==key and Path(runners.currentText())==runner):
            status.setText("Selection or runner changed. Rebuild before installing.");return
        try:
            name=studio.nickname(nickname.text())
            if message(dialog,"Install finished car",f"Install {name} ({key[1]}) into {runner.parent}?\nThe selected runner must be closed; original game files remain unchanged.",kind="question")!=QMessageBox.Yes:return
            result=load_with_progress(dialog,"Installing verified vehicle into your selected runner...",lambda:install(package,runner,display_name=name,menu_mode=True))
            status.setText(result+"\nUse the normal shared vehicle menu in-game. No game was launched.")
        except Exception as exc:status.setText(str(exc))
    def edit_selected():
        i=local.currentRow()
        if not 0<=i<len(local_rows):return
        row,folder=local_rows[i]
        if row.get("_starter"):return
        if row.get("_opened"):
            leave_page();QTimer.singleShot(0,lambda:studio.restore_finished_project(opened))
        elif "project" not in row["files"]:
            leave_page();QTimer.singleShot(0,lambda:studio.open_finished_glb(folder/catalog.NAMES["fitted"],mode="edit"))
    edit.clicked.connect(edit_selected);starter_open.clicked.connect(open_starter)
    local.itemDoubleClicked.connect(lambda _:open_starter() if 0<=local.currentRow()<len(local_rows) and (local_rows[local.currentRow()][0].get("_starter") or valid_editable(local_rows[local.currentRow()][0])) else None)
    local.currentItemChanged.connect(refresh_local_selection);runners.currentTextChanged.connect(refresh_local_selection)
    remote.itemChanged.connect(checked_changed);remote.currentItemChanged.connect(preview_selected)
    prev.clicked.connect(lambda:change_page(-1));next_.clicked.connect(lambda:change_page(1));check.clicked.connect(check_updates)
    import_btn.clicked.connect(import_checked);build.clicked.connect(build_selected);install_btn.clicked.connect(install_selected)
    prev.setEnabled(False);next_.setEnabled(False);import_btn.setEnabled(False);install_btn.setEnabled(False)
    reload_local()
    tabs.setCurrentWidget(remote_tab if updates else local_tab)
    if opened is not None:status.setText("Opened self-contained Finished GLB. Build the exact fitted version or edit its original source; no game files changed.")
    pages.addWidget(dialog);pages.setCurrentWidget(dialog);studio.set_step(0)
    pages.currentChanged.connect(dispose)
    return dialog
