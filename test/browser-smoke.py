"""Verify the Windows release archive in a fresh Edge profile with mock speech."""
import io
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bridge'))
import server

voice = {'id': 'cloud:cosyvoice-v3.5-flash-demo', 'name': 'Demo', 'model': 'cosyvoice-v3.5-flash'}
requests = []
buffer = io.BytesIO()
with wave.open(buffer, 'wb') as audio:
    audio.setnchannels(1)
    audio.setsampwidth(2)
    audio.setframerate(24000)
    audio.writeframes(b'\0\0' * 96000)


def synthesize(text, voice_id):
    requests.append((text, voice_id))
    return buffer.getvalue()


server.cloud_provider.public_voices = lambda: [voice]
server.cloud_provider.sync_voices = lambda: [voice]
server.cloud_provider.synthesize = synthesize

fixture = ('A reader opens a book and finds a little room to breathe. '
           'Some ideas are easier to follow when we can listen at our own pace. '
           'We can pause, look back at the highlighted paragraph, and begin again when we are ready.')
url = 'https://weread.qq.com/web/reader/release-smoke'
edge = Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft/Edge/Application/msedge.exe'
version = json.loads((ROOT / 'extension/manifest.json').read_text(encoding='utf-8'))['version']
archive = ROOT / 'release' / f'VoiceDock-{version}-windows.zip'
screenshots = Path(os.environ['VOICEDOCK_SCREENSHOTS']) if os.environ.get('VOICEDOCK_SCREENSHOTS') else None
if screenshots:
    screenshots.mkdir(parents=True, exist_ok=True)

with server.ThreadingHTTPServer(('127.0.0.1', server.PORT), server.Handler) as bridge:
    bridge.pairing_code = secrets.token_urlsafe(32)
    threading.Thread(target=bridge.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix='voicedock-smoke-', ignore_cleanup_errors=True) as scratch:
            installation = Path(scratch) / 'install'
            with ZipFile(archive) as package:
                package.extractall(installation)
            extension = installation / 'extension'
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch_persistent_context(
                    str(Path(scratch) / 'profile'), executable_path=str(edge),
                    headless=True, args=[
                        '--load-extension=' + str(extension),
                        '--disable-extensions-except=' + str(extension),
                        '--autoplay-policy=no-user-gesture-required',
                    ], viewport={'width':1280,'height':800}
                )
                try:
                    browser.route(url, lambda route: route.fulfill(
                        content_type='text/html; charset=utf-8',
                        body=f'''<style>
                        body{{margin:0;background:#f5f3ef;color:#292332;font-family:system-ui,'Microsoft YaHei',sans-serif}}
                        header{{margin:64px 72px 32px}}header small{{color:#786986;letter-spacing:2px}}
                        h1{{font-size:42px;margin:20px 0}}header p{{color:#746b7b;font-size:17px}}
                        article{{margin:36px 72px;max-width:680px;padding:36px;background:white;border-radius:16px}}
                        article p{{font:26px/1.95 Georgia,serif;margin:0}}footer{{margin:30px 72px;color:#786986;font-size:14px}}
                        </style><header><small>VOICEDOCK · 网页朗读</small><h1>看不动了，就听吧。</h1>
                        <p>选中文字，从这里往后读。抬眼就能找到进度。</p></header>
                        <article class="readerChapterContent"><p>{fixture}</p></article>
                        <footer>界面演示 · 原创示例文字 · 浏览器模拟播放，不代表云端音质</footer>'''
                    ))
                    worker = browser.service_workers[0] if browser.service_workers else browser.wait_for_event('serviceworker')
                    extension_id = worker.url.split('/')[2]
                    origin = 'chrome-extension://' + extension_id
                    worker.evaluate("""()=>{
                      globalThis.mockBrowserSpeech=[];
                      chrome.tts.speak=(text,options,callback)=>{
                        mockBrowserSpeech.push(text);callback?.();options.onEvent({type:'start'});
                      };
                      chrome.tts.stop=()=>{};
                    }""")
                    page = browser.new_page()
                    page.goto(url)
                    expect(page.locator('#voicedock-ball')).to_have_count(0)
                    popup = browser.new_page()
                    popup.goto(origin + '/popup.html')
                    expect(popup.get_by_text('浏览器语音', exact=True).first).to_be_visible()

                    def read():
                        started = time.perf_counter()
                        page.bring_to_front()
                        page.locator('.readerChapterContent p').evaluate("""element=>{
                          const range=document.createRange();range.selectNodeContents(element);
                          const selection=getSelection();selection.removeAllRanges();selection.addRange(range);
                          document.dispatchEvent(new Event('selectionchange'));
                        }""")
                        popup.get_by_role('button', name='从这里往后读', exact=True).evaluate('button=>button.click()')
                        try:
                            expect(page.locator('#vd-reading-highlight')).to_be_attached(timeout=15000)
                            print(f'Playback highlight ready after {time.perf_counter() - started:.2f}s; mock syntheses: {len(requests)}')
                        except AssertionError as error:
                            state = popup.evaluate('()=>chrome.runtime.sendMessage({type:"get-playback-state"})')
                            audio = popup.evaluate('()=>chrome.runtime.sendMessage({type:"get-audio-state"}).catch(()=>null)')
                            raise AssertionError({'progress':state.get('progress'),'audio':audio,'requests':requests}) from error

                    read()
                    assert worker.evaluate('()=>mockBrowserSpeech') == [fixture]
                    assert not requests, 'Fresh install must not call the cloud'
                    popup.evaluate('()=>chrome.runtime.sendMessage({type:"stop-all"})')

                    settings = browser.new_page()
                    settings.goto(origin + '/options.html')
                    ball = settings.get_by_label('显示网页朗读悬浮球')
                    expect(ball).not_to_be_checked()
                    ball.check()
                    expect(page.locator('#voicedock-ball')).to_be_visible()
                    if screenshots:
                        page.locator('#voicedock-ball').get_by_role('button', name='打开朗读控制').click()
                        read()
                        expect(page.locator('#voicedock-ball').get_by_role('button', name='暂停', exact=True)).to_be_enabled()
                        page.locator('h1').click()
                        page.screenshot(path=str(screenshots / 'page-reading.png'))
                        popup.evaluate('()=>chrome.runtime.sendMessage({type:"stop-all"})')
                        settings.screenshot(path=str(screenshots / 'settings.png'))
                    ball.uncheck()
                    expect(page.locator('#voicedock-ball')).to_have_count(0)
                    settings.get_by_label('本机连接码').fill(bridge.pairing_code)
                    settings.locator('#consent').check()
                    settings.get_by_role('button', name='连接服务', exact=True).click()
                    expect(settings.get_by_role('status')).to_contain_text('连接成功')
                    popup.reload()
                    popup.get_by_role('button', name='同步平台音色', exact=True).click()
                    popup.get_by_label('朗读音色', exact=True).select_option(voice['id'])
                    expect(popup.get_by_text('Demo · Flash', exact=True).last).to_be_visible()
                    read()
                    assert requests == [(fixture, 'cosyvoice-v3.5-flash-demo')], requests
                    popup.evaluate('()=>chrome.runtime.sendMessage({type:"keyboard-pause"}).catch(()=>{})')
                    popup.wait_for_function('async()=>Boolean((await chrome.runtime.sendMessage({type:"get-audio-state"}))?.isPaused)')
                    paused = popup.evaluate('()=>chrome.runtime.sendMessage({type:"get-audio-state"})')
                    # Terminate only this temporary extension's worker, leaving its real audio document alive.
                    cdp = browser.new_cdp_session(popup)
                    versions = {}
                    cdp.on('ServiceWorker.workerVersionUpdated', lambda event: versions.update(
                        {entry['versionId']:entry for entry in event['versions']}
                    ))
                    cdp.send('ServiceWorker.enable')
                    def restart_worker():
                        for _ in range(30):
                            running = [entry for entry in versions.values()
                                       if entry.get('scriptURL') == origin + '/background.js'
                                       and entry.get('runningStatus') == 'running']
                            if running:
                                break
                            popup.wait_for_timeout(100)
                        assert running, 'The temporary extension worker must be visible to the browser test.'
                        cdp.send('ServiceWorker.stopWorker', {'versionId':running[-1]['versionId']})
                    restart_worker()
                    popup.wait_for_function('async()=>{try{const s=await chrome.runtime.sendMessage({type:"get-playback-state"});return s.isPlaying&&s.isPaused;}catch{return false;}}')
                    assert requests == [(fixture, 'cosyvoice-v3.5-flash-demo')], 'Worker recovery must not synthesize again'
                    popup.evaluate('()=>chrome.runtime.sendMessage({type:"keyboard-pause"}).catch(()=>{})')
                    popup.wait_for_function('async()=>{const s=await chrome.runtime.sendMessage({type:"get-audio-state"});return s?.isPlaying&&!s.isPaused;}')
                    popup.evaluate('()=>chrome.runtime.sendMessage({type:"stop-all"})')
                    popup.wait_for_function('async()=>!(await chrome.runtime.sendMessage({type:"get-audio-state"}))?.isPlaying')
                    restart_worker()
                    popup.evaluate('run=>chrome.runtime.sendMessage({type:"playback-progress",runId:run.runId,documentId:run.documentId,phase:"playing",paused:false})', paused)
                    assert not popup.evaluate('async()=>(await chrome.runtime.sendMessage({type:"get-playback-state"})).isPlaying')
                    page.evaluate("""()=>{
                      const root=document.querySelector('.readerChapterContent');
                      root.querySelector('p').textContent='This sentence ends. The next thought';
                      const next=document.createElement('button');
                      next.textContent='下一页';
                      next.onclick=()=>{
                        root.querySelector('p').textContent='continues across the page.';
                        next.disabled=true;
                      };
                      root.after(next);
                    }""")
                    read()
                    for _ in range(100):
                        if requests[-1][0] == 'The next thought continues across the page.':
                            break
                        page.wait_for_timeout(100)
                    assert [text for text, _voice in requests[1:]] == [
                        'This sentence ends.', 'The next thought continues across the page.'
                    ], requests
                    expect(page.locator('#vd-reading-highlight')).to_be_attached()
                    popup.evaluate('()=>chrome.runtime.sendMessage({type:"stop-all"})')
                    settings.get_by_role('button', name='断开连接', exact=True).click()
                    expect(settings.get_by_role('status')).to_contain_text('已断开云端连接')
                    assert not settings.evaluate("async()=>Boolean((await chrome.storage.local.get('bridgePairingCode')).bridgePairingCode)")
                    print('Archive install, consent, pairing, real audio pause/resume, worker restart, stop safety, highlight and cross-page speech verified with mock synthesis.')
                finally:
                    browser.close()
    finally:
        bridge.shutdown()
