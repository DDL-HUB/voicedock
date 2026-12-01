"""Failure recovery with real temporary configuration files and no cloud calls."""
import importlib.util
import json
import queue
import tempfile
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location('recovery_app', Path(__file__).with_name('app.py'))
desktop = importlib.util.module_from_spec(spec)
spec.loader.exec_module(desktop)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        for module, name, path in (
            (desktop.cloud_credentials, 'DATA_DIR', self.directory),
            (desktop.cloud_credentials, 'FILE', self.directory / 'keys.dpapi'),
            (desktop.cloud_provider, 'CONFIG', self.directory / 'config.json'),
            (desktop.server, 'PAIRING_FILE', self.directory / 'pairing'),
        ):
            self.stack.enter_context(patch.object(module, name, path))
        desktop.cloud_credentials.save(['old-synthetic-key'])
        desktop.cloud_provider.save_config({'enabled':True, 'voices':[], 'model':'cosyvoice-v3.5-flash'})
        desktop.server.PAIRING_FILE.write_text('a' * 43)
        self.application = desktop.Desktop.__new__(desktop.Desktop)
        self.application.root = MagicMock()
        self.application.bridge = None
        self.application.status = MagicMock()
        self.application.keys = MagicMock()
        self.application.keys.get.return_value = 'new-synthetic-key'
        self.application.start = MagicMock()
        self.application.notifications = queue.Queue()
        self.application.connection_state = 'connection_failed'

    def assert_recovered(self):
        self.assertEqual(desktop.cloud_credentials.load(), ['new-synthetic-key'])
        self.assertTrue(desktop.cloud_provider.config()['enabled'])
        self.assertRegex(desktop.server.PAIRING_FILE.read_text(), r'^[A-Za-z0-9_-]{43}$')
        self.application.start.assert_called_once()

    def test_new_key_recovers_unreadable_old_credentials(self):
        desktop.cloud_credentials.FILE.write_bytes(b'corrupt encrypted credentials')
        self.application.save()
        self.assert_recovered()

    def test_new_key_recovers_invalid_json_configuration(self):
        desktop.cloud_provider.CONFIG.write_text('{corrupt json')
        self.application.save()
        self.assert_recovered()

    def test_invalid_configuration_never_starts_a_server_or_cloud_request(self):
        desktop.cloud_provider.CONFIG.write_text('[]')
        with patch.object(desktop.server, 'ThreadingHTTPServer') as bind, \
                patch.object(desktop.cloud_provider.requests, 'post') as network:
            desktop.Desktop.start(self.application)
        self.assertFalse(bind.called)
        self.assertFalse(network.called)
        self.assertEqual(self.application.connection_state, 'configuration_error')

    def test_new_key_recovers_invalid_pairing_encoding(self):
        desktop.server.PAIRING_FILE.write_bytes(b'\xff\xfe')
        self.application.save()
        self.assert_recovered()

    def test_configuration_write_failure_restores_all_old_files(self):
        paths = [desktop.cloud_credentials.FILE, desktop.cloud_provider.CONFIG, desktop.server.PAIRING_FILE]
        previous = {path:path.read_bytes() for path in paths}
        with patch.object(desktop.cloud_provider, 'save_config', side_effect=OSError('disk full')):
            self.application.save()
        self.assertEqual({path:path.read_bytes() for path in paths}, previous)
        self.application.start.assert_not_called()

    def test_active_synthesis_prevents_key_replacement(self):
        self.application.bridge = MagicMock()
        with desktop.server.SYNTH_LOCK:
            self.application.save()
        self.assertEqual(desktop.cloud_credentials.load(), ['old-synthetic-key'])
        self.application.start.assert_not_called()

    def test_diagnostics_only_export_status_fields_without_credentials_or_paths(self):
        desktop.cloud_provider.CONFIG.write_text(json.dumps({'voice_id':'private voice identifier', 'text':'private reading text'}))
        with patch.object(desktop.cloud_credentials, 'load') as decrypt, \
                patch.object(desktop.cloud_provider.requests, 'post') as network:
            self.application.copy_diagnostics()
        data = self.application.root.clipboard_append.call_args.args[0]
        report = json.loads(data)
        self.assertEqual(report['appVersion'], desktop.VERSION)
        self.assertEqual(report['service']['state'], 'connection_failed')
        self.assertEqual(set(report), {'formatVersion','appVersion','runtime','service'})
        for private in ('old-synthetic-key','private voice identifier','private reading text',str(self.directory),'a'*43):
            self.assertNotIn(private, data)
        decrypt.assert_not_called()
        network.assert_not_called()


class InstallationRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.directory = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.bundle = self.directory / 'bundle'
        (self.bundle / 'extension').mkdir(parents=True)
        (self.bundle / 'extension/manifest.json').write_text('{"version":"new"}')
        for name in ('LICENSE','PRIVACY.md','THIRD_PARTY.md'):
            (self.bundle / name).write_text('new notice')
        self.source = self.directory / 'download.exe'
        self.source.write_bytes(b'new runtime')
        self.installed = self.directory / 'installed'
        (self.installed / 'extension').mkdir(parents=True)
        (self.installed / 'VoiceDock.exe').write_bytes(b'old runtime')
        (self.installed / 'extension/manifest.json').write_text('{"version":"old"}')
        self.stack.enter_context(patch.object(desktop, 'INSTALL_DIR', self.installed))
        self.stack.enter_context(patch.object(desktop, 'installation_metadata', side_effect=lambda _paths: nullcontext(lambda: None)))
        self.stack.enter_context(patch.object(desktop, 'BUNDLE', self.bundle))
        self.stack.enter_context(patch.object(desktop.sys, 'executable', str(self.source)))
        for module, name in ((desktop.tk,'Tk'),(desktop.subprocess,'run'),(desktop.winreg,'CreateKey'),
                             (desktop.winreg,'SetValueEx'),(desktop.messagebox,'showerror')):
            self.stack.enter_context(patch.object(module, name))
        self.stack.enter_context(patch.object(desktop, 'desktop_running', return_value=False))
        self.stack.enter_context(patch.object(desktop.messagebox, 'askokcancel', return_value=True))

    def assert_old_installation(self):
        self.assertEqual((self.installed / 'VoiceDock.exe').read_bytes(), b'old runtime')
        self.assertEqual(json.loads((self.installed / 'extension/manifest.json').read_text())['version'], 'old')

    def test_incomplete_download_copy_cannot_damage_previous_installation(self):
        original = desktop.shutil.copy2
        def failing_copy(source, destination, **kwargs):
            if Path(source).name == 'LICENSE':
                raise OSError('disk full')
            return original(source, destination, **kwargs)
        with patch.object(desktop.shutil, 'copy2', side_effect=failing_copy), \
                patch.object(desktop.subprocess, 'Popen') as launch:
            desktop.install()
        self.assert_old_installation()
        self.assertFalse(launch.called, 'Incomplete copies must not launch a partially installed application.')

    def test_failed_updated_application_launch_restores_previous_installation(self):
        with patch.object(desktop.subprocess, 'Popen', side_effect=OSError('launch failed')):
            desktop.install()
        self.assert_old_installation()

    def test_failed_rollback_preserves_the_only_old_runtime_for_manual_recovery(self):
        original = Path.replace
        def cannot_restore(path, target):
            if path.name == 'previous':
                raise PermissionError('old directory cannot be restored right now')
            return original(path, target)
        with patch.object(Path, 'replace', cannot_restore), self.assertRaises(OSError):
            with desktop.staged_installation():
                raise OSError('updated application cannot launch')
        survivors = list(self.directory.glob('.voicedock-install-*/previous/VoiceDock.exe'))
        self.assertEqual(len(survivors), 1, 'The only previous version must survive a failed rollback.')
        self.assertEqual(survivors[0].read_bytes(), b'old runtime')

    def test_running_application_blocks_uninstall_without_deleting_files(self):
        with patch.object(desktop, 'desktop_running', return_value=True), \
                patch.object(desktop.messagebox, 'askyesno', return_value=True), \
                patch.object(desktop.messagebox, 'showinfo') as notice, \
                patch.object(desktop.subprocess, 'Popen') as launch:
            desktop.uninstall()
        self.assertFalse(launch.called, 'Uninstall must not start file deletion while the application is running.')
        notice.assert_called_once()
        self.assert_old_installation()


if __name__ == '__main__':
    unittest.main()
