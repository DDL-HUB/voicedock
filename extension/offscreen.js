// Offscreen document: fetches audio from the local engine (Piper or Kokoro)
// and plays it.
// This runs in a real DOM context, unlike the service worker.

let currentAudio = null;
let currentResumePlay=null,currentPausePlay=null;
let currentBlobUrl = null;
let rejectCurrentPlay = null;    // C1: lets stopCurrentAudio() settle a pending playBlob() Promise
let currentDisconnectNodes = null; // stores the active chunk's disconnectNodes so stopCurrentAudio can call it
let currentGainNode = null;      // exposed so set-volume can adjust gain in real-time
let audioCtx = null;             // Web Audio API context - reused across chunks for volume boost
let playbackQueue = [];
let isPlaying = false;
let isPaused  = false; // true while audio is paused mid-queue
let playGeneration = 0; // incremented on each new speak request; stale queues self-terminate
let currentVolume = 1.0; // updated by speak-text and set-volume; used for per-chunk initial gain
let currentRate = 1.0;   // updated by speak-text and set-rate; applied live + to later chunks
let currentEngine = "piper"; // engine of the active speak-text request
let currentDocumentId='',currentRunId='',playbackTick=null;
let currentGapMs=0,currentPauseRevision=0;
const pauseWaiters=new Set();
function waitWhilePaused(live){
  if(!isPaused||!live())return Promise.resolve();
  return new Promise(resolve=>{
    const wake=()=>{if(!isPaused||!live()){pauseWaiters.delete(wake);resolve();}};
    pauseWaiters.add(wake);
  });
}
function wakePausedQueues(){for(const wake of pauseWaiters)wake();}
async function waitSentenceGap(live){
  let elapsed=0,last=Date.now();
  while(live()&&elapsed<currentGapMs){await new Promise(r=>setTimeout(r,20));const now=Date.now();if(!isPaused)elapsed+=now-last;last=now;}
}

const ENGINE_LABELS = { piper: "语音服务", kokoro: "Kokoro" };
const engineLabel = (engine) => ENGINE_LABELS[engine] || "TTS";

function sendProgress(current, total, label = "",extra={}) {
  chrome.runtime.sendMessage({
    type: "playback-progress",
    engine: currentEngine,
    current,
    total,
    percent: total > 0 ? current / total : null,
    label
    ,documentId:currentDocumentId,runId:currentRunId,paused:isPaused,pauseRevision:currentPauseRevision,...extra
  }).catch(() => {});
}

// ─── Chunk Splitter ───────────────────────────────────────────────────────────
function splitIntoChunks(text, maxLength = 350, firstMaxLength = 140, mode='sentence') {
  if(globalThis.VDReading)return VDReading.readingAudioUnits(text,5000,mode).map(unit=>unit.text);
  // C3 fix: was \S+$ (matched only the final word); [^.!?]+$ captures the full
  // trailing clause so unpunctuated text like "Hello world. No period here" keeps
  // all trailing words instead of dropping everything but "here".
  const sentences = text.match(/[^.!?]+[.!?]+|[^.!?]+$/g) || [text];

  const chunks = [];
  let current = "";

  for (const sentence of sentences) {
    // Cap the first chunk smaller so the first audio synthesizes - and starts
    // playing - sooner; later chunks use the full length for fewer requests.
    const cap = chunks.length === 0 ? firstMaxLength : maxLength;
    const candidate = current ? current + " " + sentence : sentence;
    if (candidate.length > cap) {
      if (current.trim()) chunks.push(current.trim());
      current = sentence;
    } else {
      current = candidate;
    }
  }

  if (current.trim()) chunks.push(current.trim());
  const bounded=[];
  for (let part of chunks.length>0?chunks:[text]) {
    part=part.trim();
    let cap=bounded.length===0?firstMaxLength:maxLength;
    while(part.length>cap){
      let end=part.lastIndexOf(' ',cap);
      if(end<cap*.35)end=cap;
      bounded.push(part.slice(0,end).trim());part=part.slice(end).trimStart();cap=maxLength;
    }
    if(part)bounded.push(part);
  }
  return bounded;
}

// ─── Fetch Audio from the local engine ────────────────────────────────────────
// Bound synthesis waiting, including cached recovery and intentional cancellation.
const FETCH_TIMEOUT_MS = 125_000;

// In-flight fetches so a stop (or a new speak request) can abort a prefetch
// that's still synthesizing on the server - otherwise the discarded chunk keeps
// running for up to FETCH_TIMEOUT_MS, wasting engine CPU on audio nobody hears.
const activeFetches = new Set();
function abortPendingFetches() {
  for (const c of activeFetches) { try { c.abort(); } catch (_) {} }
  activeFetches.clear();
}

async function fetchEngineAudio(text, ttsUrl, voice = "", engine = currentEngine, bridgePairingCode = '') {
  const controller = new AbortController();
  activeFetches.add(controller);
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);

  let response;
  const headers = { 'Content-Type': 'application/json' };
  try {
    if (engine === 'piper' && bridgePairingCode && ttsUrl.startsWith('http://127.0.0.1:8766/voicedock/')) {
      headers['X-VoiceDock-Pairing'] = bridgePairingCode;
    }
    if (controller.signal.aborted) throw new Error('Playback stopped');
    for(let attempt=0;attempt<40;attempt++){
    response = await fetch(ttsUrl, {
      method: "POST",
      headers,
      redirect: 'error',
      body: JSON.stringify(voice ? { text, voice } : { text }),
      signal: controller.signal
    });
    if(response.status!==429)break;
    await new Promise(resolve=>setTimeout(resolve,500));if(controller.signal.aborted)throw new Error('Playback stopped');
    }
    if (!response.ok) {
      let details='';try{details=(await response.json()).error||'';}catch(_){}
      const error=new Error(`${engineLabel(engine)} server error ${response.status}: ${details}`);error.recoverable=[502,503,504].includes(response.status);throw error;
    }
    return await response.blob();
  } catch(error){
    // Recovery reads only completed cached audio. It never silently repeats a
    // paid synthesis whose result may have been lost in transit.
    if(!controller.signal.aborted&&(error.name==='TypeError'||error.recoverable)){
      for(let retry=0;retry<2&&!controller.signal.aborted;retry++){
        await new Promise(r=>setTimeout(r,700));if(controller.signal.aborted)break;
        try{const cached=await fetch(ttsUrl.replace(/\/tts$/,'/cached-tts'),{method:'POST',headers,redirect:'error',body:JSON.stringify({text,voice}),signal:controller.signal});if(cached.status===200)return await cached.blob();}catch(_){}
      }
    }
    throw error;
  } finally {
    clearTimeout(timer); // always clear, whether fetch succeeded, failed, or aborted
    activeFetches.delete(controller);
  }

}

// ─── Play a Single Audio Blob ─────────────────────────────────────────────────
// C1: stores its own reject in rejectCurrentPlay so stopCurrentAudio() can
//     settle the Promise immediately when stop is called mid-playback.
// C5: reads MediaError from e.target.error instead of the undefined e.message.
// C6: accepts rate and applies it via audio.playbackRate.
function playBlob(blob, volume = 1.0, rate = 1.0,onStarted=()=>{},live=()=>true) {
  return new Promise((resolve, reject) => {
    stopCurrentAudio();
    let audio=null,url=null,source=null,gain=null,tick=null,settled=false,attempt=0;
    const cancel=error=>finish(error);
    const disconnect=()=>{
      try{source?.disconnect();}catch(_){}
      try{gain?.disconnect();}catch(_){}
      if(currentGainNode===gain)currentGainNode=null;
      if(currentDisconnectNodes===disconnect)currentDisconnectNodes=null;
    };
    function finish(error){
      if(settled)return;settled=true;attempt++;
      clearInterval(tick);if(playbackTick===tick)playbackTick=null;
      if(rejectCurrentPlay===cancel)rejectCurrentPlay=null;
      if(currentResumePlay===resume)currentResumePlay=null;
      if(currentPausePlay===pause)currentPausePlay=null;
      if(audio){
        audio.onended=null;audio.onerror=null;audio.onplaying=null;
        try{audio.pause();audio.removeAttribute('src');audio.load();}catch(_){}
        if(currentAudio===audio)currentAudio=null;
      }
      if(url){URL.revokeObjectURL(url);if(currentBlobUrl===url)currentBlobUrl=null;}
      disconnect();
      if(error)reject(error);else resolve();
    }
    function resume(){
      if(settled||!live())return;
      const revision=++attempt;
      try{
        Promise.resolve(audio.play()).catch(error=>{
          if(settled||revision!==attempt||!live())return;
          if(isPaused&&error.name==='AbortError')return;
          finish(error);
        });
      }catch(error){finish(error);}
    }
    function pause(){attempt++;audio?.pause();}
    rejectCurrentPlay=cancel;
    try{
      url=URL.createObjectURL(blob);currentBlobUrl=url;
      audio=new Audio(url);currentAudio=audio;
      audio.playbackRate=Math.max(0.1,Math.min(4.0,rate));
      if(!audioCtx||audioCtx.state==='closed')audioCtx=new AudioContext();
      source=audioCtx.createMediaElementSource(audio);gain=audioCtx.createGain();
      gain.gain.value=Math.max(0,volume);source.connect(gain);gain.connect(audioCtx.destination);
      currentGainNode=gain;currentDisconnectNodes=disconnect;
      currentResumePlay=resume;currentPausePlay=pause;
      Promise.resolve(audioCtx.resume()).catch(error=>{if(!settled&&live())finish(error);});
      let started=false;
      audio.onplaying=()=>{if(currentAudio===audio&&live()&&!isPaused){started=true;onStarted();}};
      tick=setInterval(()=>{if(started&&currentAudio===audio&&live())onStarted();},1000);
      playbackTick=tick;
      audio.onended=()=>finish();
      audio.onerror=event=>{
        const detail=event.target?.error;
        finish(new Error('Audio playback error: '+(detail?.message||('MediaError code '+(detail?.code??'unknown')))));
      };
      resume();
    }catch(error){finish(error);}
  });
}

// ─── Stop Current Audio ───────────────────────────────────────────────────────
// C1 fix: explicitly rejects the pending playBlob() Promise before clearing
// audio state, so await playBlob() in playQueue() always settles on stop.
function stopCurrentAudio() {
  clearInterval(playbackTick);playbackTick=null;
  if (rejectCurrentPlay) {
    const r = rejectCurrentPlay;
    rejectCurrentPlay = null;
    // V3 fix: use a sentinel property instead of string comparison so browser
    // DOMExceptions with coincidentally matching messages are never misidentified.
    const stopErr = new Error("Playback stopped");
    stopErr.isStop = true;
    r(stopErr); // settles the pending playBlob Promise
  }
  if (currentAudio) {
    currentAudio.onended=null;currentAudio.onerror=null;currentAudio.onplaying=null;
    currentAudio.pause();
    currentAudio.removeAttribute('src');currentAudio.load();
    currentAudio = null;
  }
  if (currentBlobUrl) {
    URL.revokeObjectURL(currentBlobUrl);
    currentBlobUrl = null;
  }
  // Disconnect Web Audio nodes for the chunk that was just stopped.
  // (disconnectNodes is a closure inside playBlob; we keep a module-level
  //  reference so we can call it from here even when stop fires mid-playback.)
  if (currentDisconnectNodes) {
    currentDisconnectNodes();
    currentDisconnectNodes = null;
  }
}

// ─── Stop and Clear Queue ─────────────────────────────────────────────────────
function stopAll() {
  playGeneration++;
  playbackQueue = [];
  isPlaying = false;
  isPaused  = false;
  wakePausedQueues();
  abortPendingFetches(); // cancel any prefetch still synthesizing on the server
  stopCurrentAudio();
}

// ─── Sequential Queue Player ──────────────────────────────────────────────────
// Architectural simplification: background.js now does a health-check pre-flight
// and fires speak-text as fire-and-forget, so playQueue no longer needs to call
// sendResponse. It simply plays chunks until done, stopped, or an error occurs.
// volume/rate are intentionally NOT parameters: playBlob reads the live module
// values currentVolume/currentRate (set by speak-text and updated by the overlay
// rocker) so adjustments carry across chunk boundaries. Passing them in would
// invite a refactor that silently breaks live adjustment.
async function playQueue(chunks, ttsUrl, voice, engine, generation,units=[],bridgePairingCode='') {
  isPlaying = true;
  playbackQueue = [...chunks];
  const totalChunks = chunks.length;
  let failed = false;
  sendProgress(0, totalChunks, "正在准备…",{phase:'waiting'});

  const live = () => isPlaying && playGeneration === generation;
  if(isPaused){await waitWhilePaused(live);if(!live())return;}

  // Pipeline: synthesize chunk i+1 while chunk i plays, so there's no gap
  // between chunks and the rest is fetched while audio is already going. The
  // .then(ok, err) wrapper keeps a prefetched promise from rejecting unhandled.
  const fetchChunk = (i) => fetchEngineAudio(chunks[i], ttsUrl, voice, engine, bridgePairingCode)
    .then((blob) => ({ blob }), (err) => ({ err }));
  let pending = fetchChunk(0);

  const reportError = (err) => {
    if (err && err.isStop === true) return; // intentional stop - exit silently
    if (live()) {
      console.error("TTS chunk error:", err);
      failed = true;
      chrome.runtime.sendMessage({
        type: "playback-error",
        documentId:currentDocumentId,runId:currentRunId,
        engine,
        error: (err && err.message) || `${engineLabel(engine)} playback failed.`
      }).catch(() => {});
    }
  };

  for (let i = 0; i < totalChunks && live(); i++) {
    sendProgress(i, totalChunks, `正在生成 ${i+1}/${totalChunks}`,{phase:'waiting',text:chunks[i],start:units[i]?.start??0,end:units[i]?.end??chunks[i].length});
    const { blob, err } = await pending;
    if (!live()) break;
    if (err) { reportError(err); break; }
    if (isPaused) {
      await waitWhilePaused(live);
      if (!live()) break;
    }
    // Prefetch only after pause has cleared, then overlap it with this audio.
    if (i + 1 < totalChunks) pending = fetchChunk(i + 1);

    try {
      // Read the live module values so volume/speed changes from the overlay
      // rocker carry across chunk boundaries.
      await playBlob(blob,currentVolume,currentRate,()=>sendProgress(i+1,totalChunks,`${i+1}/${totalChunks}`,
        {phase:'playing',text:chunks[i],start:units[i]?.start??0,end:units[i]?.end??chunks[i].length}),live);
      if(i+1<totalChunks)await waitSentenceGap(live);
    } catch (playErr) {
      if (playErr.isStop === true) break; // intentional stop
      reportError(playErr);
      break;
    }
  }

  // Only reset isPlaying if we're still the active generation
  if (playGeneration === generation) {
    if(failed){abortPendingFetches();stopCurrentAudio();}
    isPlaying = false;
    isPaused  = false;
    if (!failed) {
      // Notify background so it can update the popup's now-playing indicator
      chrome.runtime.sendMessage({ type: "playback-ended",documentId:currentDocumentId,runId:currentRunId }).catch(() => {});
    }
  }
}

// ─── Message Handler ──────────────────────────────────────────────────────────
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if(message.type==='get-audio-state'){
    sendResponse({isPlaying,isPaused,runId:currentRunId,documentId:currentDocumentId,pauseRevision:currentPauseRevision,
      fetching:activeFetches.size,audioContextState:audioCtx?.state||'none',
      media:currentAudio?{readyState:currentAudio.readyState,networkState:currentAudio.networkState,paused:currentAudio.paused,currentTime:currentAudio.currentTime}:null});return;
  }
  if(message.runId&&message.type!=='speak-text'&&message.runId!==currentRunId)return;
  if(message.type==='set-gap'){currentGapMs=Math.max(0,Math.min(2000,Number(message.gapMs)||0));return;}
  if (message.type === "stop-audio") {
    stopAll();
    sendResponse({ok:true});return;
  }

  if (message.type === "pause-audio") {
    if(message.pauseRevision!=null&&message.pauseRevision<currentPauseRevision)return;
    currentPauseRevision=message.pauseRevision??currentPauseRevision;
    if (isPlaying) {
      isPaused = true;                             // set regardless of whether a chunk is mid-play
      if (currentAudio && !currentAudio.paused) {
        if(currentPausePlay)currentPausePlay();else currentAudio.pause();
      }
    }
    return;
  }

  if (message.type === "resume-audio") {
    if(message.pauseRevision!=null&&message.pauseRevision<currentPauseRevision)return;
    currentPauseRevision=message.pauseRevision??currentPauseRevision;
    if (isPaused) {
      isPaused = false;
      wakePausedQueues();
      if (currentAudio && currentAudio.paused) {
        if(currentResumePlay)currentResumePlay();
      }
      // If currentAudio is null the queue is between chunks; it will check isPaused
      // before calling playBlob and resume naturally.
    }
    return;
  }

  if (message.type === "set-volume") {
    // Real-time gain adjustment from the overlay rocker
    currentVolume = Math.max(0, message.volume ?? 1.0);
    if (currentGainNode) currentGainNode.gain.value = currentVolume;
    return;
  }

  if (message.type === "set-rate") {
    // Real-time playback-speed adjustment from the overlay rocker. Applies to the
    // currently playing chunk immediately and to later chunks via currentRate.
    currentRate = Math.max(0.1, Math.min(4.0, message.rate ?? 1.0));
    if (currentAudio) currentAudio.playbackRate = currentRate;
    return;
  }

  if (message.type === "speak-text") {
    const { text, ttsUrl, engine = "piper", volume = 1.0, rate = 1.0, voice = "" } = message;
    currentDocumentId=message.documentId||'';currentRunId=message.runId||'';
    currentPauseRevision=Number(message.pauseRevision)||0;
    currentVolume = volume; // live value; playQueue reads this for each chunk
    currentGapMs=Math.max(0,Math.min(2000,Number(message.gapMs)||0));
    currentRate = rate;     // live value; playQueue reads this for each chunk

    // Stop previous playback and bump generation so stale queues self-terminate
    stopAll();
    isPaused=message.paused===true;
    const gen = playGeneration;
    currentEngine = engine;

    const mode=message.readingMode==='sentence'?'sentence':'paragraph';
    const chunks = splitIntoChunks(text,350,140,mode);
    const units=globalThis.VDReading?VDReading.readingAudioUnits(text,5000,mode):[];

    // Fire-and-forget: background.js no longer awaits a response, so respond
    // immediately and let playback run independently. This eliminates the
    // long-lived message channel that Chrome was killing mid-flight.
    playQueue(chunks, ttsUrl, voice, engine, gen,units,message.bridgePairingCode).catch((err) => {
      console.error("Queue playback error:", err);
    });

    sendResponse({ ok: true });
    return false; // synchronous response already sent - port can close immediately
  }
});
