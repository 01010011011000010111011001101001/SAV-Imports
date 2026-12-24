# Third-party review

Vehicle Forge's original code is Copyright © 2026 zexrox and licensed under
GPL-3.0-only. Earlier revisions retain their MIT license in Git history.
Vise Forge is independently MIT-licensed.
The runner patches retain their GPL-3.0-or-later terms and accompanying license.

Vehicle Forge adapts the SixNG contributors' GPL-3.0-only
`crates/sixng-core/src/{gamecipher,gameexe,rpf9toc}.rs` at revision
`7010e8840e202ca7aef1c199a819ac41ac6d9cef`. The adapted code in
`compiler/texture_dictionary/src/` uses the locally supplied, fingerprinted
title executable and archive to read the single stock startup XML row.
`compiler/sixng_clear_changeset.py` retains the separate clear-entry path.
SixNG binaries, title executables, game data and key material are external.
The root LICENSE includes the GNU GPL version 3 text. See the
[SixNG source and license](https://github.com/holdmysocks/SixNG/tree/7010e8840e202ca7aef1c199a819ac41ac6d9cef).

For source-only use, the locked Python dependencies are installed separately.
PySide6 Essentials and Shiboken6 6.12.1 offer a GPL-3.0-only option alongside
their other license options. The locked NumPy, Pillow, PyOpenGL, mmh3,
zstandard and zopfli dependencies report permissive terms in their distribution
metadata. The separately installed PyInstaller build tool retains its GPL
terms and bootloader exception. Package license files and upstream copyright
notices govern the corresponding dependencies.

The adapted meshlet encoder retains the [OpenRage MIT notice](compiler/OpenRage-LICENSE.txt). The Rust encoder pins or-io in compiler/texture_dictionary/Cargo.toml. Review the complete lockfile and upstream third-party notices for bundled dependencies. The Python entry points depend on Qt for Python, Shiboken, PyOpenGL, NumPy, Pillow, mmh3, zstandard, zopfli and PyInstaller. Preserve component terms. Before binary redistribution, audit each Qt module, supply applicable license texts and corresponding sources, ensure replacement of shared libraries, and review bundled codecs and the bootloader. Binary clearance is pending.
