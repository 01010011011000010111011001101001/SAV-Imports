"""Shared spawn menu for verified SAV Imports runner installs."""
import hashlib,json,re,unicodedata
from portable_runtime import resource_root

SCRIPT="scripts/sav-imports-menu.luau"
STATE="SAVImports/spawn-menu.json"
UI_ASSETS={
    "scripts/SAVImports/ui/logo.png":"assets/branding/sav-imports.png",
    "scripts/SAVImports/ui/Rajdhani-Regular.ttf":"assets/fonts/rajdhani/Rajdhani-Regular.ttf",
    "scripts/SAVImports/ui/Rajdhani-OFL.txt":"assets/fonts/rajdhani/OFL.txt",
}
def ui_assets():
    return {rel:(resource_root()/source).read_bytes() for rel,source in UI_ASSETS.items()}
def _adopt_ui_assets(root):
    from runner_install import under,sha
    for rel,data in ui_assets().items():
        target=under(root,rel)
        if target.exists() and (not target.is_file() or sha(target)!=hashlib.sha256(data).hexdigest()):
            raise ValueError("Existing non-SAV menu asset preserved: "+rel)

DEFAULT={"key":119,"ctrl":False,"shift":False}
ID=re.compile(r"sav-[a-f0-9]{12}")

def nickname(name):
    name=unicodedata.normalize("NFC", str(name)).strip()
    if not 1<=len(name)<=48 or len(name.encode("utf8"))>192 or any(unicodedata.category(c)[0]=="C" for c in name):
        raise ValueError("Use a vehicle nickname of 1–48 visible characters.")
    return name

def lua(s):
    return '"'+''.join(chr(b) if 32<=b<=126 and b not in (34,92) else chr(92)+f"{b:03d}" for b in s.encode("utf8"))+'"'

def checked_settings(key,ctrl=False,shift=False):
    if type(key) is not int or not (65<=key<=90 or 112<=key<=123) or type(ctrl) is not bool or type(shift) is not bool:
        raise ValueError("Choose a letter or function key for the shared menu.")
    return {"key":key,"ctrl":ctrl,"shift":shift}

def controls_label(s):
    return ("Ctrl+" if s["ctrl"] else "")+("Shift+" if s["shift"] else "")+(f"F{s['key']-111}" if s["key"]>=112 else chr(s["key"]))

def read_settings(root):
    from runner_install import under,sha
    st=under(root,STATE); script=under(root,SCRIPT)
    if not st.exists() and not script.exists():
        _adopt_ui_assets(root);return dict(DEFAULT)
    if not st.is_file() or not script.is_file():raise ValueError("Incomplete spawn-menu ownership record; files preserved.")
    try:
        if st.stat().st_size>8192 or script.stat().st_size>1024**2:raise ValueError
        d=json.loads(st.read_text(encoding="utf8"))
        if d["schema"] not in (1,2) or d["sha256"]!=sha(script):raise ValueError
        if d["schema"]==1:_adopt_ui_assets(root)
        else:
            if set(d.get("assets",{}))!=set(UI_ASSETS):raise ValueError
            if any(not under(root,rel).is_file() or sha(under(root,rel))!=digest for rel,digest in d["assets"].items()):raise ValueError
        return checked_settings(**d["settings"])
    except (OSError,TypeError,ValueError,KeyError):
        raise ValueError("Shared spawn menu changed or is not owned by SAV Imports; files preserved.") from None

def vehicle_script(text, id, legacy_controls):
    if not ID.fullmatch(id):raise ValueError("Invalid menu vehicle identity.")
    text=legacy_controls(text,120,121,True,True).decode("utf8")
    anchor="local held=false;local heldRemove=false"
    if text.count(anchor)!=1:raise ValueError("Unsupported vehicle script template.")
    event="sav.imports.menu."+id
    multiple="local function selectedLive()" in text and "local function queueSpawn()" in text
    passenger_target="selectedLive()" if multiple else "live"
    # Multi-instance runtimes queue every distinct menu event, rather than
    # overwriting a singleton pending action when events arrive in one frame.
    menu_actions=('  elseif action=="spawn" then queueSpawn() elseif action=="restore" then restoreSelected() end\n'
                  if multiple else '  elseif action=="spawn" or action=="restore" then sav_menu_action=action end\n')
    hook=('local sav_menu_action=nil\n'
          'if vise.events and type(vise.events.on)=="function" then\n'
          ' vise.events.on("'+event+'", function(action)\n'
          '  if action=="passenger" then\n'
          '   local target='+passenger_target+';if target then target.passengerManual=not target.passengerManual;note("Manual passenger door: "..tostring(target.passengerManual)) else note("Spawn this vehicle first.") end\n'
          +menu_actions+ 
          ' end)\n'
          'else note("Shared Spawn Menu requires VISE cross-script events.") end\n')
    text=text.replace(anchor,hook+anchor)
    old=(' local spawn=mods and vise.input.is_key_down(0x78)\n'
         ' local remove=mods and vise.input.is_key_down(0x79)')
    if text.count(old)!=1:raise ValueError("Unsupported vehicle control template.")
    if multiple:
        return text.replace(old,' local spawn=false\n local remove=false').replace(
            'Ctrl+Shift+F9 spawn | Ctrl+Shift+F10 restore donor','Use the SAV Imports spawn menu.').encode("utf8")
    return text.replace(old,' local action=sav_menu_action;sav_menu_action=nil\n local spawn=action=="spawn"\n local remove=action=="restore"').replace(
        'Ctrl+Shift+F9 spawn | Ctrl+Shift+F10 restore donor','Use the SAV Imports spawn menu.').encode("utf8")

def valid_receiver(text,id):
    return ('vise.events.on("sav.imports.menu.'+id+'",') in text

def entries(root,exclude=None):
    from runner_install import under,read_receipt,sha
    d=under(root,"SAVImports/receipts")
    if not d.is_dir():return []
    out=[]
    for r in sorted(d.glob("sav-*.txt")):
        id=r.stem
        if id==exclude or not ID.fullmatch(id):continue
        try:
            metadata=under(root,f"SAVImports/receipts/{id}.json")
            if not metadata.is_file() or metadata.stat().st_size>1024**2:continue
            m=json.loads(metadata.read_text(encoding="utf8"))
            if m.get("id")!=id or m.get("menu_mode") is not True:continue
            _,owned=read_receipt(root,id)
            s=f"scripts/{id}.luau"
            files=[(s,owned[s]),*((p,v) for p,v in owned.items() if p.endswith(".zdr"))]
            if len(files)<2:continue
            if any(not under(root,p).is_file() or sha(under(root,p))!=v for p,v in files):continue
            if not valid_receiver(under(root,s).read_text(encoding="utf8"),id):continue
            out.append((id,nickname(m["name"])))
        except (OSError,TypeError,ValueError,KeyError):continue
    return out

def runner_hotkey_warning(root,settings):
    """Advisory only: the chosen runner documents its own live F8 binding.

    Do not change its settings or the user's requested SAV Imports shortcut.
    Warn even on modified F8: the native runner may independently poll F8.
    """
    if settings.get("key")!=119:return ""
    from pathlib import Path
    from runner_install import under
    try:
        config=under(Path(root),"bindings.ini")
        if not config.is_file() or config.stat().st_size>65536:return ""
        # Both American and British spelling, with or without a hyphen.
        raw=config.read_text(encoding="utf-8-sig",errors="replace")
        if not re.search(r"\bF8\s*=\s*auto[\s-]*cent(?:er|re)\b",raw,re.I):return ""
    except (OSError,ValueError):return ""
    return (" Warning: the selected runner also documents F8 as its vehicle auto-center shortcut. "
            "For an independent menu key, choose another shortcut (for example F7) in My Installed Cars. "
            "Runner bindings have not been changed.")

def check_legacy_conflict(root,settings,exclude=None):
    from runner_install import installed
    for car in installed(root):
        if car["id"]==exclude or car.get("menu_mode"):continue
        if (settings["ctrl"],settings["shift"])==(car["ctrl"],car["shift"]) and settings["key"] in (car["spawn"],car["restore"]):
            raise ValueError("The shared menu shortcut conflicts with "+car["name"]+"; choose another key.")

def render(rows,settings):
    if len(rows)>512:raise ValueError("The shared menu supports up to 512 installed cars.")
    if len({id for id,_ in rows})!=len(rows) or any(not ID.fullmatch(id) for id,_ in rows):
        raise ValueError("Invalid or duplicate menu vehicle identity.")
    rows=sorted(rows,key=lambda row:(row[1].casefold(),row[0]))
    source=(resource_root()/"spawn_menu.luau").read_text(encoding="utf8")
    substitutions={
        "__ROWS__":",\n".join("{"+lua(id)+","+lua(nickname(name))+"}" for id,name in rows),
        "__KEY__":str(settings["key"]), "__CTRL__":str(settings["ctrl"]).lower(), "__SHIFT__":str(settings["shift"]).lower(),
        "__LABEL__":lua(controls_label(settings)),
    }
    if any(source.count(token)!=1 for token in substitutions):raise ValueError("Invalid shared menu template.")
    source=re.sub("|".join(substitutions),lambda m:substitutions[m[0]],source)
    body=source.encode("utf8")
    assets=ui_assets()
    state=json.dumps({"schema":2,"sha256":hashlib.sha256(body).hexdigest(),"settings":settings,
        "assets":{rel:hashlib.sha256(data).hexdigest() for rel,data in assets.items()}},indent=2).encode("utf8")
    return {**assets,SCRIPT:body,STATE:state}
