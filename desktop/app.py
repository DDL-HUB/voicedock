"""Windows desktop controller and per-user installer for VoiceDock."""
import json
import ctypes
import hashlib
import http.client
import os
import queue
import secrets
import shutil
import subprocess
import sys
import threading
import tempfile
import tkinter as tk
import webbrowser
import winreg
from pathlib import Path
from tkinter import messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
import cloud_credentials
import cloud_provider
import server

INSTALL_DIR = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Programs' / 'VoiceDockReader'
UNINSTALL_KEY = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\VoiceDockReader'
BUNDLE = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[1]))
VERSION = json.loads((BUNDLE / 'extension/manifest.json').read_text(encoding='utf-8'))['version']


def instance_name():
    identity = hashlib.sha256(str(cloud_credentials.DATA_DIR.resolve()).lower().encode()).hexdigest()[:16]
    return 'Local\\VoiceDockReader-' + identity


def take_instance_lock():
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.CreateMutexW(None, False, instance_name())
    if not handle:
        raise OSError('Unable to create the desktop instance lock.')
    if kernel.GetLastError() == 183:
        kernel.CloseHandle(handle)
        return None
    return handle


def desktop_running():
    kernel = ctypes.windll.kernel32
    kernel.OpenMutexW.argtypes = [ctypes.c_ulong, ctypes.c_bool, ctypes.c_wchar_p]
    kernel.OpenMutexW.restype = ctypes.c_void_p
    handle = kernel.OpenMutexW(0x100000, False, instance_name())
    if not handle:
        return False
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel.CloseHandle(handle)
    return True


def install():
    root = tk.Tk()
    root.withdraw()
    if desktop_running():
        messagebox.showinfo('VoiceDock 正在运行', '请先退出已打开的 VoiceDock，再重新安装或更新。')
        root.destroy()
        return
    if not messagebox.askokcancel('安装 VoiceDock', '将为当前用户安装 VoiceDock，并创建桌面和开始菜单快捷方式。'):
        root.destroy()
        return
    try:
        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        target = INSTALL_DIR / 'VoiceDock.exe'
        shutil.copy2(sys.executable, target)
        shutil.copytree(BUNDLE / 'extension', INSTALL_DIR / 'extension', dirs_exist_ok=True)
        for name in ('LICENSE', 'THIRD_PARTY.md', 'PRIVACY.md'):
            shutil.copy2(BUNDLE / name, INSTALL_DIR / name)
        if (BUNDLE / 'THIRD_PARTY_RUNTIME.txt').is_file():
            shutil.copy2(BUNDLE / 'THIRD_PARTY_RUNTIME.txt', INSTALL_DIR / 'THIRD_PARTY_RUNTIME.txt')
        environment = {**os.environ, 'VD_INSTALL_DIR': str(INSTALL_DIR)}
        script = r"""$ErrorActionPreference='Stop'
$shell=New-Object -ComObject WScript.Shell
$locations=@([Environment]::GetFolderPath('Desktop'),(Join-Path ([Environment]::GetFolderPath('Programs')) 'VoiceDock'))
foreach($folder in $locations){
 New-Item -ItemType Directory -Path $folder -Force | Out-Null
 $shortcut=$shell.CreateShortcut((Join-Path $folder 'VoiceDock.lnk'))
 $shortcut.TargetPath=Join-Path $env:VD_INSTALL_DIR 'VoiceDock.exe'
 $shortcut.WorkingDirectory=$env:VD_INSTALL_DIR
 $shortcut.Save()
}"""
        subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                       env=environment, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            values = {'DisplayName':'VoiceDock', 'DisplayVersion':VERSION,
                      'InstallLocation':str(INSTALL_DIR), 'DisplayIcon':str(target),
                      'UninstallString':f'"{target}" --uninstall'}
            for name, value in values.items():
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        subprocess.Popen([str(target)], creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        messagebox.showerror('安装未完成', '请关闭已运行的 VoiceDock 后重试，并确认当前用户可以写入安装目录。')
    finally:
        root.destroy()


def uninstall():
    root = tk.Tk()
    root.withdraw()
    if messagebox.askyesno('卸载 VoiceDock', '移除程序及快捷方式？声音配置保留在用户数据目录。请先关闭其他 VoiceDock 窗口。'):
        environment = {**os.environ, 'VD_UNINSTALL_DIR':str(INSTALL_DIR), 'VD_UNINSTALL_PID':str(os.getpid())}
        script = r"""$ErrorActionPreference='Stop'
Wait-Process -Id ([int]$env:VD_UNINSTALL_PID) -Timeout 30 -ErrorAction SilentlyContinue
$expected=Join-Path $env:LOCALAPPDATA 'Programs\VoiceDockReader'
if([IO.Path]::GetFullPath($env:VD_UNINSTALL_DIR) -ne [IO.Path]::GetFullPath($expected)){exit 1}
$removed=$false
for($attempt=0;$attempt -lt 30;$attempt++){
 try{
  if(Test-Path -LiteralPath $expected){Remove-Item -LiteralPath $expected -Recurse -Force}
  $removed=$true
  break
 }catch{Start-Sleep -Seconds 1}
}
if(-not $removed){exit 1}
$desktop=Join-Path ([Environment]::GetFolderPath('Desktop')) 'VoiceDock.lnk'
$menu=Join-Path ([Environment]::GetFolderPath('Programs')) 'VoiceDock\VoiceDock.lnk'
foreach($file in @($desktop,$menu)){if(Test-Path -LiteralPath $file){Remove-Item -LiteralPath $file}}
$key='HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\VoiceDockReader'
if(Test-Path -LiteralPath $key){Remove-Item -LiteralPath $key}
"""
        subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-WindowStyle','Hidden','-Command',script],
                         env=environment, creationflags=subprocess.CREATE_NO_WINDOW)
    root.destroy()


class Desktop:
    def __init__(self, root):
        self.root = root
        self.bridge = None
        self.thread = None
        self.notifications = queue.Queue()
        self.closed = False
        self.root.title('VoiceDock · 看不动了，就听吧')
        icon = BUNDLE / 'desktop/icon.ico'
        if icon.is_file():
            self.root.iconbitmap(str(icon))
        width = min(700, root.winfo_screenwidth() - 60)
        height = min(720, root.winfo_screenheight() - 100)
        self.root.geometry(f'{width}x{height}')
        self.root.minsize(min(620, width), min(480, height))
        self.root.configure(bg='#191724')
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('.', font=('Microsoft YaHei UI', 10), background='#191724', foreground='#f4effa')
        style.configure('TButton', padding=(14, 10), background='#49345f')
        style.map('TButton', background=[('active', '#6d4d8a')])
        style.configure('TEntry', fieldbackground='#302a3b', foreground='#f4effa', padding=8)
        canvas = tk.Canvas(root, bg='#191724', highlightthickness=0)
        scrollbar = ttk.Scrollbar(root, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        frame = ttk.Frame(canvas, padding=24)
        body = canvas.create_window((0, 0), window=frame, anchor='nw')
        frame.bind('<Configure>', lambda _event: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda event: canvas.itemconfigure(body, width=event.width))
        root.bind('<MouseWheel>', lambda event: canvas.yview_scroll(int(-event.delta / 120), 'units'))
        ttk.Label(frame, text='VoiceDock', font=('Segoe UI', 26, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='看不动了，就听吧。', font=('Microsoft YaHei UI', 13)).pack(anchor='w', pady=(4, 18))
        self.status = tk.StringVar(value='浏览器语音可直接使用。连接 Flash 后可用自定义音色。')
        ttk.Label(frame, textvariable=self.status, wraplength=610).pack(anchor='w', pady=(0, 15))
        self.keys = tk.StringVar()
        ttk.Label(frame, text='阿里云百炼 API Key').pack(anchor='w')
        self.key_entry = ttk.Entry(frame, textvariable=self.keys, show='●')
        self.key_entry.pack(fill='x', pady=(6, 10))
        ttk.Label(frame, text='保存后由 Windows 加密保管。朗读文字会发送至阿里云并由你的账号计费。', wraplength=610).pack(anchor='w')
        actions = ttk.Frame(frame)
        actions.pack(fill='x', pady=14)
        ttk.Button(actions, text='保存并启动', command=self.save).pack(side='left')
        ttk.Button(actions, text='启动服务', command=self.start).pack(side='left', padx=8)
        ttk.Button(actions, text='停止云端服务', command=self.stop).pack(side='left')
        ttk.Separator(frame).pack(fill='x', pady=8)
        ttk.Label(frame, text='第一次使用', font=('Microsoft YaHei UI', 12, 'bold')).pack(anchor='w', pady=8)
        ttk.Label(frame, text='1. 在浏览器扩展管理页开启开发者模式，加载扩展文件夹。\n2. 在扩展设置中粘贴本机连接码。\n3. 同步并选择音色，选中文字后点击朗读。', wraplength=610).pack(anchor='w')
        setup = ttk.Frame(frame)
        setup.pack(fill='x', pady=14)
        ttk.Button(setup, text='打开扩展文件夹', command=self.open_extension).pack(side='left')
        ttk.Button(setup, text='复制本机连接码', command=self.copy_pairing).pack(side='left', padx=8)
        links = ttk.Frame(frame)
        links.pack(fill='x', pady=5)
        ttk.Button(links, text='下载与更新', command=lambda: webbrowser.open('https://github.com/DDL-HUB/voicedock/releases')).pack(side='left')
        ttk.Button(links, text='使用帮助', command=lambda: webbrowser.open('https://github.com/DDL-HUB/voicedock#readme')).pack(side='left', padx=8)
        ttk.Label(frame, text='停止云端服务会拒绝后续合成。停止当前播放请点击浏览器插件里的「停止」。\n关闭此窗口会停止本程序启动的云端服务。', wraplength=610).pack(anchor='w', pady=(14, 0))
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.after(100, self.poll_notifications)
        if cloud_credentials.FILE.exists() and server.PAIRING_FILE.exists():
            root.after(100, self.start)

    def save(self):
        key = self.keys.get().strip()
        if not key or any(character.isspace() for character in key):
            self.status.set('请填写有效的 API Key。')
            return
        if self.bridge and server.SYNTH_LOCK.locked():
            self.status.set('正在合成，请先在插件中停止朗读，再保存密钥。')
            return
        try:
            previous_keys = cloud_credentials.load() if cloud_credentials.FILE.exists() else []
            cloud_credentials.save([key])
            options = cloud_provider.config()
            if previous_keys != [key]:
                for field in ('voice_id', 'name', 'voices', 'hidden_voices'):
                    options.pop(field, None)
            options.update(enabled=True, model='cosyvoice-v3.5-flash', key_index=0)
            cloud_provider.save_config(options)
            if not server.PAIRING_FILE.exists() or not server.re.fullmatch(r'[A-Za-z0-9_-]{43}', server.PAIRING_FILE.read_text(encoding='ascii').strip()):
                server.PAIRING_FILE.write_text(secrets.token_urlsafe(32), encoding='ascii')
            self.keys.set('')
            self.start()
        except (OSError, ValueError):
            self.status.set('配置保存失败，请检查用户数据目录的写入权限。')

    def start(self):
        if self.bridge:
            self.status.set('正在重新检查本机连接…')
            threading.Thread(target=self.check_connection, args=(self.bridge, self.bridge.pairing_code), daemon=True).start()
            return
        if not cloud_credentials.FILE.exists() or not server.PAIRING_FILE.exists():
            self.status.set('请先填写 API Key，点击「保存并启动」。')
            return
        try:
            code = server.PAIRING_FILE.read_text(encoding='ascii').strip()
            if not server.re.fullmatch(r'[A-Za-z0-9_-]{43}', code):
                raise ValueError('invalid pairing')
            self.bridge = server.ThreadingHTTPServer(('127.0.0.1', server.PORT), server.Handler)
            self.bridge.daemon_threads = True
            self.bridge.pairing_code = code
            self.thread = threading.Thread(target=self.bridge.serve_forever, daemon=True)
            self.thread.start()
            self.status.set('正在检查本机连接…')
            threading.Thread(target=self.check_connection, args=(self.bridge, code), daemon=True).start()
        except OSError:
            self.bridge = None
            self.status.set('服务端口正在使用。请关闭旧的服务窗口后再点启动。')
        except ValueError:
            self.status.set('连接码异常，请重新保存 API Key。')

    def stop(self):
        if self.bridge:
            self.bridge.shutdown()
            self.bridge.server_close()
            self.bridge = None
        self.status.set('云端服务已停止。需要朗读时可重新启动。')

    def check_connection(self, bridge, code):
        connection = http.client.HTTPConnection('127.0.0.1', server.PORT, timeout=3)
        try:
            connection.request('GET', '/voicedock/health', headers={server.PAIRING_HEADER:code})
            response = connection.getresponse()
            ready = response.status == 200 and json.loads(response.read()).get('status') == 'ok'
        except (OSError, ValueError):
            ready = False
        finally:
            connection.close()
        self.notifications.put((bridge, ready))

    def poll_notifications(self):
        while not self.notifications.empty():
            bridge, ready = self.notifications.get_nowait()
            if bridge is self.bridge:
                self.status.set('云端服务已就绪。打开浏览器插件即可开始朗读。' if ready else
                                '本机连接检查失败。请检查安全软件对 VoiceDock 的网络权限，再重新启动服务。')
        if not self.closed:
            self.root.after(100, self.poll_notifications)

    def copy_pairing(self):
        try:
            code = server.PAIRING_FILE.read_text(encoding='ascii').strip()
            self.root.clipboard_clear()
            self.root.clipboard_append(code)
            self.status.set('连接码已复制。到浏览器插件设置里粘贴，再点击「连接服务」。')
        except OSError:
            self.status.set('请先保存 API Key 以生成本机连接码。')

    def open_extension(self):
        directory = INSTALL_DIR / 'extension' if getattr(sys, 'frozen', False) else BUNDLE / 'extension'
        os.startfile(directory)

    def close(self):
        self.closed = True
        self.stop()
        self.root.destroy()


def main():
    frozen = getattr(sys, 'frozen', False)
    smoke = '--smoke-test' in sys.argv
    if smoke and (os.environ.get('VOICEDOCK_SMOKE') != '1' or
                  not cloud_credentials.DATA_DIR.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())):
        raise SystemExit('Smoke tests require an isolated temporary user-data directory.')
    if '--uninstall' in sys.argv:
        uninstall()
        return
    if frozen and not smoke and Path(sys.executable).resolve().parent != INSTALL_DIR.resolve():
        install()
        return
    lock = take_instance_lock()
    if lock is None:
        user32 = ctypes.windll.user32
        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user32.FindWindowW.restype = ctypes.c_void_p
        handle = user32.FindWindowW(None, 'VoiceDock · 看不动了，就听吧')
        if handle:
            user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
            user32.ShowWindow(handle, 9)
            user32.SetForegroundWindow(handle)
        return
    root = tk.Tk()
    if smoke:
        root.withdraw()
    application = Desktop(root)
    if smoke:
        application.keys.set('synthetic-desktop-test-value')
        application.save()
        assert application.bridge is not None
        code = server.PAIRING_FILE.read_text(encoding='ascii').strip()
        output = Path(sys.argv[sys.argv.index('--smoke-test')+1])
        output.write_text(json.dumps({'ready':True,'pairing':code}), encoding='utf-8')
        def finish_smoke():
            application.stop()
            assert application.bridge is None
            assert cloud_credentials.load() == ['synthetic-desktop-test-value']
            output.write_text(json.dumps({'ui':True,'serviceStarted':True,'credentials':True,'stopped':True,'networkVerified':False}), encoding='utf-8')
            root.destroy()
        root.after(8000, finish_smoke)
        root.mainloop()
        ctypes.windll.kernel32.CloseHandle(lock)
        return
    try:
        root.mainloop()
    finally:
        ctypes.windll.kernel32.CloseHandle(lock)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        if '--smoke-test' in sys.argv and os.environ.get('VOICEDOCK_SMOKE') == '1':
            import traceback
            output = Path(sys.argv[sys.argv.index('--smoke-test')+1])
            if output.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve()):
                output.write_text(traceback.format_exc(), encoding='utf-8')
            sys.exit(1)
        raise
