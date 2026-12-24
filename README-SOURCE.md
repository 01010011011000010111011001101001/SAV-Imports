# SAV Imports v1.0 corresponding project source candidate

This archive contains the exact reviewed project and vendor source used for the Windows public candidate, plus the standard PyInstaller build recipe, exact frozen importer inventory and hashes for non-code inputs. It does not include the private edition, native carrier, game or donor data. Credited Supra GT500 and Lancia 037 recipes are present; their CC BY model files are separate runtime inputs, not project source. No protected-archive reader is included. The matching external donor ZIP restores prepared donors and Phoenix references; the native encoder, registration helpers and verified VISE bundle are included in the executable. A full native rig cannot be generated from an ordinary fresh GTA installation by this app alone.

Run the version-locked official Python/Qt packages from requirements.txt on Windows. Install the matching PyInstaller and then run python rebuild-public-v9.py path/to/runtime-inputs. Directory-layout and content hash requirements are listed in runtime-input-index-public.json. The separately licensed geometry, workshop textures, fonts, models and optional official VISE bundle retain their own terms. Contributor and CC BY notices are included. The original support scripts used for local packaging are functionally replicated with a portable input layout and a distinct staging root; transient output/work directories can be recreated. Distribution is not yet authorized solely by the existence of this archive: see the source and runtime license terms and obtain any required corresponding sources for binary dependencies before distribution.

See `EXPORT-HOTFIX.md` and `GRADIENT-AND-LIGHTS.md` for the live-verified export corrections.

See `UI-PARTS-AND-MOTION-FIXES.md` for the current changes and validation limits.

See `ARCHER-EXPORT-AND-PICTURES.md` for the current changes and validation limits.
