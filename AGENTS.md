# SAV Imports contributor and coding-agent guide

## Orientation
- Use the checked-out source tree directly; the historical ZIP archive is not needed for edits. The top-level README explains build prerequisites; SCRIPT_GUIDE.md maps application-owned scripts.
- Read the code and existing contracts before changing behavior. The README is an orientation, not a complete API.
- Main entry point: source/sav_portable.py. Main editor: source/studio.py. Build recipe: rebuild-public-v9.py.
- Keep changes narrowly scoped, document schema changes, and include a reproducible validation report.

## Release boundaries
- Keep private machine paths, credentials, personal metadata, and game files out of source and artifacts.
- Do not introduce automatic modification of original game archives or assumptions about the developer's local runner.
- Respect separate model, runtime and third-party licenses; do not treat a model's presence in a local project as permission to redistribute it.
- Do not bypass manifest validation or disable hash checks to make a build pass.
- Preserve existing vehicle fit recipes and stock steering. Replacement steering wheel add-ons are intentionally disabled in v1.0.

## Implementation guidance
- Reuse the existing Qt theme and control patterns. Keep shared fitment state consistent between screens.
- Preview and commit must produce the same owning-part transforms; keep undo and cancellation reliable.
- Use the smallest possible update when manipulating geometry; avoid rebuilding the entire vehicle on every pointer move.
- Ground wheel contact automatically; preserve manual recheck and exact controls.
- Keep portable cache extraction deterministic, validated and recoverable. Update cache pins only for an explicitly approved replacement dataset.
- Distinguish compatible format support from broader unsupported FBX or native asset variants.

## Validation
Report the exact command, environment, exit status and known limitations of each check. Prefer isolated source tests, Qt offscreen checks, frozen startup/exit tests, and a disposable runner for native validation. Never report a live game test as complete based only on an offline preview.
