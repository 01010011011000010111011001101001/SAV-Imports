"""User-initiated official release updates. No background network requests."""
from __future__ import annotations
import base64,hashlib,json,os,re,shutil,subprocess,sys,tempfile
from pathlib import Path
from urllib.parse import urlsplit,quote
from urllib.request import Request,build_opener,HTTPRedirectHandler

OWNER="01010011011000010111011001101001"
REPO="SAV-Imports"
RELEASE_API=f"https://api.github.com/repos/{OWNER}/{REPO}/releases/latest"
RELEASE_PAGE=f"https://github.com/{OWNER}/{REPO}/releases"
CURRENT_VERSION=(1,0,0)
CURRENT_BUILD=20261224045101
MANIFEST_NAME="SAV.Imports.update.json"
EXE_RE=re.compile(r"SAV[. ]Imports[. ]v[0-9]+(?:\.[0-9]+){1,2}\.exe",re.I)
HEX=re.compile(r"[a-f0-9]{64}")
TAG=re.compile(r"v(\d+)\.(\d+)(?:\.(\d+))?")
MAX_EXE=2*1024**3
RELEASE_HOSTS={"github.com","release-assets.githubusercontent.com","objects.githubusercontent.com","github-releases.githubusercontent.com"}
class UpdateError(ValueError):pass

def sha(path):
 with Path(path).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def valid_url(url,hosts):
 p=urlsplit(url)
 return p.scheme=="https" and p.hostname in hosts and not (p.username or p.password or p.port not in (None,443) or p.fragment)

class OfficialRedirect(HTTPRedirectHandler):
 def __init__(self,hosts):self.hosts=set(hosts);super().__init__()
 def redirect_request(self,req,fp,code,msg,headers,newurl):
  if not valid_url(newurl,self.hosts):raise UpdateError("Release download redirected outside official GitHub hosts.")
  return super().redirect_request(req,fp,code,msg,headers,newurl)

def open_url(url,hosts,accept="application/octet-stream"):
 if not valid_url(url,hosts):raise UpdateError("Invalid official release URL.")
 return build_opener(OfficialRedirect(hosts)).open(Request(url,headers={"User-Agent":"SAV-Imports-Updater/1.0","Accept":accept}),timeout=30)

def read_json(url,hosts,limit=1024*1024,accept="application/json"):
 with open_url(url,hosts,accept) as response:
  data=response.read(limit+1)
 if len(data)>limit:raise UpdateError("Release metadata is too large.")
 try:return json.loads(data)
 except (UnicodeError,ValueError) as exc:raise UpdateError("Invalid release metadata.") from exc

def version(tag):
 m=TAG.fullmatch(tag or "")
 if not m:raise UpdateError("Unsupported release version.")
 return tuple(int(x or 0) for x in m.groups())

def asset(release,name):
 matches=[x for x in release.get("assets",[]) if x.get("name")==name and x.get("state")=="uploaded"]
 if len(matches)!=1:raise UpdateError("This release does not contain a unique updater asset: "+name)
 row=matches[0]
 expected=f"https://github.com/{OWNER}/{REPO}/releases/download/{quote(release['tag_name'],safe='')}/{quote(name,safe='')}"
 if row.get("browser_download_url")!=expected:raise UpdateError("Unexpected asset location.")
 return row

def validate_release(release,manifest):
 if not isinstance(release,dict) or release.get("draft") or release.get("prerelease"):raise UpdateError("No stable release is available.")
 tag=release.get("tag_name");v=version(tag)
 if not isinstance(manifest,dict) or manifest.get("schema")!=1 or manifest.get("tag")!=tag:
  raise UpdateError("Update manifest does not match the release.")
 build=manifest.get("build");name=manifest.get("asset");size=manifest.get("bytes");digest=manifest.get("sha256")
 if type(build)is not int or not 0<build<10**16 or not isinstance(name,str) or not EXE_RE.fullmatch(name) or type(size)is not int or not 1024*1024<=size<MAX_EXE or not isinstance(digest,str) or not HEX.fullmatch(digest):
  raise UpdateError("Invalid release manifest.")
 file=asset(release,name)
 if file.get("size")!=size:raise UpdateError("Release asset size does not match the updater manifest.")
 if file.get("digest") and file["digest"]!="sha256:"+digest:raise UpdateError("GitHub asset checksum disagrees with the manifest.")
 if v<CURRENT_VERSION or (v==CURRENT_VERSION and build<=CURRENT_BUILD):return None
 return {"tag":tag,"build":build,"name":name,"size":size,"sha":digest,"url":file["browser_download_url"]}

def check():
 release=read_json(RELEASE_API,{"api.github.com"},accept="application/vnd.github+json")
 if not isinstance(release,dict) or release.get("draft") or release.get("prerelease"):raise UpdateError("No stable SAV Imports release is available.")
 version(release.get("tag_name"))
 row=asset(release,MANIFEST_NAME)
 manifest=read_json(row["browser_download_url"],RELEASE_HOSTS,limit=16384)
 return validate_release(release,manifest)

def download(update,target,report=lambda *_:None):
 target=Path(target).resolve(strict=True)
 if not target.is_file() or target.suffix.lower()!=".exe":raise UpdateError("Updater requires the portable Windows EXE.")
 if shutil.disk_usage(target.parent).free<update["size"]+256*1024**2:raise UpdateError("Not enough free disk space beside the EXE.")
 # Same-volume unique directory permits an atomic Replace after exit.
 stage=Path(tempfile.mkdtemp(prefix=".sav-update-",dir=target.parent))
 file=stage/"new.exe";digest=hashlib.sha256();received=0
 try:
  with open_url(update["url"],RELEASE_HOSTS) as response,file.open("xb") as out:
   while True:
    chunk=response.read(1024*1024)
    if not chunk:break
    received+=len(chunk)
    if received>update["size"]:raise UpdateError("Download exceeded expected file size.")
    digest.update(chunk);out.write(chunk);report(received,update["size"],"Downloading and verifying SAV Imports")
   out.flush();os.fsync(out.fileno())
  if received!=update["size"] or digest.hexdigest()!=update["sha"]:raise UpdateError("Downloaded EXE did not match the published size and checksum.")
  with file.open("rb") as f:
   if f.read(2)!=b"MZ":raise UpdateError("Downloaded file is not a Windows executable.")
  return file
 except BaseException:
  if file.is_file():file.unlink()
  if stage.is_dir():stage.rmdir()
  raise

# The downloaded release is never interpreted as commands. Literal paths and
# checksum values travel via environment variables to this fixed local script.
APPLY=r"""
$ErrorActionPreference='Stop'
$target=$env:SAV_UP_TARGET; $new=$env:SAV_UP_NEW; $backup=$env:SAV_UP_BACKUP
function HashFile([string]$path) {
 $stream=[IO.File]::OpenRead($path)
 $hasher=[Security.Cryptography.SHA256]::Create()
 try { return [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-','').ToLowerInvariant() }
 finally {$hasher.Dispose();$stream.Dispose()}
}
try {
 $parentPid=[int]$env:SAV_UP_PID
 if($parentPid -gt 0) {
  $proc=$null
  try {$proc=[Diagnostics.Process]::GetProcessById($parentPid)}catch [ArgumentException]{}
  if($null -ne $proc) {
   if(-not $proc.WaitForExit(120000)){throw 'SAV Imports did not exit. Update left staged.'}
   $proc.Dispose()
  }
 }
 if ((HashFile $new) -ne $env:SAV_UP_SHA) { throw 'Staged update checksum changed.' }
 if ((HashFile $target) -ne $env:SAV_UP_OLD_SHA) { throw 'Current executable changed since download.' }
 if([IO.File]::Exists($backup)) { throw 'Backup name already exists.' }
 $done=$false
 for($i=0;$i -lt 60;$i++){
  try { [IO.File]::Replace($new,$target,$backup); $done=$true; break }
  catch [IO.IOException] { [Threading.Thread]::Sleep(1000) }
 }
 if(-not $done){throw 'EXE is still open or locked. Update left staged.'}
 if((HashFile $target) -ne $env:SAV_UP_SHA){
  [IO.File]::Replace($backup,$target,$new);throw 'Replacement verification failed; previous executable restored.'
 }
 if($env:SAV_UP_RESTART -eq '1'){
  $start=[Diagnostics.ProcessStartInfo]::new();$start.FileName=$target;$start.WorkingDirectory=[IO.Path]::GetDirectoryName($target);$start.UseShellExecute=$true
  [void][Diagnostics.Process]::Start($start)
 }
 if([IO.Directory]::Exists([IO.Path]::GetDirectoryName($new))){try{[IO.Directory]::Delete([IO.Path]::GetDirectoryName($new),$false)}catch{}}
 exit 0
} catch {
 $message=$_.Exception.Message
 try { [IO.File]::AppendAllText(($target+'.update-error.txt'),$message+[Environment]::NewLine) } catch {}
 if($env:SAV_UP_RESTART -eq '1'){try {[void][Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms'); [void][Windows.Forms.MessageBox]::Show($message,'SAV Imports update failed')}catch{}}
 exit 1
}
"""

def replacement_env(file,target,digest,old_sha,*,pid,restart):
 target=Path(target).resolve(strict=True);file=Path(file).resolve(strict=True)
 if file.parent.parent!=target.parent or not file.parent.name.startswith(".sav-update-") or file.name!="new.exe":raise UpdateError("Update staging path is invalid.")
 if not HEX.fullmatch(digest) or not HEX.fullmatch(old_sha):raise UpdateError("Invalid update checksum.")
 import uuid
 backup=target.with_name(target.stem+".previous-"+uuid.uuid4().hex[:8]+target.suffix)
 return {**os.environ,"PYINSTALLER_RESET_ENVIRONMENT":"1","SAV_UP_TARGET":str(target),"SAV_UP_NEW":str(file),"SAV_UP_BACKUP":str(backup),"SAV_UP_SHA":digest,"SAV_UP_OLD_SHA":old_sha,"SAV_UP_PID":str(pid),"SAV_UP_RESTART":"1" if restart else "0"}

def apply_command():
 powershell=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
 if not powershell.is_file():raise UpdateError("Windows PowerShell is unavailable.")
 return [str(powershell),"-NoProfile","-NonInteractive","-EncodedCommand",base64.b64encode(APPLY.encode("utf-16le")).decode("ascii")]

def launch(file,target,digest,old_sha):
 env=replacement_env(file,target,digest,old_sha,pid=os.getpid(),restart=True)
 subprocess.Popen(apply_command(),env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)|getattr(subprocess,"CREATE_NEW_PROCESS_GROUP",0),
                  stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
