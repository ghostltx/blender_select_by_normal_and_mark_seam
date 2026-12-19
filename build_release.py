"""Build release archives from an explicit Git tag, using only allowed files."""
import argparse
import hashlib
import subprocess
import zipfile
from pathlib import Path

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument('--ref', required=True)
args = parser.parse_args()
if not args.ref.startswith('v') or any(c not in 'v0123456789.' for c in args.ref):
    parser.error('Expected a version tag such as v1.6.0')
subprocess.run(['git', 'rev-parse', '--verify', 'refs/tags/' + args.ref], cwd=root, check=True)
out = root / 'dist'
out.mkdir(exist_ok=True)
archive = out / f'Xelias-Shortcuts-{args.ref}-Blender.zip'
with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
    for name in ('select_by_normal_and_mark_seam.py', 'README.md', 'CHANGELOG.md'):
        data = subprocess.check_output(['git', 'show', f'{args.ref}:{name}'], cwd=root)
        info = zipfile.ZipInfo(name, (2026, 12, 19, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, data)
checksum = out / f'SHA256SUMS-{args.ref}.txt'
checksum.write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name + '\n', encoding='ascii')
print(archive)
