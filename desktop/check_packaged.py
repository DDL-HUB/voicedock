"""Verify the real Windows executable using isolated temporary credentials."""
import http.client
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path


def main():
    executable = Path(__file__).resolve().parents[1] / 'release' / 'VoiceDock.exe'
    with tempfile.TemporaryDirectory(prefix='voicedock-exe-', ignore_cleanup_errors=True) as directory:
        result = Path(directory) / 'result.json'
        environment = {**os.environ, 'LOCALAPPDATA':directory, 'VOICEDOCK_SMOKE':'1'}
        process = subprocess.Popen([str(executable), '--smoke-test', str(result)],
                                   env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 30
            while not result.exists() and time.monotonic() < deadline and process.poll() is None:
                time.sleep(.1)
            if not result.exists():
                raise RuntimeError('Packaged desktop failed to start within 30 seconds.')
            ready = json.loads(result.read_text(encoding='utf-8'))
            if not ready.get('ready'):
                raise RuntimeError('Packaged desktop did not report a ready service.')
            connection = http.client.HTTPConnection('127.0.0.1', 8766, timeout=3)
            try:
                connection.request('GET', '/voicedock/health', headers={'X-VoiceDock-Pairing':ready['pairing']})
                response = connection.getresponse()
                if response.status != 200 or json.loads(response.read()).get('status') != 'ok':
                    raise RuntimeError('Packaged desktop service health check failed.')
            finally:
                connection.close()
            if process.wait(timeout=20) != 0:
                raise RuntimeError('Packaged desktop did not exit cleanly.')
            completed = json.loads(result.read_text(encoding='utf-8'))
            if not all(completed.get(name) for name in ('ui', 'credentials', 'stopped', 'recovered', 'diagnostics')):
                raise RuntimeError('Packaged desktop lifecycle checks failed.')
            print('Packaged EXE passed UI, external authenticated HTTP, encrypted credentials, corrupt configuration recovery, safe diagnostics, and shutdown.')
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)


if __name__ == '__main__':
    main()
