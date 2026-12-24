# Standard PyInstaller recipe for the reviewed public Windows source.
from pathlib import Path
import hashlib, json, os, argparse, subprocess
import PyInstaller.__main__
from startup_splash_build import install
root=Path(__file__).resolve().parent
src=root/'source'; vendor=src/'vendor'/'vehicle-forge'
ap=argparse.ArgumentParser()
ap.add_argument('runtime_inputs',type=Path,help='Folder with the non-code assets listed in runtime-input-index-public.json, under their exact relative names.')
a=ap.parse_args()
data=a.runtime_inputs.resolve()
os.environ['TMP']=os.environ.get('TMP',str(root))
def path_hash(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
# Every input is checked before it is ever sent to the ordinary package tool.
assets={}
for row in json.loads((root/'runtime-input-index-public.json').read_bytes())['inputs']:
    rel=Path(row['path']); q=(data/rel).resolve(strict=True)
    q.relative_to(data)
    if q.is_symlink() or q.stat().st_size!=row['size'] or path_hash(q)!=row['sha256']:
        raise ValueError('Non-code input did not match: '+row['path'])
    assets[rel.as_posix()]=q
assets['addon-parts/local-addon-catalog.json']=root/'approved-public-assets/local-addon-catalog.json'
assets['licenses/ADD-PARTS-CC-BY-ATTRIBUTION.md']=root/'approved-public-assets/ADD-PARTS-CC-BY-ATTRIBUTION.md'
assets['licenses/THIRD-PARTY-ASSET-NOTICES.md']=root/'THIRD-PARTY-ASSET-NOTICES.md'
assets['starter-cars/catalogue.json']=src/'starter-cars/catalogue.json'
for row in json.loads((src/'starter-cars/catalogue.json').read_bytes())['cars']:
    rel='starter-cars/'+row['project']
    p=src/rel
    if path_hash(p)!=row['project_sha256']:raise ValueError('Starter project integrity did not match.')
    assets[rel]=p
for n in ('overlay_motion_helpers.luau','overlay_runtime.luau','verified-donors.json','spawn_menu.luau','starter-donors.json'):
    if (src/n).is_file():assets[n]=src/n
for p in sorted(vendor.rglob('*')):
    if p.is_file() and '__pycache__' not in p.parts and p.suffix.lower() in ('.py','.json','.txt','.md',''):
        assets[p.relative_to(src).as_posix()]=p
for p in sorted((root/'licenses').rglob('*')):
    if p.is_file():assets[p.relative_to(root).as_posix()]=p
for p in sorted((root/'runtime-notices').rglob('*')):
    if p.is_file():assets[(Path('licenses')/p.relative_to(root/'runtime-notices')).as_posix()]=p
encoder_src=root/'texture-encoder'
subprocess.run(['cargo','build','--release','--locked','--offline'],cwd=encoder_src,check=True)
assets['vendor/vehicle-forge/tools/vehicle-texture-dictionary.exe']=encoder_src/'target/release/vehicle-texture-dictionary.exe'
for n in ('map_types.py','rhash.py'):
    assets['vendor/meta-tools/'+n]=src/'vendor/meta-tools'/n
name='SAV Imports v1.0'
splash=install(root,src/'assets/branding/sav-imports.png')
args=['--noconfirm','--onefile','--windowed','--noupx','--name',name,'--splash',str(splash),'--icon',str(src/'assets/branding/sav-imports.ico')]
for p in (src,src/'vendor',vendor,vendor/'compiler',vendor/'studio',vendor/'research'):
    args+=['--paths',str(p)]
for h in json.loads((root/'frozen-imports-release.json').read_bytes()):
    args+=['--hidden-import',h]
for n in ('private_local_resources','portable_donor_payload','portable_sixng','portable_clear_reference','sixng_clear_changeset','provider_inputs'):
    args+=['--exclude-module',n]
for rel,p in assets.items():
    args+=['--add-data',str(p)+':'+str(Path(rel).parent)]
PyInstaller.__main__.run(args+[str(src/'sav_portable.py')])
