"""Generate the updater manifest for the exact built Windows executable."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))
import program_updater as updater


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('--output', type=Path, default=Path('SAV.Imports.update.json'))
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    size = exe.stat().st_size
    if not 1024 * 1024 <= size < updater.MAX_EXE:
        parser.error('Executable size is outside the supported update range.')
    with exe.open('rb') as stream:
        if stream.read(2) != b'MZ':
            parser.error('This is not a Windows executable.')
        stream.seek(0)
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    tag = 'v' + '.'.join(map(str, updater.CURRENT_VERSION))
    name = 'SAV.Imports.v' + '.'.join(map(str, updater.CURRENT_VERSION[:2])) + '.exe'
    data = {'schema': 1, 'tag': tag, 'build': updater.CURRENT_BUILD, 'asset': name,
            'bytes': size, 'sha256': digest}
    args.output.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    print(f'Wrote {args.output}; upload {exe.name} under release asset name {name}.')


if __name__ == '__main__':
    main()
