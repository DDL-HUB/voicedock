# 商店提交准备

本页提供可复用文案和当前实现对应的数据说明，不代表已经上架或通过审核。准备日期：2026-12-01。

## 商店文案

名称：VoiceDock 网页朗读

简介：看不动了，就听吧。选中文字开始朗读，原文高亮跟随；支持自然段、逐句、调速、定时停止和可选 Flash 音色。

详细介绍：

收藏的长文、看到一半的博客、在线文档，还有舍不得放下的那一章。不想一直盯着屏幕时，让 VoiceDock 接着读。

从网页选中的位置开始，声音读到哪，原文就亮到哪。自然段模式让语气更连贯，也能切换逐句模式，调整语速、段间停顿与定时停止。需要编辑内容时，可以展开独立粘贴朗读窗口。

在支持的微信读书页面，VoiceDock 可按双页顺序朗读并自动翻页。悬浮球默认关闭，需要全屏控制时可在设置中开启。网站版式与加载情况可能影响续读。

浏览器语音无需 API Key。Windows 用户也可安装开源桌面程序，填写自己的百炼 API Key，连接 CosyVoice Flash；相关文字会发送给阿里云，费用由自己的账号承担。VoiceDock 没有开发者中转服务器、广告或遥测。

项目代码按 MIT 开源。安装与反馈：https://github.com/DDL-HUB/voicedock

## 单一用途与权限说明

单一用途：将用户主动选择或打开的网页正文转换为语音，提供原文高亮和连续阅读控制。

| 权限/范围 | 实际用途 |
| --- | --- |
| activeTab、scripting | 用户主动调用时读取选区、正文并显示高亮 |
| contextMenus | 选区右键朗读 |
| tts | 调用浏览器提供的语音 |
| storage | 保存偏好、连接码，临时保存阅读进度 |
| offscreen | 播放合成音频 |
| alarms | 定时停止 |
| weread.qq.com/web/reader/* | 在阅读页绘制前记录画布文字及位置，适配高亮和续读 |
| 127.0.0.1:8766 | 用户主动连接的本机语音服务，使用连接码认证 |

隐私政策：https://github.com/DDL-HUB/voicedock/blob/main/PRIVACY.md

数据声明应如实包含网页正文的处理与可选云端传输，不能填写为「从不访问或发送网站内容」。本机 API Key 用 Windows 加密保存，不传给扩展；本机连接码留在扩展本地。不存在远程托管执行代码，云端返回的是语音数据。

## 提交前还需完成

已准备两张 1280×800 的实际界面截图：[原文高亮与控制面板](screenshots/page-reading.png)、[扩展设置](screenshots/settings.png)。页面文字为原创示例，播放为模拟，不包含真实账号或私人内容。

- 用实际维护者身份注册并核验开发者账户，填写有效联系方式。Chrome 开发者账户需要一次性注册费；此步骤未代为付款。
- 上传本版扩展 ZIP、128px 图标，以及实际界面截图。截图必须和当前版本一致，不使用私人网页或账号。浏览器模拟演示图不能作为音质证明。
- 核对隐私政策、逐项权限理由、数据使用声明、类别和各平台当前素材尺寸要求。
- 完成真实账号试听、多台用户电脑、微信读书实际书页及可访问性验收，再提交审核。
- Windows 直接分发的 EXE 仍需确定真实签名身份并取得可用证书/签名服务。没有购买或伪造可信证书，也没有把自签名作为公开可信签名。

以上依据 [Chrome 发布流程](https://developer.chrome.com/docs/webstore/publish)、[隐私字段](https://developer.chrome.com/docs/webstore/cws-dashboard-privacy)、[商店图片要求](https://developer.chrome.com/docs/webstore/images)、[开发者注册](https://developer.chrome.com/docs/webstore/register/) 和 [Microsoft 签名选项](https://learn.microsoft.com/windows/apps/package-and-deploy/code-signing-options) 编写，实际提交时需复核。
