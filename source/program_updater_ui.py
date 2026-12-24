"""SAV Imports in-app update prompt and progress."""
from pathlib import Path
import sys
from PySide6.QtWidgets import QMessageBox,QApplication
import program_updater as updater

def show_program_updates(studio):
 from studio import load_with_progress
 from sav_dialogs import message
 if not getattr(sys,"frozen",False):
  message(studio,"Program updates","Program updates are available in the packaged Windows application.",kind="information");return
 target=Path(sys.executable).resolve()
 try:
  update=load_with_progress(studio,"Checking official SAV Imports releases...",updater.check,title="Program updates")
  if update is None:
   message(studio,"Program updates","You're on the newest available build.",kind="information");return
  if message(studio,"Update available",f"SAV Imports {update['tag']} is available ({update['size']/1024**2:.0f} MB).\nDownload the verified update now? Save your current project before installing.",kind="question")!=QMessageBox.Yes:return
  old_sha=load_with_progress(studio,"Checking the current program file...",lambda:updater.sha(target),title="Program updates")
  file=load_with_progress(studio,"Downloading the official program update...",lambda report:updater.download(update,target,report),title="Program updates",reports_progress=True)
  if message(studio,"Ready to update","Download and checksum verified. Close SAV Imports, replace the executable and reopen it?\nYour files and previous EXE will be preserved. Save any unsaved project first.",kind="question")!=QMessageBox.Yes:
   # Staged update remains for recovery; no executable replaced.
   message(studio,"Update postponed","The current program has not been changed.",kind="information");return
  updater.launch(file,target,update["sha"],old_sha)
  QApplication.quit()
 except Exception as exc:
  message(studio,"Program update unavailable",str(exc)+"\nThe current executable has not been replaced.",kind="warning")
