"""Native preparation with user-supplied, already-exposed local resources only."""
from pathlib import Path
import json,os,re,struct,sys
from portable_runtime import resource_root,data_root
from portable_user_resources import get_path,require_path,validate_path

def forge_root():
    path=require_path("forge")
    for kind in ("research","compiler","studio"):
        folder=path/kind
        if folder.is_dir() and str(folder) not in sys.path:sys.path.insert(0,str(folder))
    return path

def meta_tool_root():
    path=validate_path("meta_tools",require_path("meta_tools"))
    if str(path) not in sys.path:sys.path.insert(0,str(path))
    return path

def _input(k,root=None):
    explicit=get_path(k)
    if explicit:return validate_path(k,explicit)
    bases=[]
    if root is not None:bases.append(Path(root))
    for key in ("game_folder","runner"):
        try:selected=get_path(key)
        except KeyError:selected=None
        if selected:bases.append(selected if selected.is_dir() else selected.parent)
    tested=set()
    for base in bases:
        try:base=base.resolve(strict=True)
        except OSError:continue
        if not base.is_dir() or base in tested:continue
        tested.add(base)
        # Only documented loose resources beneath a user-selected directory.
        # Never inspect or decode an unexposed archive or an opaque download.
        local=[base,base/"Resources",base/"Local Resources",base/"GameData",base/"GameData"/"References"]
        for folder in local:
            if k=="phoenix_reference":
                names=(folder,folder/"Phoenix")
            elif k=="stock_meta":
                names=(folder/"am_electronics.ztyp",folder/"am_electronics",folder/"meta"/"am_electronics")
            elif k=="carrier":
                names=(folder/"carrier.zdr",)
            else:names=()
            for p in names:
                try:
                    resolved=p.resolve(strict=True)
                    if resolved.is_relative_to(base):return validate_path(k,resolved)
                except (OSError,ValueError):pass
    if k=="phoenix_reference":
        for base in tested:
            ready=prepared_phoenix(base)
            if ready is not None:return ready
    return validate_path(k,require_path(k))

def prepared_phoenix(selected_root):
    """Read only an already-prepared local Forge profile tied to the selected folder.

    This neither bootstraps a third-party executable nor examines archives.  The
    returned originals are still checked structurally before use by the converter.
    """
    chosen=Path(selected_root).expanduser().resolve()
    if chosen.is_file():chosen=chosen.parent
    if not chosen.is_dir():return None
    forge_root()
    from game_resources import read,cache_path
    candidates=[Path.home()/"AppData"/"Local"/"VehicleForge"]
    if os.environ.get("LOCALAPPDATA"):candidates.insert(0,Path(os.environ["LOCALAPPDATA"])/"VehicleForge")
    for base in dict.fromkeys(candidates):
        try:
            base=base.resolve(strict=True)
            state=read(base)
            profile=state["profiles"].get(state["active"])
            if not profile:continue
            exact=[]
            if profile.get("directory"):exact.append(Path(profile["directory"]).resolve(strict=True))
            if profile.get("title"):exact.append(Path(profile["title"]).resolve(strict=True).parent)
            if chosen not in exact:continue
            p=cache_path(base,profile).resolve(strict=True)
            if not p.is_relative_to(base/"GameData") or not 0<p.stat().st_size<=32*1024**2:continue
            cache=json.loads(p.read_text(encoding="utf-8"))
            if cache.get("schema")!=1 or cache.get("build")!="1.0.2.1":continue
            path=Path(cache["source"]).resolve(strict=True)
            if path.parent!=(base/"References").resolve(strict=True):continue
            return validate_path("phoenix_reference",path)
        except (OSError,ValueError,AttributeError,TypeError,KeyError):continue
    return None

def phoenix_template():
    root=_input("phoenix_reference")
    from reference_data import generate
    try:profile=generate(root)
    except (ValueError,OSError,struct.error,IndexError,KeyError) as e:
        raise ValueError("Local Phoenix resources are incompatible. Use exposed originals for supported build 1.0.2.1.") from e
    return root/"phoenix_hi.zft",profile["records"]["phoenix_hi.zft"]

def texture_encoder(forge):
    for base in (resource_root()/"vendor"/"vehicle-forge",Path(forge)):
        root=base.resolve()
        exe=(root/"tools"/"vehicle-texture-dictionary.exe").resolve()
        if not exe.is_relative_to(root):raise ValueError("Unsafe external texture encoder path.")
        if exe.is_file():return exe
    raise ValueError("Native texture encoder missing. Update SAV Imports or select a complete compatible Vehicle Forge tools installation.")

def verified_runner_carrier(exe):
    """Reuse a currently owned, hash-verified drawable from an explicitly chosen runner."""
    if not exe:
        return None
    from runner_install import RUNNER, read_receipt, sha, under
    try:
        exe = Path(exe).expanduser().resolve(strict=True)
        if (not exe.is_file() or not re.fullmatch(RUNNER, exe.name, re.I)
                or re.search("launcher|setup|installer|uninstall", exe.name, re.I)):
            return None
        root = exe.parent
        folder = under(root, "SAVImports/receipts")
        if not folder.is_dir():
            return None
    except (OSError, RuntimeError, ValueError):
        return None
    for receipt in sorted(folder.glob("sav-*.txt")):
        identity = receipt.stem
        if not re.fullmatch(r"sav-[a-f0-9]{12}", identity):
            continue
        try:
            if under(root, "SAVImports/receipts/"+receipt.name).stat().st_size > 1024**2:
                continue
            _, owned = read_receipt(root, identity)
            script_rel = f"scripts/{identity}.luau"
            script = under(root, script_rel)
            if not script.is_file() or script_rel not in owned or sha(script) != owned[script_rel]:
                continue
            prefix = f"mods/stream/SAV-{identity[4:]}/addon/"
            for rel, digest in sorted(owned.items()):
                if not rel.startswith(prefix) or not rel.endswith(".zdr"):
                    continue
                try:
                    path = validate_path("carrier", under(root, rel))
                    with path.open("rb") as stream:
                        _, _, hv, hp = struct.unpack("<4sIII", stream.read(16))
                    size = path.stat().st_size
                    if (hv & ~15) >= 192 and size <= 512*1024**2 and size == 16+(hv & ~15)+(hp & ~15) and sha(path) == digest:
                        return path
                except (OSError,RuntimeError,ValueError,struct.error):
                    continue
        except (OSError,RuntimeError,ValueError):
            continue
    return None

def carrier_path(runner=None):
    explicit = get_path("carrier")
    if explicit:
        return validate_path("carrier", explicit)
    installed = verified_runner_carrier(runner)
    if installed:
        return installed
    try:return _input("carrier")
    except (OSError,ValueError):return None  # the native converter can author its own standalone header

def read_archetype_data(path):
    f=path.open("rb")
    with f:
        size=path.stat().st_size
        if not 128<=size<=96*1024**2:raise ValueError("Invalid local archetype size.")
        raw=f.read()
    if raw.startswith(b"RSC8"):
        magic,version,vs,ps=struct.unpack_from("<4sIII",raw)
        stored=vs&0x7ffffff0
        if version&0xff00!=0x1f00 or len(raw)!=16+stored or ps&0x7ffffff0:
            raise ValueError("Use locally exposed, uncompressed am_electronics data; archive decoding is not supported here.")
        return raw[16:],vs,ps,raw
    if len(raw)%16:raise ValueError("Invalid raw am_electronics system resource.")
    return raw,len(raw),3,None

def archetype_data(*,template=False,root=None):
    path=get_path("catalogue_template") if template else None
    return read_archetype_data(validate_path("catalogue_template",path) if path else _input("stock_meta",root))


def discover_prepared_native(selected_root):
    """Return verified loose native inputs for the selected game/resource root.

    No archive inspection, external tool launch, or game-directory writes.
    Metadata scripts remain explicit: picking a game folder does not grant
    permission to execute arbitrary Python found beneath that folder.
    """
    root = Path(selected_root).expanduser().resolve(strict=True)
    if not root.is_dir():
        return {}
    found = {}
    folders = (root, root/"Resources", root/"Local Resources",
               root/"References", root/"GameData"/"References")
    for folder in folders:
        for key, names in (
            ("phoenix_reference", (folder, folder/"Phoenix", folder/"phoenix-reference")),
            ("carrier", (folder/"carrier.zdr",)),
            ("stock_meta", (folder/"am_electronics.ztyp", folder/"am_electronics",
                            folder/"meta"/"am_electronics")),
        ):
            if key in found:
                continue
            for path in names:
                try:
                    path = path.resolve(strict=True)
                    if not path.is_relative_to(root):
                        continue
                    path = validate_path(key, path)
                    if key == "carrier":
                        with path.open("rb") as stream:
                            _, _, hv, hp = struct.unpack("<4sIII", stream.read(16))
                        # Match the converter: it requires stored, loose streams
                        # including an actual standalone drawable root prefix.
                        if (hv & ~15) < 192 or path.stat().st_size != 16+(hv & ~15)+(hp & ~15):
                            continue
                    elif key == "stock_meta":
                        read_archetype_data(path)
                    found[key] = path
                    break
                except (OSError, RuntimeError, ValueError, struct.error):
                    continue
    if "phoenix_reference" not in found:
        try:
            prepared = prepared_phoenix(root)
            if prepared is not None:
                found["phoenix_reference"] = prepared
        except (ImportError, OSError, RuntimeError, ValueError):
            pass
    return found

