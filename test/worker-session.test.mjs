import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {randomUUID} from 'node:crypto';
import * as shared from '../extension/src/shared.js';

const source=fs.readFileSync(new URL('../extension/background.js',import.meta.url),'utf8')
 .replace(/import\s*\{[\s\S]*?\}\s*from "\.\/src\/shared\.js";/,'')
 .replace("import './reading.js';",'');
const reading=fs.readFileSync(new URL('../extension/reading.js',import.meta.url),'utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
async function flush(){for(let i=0;i<8;i++)await tick();}

function worker(t,saved={},hooks={}){
 const listeners={},messages=[],timers=new Set();
 const local={profiles:[{id:'voice',name:'Test voice',engine:'piper',voice:'flash-default'}],activeId:'voice',fallback:false};
 const event=name=>({addListener(fn){(listeners[name]||=[]).push(fn);}});
 const get=(store,keys)=>Object.fromEntries([].concat(keys).filter(key=>key in store).map(key=>[key,structuredClone(store[key])]));
 const chrome={
  runtime:{lastError:null,onInstalled:event('installed'),onStartup:event('startup'),onMessage:event('message'),getURL:path=>'chrome-extension://fixture/'+path,
   getContexts:async()=>[{}],sendMessage:async message=>{messages.push(message);return hooks.offscreen?.(message)||{ok:true};}},
  storage:{onChanged:event('storage'),local:{get:async keys=>get(local,keys),set:async data=>Object.assign(local,structuredClone(data)),remove:async()=>{}},
   session:{get:async keys=>hooks.restore?hooks.restore(keys,get(saved,keys)):get(saved,keys),
    set:async data=>{if(hooks.write)await hooks.write(data);Object.assign(saved,structuredClone(data));}}},
  contextMenus:{onClicked:event('context-menu'),update:async()=>{},removeAll:async()=>{},create(){}},
  commands:{onCommand:event('command')},tts:{stop(){},pause(){},resume(){},speak(){}},
  tabs:{query:(_query,callback)=>callback?.([]),sendMessage:async(_id,message)=>message.type.startsWith('get-reading-context')&&hooks.readingContext?hooks.readingContext():{ok:true}},
  offscreen:{createDocument:async()=>{}},alarms:{onAlarm:event('alarm'),create:async()=>{},clear:async()=>{}}
 };
 const context=vm.createContext({...shared,chrome,structuredClone,AbortController,crypto:{randomUUID},console:{error(){},warn(){},log(){}},
  bridgeHeaders:hooks.headers|| (async()=>({})),fetch:async()=>({ok:true,json:async()=>({status:'ok'})}),
  setTimeout(fn,ms){const id=setTimeout(fn,ms);timers.add(id);return id;},clearTimeout(id){timers.delete(id);clearTimeout(id);},
 });
 vm.runInContext(reading,context);vm.runInContext(source,context);
 t.after(()=>{for(const timer of timers)clearTimeout(timer);});
 const send=(message,sender={})=>new Promise(resolve=>{if(listeners.message[0](message,sender,resolve)!==true)resolve();});
 return {context,send,messages,saved};
}
const start=async h=>{await h.send({type:'read-document',text:'A complete example paragraph.'});await flush();return h.messages.findLast(m=>m.type==='speak-text');};
const progress=run=>({type:'playback-progress',engine:'piper',documentId:run.documentId,runId:run.runId,current:1,total:2,phase:'playing',start:0,end:5,label:'1/2'});

test('a worker restart cannot revive a stopped run from delayed progress',async t=>{
 const saved={},first=worker(t,saved),run=await start(first);
 await first.send({type:'stop-all'});await flush();
 const restarted=worker(t,saved);await flush();
 await restarted.send(progress(run));await flush();
 assert.equal((await restarted.send({type:'get-playback-state'})).isPlaying,false);
 assert.equal(restarted.messages.filter(m=>m.type==='speak-text').length,0);
});

test('a still-authorized offscreen run can reattach after a worker restart without new synthesis',async t=>{
 const saved={},first=worker(t,saved),run=await start(first);
 const restarted=worker(t,saved);await flush();
 await restarted.send({...progress(run),paused:true});await flush();
 const state=await restarted.send({type:'get-playback-state'});
 assert.equal(state.isPlaying,true);assert.equal(state.isPaused,true);assert.equal(state.engine,'piper');
 assert.equal(restarted.messages.filter(m=>m.type==='speak-text').length,0);
});

test('natural completion remains ended when an old progress event arrives after restart',async t=>{
 const saved={},first=worker(t,saved),run=await start(first);
 await first.send({type:'playback-ended',documentId:run.documentId,runId:run.runId});await flush();
 const restarted=worker(t,saved);await flush();await restarted.send(progress(run));await flush();
 assert.equal((await restarted.send({type:'get-playback-state'})).isPlaying,false);
});

test('an already-paused offscreen run is recovered by querying its state without speaking',async t=>{
 const saved={},first=worker(t,saved),run=await start(first);
 const restarted=worker(t,saved,{offscreen:message=>message.type==='get-audio-state'?{isPlaying:true,isPaused:true,runId:run.runId,documentId:run.documentId}:null});
 await flush();const state=await restarted.send({type:'get-playback-state'});
 assert.equal(state.isPlaying,true);assert.equal(state.isPaused,true);
 assert.equal(restarted.messages.filter(m=>m.type==='speak-text').length,0);
});

test('stop during restoration wins over the saved active run',async t=>{
 const saved={},first=worker(t,saved),run=await start(first);
 let restore;
 const restarted=worker(t,saved,{restore:(_keys,snapshot)=>new Promise(resolve=>{restore=()=>resolve(snapshot);})});
 const stopping=restarted.send({type:'stop-all'});assert(restore);restore();await stopping;await flush();
 await restarted.send(progress(run));await flush();
 assert.equal((await restarted.send({type:'get-playback-state'})).isPlaying,false);
});

test('stop during a pending session write prevents the delayed synthesis dispatch',async t=>{
 let release,hold=true;
 const h=worker(t,{}, {write:()=>hold?new Promise(resolve=>{release=()=>{hold=false;resolve();};}):Promise.resolve()});
 await flush();const reading=h.send({type:'read-document',text:'Do not synthesize after stop.'});
 for(let i=0;i<20&&!release;i++)await tick();assert(release);
 const stopping=h.send({type:'stop-all'});release();await reading;await stopping;await flush();
 assert.equal(h.messages.filter(m=>m.type==='speak-text').length,0);
 assert.equal((await h.send({type:'get-playback-state'})).isPlaying,false);
});

test('a failed session write cannot dispatch an untracked synthesis request',async t=>{
 const h=worker(t,{}, {write:async()=>{throw new Error('Session storage unavailable');}});
 const reply=await h.send({type:'read-document',text:'Must remain silent.'});await flush();
 assert.equal(reply.ok,false);
 assert.equal(h.messages.filter(m=>m.type==='speak-text').length,0);
});

test('other websites receive controls without pasted reading text or document identity',async t=>{
 const h=worker(t),run=await start(h);
 await h.send({...progress(run),text:'Private example paragraph.'});await flush();
 const reader=await h.send({type:'get-playback-state'});
 assert.equal(reader.progress.text,'Private example paragraph.');
 const extension=await h.send({type:'get-playback-state'},{tab:{id:91},url:'chrome-extension://fixture/reader.html'});
 assert.equal(extension.progress.text,'Private example paragraph.');
 const other=await h.send({type:'get-playback-state'},{tab:{id:90},url:'https://different.example/article'});
 assert.equal(other.isPlaying,true);
 assert.equal(other.progress.text,'');assert.equal(other.documentId,'');assert.equal(other.pageFollow,null);
});

test('the source page receives highlight offsets without duplicating paragraph text or held page tails',async t=>{
 const h=worker(t,{}, {readingContext:()=>({id:'source-page',text:'Complete. Unread words',scope:'weread-body',kind:'page',followPage:true,canAutoTurn:true,pageKey:'one'})});
 const sender={tab:{id:70,url:'https://weread.qq.com/web/reader/example'},url:'https://weread.qq.com/web/reader/example'};
 await h.send({type:'ball-read-selection'},sender);await flush();
 const run=h.messages.findLast(m=>m.type==='speak-text');
 await h.send({...progress(run),text:'Complete.'});await flush();
 const state=await h.send({type:'get-playback-state'},sender);
 assert.equal(state.progress.start,0);assert.equal(state.progress.end,5);assert.equal(state.documentId,'source-page');
 assert.equal(state.progress.text,'');assert.equal(state.pageFollow.documentId,'source-page');
 assert.equal(state.pageFollow.pendingTail,undefined);
});

test('pause and live rate changes during initialization travel with the first speak request',async t=>{
 let calls=0,release;
 const h=worker(t,{}, {headers:()=>++calls===2?new Promise(resolve=>{release=()=>resolve({});}):Promise.resolve({})});
 const reading=h.send({type:'read-document',text:'Wait for explicit resume.'});
 for(let i=0;i<30&&!release;i++)await tick();assert(release);
 assert.equal((await h.send({type:'get-playback-state'})).isPlaying,true);
 await h.send({type:'keyboard-pause'});await h.send({type:'set-live-rate',rate:1.6});await flush();
 release();await reading;await flush();
 const speak=h.messages.findLast(message=>message.type==='speak-text');
 assert.equal(speak.paused,true);assert(speak.pauseRevision>0);assert.equal(speak.rate,1.6);
 assert.equal(h.messages.filter(message=>message.type==='pause-audio').length,0);
});

test('a status poll during session initialization cannot revoke the pending reading',async t=>{
 let release,hold=true;
 const h=worker(t,{}, {write:data=>data.playbackLease&&hold?new Promise(resolve=>{release=()=>{hold=false;resolve();};}):Promise.resolve()});
 const reading=h.send({type:'read-document',text:'Keep the pending reading authorized.'});
 for(let i=0;i<30&&!release;i++)await tick();assert(release);
 await h.send({type:'get-playback-state'});
 release();const reply=await reading;await flush();
 const speak=h.messages.findLast(message=>message.type==='speak-text');
 assert.equal(reply.ok,true);assert(speak.runId);
 assert.equal(h.saved.playbackLease?.runId,speak.runId);
});

test('a fallback state write failure invalidates the pending playback lease',async t=>{
 const h=worker(t,{}, {write:async data=>{if(data.playbackLease?.engine==='browser')throw new Error('Storage unavailable');}});
 await h.context.chrome.storage.local.set({fallback:true});h.context.fetch=async()=>({ok:false});
 const reply=await h.send({type:'test-voice',text:'No untracked fallback.',settings:{engine:'kokoro',voice:'af_heart'}});await flush();
 assert.equal(reply.ok,false);assert.equal(h.saved.playbackLease,null);
 assert.equal(h.messages.filter(message=>message.type==='speak-text').length,0);
});
