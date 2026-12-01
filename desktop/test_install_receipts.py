"""Installer side effects are isolated to temporary files and an in-memory registry."""
import importlib.util
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('receipt_app',Path(__file__).with_name('app.py'))
desktop=importlib.util.module_from_spec(spec)
spec.loader.exec_module(desktop)


class RegistryKey:
    def __enter__(self):return self
    def __exit__(self,*_args):pass


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.root=Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.bundle=self.root/'bundle';(self.bundle/'extension').mkdir(parents=True)
        (self.bundle/'extension/manifest.json').write_text('{}')
        for name in ('LICENSE','PRIVACY.md','THIRD_PARTY.md'):(self.bundle/name).write_text('test notice')
        self.download=self.root/'download.exe';self.download.write_bytes(b'new version')
        self.destination=self.root/'installed'
        self.links=(self.root/'Desktop/VoiceDock.lnk',self.root/'Programs/VoiceDock/VoiceDock.lnk')
        self.registry=None;self.fail_shortcuts=False
        for module,name,value in (
            (desktop,'INSTALL_DIR',self.destination),(desktop,'BUNDLE',self.bundle),
            (desktop.sys,'executable',str(self.download)),(desktop.cloud_credentials,'DATA_DIR',self.root/'data'),
        ):self.stack.enter_context(patch.object(module,name,value))
        self.stack.enter_context(patch.object(desktop,'shortcut_paths',return_value=self.links,create=True))
        for module,name in ((desktop.tk,'Tk'),(desktop.messagebox,'showerror'),(desktop.messagebox,'showinfo')):
            self.stack.enter_context(patch.object(module,name))
        self.stack.enter_context(patch.object(desktop,'desktop_running',return_value=False))
        self.stack.enter_context(patch.object(desktop.messagebox,'askokcancel',return_value=True))
        self.stack.enter_context(patch.object(desktop.subprocess,'run',side_effect=self.write_shortcuts))
        self.stack.enter_context(patch.object(desktop.subprocess,'Popen',side_effect=OSError('cannot launch')))
        methods={'OpenKey':self.open_key,'CreateKey':self.create_key,'QueryInfoKey':lambda _key:(0,len(self.registry),0),
                 'EnumValue':lambda _key,i:(list(self.registry)[i],*self.registry[list(self.registry)[i]]),
                 'SetValueEx':self.set_value,'DeleteValue':lambda _key,name:self.registry.pop(name),
                 'DeleteKey':self.delete_key}
        for name,function in methods.items():self.stack.enter_context(patch.object(desktop.winreg,name,function))

    def open_key(self,*_args):
        if self.registry is None:raise FileNotFoundError()
        return RegistryKey()
    def create_key(self,*_args):
        if self.registry is None:self.registry={}
        return RegistryKey()
    def set_value(self,_key,name,_reserved,kind,value):self.registry[name]=(value,kind)
    def delete_key(self,*_args):
        if self.registry is None:raise FileNotFoundError()
        self.registry=None
    def write_shortcuts(self,*_args,**_kwargs):
        for i,path in enumerate(self.links):
            path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'new shortcut')
            if self.fail_shortcuts and i==0:raise subprocess.CalledProcessError(1,'shortcut fixture')
    def old_installation(self):
        self.destination.mkdir();(self.destination/'VoiceDock.exe').write_bytes(b'old version')
        for path in self.links:path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'old shortcut')
        self.registry={'DisplayVersion':('old',desktop.winreg.REG_SZ),'CustomValue':(7,desktop.winreg.REG_DWORD)}

    def test_first_install_launch_failure_removes_dangling_shortcuts_and_registration(self):
        desktop.install()
        self.assertIsNone(self.registry)
        self.assertTrue(all(not path.exists() for path in self.links))
        self.assertFalse(self.destination.exists())

    def test_failed_update_restores_the_previous_registry_values_and_shortcuts(self):
        self.old_installation();old=dict(self.registry)
        desktop.install()
        self.assertEqual(self.registry,old)
        self.assertTrue(all(path.read_bytes()==b'old shortcut' for path in self.links))
        self.assertEqual((self.destination/'VoiceDock.exe').read_bytes(),b'old version')

    def test_partially_written_shortcuts_are_restored_on_failure(self):
        self.old_installation();old=dict(self.registry);self.fail_shortcuts=True
        desktop.install()
        self.assertTrue(all(path.read_bytes()==b'old shortcut' for path in self.links))
        self.assertEqual(self.registry,old)

    def test_a_second_installer_cannot_change_files_while_setup_is_active(self):
        handle=desktop.take_instance_lock(desktop.setup_name())
        try:
            desktop.install()
            self.assertIsNone(self.registry)
            self.assertFalse(self.destination.exists())
            self.assertTrue(all(not path.exists() for path in self.links))
        finally:desktop.ctypes.windll.kernel32.CloseHandle(handle)

    def test_install_lock_is_shared_across_windows_sessions_and_data_overrides(self):
        name=desktop.setup_name()
        self.assertTrue(name.startswith('Global\\'))
        handle=desktop.take_instance_lock(name)
        try:
            with patch.object(desktop.cloud_credentials,'DATA_DIR',self.root/'other-data'):
                self.assertEqual(desktop.setup_name(),name)
                desktop.install()
            self.assertFalse(self.destination.exists())
            self.assertIsNone(self.registry)
        finally:desktop.ctypes.windll.kernel32.CloseHandle(handle)

    def test_registration_write_failure_restores_previous_typed_values(self):
        self.old_installation();old=dict(self.registry);failed=False
        def write(key,name,reserved,kind,value):
            nonlocal failed
            if name=='DisplayVersion' and not failed:
                failed=True
                raise OSError('registry is temporarily unavailable')
            self.set_value(key,name,reserved,kind,value)
        with patch.object(desktop.winreg,'SetValueEx',side_effect=write):desktop.install()
        self.assertEqual(self.registry,old)
        self.assertTrue(all(path.read_bytes()==b'old shortcut' for path in self.links))
        self.assertEqual((self.destination/'VoiceDock.exe').read_bytes(),b'old version')

    def test_copy_failure_does_not_rewrite_unmodified_installation_records(self):
        self.old_installation();old=dict(self.registry)
        with patch.object(desktop.shutil,'copy2',side_effect=OSError('disk full')), \
                patch.object(desktop.winreg,'CreateKey') as create, \
                patch.object(desktop.winreg,'DeleteKey') as delete:
            desktop.install()
        create.assert_not_called();delete.assert_not_called()
        self.assertEqual(self.registry,old)
        self.assertTrue(all(path.read_bytes()==b'old shortcut' for path in self.links))

    def test_metadata_failure_keeps_the_runtime_recovery_location_visible(self):
        self.old_installation();original=Path.replace
        def cannot_restore(path,target):
            if path.name=='previous':raise PermissionError('cannot restore old runtime')
            return original(path,target)
        with patch.object(Path,'replace',cannot_restore), \
                patch.object(desktop.winreg,'CreateKey',side_effect=PermissionError('cannot restore registration')), \
                patch.object(desktop.messagebox,'showerror') as notice:
            desktop.install()
        message=notice.call_args.args[1]
        self.assertIn('previous',message)
        self.assertIn('卸载记录',message)
        self.assertEqual(len(list(self.root.glob('.voicedock-install-*/previous/VoiceDock.exe'))),1)


if __name__=='__main__':unittest.main()
