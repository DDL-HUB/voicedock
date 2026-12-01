# 参与开发

欢迎修复阅读适配、可访问性、界面和 Windows 兼容性问题。开始前先在 Issue 中写清楚触发条件；提交修改时说明修改前后的行为和验证方式。

## 本地验证

```powershell
npm ci
npm test
npm run build
python -m pip install -r bridge/requirements.txt
python -m unittest discover -s bridge -q
python -m unittest discover -s desktop -q
python tools/package-release.py
```

桌面测试需要 Windows。浏览器检查另外需要 Playwright 和 Edge，运行 `python test/browser-smoke.py`，它使用临时浏览器配置和模拟语音，不应调用真实付费合成。

Windows CI 还构建 EXE 并实际安装、覆盖更新和卸载。`desktop/check_installation.py` 只能在干净 GitHub Actions Windows 用户环境运行，避免碰到已有安装。

## 提交边界

- 不提交 API Key、本机连接码、DPAPI 文件、私人音色 ID、书页、音频、账号资料或真实用户路径。
- 不把系统语音称为离线语音；是否在线取决于所选浏览器和系统语音。
- 语音请求失败后不自动换号、换音色或重复付费合成。停止后不得被延迟回调重新启动。
- 修改提取、分段或分页时，保留源文偏移与原页高亮，补充能复现原问题的回归测试。
- 原项目与依赖版权声明必须保留。新增发行文件应加入明确打包清单，避免打包整个工作目录。

发布前按 [发布记录](RELEASE_CHECKLIST.md) 区分已验证与待验证内容。安全问题请按 [安全反馈](SECURITY.md) 私密提交。
