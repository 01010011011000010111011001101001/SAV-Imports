# SAV Imports v1.0: UI, parts and motion repairs

- Easy Mode All Parts opens the Review Vehicle panel. Add Parts failure cleanup restores navigation; Escape and Close release the single Export & Install dialog. Repeated mode switches were tested in offscreen Qt.
- Door detection is advisory: only explicit approvals become moving geometry. Existing legacy saved approvals may include older false positives; review them rather than automatically accepting them again.
- Transfer and delete detected groups or selected faces, with undo and stable source-face IDs. Original source mesh remains untouched. Delete is exposed only in the Parts screen.
- Project saves preserve committed add-on geometry in a hash-addressed sidecar (`.sav-project.json.assets`); keep it beside the JSON. Legacy bundled assets can be matched by hash; missing unverified files are reported rather than silently dropped.
- Imported custom accessories, spoiler and bonnet attachments can use configurable continuous or wheel-linked rotation with a chosen pivot, axis, direction and speed/ratio. Preview rotation, commit neutral geometry and save motion parameters. This uses an independent native prop and preserves the parent transform.
- Offline source tests: exact saved add-on restoration, 298-candidate four-door review, transfer and deletion, fitted GLB export, native encoding, overlay registration and deterministic motion harness. Actual gameplay validation of the new rotating parts remains pending.
- Existing donor ZIP is unchanged. No private user project, personal filesystem path or game asset is added to this archive.
