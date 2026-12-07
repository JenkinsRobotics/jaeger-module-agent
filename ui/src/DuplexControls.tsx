import "./duplex-controls.css";
import { useEffect, useState } from "react";
import { api } from "./api";
import type { Settings } from "./types";

type Voice = Settings["voice"];
type Options = NonNullable<Voice["duplex"]>;
const DEFAULTS: Options = {method:"words",sustained_ms:260,neural_vad:true,
  echo_guard:true,speculative_hearing:true,aec:true,onset_ms:60,cut_after_ms:900,duck_percent:25,
  end_silence_ms:650,early_end_ms:300,early_decode_ms:100,min_speech_ms:220,start_percent:30,end_percent:30,
  loudness_milli:15,echo_match_percent:55,hearing_window_s:30,
  wake_word:false,wake_after_s:45,wake_words:"",camera:"asked",room_aware:true,
  backchannels:"yeah yes yep yup uh huh mm hmm mhm mmhmm ok okay right sure i see got it oh wow cool nice really"};
// Every number the listening loop uses: [key, label, unit, min, max, what it trades].
const KNOBS = [
  ["Answering after you stop",[
    ["end_silence_ms","Silence that ends your turn","ms",200,2000,"Lower answers sooner but may cut into a pause."],
    ["early_end_ms","…when you finished a sentence","ms",100,2000,"Used once early transcription shows a complete sentence."],
    ["hearing_window_s","Whisper window","s",2,30,"30 is the most accurate (default). 6 is about 0.25 s faster but mishears more in noise."],
    ["early_decode_ms","Silence before early transcription starts","ms",40,1000,"Lower starts hearing sooner; costs more compute."],
    ["min_speech_ms","Shortest sound that counts as a turn","ms",60,1000,"Raise to ignore clicks and coughs."]]],
  ["Interrupting while it speaks",[
    ["onset_ms","Speech needed to notice you","ms",20,400,"Also the Fast onset cut time."],
    ["sustained_ms","Speech confirmation","ms",80,1200,"Sustained: cut time. Dynamic: when the voice lowers."],
    ["cut_after_ms","Dynamic: speech before it stops","ms",300,3000,"Longer than “uh-huh”, shorter than a sentence."],
    ["duck_percent","Dynamic: volume while you talk","%",0,100,"100 never lowers; 0 goes silent."]]],
  ["Speech and echo detection",[
    ["start_percent","Speech probability to start a turn","%",5,95,"Higher ignores more noise."],
    ["end_percent","Speech probability that counts as quiet","%",5,95,"Higher ends turns sooner."],
    ["loudness_milli","Loudness threshold (neural detection off)","×0.001",1,200,"RMS level treated as speech."],
    ["echo_match_percent","Own-voice match needed to ignore sound","%",20,95,"Lower rejects more echo, and more of you."]]],
] as const;
type Status = {supported:boolean; microphone_active?:boolean; packets?:number; capture_drops?:number;
  sequence_gaps?:number; interruptions?:number};

/** One comparison surface, shared by chat and Voice settings. Changes stay live. */
export function DuplexControls({voice,disabled=false,advanced=false,onChange}: {
  voice: Voice; disabled?: boolean; advanced?: boolean; onChange:(patch:Partial<Voice>)=>Promise<void>;
}) {
  const [status,setStatus]=useState<Status>({supported:false});
  const [pending,setPending]=useState(false);
  const [error,setError]=useState("");
  useEffect(()=>{
    let active=true;
    const read=()=>api<Status>("/api/audio/duplex").then(s=>{if(active)setStatus(s);}).catch(()=>{});
    void read();const timer=setInterval(read,1500);
    return ()=>{active=false;clearInterval(timer);};
  },[]);
  if(!status.supported)return null;
  const options={...DEFAULTS,...voice.duplex};
  const save=async(patch:Partial<Voice>)=>{
    setPending(true);setError("");
    try{await onChange(patch);}catch(e){setError(String(e));}finally{setPending(false);}
  };
  const option=(patch:Partial<Options>)=>void save({duplex:{...options,...patch}});
  const blocked=disabled||pending;
  return <fieldset className="duplex-controls" disabled={blocked}>
    <legend>Continuous listening · compare interruption</legend>
    <label className="chat-toggle"><span>Allow automatic interruption</span><input type="checkbox"
      checked={voice.barge_mode!=="continue"} onChange={e=>void save({barge_mode:e.target.checked?"stop":"continue"})}/></label>
    <label>Interruption method<select value={options.method} onChange={e=>option({method:e.target.value as Options["method"]})}>
      <option value="dynamic">Dynamic · lowers voice, stops if you keep talking</option>
      <option value="onset">Fast onset · Gen5-style (60 ms)</option>
      <option value="sustained">Sustained speech · less sensitive</option>
      <option value="words">Recognized words · waits for transcription</option>
    </select></label>
    {(options.method==="sustained"||options.method==="dynamic") && <label>Speech confirmation
      <select value={options.sustained_ms} onChange={e=>option({sustained_ms:Number(e.target.value)})}>
        {Array.from(new Set([120,260,400,600,options.sustained_ms])).sort((a,b)=>a-b).map(ms=><option key={ms} value={ms}>{ms} ms</option>)}
      </select></label>}
    <small>{voice.barge_mode==="continue"?"Replies finish; your words are retained for the next turn.":
      options.method==="words"?"Stops when it recognizes your words. Slower to react, but its own voice from loudspeakers and room noise cannot cut it off. Use this without headphones.":
      options.method==="dynamic"?"Lowers its voice when it hears you. Stops after about a second of speech or a recognized request; “yeah” and “uh-huh” let it continue.":
      options.method==="onset"?"Fastest response, but brief sounds can cut it off.":"Requires a longer stretch of speech before cutting playback."}
      {" "}The microphone stays active in every method. “Stop speaking” remains available.</small>
    <label className="chat-toggle"><span>Need its name after a quiet spell</span><input type="checkbox" checked={options.wake_word}
      onChange={e=>option({wake_word:e.target.checked})}/></label>
    {options.wake_word && <>
      <label>Quiet before the name is needed again<select value={options.wake_after_s} onChange={e=>option({wake_after_s:Number(e.target.value)})}>
        {Array.from(new Set([15,30,45,90,180,600,options.wake_after_s])).sort((a,b)=>a-b).map(s=><option key={s} value={s}>{s<120?`${s} s`:`${s/60} min`}</option>)}
      </select></label>
      <label>Extra names it answers to
        <input type="text" maxLength={200} placeholder="nova omni" key={options.wake_words} defaultValue={options.wake_words}
          onBlur={e=>{if(e.target.value!==options.wake_words)option({wake_words:e.target.value});}}/></label>
      <small>Always listening. Mid-conversation you just talk; after the quiet spell start or end with “Jaeger”, “hey computer” or one of your names. Typing never needs it.</small>
    </>}
    <label className="chat-toggle"><span>Stay quiet when I talk to someone else</span><input type="checkbox" checked={options.room_aware}
      onChange={e=>option({room_aware:e.target.checked})}/></label>
    <small>Without its name, it judges whether your words were meant for it, and remembers what it overheard for when you do ask.</small>
    <label>Camera<select value={options.camera} onChange={e=>option({camera:e.target.value as Options["camera"]})}>
      <option value="asked">Looks when you ask (“what do you see?”)</option>
      <option value="always">Looks on every turn (slower)</option>
      <option value="off">Off</option>
    </select></label>
    <details><summary>Compare hearing filters</summary>
      {([['neural_vad','Neural speech detection (off: loudness only)'],['aec','Speaker echo cancellation'],
         ['echo_guard','Matching-waveform echo rejection'],['speculative_hearing','Early transcription']] as const).map(([key,label])=>
        <label className="chat-toggle" key={key}><span>{label}</span><input type="checkbox" checked={options[key]}
          onChange={e=>option({[key]:e.target.checked})}/></label>)}
      <small>Echo filters off may let the speaker’s own audio trigger input. Early transcription never executes provisional words.</small>
    </details>
    {advanced && <>
      {KNOBS.map(([group,knobs])=><div className="duplex-knobs" key={group}><strong>{group}</strong>
        {knobs.map(([key,label,unit,min,max,hint])=><label key={key} title={hint}><span>{label}<small>{hint}</small></span>
          {/* Saved when you leave the field, so a half-typed number is never applied. */}
          <input type="number" aria-label={label} key={options[key]} defaultValue={options[key]} min={min} max={max}
            onBlur={e=>{const n=Math.round(Number(e.target.value));
              if(n>=min&&n<=max&&n!==options[key])option({[key]:n});else e.target.value=String(options[key]);}}/>
          <em>{unit}</em></label>)}</div>)}
      <label>Words that let it keep talking (Dynamic)
        <textarea rows={2} maxLength={400} key={options.backchannels} defaultValue={options.backchannels}
          onBlur={e=>{if(e.target.value!==options.backchannels)option({backchannels:e.target.value});}}/></label>
      <button type="button" onClick={()=>void save({duplex:{...DEFAULTS,method:options.method}})}>Reset all to defaults</button>
    </>}
    <small role="status">{status.microphone_active?"Mic active":"Mic off"} · {status.packets??0} packets · {status.capture_drops??0} dropped · {status.sequence_gaps??0} gaps · {status.interruptions??0} stops</small>
    {error && <p role="alert">{error}</p>}
  </fieldset>;
}
