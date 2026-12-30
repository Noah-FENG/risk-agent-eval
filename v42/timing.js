// Supplement the existing compatible A/B/C export without changing the vote schema.
const tag=document.createElement("select")
tag.setAttribute("aria-label","问题分类")
tag.style.cssText="font:inherit;margin:8px 0;padding:5px;max-width:100%"
for(const [key,label] of Object.entries({"":"分类（选填）",correct:"结论完整",scope:"范围或权限",evidence:"证据不足",reasoning:"推理错误",reference:"参考答案问题",ambiguous:"题意不清",other:"其他"})){
 tag.add(new Option(label,key))
}
$("note").before(tag)
const clockNote=document.createElement("small")
clockNote.textContent="　记录前台停留秒数，连续闲置超过 60 秒暂停。"
tag.after(clockNote)
let meta={},tick=performance.now(),last=tick
const originalJSON=json,originalShow=show,originalRestore=restore
function current(){return meta[items[i].key]??={seconds:0,tag:null}}
function charge(){
 const now=performance.now()
 if(!document.hidden && now-last<=60000){
  current().seconds=Math.min(86400,Math.round((current().seconds+(now-tick)/1000)*10)/10)
 }
 tick=now
}
function saveTiming(){try{localStorage.setItem(storage,json())}catch{}}
try{meta=JSON.parse(localStorage.getItem(storage)||'{}').meta||{}}catch{}
tag.value=current().tag||""
tag.onchange=()=>{current().tag=tag.value||null;saveTiming()}
json=()=>{charge();return JSON.stringify({...JSON.parse(originalJSON()),meta},null,2)}
show=j=>{charge();originalShow(j);tag.value=current().tag||"";last=performance.now()}
restore=t=>{originalRestore(t);meta=JSON.parse(t).meta||{};tag.value=current().tag||"";tick=last=performance.now()}
for(const evt of ["keydown","pointerdown","scroll"])document.addEventListener(evt,()=>{charge();last=performance.now()})
document.addEventListener("visibilitychange",()=>{tick=last=performance.now();saveTiming()})
setInterval(saveTiming,5000)
