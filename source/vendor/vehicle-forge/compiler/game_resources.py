"""Local, versioned resource profiles. No executable discovery outside a selected tree."""
import hashlib
import json
import os
import tempfile
from pathlib import Path

BUILD = "1.0.2.1"
FIELDS = ("directory", "title", "catalog", "changeset", "vise")
LABELS = ("Game data directory", "Title executable", "Component catalog", "Startup XML", "Vise Forge profiles")


def home():
    return Path(os.environ["LOCALAPPDATA"]) / "VehicleForge"


def read(base=None):
    path = (base or home()) / "GameData" / "profiles-v1.json"
    if not path.exists():
        return {"schema": 1, "active": "", "profiles": {}}
    try:
        if path.stat().st_size > 1024**2:
            raise ValueError()
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["schema"] != 1 or not isinstance(data["profiles"], dict):
            raise ValueError()
        for name, row in data["profiles"].items():
            if not name.strip() or row.get("build") != BUILD or any(
                not isinstance(row.get(k, ""), str) for k in FIELDS
            ):
                raise ValueError()
        if data["active"] != "" and data["active"] not in data["profiles"]:
            raise ValueError()
        return data
    except (ValueError, KeyError, AttributeError, TypeError) as exc:
        raise ValueError("Invalid resource profiles. Restore profiles-v1.json or move it aside and reopen settings.") from exc


def check_output(directory):
    for p in (directory, *directory.parents):
        if p.is_symlink() or p.is_junction() or (p/".git").exists():
            raise ValueError("Reference data must be outside Git and linked directories.")


def write_json(path, data):
    check_output(path.parent)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        tmp.write_bytes(payload)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def save(name, fields, *, remove=False, activate=True):
    name = name.strip()
    if not name or len(name) > 80 or not name.isprintable():
        raise ValueError("Enter a profile name with 1 to 80 printable characters.")
    data = read()
    rows = data["profiles"]
    if remove:
        del rows[name]
        if data["active"] == name:
            data["active"] = ""
    else:
        row = {k: fields.get(k, "").strip() for k in FIELDS}
        for key in FIELDS:
            if row[key] and not Path(row[key]).is_absolute():
                raise ValueError("Choose an absolute path for " + key)
        if any(other.casefold() == name.casefold() and other != name for other in rows):
            raise ValueError("A profile with that name already exists.")
        rows[name] = dict(row, build=BUILD)
        if activate:
            data["active"] = name
    if len(json.dumps(data, ensure_ascii=False, indent=2).encode()) > 1024**2:
        raise ValueError("Resource profile list is full.")
    write_json(home()/"GameData"/"profiles-v1.json", data)


def cache_path(base=None, row=None):
    base = base or home()
    if row is None:
        data = read(base)
        if not data["active"]:
            if (base/"GameData"/"profiles-v1.json").exists():
                return base/"GameData"/"offline.json"
            return base/"reference-v1.json"
        row = data["profiles"][data["active"]]
    inputs = [BUILD, *(row.get(k, "") for k in ("title", "catalog", "changeset"))]
    key = hashlib.sha256(json.dumps(inputs).encode()).hexdigest()
    return base/"GameData"/("reference-"+key+".json")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def discover(directory, *, authorized_provider_port=None, authorized_protected_read=False):
    raise ValueError("Use already prepared authorized loose resources; this build does not read game archives.")


def reuse_selected_originals(row, previous):
    """Reuse a saved Advanced selection only for the same discovered title."""
    from reference_data import catalog_checksums, validated_changeset, validated_input
    notes = []
    if not row.get("title") or not previous.get("title"):
        return notes
    try:
        same_title = Path(row["title"]).resolve() == Path(previous["title"]).resolve()
    except OSError:
        return notes
    if not same_title:
        return notes
    for field, validate, label in (
        ("catalog", lambda path: validated_input(path,catalog_checksums().values(),"component catalog PSO"),
         "component catalog PSO"),
        ("changeset", validated_changeset, "ccs_core_vehicle_nonrpf.meta"),
    ):
        path = previous.get(field)
        if row.get(field) or not path or not Path(path).is_absolute():
            continue
        try:
            validate(path)
        except (OSError, ValueError):
            notes.append(f"Saved {label} is unavailable or has changed. Check the original under Advanced.")
        else:
            row[field] = path
            notes.append(f"Verified the saved {label} for this title.")
    return notes


def diagnostics(row):
    from vehicle_runtime.compatibility import TITLE, COMPONENTS
    from reference_data import catalog_checksums, validated_changeset
    messages = []
    def check(path, expected, label):
        try:
            if not path.is_file():
                messages.append("Missing " + label)
            elif expected and digest(path) not in expected:
                messages.append("Incompatible " + label)
            else:
                return True
        except OSError as exc:
            messages.append(f"{label}: {exc}")
        return False
    title = Path(row.get("title",""))
    if check(title, (TITLE,), "title executable"):
        messages.append("Detected build " + BUILD)
        for name in ("levels.rpf", "packs.rpf", "data.rpf"):
            check(title.parent/name, None, name + (" (independent handling)" if name=="data.rpf" else ""))
    catalog_ready = check(Path(row.get("catalog","")), catalog_checksums().values(), "original component catalog")
    changeset_path=Path(row.get("changeset",""))
    changeset_ready=False
    if changeset_path.is_file():
        try:
            validated_changeset(changeset_path)
        except (OSError,ValueError) as exc:
            messages.append(f"Startup XML: {exc}")
        else:
            changeset_ready=True
    else:
        messages.append("Missing original startup XML")
    if catalog_ready:
        messages.append("Verified the component catalog input.")
    else:
        messages.append("For native compilation, supply the authorized 458,752-byte catalog prefix from levels.rpf "
                        "or the complete 581,576-byte baseline PSO as a readable file or in an unencrypted provider ZIP.")
    if changeset_ready:
        messages.append("Verified the original ccs_core_vehicle_nonrpf.meta.")
    else:
        messages.append("For installation and native startup, supply the authorized 1,590-byte export of "
                        "common:/changesets/ccs_core_vehicle_nonrpf.meta from common.rpf as a readable file or in a provider ZIP. "
                        "The verified 1,594-byte form and formatting-only exports of the same stock document are also accepted.")
    if row.get("vise"):
        for name, expected in COMPONENTS.items():
            if name.startswith("profiles/"):
                check(Path(row["vise"])/Path(name).name, (expected,), name)
    else:
        messages.append("Vise Forge profiles optional for offline editing.")
    if not catalog_ready or not changeset_ready:
        messages.append("Ask your authorized resource provider for the missing originals and rescan GameData. "
                        "Advanced can select original files outside the scanned folder.")
    return messages


def has_index(base):
    try:
        return cache_path(base).is_file()
    except (OSError, ValueError):
        return False
