# VoiceDock · 网页朗读

**看不动了，就听吧。**

收藏夹里吃灰的长文、看到一半的博客、密密麻麻的在线文档，还有微信读书里舍不得放下的那一章。用 VoiceDock 选中一句，就能从那里开始听。声音读到哪，原文就亮到哪。想接着看时，抬眼就能找到进度。

VoiceDock 是一套 Windows 桌面程序与 Chrome / Edge 朗读扩展。装好扩展就能用浏览器语音，也可填写自己的 API Key，连接 CosyVoice Flash 音色。听文章可以调速，听书可以定时停止。在支持的微信读书页面，还能自动翻页接着读。

[下载 Windows 桌面版](https://github.com/DDL-HUB/voicedock/releases/tag/v1.2.3) · [安装步骤](#安装和朗读) · [隐私说明](PRIVACY.md) · [MIT 授权](LICENSE)

![原网页朗读与控制面板演示](docs/screenshots/page-reading.png)

*原创示例页面，浏览器模拟播放；展示界面与高亮，不代表云端音质。悬浮球由用户主动开启。*

## 你可以这样用

- **听网页文章** · 选中一段文字，右键朗读选区，或打开扩展从选区往后读。高亮跟随原页正文。
- **听微信读书** · 支持双页顺序和自动翻页，悬浮球默认关闭，可在扩展设置按需开启。使用 Flash 时可衔接跨页未完句。手动滚动时会暂缓自动跟随。
- **按自己的节奏听** · 自然段与逐句模式可切换。可以暂停、调速、调整段间停顿、定时停止，或把文字粘贴到独立朗读窗口。浏览器语音与 Flash 都遵守停顿设置，暂停时不进入下一段，停止会取消后续播放。
- **选择语音** · 首次安装使用浏览器语音。需要自己的 CosyVoice Flash 音色时，可在 Windows 上连接百炼账号。

## 安装和朗读

1. 从 [v1.2.3 发布页](https://github.com/DDL-HUB/voicedock/releases/tag/v1.2.3) 下载 `VoiceDock.exe`，双击安装。桌面版自带运行环境，无需另装 Python。
2. 在桌面窗口点击「打开扩展文件夹」。打开 Chrome 的 `chrome://extensions` 或 Edge 的 `edge://extensions`，开启「开发者模式」，点击「加载已解压的扩展程序」，选择该文件夹。
3. 刷新已打开的阅读页，选中文字，在工具栏点 VoiceDock，再点「从这里往后读」。浏览器语音无需填写 API Key。
4. 需要 Flash 音色时，按下节连接自己的百炼账号。

程序安装到当前用户目录，创建桌面和开始菜单快捷方式，可在 Windows「已安装的应用」中卸载。关闭桌面窗口会停止它启动的云端服务；已经开始的播放请在浏览器扩展内停止。启动程序、刷新网页和朗读结束后的普通翻页不会自动开始新的朗读。

**更新：**在桌面窗口点击「下载与更新」，下载新 EXE，退出旧窗口后运行新安装程序。更新保留用户配置，随后到扩展管理页点击扩展的「重新加载」，并刷新阅读页。目前使用手动更新。

若安装过程中复制、登记或启动失败，安装器会尝试恢复旧程序、快捷方式及卸载记录。同一时间只允许一份安装器工作；如果恢复未完成，按提示保留恢复目录并重新安装。

程序通过 GitHub 分发，EXE 暂未代码签名，扩展尚未上架商店，需要手动加载。发布页提供 SHA-256 校验值。只用系统语音时，也可下载扩展 ZIP，解压后直接加载，无需运行桌面程序。

浏览器语音取决于系统与浏览器，微信读书续读取决于版式和加载情况。自动化检查覆盖模拟书页与模拟合成；真实付费音质和全部书页兼容性仍需实际使用核对。[发布检查记录](RELEASE_CHECKLIST.md) 区分已验证和待验证内容。

如遇 EXE 本机连接超时，可使用源码包中的 `start-desktop.cmd`；该兼容入口需要 Python 3.10 或更新版本，首次启动会安装依赖。开发电脑仍存在 EXE 连接超时，但相同构建在干净 Windows 环境的认证连接测试已通过，具体环境原因尚未确认。

## 连接自己的 Flash 音色

需要自己的阿里云百炼 API Key 和 CosyVoice v3.5 Flash 音色。

1. 在桌面窗口的 API Key 输入框填写密钥，点击「保存并启动」。输入内容隐藏，保存后清空输入框。
2. 点击「复制本机连接码」，并保持桌面窗口运行。
3. 在浏览器的 VoiceDock 设置里填写连接码，连接服务并确认云端传输和计费说明。
4. 回到扩展，点「同步平台音色」，选一个音色试读。

使用 Flash 时，朗读文字通过本机服务发送至阿里云，合成由你的百炼账号计费。API Key 由 Windows 加密保存。扩展设置里可以切回浏览器语音或断开云端连接。卸载保留用户配置，数据保存和清理方式见 [隐私说明](PRIVACY.md)。

遇到连接或翻页问题，可先查看 [常见问题](docs/TROUBLESHOOTING.md)。桌面窗口提供「复制诊断信息」，仅包含版本与服务状态，不包含密钥、连接码、文件路径或正文。

## 从源码构建

扩展使用 Manifest V3，弹窗由 React 和 esbuild 构建。可选的 Flash 服务使用 Python，在本机接收已配对扩展的请求。

```powershell
npm ci
npm test
npm run build
python -m pip install -r bridge/requirements.txt
python -m unittest discover -s bridge -q
python -m unittest discover -s desktop -q
python tools/package-release.py
```

需要 Node.js 20 或更新版本。构建后可直接加载 `extension/`。打包脚本按明确的文件清单生成源码 ZIP、Windows 脚本包和扩展 ZIP，检查凭据与私人路径。

在装有 Edge 的 Windows 电脑上，可安装 Playwright 后运行 `python test/browser-smoke.py`，从安装包验证首次安装、连接、播放和跨页续读。浏览器测试使用模拟语音。真实账号与书页的发布验收记录见 [发布检查清单](RELEASE_CHECKLIST.md)。

## 参与和发布

[参与开发](CONTRIBUTING.md) · [安全反馈](SECURITY.md) · [商店提交准备](docs/STORE_SUBMISSION.md)

## 反馈与致谢

遇到问题可以在 [Issues](https://github.com/DDL-HUB/voicedock/issues) 说明浏览器、网页类型、朗读模式和复现步骤。提交前请移除 API Key、连接码和私人内容。

本项目基于 Nathan Watkins 的 VoiceDock，按 MIT 授权分发。原项目和依赖的版权信息见 [第三方授权](THIRD_PARTY.md)。

在 Windows 上安装 `pyinstaller==6.17.0` 后，执行 `python tools/build-desktop.py` 构建桌面程序，再执行 `python tools/package-release.py --checksums-only` 为全部下载文件生成最终校验值。输出包含 `VoiceDock.exe` 和完整运行时授权声明。Windows CI 还会实际安装、启动、覆盖更新和卸载 EXE，并检查配置保留及本机认证连接。
