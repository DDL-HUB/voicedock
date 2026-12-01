import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const source=fs.readFileSync(new URL('../extension/offscreen.js',import.meta.url),'utf8');
const turn=()=>new Promise(resolve=>setImmediate(resolve));
async function until(condition){for(let i=0;i<80;i++){if(condition())return;await turn();}assert.fail('Media state did not settle');}

function player(t,{pendingFirst=false,rejectPlay=false,rejectResume=false,brokenContext=false,pendingPrefetch=false}={}){
 const messages=[],audios=[],urls=new Set(),nodes=new Set(),timers=new Set(),requests=[];
 let listener,serial=0;
 class Audio{
  constructor(){this.paused=true;this.playCalls=0;audios.push(this);}
  play(){
   this.playCalls++;this.paused=false;
   if(rejectPlay||(rejectResume&&this.playCalls>1))return Promise.reject(Object.assign(new Error('Playback denied'),{name:'NotAllowedError'}));
   if(pendingFirst&&this.playCalls===1)return new Promise((resolve,reject)=>{this.rejectPending=reject;});
   queueMicrotask(()=>{if(!this.paused)this.onplaying?.();});return Promise.resolve();
  }
  pause(){this.paused=true;this.rejectPending?.(Object.assign(new Error('Play interrupted by pause'),{name:'AbortError'}));this.rejectPending=null;}
  removeAttribute(){} load(){}
  finish(){if(this.finished)return;this.finished=true;this.paused=true;this.onended?.();}
 }
 function node(){const value={gain:{value:1},connect(){},disconnect(){nodes.delete(value);}};nodes.add(value);return value;}
 class AudioContext{
  constructor(){if(brokenContext)throw new Error('Audio device unavailable');this.state='running';this.destination={};}
  createMediaElementSource(){return node();}createGain(){return node();}resume(){return Promise.resolve();}
 }
 const ctx=vm.createContext({console:{error(){}},Audio,AudioContext,AbortController,
  URL:{createObjectURL(){const url='blob:sample-'+serial++;urls.add(url);return url;},revokeObjectURL(url){urls.delete(url);}},
  setTimeout(fn,ms){const id=setTimeout(()=>{timers.delete(id);fn();},ms);timers.add(id);return id;},clearTimeout(id){timers.delete(id);clearTimeout(id);},
  setInterval(fn,ms){const id=setInterval(fn,ms);timers.add(id);return id;},clearInterval(id){timers.delete(id);clearInterval(id);},
  fetch:async(url,options)=>{requests.push({url,options});if(pendingPrefetch&&requests.length===2)return new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(new Error('aborted'))));return {ok:true,status:200,blob:async()=>({audio:true})};},
  chrome:{runtime:{onMessage:{addListener(fn){listener=fn;}},sendMessage:async message=>{messages.push(message);}}}
 });
 vm.runInContext(source,ctx);
 t.after(()=>ctx.stopAll());
 return {ctx,messages,audios,urls,nodes,timers,requests,send:message=>{let reply;listener(message,{},value=>{reply=value;});return reply;}};
}

test('a rejected playback releases its blob URL and media resources immediately',async t=>{
 const h=player(t,{rejectPlay:true});
 await h.ctx.playQueue(['first'],'http://local/tts','','piper',0);
 assert.equal(h.messages.filter(m=>m.type==='playback-error').length,1);
 assert.equal(h.urls.size,0);assert.equal(h.nodes.size,0);assert.equal(h.timers.size,0);
});

test('an unavailable audio device releases partially initialized playback resources',async t=>{
 const h=player(t,{brokenContext:true});
 await h.ctx.playQueue(['first'],'http://local/tts','','piper',0);
 assert.equal(h.urls.size,0);assert.equal(h.nodes.size,0);assert.equal(h.timers.size,0);
});

test('pausing before play resolves keeps the same chunk available for resume',async t=>{
 const h=player(t,{pendingFirst:true});
 const queue=h.ctx.playQueue(['first'],'http://local/tts','','piper',0);
 await until(()=>h.audios.length===1);
 h.send({type:'pause-audio'});await turn();await turn();
 assert.equal(h.messages.filter(m=>m.type==='playback-error').length,0);
 h.send({type:'resume-audio'});await until(()=>h.audios[0].playCalls===2);
 h.audios[0].finish();await queue;
 assert.equal(h.messages.filter(m=>m.type==='playback-ended').length,1);
 assert.equal(h.urls.size,0);assert.equal(h.nodes.size,0);
});

test('a playback failure aborts the unused prefetched request',async t=>{
 const h=player(t,{rejectPlay:true,pendingPrefetch:true});
 await h.ctx.playQueue(['first','second'],'http://local/tts','','piper',0);
 assert.equal(h.requests.length,2);
 assert.equal(h.requests[1].options.signal.aborted,true);
});

test('a rejected resume reports the error and releases paused resources',async t=>{
 const h=player(t,{pendingFirst:true,rejectResume:true});
 const queue=h.ctx.playQueue(['first'],'http://local/tts','','piper',0);
 await until(()=>h.audios.length===1);h.send({type:'pause-audio'});await turn();
 h.send({type:'resume-audio'});await queue;
 assert.equal(h.messages.filter(m=>m.type==='playback-error').length,1);
 assert.equal(h.urls.size,0);assert.equal(h.nodes.size,0);assert.equal(h.timers.size,0);
});

test('an old pause control cannot override a newer resume in the same run',async t=>{
 const h=player(t);const queue=h.ctx.playQueue(['first'],'http://local/tts','','piper',0);
 await until(()=>h.audios.length===1);
 h.send({type:'pause-audio',pauseRevision:2});h.send({type:'resume-audio',pauseRevision:3});
 h.send({type:'pause-audio',pauseRevision:2});
 const state=h.send({type:'get-audio-state'});assert.equal(state.isPaused,false);assert.equal(state.pauseRevision,3);
 h.audios[0].finish();await queue;
});

test('a new queue that is already paused makes no synthesis request before resume',async t=>{
 const h=player(t);
 h.send({type:'speak-text',text:'First.',ttsUrl:'http://local/tts',runId:'initial-run',documentId:'initial-doc',paused:true,pauseRevision:5});
 await turn();await turn();
 assert.equal(h.requests.length,0);
 const state=h.send({type:'get-audio-state'});assert.equal(state.isPaused,true);assert.equal(state.pauseRevision,5);
 h.send({type:'resume-audio',runId:'initial-run',pauseRevision:6});await until(()=>h.audios.length===1);
 h.audios[0].finish();await until(()=>h.messages.some(m=>m.type==='playback-ended'));
 assert.equal(h.requests.length,1);assert.equal(h.urls.size,0);
});

test('pausing while the first synthesis finishes prevents the next prefetch',async t=>{
 const h=player(t);let release;
 h.ctx.fetch=(url,options)=>{
  h.requests.push({url,options});const result={ok:true,status:200,blob:async()=>({audio:true})};
  return h.requests.length===1?new Promise(resolve=>{release=()=>resolve(result);}):Promise.resolve(result);
 };
 const queue=h.ctx.playQueue(['first','second'],'http://local/tts','','piper',0);
 h.send({type:'pause-audio'});release();await turn();await turn();
 assert.equal(h.requests.length,1);assert.equal(h.audios.length,0);
 h.send({type:'resume-audio'});await until(()=>h.audios.length===1);h.audios[0].finish();
 await until(()=>h.audios.length===2);h.audios[1].finish();await queue;
 assert.equal(h.requests.length,2);assert.equal(h.urls.size,0);
});

test('five hundred sequential chunks keep URLs nodes and timers bounded',async t=>{
 const h=player(t);const chunks=Array.from({length:500},(_,i)=>'Paragraph '+i);
 const queue=h.ctx.playQueue(chunks,'http://local/tts','','piper',0);let done=false;queue.then(()=>done=true);
 for(let i=0;i<1200&&!done;i++){
  await turn();
  assert(h.urls.size<=1);assert(h.nodes.size<=2);assert(h.timers.size<=2);
  const audio=h.audios.at(-1);if(audio&&!audio.finished)audio.finish();
 }
 assert(done);await queue;
 assert.equal(h.audios.length,500);assert.equal(h.requests.length,500);
 assert.equal(h.urls.size,0);assert.equal(h.nodes.size,0);assert.equal(h.timers.size,0);
 assert.equal(h.messages.filter(m=>m.type==='playback-ended').length,1);
});
