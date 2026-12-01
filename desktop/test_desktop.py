"""Installer and error handling regressions without changing a Windows profile."""
import importlib.util
import queue
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location('voicedock_desktop', Path(__file__).with_name('app.py'))
desktop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(desktop)


class DesktopTests(unittest.TestCase):
    def test_duplicate_instance_is_rejected_and_exit_releases_the_lock(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(desktop.cloud_credentials, 'DATA_DIR', Path(directory)):
            first = desktop.take_instance_lock()
            self.assertTrue(first)
            try:
                self.assertTrue(desktop.desktop_running())
                self.assertIsNone(desktop.take_instance_lock())
            finally:
                desktop.ctypes.windll.kernel32.CloseHandle(first)
            self.assertFalse(desktop.desktop_running())
    def test_install_copies_runtime_and_extension_and_registers_uninstall(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            source = root / 'bundle'
            (source / 'extension').mkdir(parents=True)
            (source / 'extension/manifest.json').write_text('{}')
            for name in ('LICENSE', 'THIRD_PARTY.md', 'PRIVACY.md'):
                (source / name).write_text('test fixture')
            executable = root / 'source.exe'
            executable.write_bytes(b'installer fixture')
            destination = root / 'installed'
            with patch.object(desktop, 'INSTALL_DIR', destination), patch.object(desktop, 'BUNDLE', source), \
                    patch.object(desktop, 'installation_metadata', return_value=nullcontext(lambda: None)), \
                    patch.object(desktop.sys, 'executable', str(executable)), \
                    patch.object(desktop.tk, 'Tk'), patch.object(desktop.messagebox, 'askokcancel', return_value=True), \
                    patch.object(desktop.subprocess, 'run') as shortcuts, \
                    patch.object(desktop.subprocess, 'Popen') as launch, \
                    patch.object(desktop.winreg, 'CreateKey', return_value=MagicMock()), \
                    patch.object(desktop.winreg, 'SetValueEx') as register:
                desktop.install()
                self.assertEqual((destination / 'VoiceDock.exe').read_bytes(), executable.read_bytes())
                self.assertTrue((destination / 'extension/manifest.json').is_file())
                shortcuts.assert_called_once()
                launch.assert_called_once()
                uninstall = next(call.args[-1] for call in register.call_args_list if call.args[1] == 'UninstallString')
                self.assertEqual(uninstall, f'"{destination / "VoiceDock.exe"}" --uninstall')

    def test_cancelling_install_leaves_no_installed_files(self):
        with patch.object(desktop.tk, 'Tk'), \
                patch.object(desktop.messagebox, 'askokcancel', return_value=False), \
                patch.object(desktop.shutil, 'copy2') as copy, \
                patch.object(desktop.subprocess, 'run') as command:
            desktop.install()
            copy.assert_not_called()
            command.assert_not_called()

    def test_network_failure_is_reported_without_becoming_ready(self):
        application = desktop.Desktop.__new__(desktop.Desktop)
        application.notifications = queue.Queue()
        bridge = object()
        with patch.object(desktop.http.client.HTTPConnection, 'request', side_effect=TimeoutError):
            application.check_connection(bridge, 'synthetic-test-code')
        self.assertEqual(application.notifications.get_nowait(), (bridge, False))


if __name__ == '__main__':
    unittest.main()
