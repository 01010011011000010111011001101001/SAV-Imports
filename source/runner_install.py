"""Install a generated SAV vehicle directly into a selected closed VISE runner."""
from pathlib import Path
import csv,hashlib,json,os,re,shutil,subprocess,time,zipfile,stat
from portable_runtime import data_root
import spawn_menu
HISTORY=data_root()/"state"/"runner-history.json"
_REQUIRED_VISE=("ViceHook.dll","vise_core.dll","xinput1_4.dll","vise.ini","vise-vfs.ini",
                "plugins/vise-luau.asi","plugins/vise-vfs.asi",
                "profiles/1.0.2.1.json","profiles/natives.1.0.2.1.json")
RUNNER=r"^(vodka|larp|americas|victory|vesper|whiskey|whisky|cnf[-_]?larp|larpslop|dilih|jaxe|minixs|gimzzy|darner|oceandrive|thanos|kittygasm|aura|sousa|foxhound)[a-z0-9._-]*\.exe$"
def discover():
    home=Path.home();roots=[home/'AppData'/'Roaming',home/'AppData'/'Local',home/'Desktop',home/'Downloads']
    result=[]
    for root in roots:
        if not root.is_dir():continue
        for folder in [root]+[p for p in root.iterdir() if p.is_dir() and re.search(r'vodka|larp|americas|victory|vesper|whisk|runner|dilih|foxhound',p.name,re.I)]:
            try:
                for p in folder.glob('*.exe'):
                    if re.fullmatch(RUNNER,p.name,re.I) and not re.search('launcher|setup|installer|uninstall',p.name,re.I):result.append(p.resolve())
            except OSError:pass
    if HISTORY.is_file():
        try:result.extend(Path(x) for x in json.loads(HISTORY.read_text(encoding="utf-8")) if Path(x).is_file())
        except (OSError,ValueError):pass
    return sorted(set(result),key=lambda p:(p.name.lower()!='vodka.exe',str(p).lower()))
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def h(data):return hashlib.sha256(data).hexdigest()
def under(root,rel):
    root=root.resolve();path=root/rel
    resolved=path.resolve()
    if root not in resolved.parents:raise ValueError('Path outside runner.')
    for p in [path,*path.parents]:
        if p==root:break
        if p.exists() and (p.is_symlink() or getattr(p.stat(),'st_file_attributes',0)&stat.FILE_ATTRIBUTE_REPARSE_POINT):raise ValueError('Junction or symlink in target path.')
    return resolved
def check_root(exe):
    exe=Path(exe).resolve()
    if not exe.is_file() or not re.fullmatch(RUNNER,exe.name,re.I) or re.search('launcher|setup|installer|uninstall',exe.name,re.I):
        raise ValueError('Select a supported Windows runner executable, not the game or installer.')
    result=subprocess.run(['tasklist','/FO','CSV','/NH'],capture_output=True,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=15)
    if result.returncode:raise ValueError('Could not verify the runner is closed.')
    for row in csv.reader(result.stdout.splitlines()):
        if row and (row[0].lower()==exe.name.lower() or re.fullmatch(r'(gta6|larp|vodka|americas|sixng)([-_].*)?\.exe',row[0],re.I)):raise ValueError('Close GTA and the selected runner before installing.')
    return exe.parent
def control_text(spawn,restore,ctrl,shift):
    prefix=('Ctrl+' if ctrl else '')+('Shift+' if shift else '')
    def name(k):return 'F'+str(k-111) if 112<=k<=123 else chr(k)
    return prefix+name(spawn)+' spawn | '+prefix+name(restore)+' restore donor'
def script_controls(text,spawn,restore,ctrl,shift):
    if spawn==restore or not all((65<=k<=90 or 112<=k<=123) for k in (spawn,restore)):raise ValueError('Choose different valid keys.')
    rules={
      'local mods=vise.input.is_key_down(0x11) and vise.input.is_key_down(0x10)':'local mods='+('' if ctrl else 'not ')+'vise.input.is_key_down(0x11) and '+('' if shift else 'not ')+'vise.input.is_key_down(0x10)',
      'local spawn=mods and vise.input.is_key_down(0x78)':f'local spawn=mods and vise.input.is_key_down(0x{spawn:02X})',
      'local remove=mods and vise.input.is_key_down(0x79)':f'local remove=mods and vise.input.is_key_down(0x{restore:02X})',
      'Ctrl+Shift+F9 spawn | Ctrl+Shift+F10 restore donor':control_text(spawn,restore,ctrl,shift)}
    for a,b in rules.items():
        if text.count(a)!=1:raise ValueError('Control template mismatch.')
        text=text.replace(a,b)
    return text.encode('utf-8')
def identity(package):
    scripts=list((package/'scripts').glob('*.luau'))
    if len(scripts)!=1 or not re.fullmatch(r'sav-[a-f0-9]{12}',scripts[0].stem):raise ValueError('Invalid SAV package.')
    return scripts[0].stem
def config_ok(path):
    if not path.is_file():return False
    text=path.read_text(encoding='utf-8')
    return all(re.search(p,text,re.I|re.M) for p in (r'^\s*enabled\s*=\s*true\s*$',r'^\s*enable_stream_overrides\s*=\s*true\s*$',r'^\s*allow_rpf_overrides\s*=\s*false\s*$',r'^\s*stream_dir\s*=\s*mods[/\\]stream\s*$'))
def installed_preview_rel(id):
    if not re.fullmatch(r"sav-[a-f0-9]{12}",id):raise ValueError("Invalid installed preview identity.")
    return f"SAVImports/previews/{id}/fitted.glb"

def read_receipt(root,id):
    p=under(root,'SAVImports/receipts/'+id+'.txt')
    if not p.exists():return p,{}
    rows=dict(line.split('\t') for line in p.read_text(encoding='utf-8').splitlines())
    for rel,checksum in rows.items():
        folder="SAV-"+id[4:]
        valid=rel in (f"scripts/{id}.luau",installed_preview_rel(id)) or (rel.startswith(f"mods/stream/{folder}/addon/") and Path(rel).suffix==".zdr" and len(rel.split("/"))==5) or rel==f"mods/stream/addon/{folder}/{id}.ztyp"
        if not re.fullmatch(r'[0-9a-f]{64}',checksum) or not valid:raise ValueError('Invalid receipt.')
        under(root,rel)
    return p,rows
def install(package,exe,spawn=120,restore=121,ctrl=True,shift=True,repair=False,display_name=None,menu_mode=False,menu_key=None):
    package=Path(package).resolve();id=identity(package);root=check_root(exe)
    if repair:raise ValueError("Portable SAV Imports does not install or repair VISE. Prepare a compatible runner separately.")
    missing=[]
    for rel in _REQUIRED_VISE:
        f=under(root,rel)
        if not f.is_file() or not f.stat().st_size:missing.append(rel)
    if missing:
        raise ValueError("Compatible VISE must already be installed in the selected runner. Missing: "+", ".join(missing))
    if not config_ok(under(root,"vise-vfs.ini")):
        raise ValueError("The existing VISE VFS configuration does not mount the expected mods paths.")
    receipt,owned=read_receipt(root,id)
    if any(rel.endswith(".ztyp") for rel in owned):raise ValueError("Uninstall the earlier standalone-catalogue build first.")
    menu=menu_settings(root)
    prior_menu=under(root,spawn_menu.STATE).is_file()
    if menu_mode:
        if menu_key is not None and menu_key!=menu["key"]:
            menu=spawn_menu.checked_settings(menu_key,False,False)
        spawn_menu.check_legacy_conflict(root,menu,exclude=id)
    else:
        ensure_free_chord(root,id,spawn,ctrl,shift)
        if prior_menu and (menu["ctrl"],menu["shift"])==(ctrl,shift) and menu["key"] in (spawn,restore):
            raise ValueError("A legacy shortcut conflicts with the shared spawn menu.")
    if under(root,'plugins/vise-vfs.ini').exists():raise ValueError('Duplicate VFS configuration; choose a clean compatible runner.')
    box=under(root,'SAVImports/backup/'+id+'-'+str(time.time_ns()))
    manifest=json.loads((package/'binding-manifest.json').read_text(encoding='utf-8'))
    expected_paths={f'mods/stream/{id.upper()[:3]+id[3:]}/addon/{p["name"]}.zdr' for p in manifest['parts']}
    # Paths must match the generator exactly. No unrelated files are imported.
    folder='SAV-'+id[4:]
    expected_paths={f'mods/stream/{folder}/addon/{p["name"]}.zdr' for p in manifest['parts']}
    expected_paths|={f'mods/stream/addon/{folder}/{id}.ztyp',f'scripts/{id}.luau'}
    files={p.relative_to(package).as_posix():p for base in ('mods','scripts') for p in (package/base).rglob('*') if p.is_file()}
    if set(files)!=expected_paths:raise ValueError('Package file inventory changed.')
    name=spawn_menu.nickname(display_name or Path(manifest["source_fit"]["source"]).stem[:48])
    names={Path(p).name.lower():under(root,p) for p in files if p.startswith('mods/stream/')}
    stream=under(root,'mods/stream')
    if stream.is_dir():
        for f in stream.rglob('*'):
            if f.is_file() and f.name.lower() in names and f.resolve()!=names[f.name.lower()]:raise ValueError('Competing stream asset: '+f.name)
    desired={};jobs=[];done=[]
    def add(rel,kind,checksum,data=None,source=None):
        p=under(root,rel)
        if p.is_dir():raise ValueError('Folder collision: '+rel)
        if kind=='mod':desired[rel]=checksum
        if p.is_file():
            previous=sha(p)
            if previous==checksum:return
            if kind=='runtime' and (rel=='vise.ini' or (rel=='vise-vfs.ini' and config_ok(p))):return
            if (kind=='mod' and owned.get(rel)!=previous) or (kind=='runtime' and not repair):
                raise ValueError('Different existing file: '+rel+'. Nothing changed. For VISE, explicitly select repair if wanted.')
        jobs.append((rel,p,checksum,data,source))
    # Do not mount the independently generated catalogue. The working
    # Deluxo route uses a stock-name loose am_electronics resource instead.
    from overlay_registration import merge,remove,stock
    catalog_rel=f"mods/stream/addon/{folder}/{id}.ztyp"
    catalog_candidates=list(stream.rglob("am_electronics.ztyp")) if stream.is_dir() else []
    if len(catalog_candidates)>1:raise ValueError("Multiple am_electronics overrides; choose a clean compatible runner.")
    shared=catalog_candidates[0].resolve() if catalog_candidates else under(root,"mods/stream/addon/SAV-Shared/am_electronics.ztyp")
    if root not in shared.parents:raise ValueError("Invalid shared catalogue location.")
    shared_rel=shared.relative_to(root).as_posix()
    baseline=shared.read_bytes() if shared.is_file() else stock(root)
    registration_file=receipt.with_suffix(".registration.json")
    names=[p["name"] for p in manifest["parts"]]
    preview=manifest.get("preview")
    if not isinstance(preview,dict) or preview.get("status")!="verified" or preview.get("path")!="preview/fitted.glb" or preview.get("fit_id")!=id:
        raise ValueError("This package has no verified garage preview. Rebuild the fitted GLB and native package before installing.")
    digest=preview.get("sha256")
    if not isinstance(digest,str) or not re.fullmatch(r"[0-9a-f]{64}",digest):
        raise ValueError("Invalid installed preview checksum.")
    from garage_installed import _verify_glb,_prefix,fit_identity
    if fit_identity(manifest["source_fit"])!=id:
        raise ValueError("Fitted preview identity differs from this package.")
    preview_file,preview_digest=_verify_glb(under(package,"preview/fitted.glb"),package,_prefix(names),digest)
    preview_rel=installed_preview_rel(id)
    add(preview_rel,'mod',preview_digest,source=preview_file)
    if registration_file.is_file():
        registration=json.loads(registration_file.read_text(encoding="utf-8"))
        if registration["catalogue"]!=shared_rel or set(registration["names"])!=set(names):raise ValueError("Existing shared registration identity differs.")
        # Keep the same registration on control changes/reinstall.
        from overlay_registration import Meta,_archetypes,_find
        m=Meta(baseline[16:]);_,refs=_archetypes(m)
        if not all(_find(m,refs,name) for name in names):raise ValueError("Existing shared catalogue entries missing.")
        merged=baseline
    else:
        merged,before_count,after_count=merge(baseline,files[catalog_rel].read_bytes(),names)
        if after_count-before_count!=len(names):raise ValueError("Catalogue count mismatch.")
    if not shared.is_file() or merged!=baseline:jobs.append((shared_rel,shared,h(merged),merged,None))
    for rel,p in files.items():
        if rel==catalog_rel:continue
        if rel.endswith('.luau'):
            text=p.read_text(encoding='utf-8')
            data=spawn_menu.vehicle_script(text,id,script_controls) if menu_mode else script_controls(text,spawn,restore,ctrl,shift)
            add(rel,'mod',h(data),data=data)
        else:add(rel,'mod',sha(p),source=p)
    if prior_menu or menu_mode:
        rows=spawn_menu.entries(root,exclude=id)
        if menu_mode:rows.append((id,name))
        for rel,data in spawn_menu.render(rows,menu).items():
            jobs.append((rel,under(root,rel),h(data),data,None))
    meta={"id":id,"name":name,"donor":manifest["donor"],"preview":{"path":preview_rel,"sha256":preview_digest},"runner":str(Path(exe).resolve()),"spawn":0 if menu_mode else spawn,"restore":0 if menu_mode else restore,"ctrl":ctrl,"shift":shift,"menu_mode":bool(menu_mode)}
    meta_rel=f"SAVImports/receipts/{id}.json"
    meta_data=json.dumps(meta,indent=2).encode("utf8")
    jobs.append((meta_rel,under(root,meta_rel),h(meta_data),meta_data,None))
    box.mkdir(parents=True)
    try:
        for rel,p,check,data,source in jobs:
            temp=under(box,'new/'+rel);temp.parent.mkdir(parents=True,exist_ok=True)
            if source is not None:shutil.copy2(source,temp)
            else:temp.write_bytes(data)
            if sha(temp)!=check:raise ValueError('Staged checksum failed.')
            backup=None
            if p.exists():
                backup=under(box,'previous/'+rel);backup.parent.mkdir(parents=True,exist_ok=True);os.replace(p,backup)
            done.append((p,backup))
            p.parent.mkdir(parents=True,exist_ok=True);os.replace(temp,p)
            if sha(p)!=check:raise ValueError('Installed checksum failed.')
        receipt.parent.mkdir(parents=True,exist_ok=True);tmp=receipt.with_suffix('.tmp')
        tmp.write_text('\n'.join(f'{rel}\t{digest}' for rel,digest in desired.items())+'\n',encoding='utf-8')
        write_json(registration_file,{"catalogue":shared_rel,"names":names,"location":"loose stock-name override; not a game-file edit"})
        os.replace(tmp,receipt)
    except BaseException:
        for p,backup in reversed(done):
            if p.is_file():p.unlink()
            if backup is not None:os.replace(backup,p)
        raise
    if "installer-tests" not in Path(exe).parts:remember_runner(Path(exe).resolve())
    label=spawn_menu.controls_label(menu)+" opens SAV Imports" if menu_mode else control_text(spawn,restore,ctrl,shift)
    warning=spawn_menu.runner_hotkey_warning(root,menu) if menu_mode else ""
    return f'Installed and verified {len(desired)-1} mod files and the garage preview. {label}. Existing VISE left unchanged.'+warning
def uninstall(package,exe):
    return uninstall_id(identity(Path(package)),exe)
def uninstall_id(id,exe):
    if not re.fullmatch(r"sav-[a-f0-9]{12}",id):raise ValueError("Invalid vehicle identity.")
    root=check_root(exe);receipt,owned=read_receipt(root,id)
    if not owned:return 'Vehicle not installed.'
    archive=under(root,'SAVImports/removed/'+id+'-'+str(time.time_ns()))
    for rel,check in owned.items():
        p=under(root,rel)
        if p.exists() and (not p.is_file() or sha(p)!=check):raise ValueError('Modified file preserved: '+rel)
    menu_updates=None
    if under(root,spawn_menu.STATE).exists() or under(root,spawn_menu.SCRIPT).exists():
        settings=menu_settings(root)
        menu_updates=spawn_menu.render(spawn_menu.entries(root,exclude=id),settings)
    moved=[];catalogue=None;original_catalogue=None;registration=receipt.with_suffix(".registration.json")
    if registration.is_file():
        from overlay_registration import remove
        meta=json.loads(registration.read_text(encoding="utf-8"));catalogue=under(root,meta["catalogue"])
        if catalogue.name!="am_electronics.ztyp" or not catalogue.is_file():raise ValueError("Shared catalogue missing; preserving vehicle.")
        original_catalogue=catalogue.read_bytes();updated=remove(original_catalogue,meta["names"])
    try:
        if catalogue is not None:
            saved=under(archive,"am_electronics.before.ztyp");saved.parent.mkdir(parents=True,exist_ok=True);saved.write_bytes(original_catalogue)
            temp=catalogue.with_suffix(".savtmp");temp.write_bytes(updated);os.replace(temp,catalogue)
            saved_meta=under(archive,"registration.json");os.replace(registration,saved_meta);moved.append((saved_meta,registration))
        for rel in owned:
            p=under(root,rel)
            if p.is_file():
                dest=under(archive,rel);dest.parent.mkdir(parents=True,exist_ok=True);os.replace(p,dest);moved.append((dest,p))
        if receipt.with_suffix('.json').is_file():
            meta=under(archive,'vehicle.json');os.replace(receipt.with_suffix('.json'),meta);moved.append((meta,receipt.with_suffix('.json')))
        saved_receipt=under(archive,'receipt.txt');os.replace(receipt,saved_receipt);moved.append((saved_receipt,receipt))
        if menu_updates is not None:_write_menu(root,menu_updates)
    except BaseException:
        for dest,p in reversed(moved):os.replace(dest,p)
        if catalogue is not None and original_catalogue is not None:
            temp=catalogue.with_suffix(".savtmp");temp.write_bytes(original_catalogue);os.replace(temp,catalogue)
        raise
    return 'Vehicle removed to recovery backup; shared VISE left intact.'

def menu_settings(root):
    return spawn_menu.read_settings(Path(root).resolve())

def _write_menu(root,updates):
    originals={};changed=[]
    try:
        for rel,data in updates.items():
            target=under(root,rel)
            originals[target]=target.read_bytes() if target.is_file() else None
            target.parent.mkdir(parents=True,exist_ok=True)
            temp=target.with_name(target.name+".sav-"+str(time.time_ns()))
            try:
                with temp.open("xb") as f:f.write(data)
                os.replace(temp,target);changed.append(target)
            finally:
                if temp.exists():temp.unlink()
    except BaseException:
        for target in reversed(changed):
            previous=originals[target]
            if previous is None:target.unlink()
            else:
                temp=target.with_name(target.name+".sav-"+str(time.time_ns()))
                with temp.open("xb") as f:f.write(previous)
                os.replace(temp,target)
        raise

def change_menu_settings(exe,key,ctrl=False,shift=False):
    root=check_root(exe);menu_settings(root)
    settings=spawn_menu.checked_settings(key,ctrl,shift)
    spawn_menu.check_legacy_conflict(root,settings)
    _write_menu(root,spawn_menu.render(spawn_menu.entries(root),settings))
    return spawn_menu.controls_label(settings)+" opens SAV Imports."+spawn_menu.runner_hotkey_warning(root,settings)

def write_json(p,value):
    p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,indent=2),encoding="utf-8");os.replace(tmp,p)
def remember_runner(exe):
    rows=[]
    if HISTORY.is_file():
        try:rows=json.loads(HISTORY.read_text(encoding="utf-8"))
        except (OSError,ValueError):pass
    if str(exe) not in rows:rows.append(str(exe));write_json(HISTORY,rows)
def parse_controls(text):
    # Only recognize generated runtime lines; reject altered scripts rather than guessing.
    sp=re.search(r"(?m)^ local spawn=(?:mods and vise\.input\.is_key_down\(0x([0-9A-Fa-f]+)\)|(false))$",text)
    rm=re.search(r"(?m)^ local remove=mods and vise\.input\.is_key_down\(0x([0-9A-Fa-f]+)\)$",text)
    mods=re.search(r"(?m)^ local mods=(not )?vise\.input\.is_key_down\(0x11\) and (not )?vise\.input\.is_key_down\(0x10\)$",text)
    if not sp or not rm or not mods:raise ValueError("Unrecognized generated control lines.")
    return {"spawn":int(sp[1],16) if sp[1] else 0,"restore":int(rm[1],16),"ctrl":mods[1] is None,"shift":mods[2] is None}
def installed(root):
    root=Path(root).resolve();folder=under(root,"SAVImports/receipts")
    if not folder.is_dir():return []
    rows=[]
    for p in sorted(folder.glob("sav-*.txt")):
        id=p.stem
        if not re.fullmatch(r"sav-[a-f0-9]{12}",id):continue
        meta={}
        if p.with_suffix(".json").is_file():
            try:meta=json.loads(p.with_suffix(".json").read_text(encoding="utf-8"))
            except (OSError,ValueError):pass
        item={"id":id,"name":meta.get("name",id),"donor":meta.get("donor",""),"status":"Installed","spawn":0,"restore":121,"ctrl":True,"shift":True}
        try:
            _,owned=read_receipt(root,id);script=under(root,f"scripts/{id}.luau")
            if not script.is_file() or sha(script)!=owned.get(f"scripts/{id}.luau"):raise ValueError("Missing or changed script")
            code=script.read_text(encoding="utf-8")
            menu_mode=meta.get("menu_mode") is True and spawn_menu.valid_receiver(code,id)
            item.update(menu_mode=menu_mode,menu_enabled=menu_mode)
            if menu_mode:item.update(spawn=0,restore=0)
            else:item.update(parse_controls(code))
            if any(not under(root,rel).is_file() for rel in owned):item["status"]="Files missing"
            elif not item["spawn"] and not menu_mode:item["status"]="Installed - spawn unbound"
        except (OSError,ValueError) as exc:item["status"]="Needs review: "+str(exc)
        rows.append(item)
    return rows
def ensure_free_chord(root,id,spawn,ctrl,shift):
    if not spawn:return
    for car in installed(root):
        if car["id"]!=id and (car["spawn"],car["ctrl"],car["shift"])==(spawn,ctrl,shift):
            raise ValueError("Spawn shortcut already assigned to "+car["name"]+". Unbind that car or choose another shortcut.")
def change_controls(id,exe,spawn=None,restore=None,ctrl=None,shift=None):
    if not re.fullmatch(r"sav-[a-f0-9]{12}",id):raise ValueError("Invalid car identity.")
    root=check_root(exe);receipt,owned=read_receipt(root,id);rel=f"scripts/{id}.luau";script=under(root,rel)
    if not script.is_file() or sha(script)!=owned.get(rel):raise ValueError("Installed script changed; preserving it.")
    old=script.read_text(encoding="utf-8")
    if spawn_menu.valid_receiver(old,id):raise ValueError("This car uses the shared SAV Imports menu.")
    prev=parse_controls(old)
    values={k:prev[k] if v is None else v for k,v in dict(spawn=spawn,restore=restore,ctrl=ctrl,shift=shift).items()}
    spawn,restore,ctrl,shift=(values[k] for k in ("spawn","restore","ctrl","shift"))
    if spawn==restore or not (65<=restore<=90 or 112<=restore<=123) or not (spawn==0 or 65<=spawn<=90 or 112<=spawn<=123):raise ValueError("Invalid or duplicate controls.")
    ensure_free_chord(root,id,spawn,ctrl,shift)
    if under(root,spawn_menu.STATE).is_file():
        menu=menu_settings(root)
        if (menu["ctrl"],menu["shift"])==(ctrl,shift) and menu["key"] in (spawn,restore):
            raise ValueError("This shortcut conflicts with the shared SAV Imports menu.")
    mods=" local mods="+("" if ctrl else "not ")+"vise.input.is_key_down(0x11) and "+("" if shift else "not ")+"vise.input.is_key_down(0x10)"
    new,n=re.subn(r"(?m)^ local mods=.*$",mods,old);assert n==1
    new,n=re.subn(r"(?m)^ local spawn=.*$"," local spawn="+(f"mods and vise.input.is_key_down(0x{spawn:02X})" if spawn else "false"),new);assert n==1
    new,n=re.subn(r"(?m)^ local remove=.*$",f" local remove=mods and vise.input.is_key_down(0x{restore:02X})",new);assert n==1
    label=control_text(spawn,restore,ctrl,shift) if spawn else "Spawn unbound | "+control_text(120,restore,ctrl,shift).split(" | ",1)[1]
    new,n=re.subn(r'(?m)^note\("[^"\n]* spawn[^"\n]*restore donor"\)$','note("'+label+'")',new)
    if not n:new=re.sub(r'(?m)^note\("Spawn unbound[^"\n]*restore donor"\)$','note("'+label+'")',new)
    box=under(root,"SAVImports/backup/"+id+"-controls-"+str(time.time_ns()));box.mkdir(parents=True)
    shutil.copy2(script,box/"previous.luau");shutil.copy2(receipt,box/"receipt.txt")
    temp=script.with_suffix(".savtmp");temp.write_text(new,encoding="utf-8");owned[rel]=sha(temp)
    try:
        os.replace(temp,script);tmp=receipt.with_suffix(".tmp");tmp.write_text("\n".join(f"{k}\t{v}" for k,v in owned.items())+"\n",encoding="utf-8");os.replace(tmp,receipt)
    except BaseException:
        shutil.copy2(box/"previous.luau",script);shutil.copy2(box/"receipt.txt",receipt);raise
    m=receipt.with_suffix(".json");meta=json.loads(m.read_text(encoding="utf-8")) if m.exists() else {"id":id,"name":id,"runner":str(exe)}
    meta.update(values);write_json(m,meta)
    return "Spawn unbound; car remains installed." if not spawn else "Controls updated: "+label
