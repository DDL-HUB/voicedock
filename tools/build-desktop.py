"""Build a Windows self-installing desktop executable with its own Python runtime."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onefile',
           '--windowed', '--name', 'VoiceDock', '--distpath', str(ROOT/'release'),
           '--paths', str(ROOT/'bridge')]
for source in ('extension','LICENSE','PRIVACY.md','THIRD_PARTY.md'):
    destination = 'extension' if source == 'extension' else '.'
    command += ['--add-data', f'{ROOT/source};{destination}']
command.append(str(ROOT/'desktop/app.py'))
subprocess.run(command, cwd=ROOT, check=True)
