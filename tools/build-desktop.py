"""Build a Windows self-installing desktop executable with its own Python runtime."""
import subprocess
import sys
import importlib.metadata
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
version = json.loads((ROOT/'extension/manifest.json').read_text(encoding='utf-8'))['version']
numbers = tuple(int(part) for part in version.split('.')) + (0,)
release = ROOT / 'release'
release.mkdir(exist_ok=True)
notices = ['VoiceDock bundled runtime notices\n']
python_license = Path(sys.base_prefix) / 'LICENSE.txt'
if python_license.is_file():
    notices.append(python_license.read_text(encoding='utf-8'))
for package in ('requests','websocket-client','urllib3','idna','charset-normalizer','certifi','pyinstaller'):
    distribution = importlib.metadata.distribution(package)
    notices.append(f'\n\n{package} {distribution.version}\n')
    for file in distribution.files or []:
        if file.name.lower().startswith(('license','copying','notice')) and file.suffix != '.py':
            path = Path(distribution.locate_file(file))
            if path.is_file():
                notices.append(path.read_text(encoding='utf-8', errors='replace'))
for path in (Path(sys.base_prefix) / 'tcl').glob('*/license.terms'):
    notices.append(path.read_text(encoding='utf-8', errors='replace'))
notice_file = release / 'THIRD_PARTY_RUNTIME.txt'
notice_file.write_text('\n'.join(notices), encoding='utf-8')
version_file = release / 'windows-version.txt'
version_file.write_text(f'''VSVersionInfo(
 ffi=FixedFileInfo(filevers={numbers},prodvers={numbers},mask=0x3f,flags=0,OS=0x40004,fileType=1,subtype=0,date=(0,0)),
 kids=[StringFileInfo([StringTable('040904B0',[
 StringStruct('ProductName','VoiceDock'),
 StringStruct('FileDescription','VoiceDock desktop reader'),
 StringStruct('FileVersion','{version}'),
 StringStruct('ProductVersion','{version}'),
 StringStruct('OriginalFilename','VoiceDock.exe')])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])''', encoding='utf-8')
command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile',
           '--windowed', '--name', 'VoiceDock', '--distpath', str(ROOT/'release'),
           '--paths', str(ROOT/'bridge')]
command += ['--icon', str(ROOT/'desktop/icon.ico'), '--version-file', str(version_file)]
for source in ('extension','LICENSE','PRIVACY.md','THIRD_PARTY.md'):
    destination = 'extension' if source == 'extension' else '.'
    command += ['--add-data', f'{ROOT/source};{destination}']
command += ['--add-data', f'{notice_file};.']
command += ['--add-data', f'{ROOT/"desktop/icon.ico"};desktop']
command.append(str(ROOT/'desktop/app.py'))
subprocess.run(command, cwd=ROOT, check=True)
