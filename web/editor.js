"use strict";
const $ = id => document.getElementById(id);
const el = tag => document.createElement(tag);
const token = document.querySelector('meta[name="editor-key"]').content;
let state, key, group = null, edits = {}, commentEdits = {}, dirty = false, timer, serial = 0;
let previewBusy = false, queued = false, currentUrl, dragFrom;
const tell = msg => { $("status").textContent = msg; };
async function api(route, payload, image = false) {
  const r = await fetch(route, {method:"POST", headers:{"Content-Type":"application/json","X-Editor-Key":token},body:JSON.stringify(payload)});
  if (!r.ok) throw Error((await r.json()).error || "操作失败");
  return image ? r.blob() : r.json();
}
let localKey=null;
function isPoster() {return group===0 && state.cfg.poster.mode==="poster";}
function payload() { return {cfg:state.cfg, rev:state.rev, key, group, edits, comment_edits:commentEdits, poster:isPoster(),local:localKey}; }
function option(value,text) { return new Option(text,value); }
function songName(k) { return edits[k]?.song_title || state.meta[k]?.song_title || k; }
function effective() { return {...state.cfg.global,...state.cfg.songs[key]}; }
function scope() { return $("scope").value==="global" || !key ? state.cfg.global : (state.cfg.songs[key] ||= {}); }
function changed() { dirty=true; $("dirty").textContent="尚未保存"; schedule(); }
function schedule() {
  serial++; clearTimeout(timer);
  timer=setTimeout(preview,200);
}
async function preview() {
  if (!key && group===null) return;
  if (previewBusy) { queued=true; return; }
  previewBusy=true; queued=false;
  const n=serial;
  try {
    const blob=await api("/preview",payload(),true);
    if (n!==serial) return;
    const old=currentUrl; currentUrl=URL.createObjectURL(blob);
    $("preview").src=currentUrl; $("preview").hidden=false; $("empty").hidden=true;
    if (old) URL.revokeObjectURL(old);
  } catch(err) { if(n===serial) { $("preview").hidden=true; $("empty").hidden=false; $("empty").textContent=err.message; } }
  finally { previewBusy=false; if(queued) { queued=false; preview(); } }
}
function tracks() {
  $("tracks").replaceChildren(); $("count").textContent=state.keys.length+" 首";
  for(const k of state.keys) {
    const b=el("button"),name=el("strong"),artist=el("small");
    b.className="track"+(k===key?" active":""); name.textContent=songName(k);
    artist.textContent=edits[k]?.artist || state.meta[k].artist;
    b.append(name,artist); b.onclick=()=>{key=k;if(isPoster() && state.cfg.poster.order.includes(k)) localKey=k; else group=null;draw();}; $("tracks").append(b);
  }
}
function parameters() {
  const global=$("scope").value==="global" || !key;
  const values=global?state.cfg.global:effective();
  $("params").replaceChildren(); $("colors").replaceChildren();
  $("inherit").hidden=global;
  for(const [k,[title,,min,max,step]] of Object.entries(state.fields)) {
    const row=el("label"),name=el("span"),num=el("input"),range=el("input");
    row.className="param"; name.textContent=title;
    num.type="number"; range.type="range";
    for(const node of [num,range]) {
      Object.assign(node,{min,max,step,value:values[k]}); node.setAttribute("aria-label",title);
      node.oninput=()=>{ if(node.value==="" || !node.validity.valid) return;
        range.value=num.value=node.value; scope()[k]=Number(node.value); caption(); changed(); };
    }
    row.append(name,num,range); $("params").append(row);
  }
  for(const [k,title] of [["*", "统一改色"],...Object.entries(state.colors)]) {
    const row=el("label"),name=el("span"),picker=el("input"),auto=el("button");
    row.className="colorrow"; name.textContent=title; picker.type="color"; picker.value=values[k]?.startsWith("#")?values[k]:"#ffffff";
    auto.textContent=values[k]==="auto"?"自动 ✓":"自动";
    const set=value=>{for (const f of k==="*"?Object.keys(state.colors):[k]) scope()[f]=value; changed(); parameters();};
    picker.onchange=()=>set(picker.value); auto.onclick=()=>set("auto");
    row.append(name,picker,auto); $("colors").append(row);
  }
}
function metadata() {
  const box=$("metadata"); box.replaceChildren(); if(!key) return;
  for(const [field,title] of Object.entries({song_title:"歌名",artist:"歌手",album:"专辑",release_date:"发行时间"})) {
    const label=el("label"),input=el("input"); label.textContent=title;
    input.value=edits[key]?.[field] ?? state.meta[key][field];
    input.oninput=()=>{(edits[key] ||= {})[field]=input.value; caption(); tracks(); changed();};
    label.append(input); box.append(label);
  }
  const label=el("label"),area=el("textarea");
  label.textContent="评语"+(key in commentEdits?"（未保存）":""); area.className="comment";
  area.value=commentEdits[key] ?? state.comment_texts[key] ?? ""; area.rows=8;
  area.oninput=()=>{commentEdits[key]=area.value; label.firstChild.textContent="评语（未保存）"; changed();};
  label.append(area); box.append(label);
  const info=el("p"),row=state.meta[key];
  info.textContent=[row.source || "本地资料",state.comments[key],row.note,...(row.candidates || []).map(c=>c.artist+" · "+c.album+" · "+c.release_date),row.source_url].filter(Boolean).join(" / "); box.append(info);
}
function place(index,song) {
  const g=state.cfg.groups[group],old=g[index];
  if(song===old) return;
  if(song) for(const list of state.cfg.groups) { const i=list.indexOf(song); if(i>=0) list[i]=old; }
  g[index]=song; state.cfg.auto_fill=false; changed(); arrange();
}
function choices(select,k) {
  select.replaceChildren(option("","空位"),...state.keys.map(s=>option(s,songName(s))));
  if(k && !state.keys.includes(k)) select.add(option(k,k+"（封面缺失）"));
  select.value=k || "";
}
function arrange() {
  $("arrange").hidden=group===null || isPoster(); if($("arrange").hidden) return;
  const g=state.cfg.groups[group]; $("slots").replaceChildren();
  g.forEach((k,i)=>{
    const box=el("div"),label=el("small"),select=el("select");
    box.className="slot"; box.draggable=true; label.textContent=i===4?"5 · 中心":String(i+1);
    choices(select,k); select.setAttribute("aria-label","位置 "+(i+1)); select.onchange=()=>place(i,select.value || null);
    box.ondragstart=()=>{dragFrom=i;}; box.ondragover=e=>e.preventDefault();
    box.ondrop=e=>{e.preventDefault();if(dragFrom==null)return; [g[i],g[dragFrom]]=[g[dragFrom],g[i]]; state.cfg.auto_fill=false;changed();arrange();};
    box.ondragend=()=>{dragFrom=null;}; box.append(label,select); $("slots").append(box);
  });
  choices($("center"),g[4]); $("center").onchange=()=>place(4,$("center").value || null);
}
function caption() {
  if(isPoster()) {
    const p=state.cfg.poster;
    const [w,h]=posterSize(p);
    $("caption").textContent=localKey?songName(localKey)+" · 局部":(p.heading||"长图")+" · "+p.order.length+" 首";
    $("dimensions").textContent="整图 "+w+" × "+h+" px";return;
  }
  $("caption").textContent=group===null?(key?songName(key):"暂无歌曲"):(group===0?"九宫格（长图位）":"九宫格");
  const n=group===null?(key?effective().size:state.cfg.global.size):2788;
  $("dimensions").textContent=n+" × "+n+" px";
}
function draw() {
  document.querySelectorAll("[data-view]").forEach(b=>b.classList.toggle("active",b.dataset.view===(group===null?"single":String(group))));
  $("single").disabled=!key; $("import").disabled=state.offline;
  if(!key) $("scope").value="global";
  $("scope").options[0].disabled=!key;
  if(!key && group===null){$("preview").hidden=true;$("empty").hidden=false;$("empty").textContent="将图片放入「封面」，或从左侧导入 QQ 音乐链接。";}
  tracks(); parameters(); metadata(); arrange(); posterPanel(); caption(); schedule();
}
function control(p,k,label,input) {
  label.dataset.key=k;
  input.oninput=()=>{
    if(input.type==="number"){if(input.value==="" || !input.validity.valid)return;p[k]=Number(input.value);}
    else p[k]=input.value;
    if(k==="rows" || k==="cols"){posterSlots();layoutChoice();}
    if(dependent.includes(k))showDependent();
    if(fonts.includes(k))fontPanel();
    caption();changed();};
  label.append(input); return label;
}
function posterPanel() {
  const p=state.cfg.poster,on=isPoster();
  $("modeBox").hidden=group!==0; $("posterPanel").hidden=!on; $("squareParams").hidden=on;
  $("canvas").classList.toggle("longPreview",on); $("grids").hidden=on; $("poster").hidden=!on;
  $("mode").value=p.mode;
  if(!on) return;
  if(!p.order.includes(localKey)) localKey=null;
  $("detail").replaceChildren(option("","完整长图"),...p.order.map(k=>option(k,"局部 · "+songName(k))));
  $("detail").value=localKey || "";
  const boxes={}; document.querySelectorAll("[data-group]").forEach(b=>{b.replaceChildren();boxes[b.dataset.group]=b;});
  for(const [k,[title,,limit]] of Object.entries(state.poster_texts)) {
    const label=el("label"),input=el("input"); label.textContent=title; label.className="wide";
    Object.assign(input,{type:"text",maxLength:limit,value:p[k] || "",placeholder:k==="heading"?"例如：我的年度歌单（留空则不显示）":"可选"});
    boxes.heading.append(control(p,k,label,input));
  }
  for(const [k,[title,choices,,grp]] of Object.entries(state.poster_choices)) {
    const label=el("label"),input=el("select"); label.textContent=title;
    input.replaceChildren(...Object.entries(choices).map(([v,t])=>option(v,t))); input.value=p[k];
    boxes[grp].append(control(p,k,label,input));
  }
  for(const [k,[title,,min,max,step,grp]] of Object.entries(state.poster_fields)) {
    const label=el("label"),input=el("input"); label.textContent=title;
    Object.assign(input,{type:"number",min,max,step:k==="ratio"?"any":step,value:p[k]});
    boxes[grp].append(control(p,k,label,input));
  }
  for(const [k,[title,,grp]] of Object.entries(state.poster_colors)) {
    const label=el("label"),input=el("input"); label.textContent=title;
    Object.assign(input,{type:"color",value:p[k]});
    boxes[grp].append(control(p,k,label,input));
  }
  const label=el("label"),input=el("select"); label.textContent="歌曲数量与排列"; label.className="wide"; input.id="layoutChoice";
  input.onchange=()=>{if(!input.value)return; const [c,r]=input.value.split("x").map(Number); p.cols=c; p.rows=r; posterPanel(); caption(); changed();};
  label.append(input); boxes.page.prepend(label);
  posterSlots(); fontPanel(); layoutChoice(); showDependent();
}
// Common composite counts and every way to split them into 2-6 columns.
const COUNTS=[4,6,8,9,10,12,14,15,16,18,20,21,24,25,27,28,30,32,35,36,40];
function layoutChoice() {
  const p=state.cfg.poster,input=$("layoutChoice"); if(!input) return;
  const n=p.order.length,opts=[option("","当前："+p.cols+" 列 × "+p.rows+" 行，共 "+p.cols*p.rows+" 格（现有 "+n+" 首）")];
  for(const total of COUNTS) for(let c=2;c<=6;c++) {
    const r=total/c; if(!Number.isInteger(r) || r<2 || r>20) continue;
    opts.push(option(c+"x"+r,total+" 首 · "+c+" 列 × "+r+" 行"+(total===n?"（正好）":total<n?"（放不下）":"")));
  }
  input.replaceChildren(...opts);
  const hit=[...input.options].find(o=>o.value===p.cols+"x"+p.rows);
  input.value=hit?hit.value:"";
  for(const o of input.options) if(o.value && Number(o.value.split("x").reduce((a,b)=>a*b))<n) o.disabled=true;
}
const dependent=["page_shape","heading_pos","heading_dir"];
function showDependent() {
  const p=state.cfg.poster,side=p.heading_pos==="left" || p.heading_pos==="right";
  const field=k=>document.querySelector('[data-key="'+k+'"]');
  const show=(k,on)=>{const f=field(k); if(f) f.hidden=!on;};
  show("page_ratio",p.page_shape==="custom");
  show("heading_dir",side); show("heading_width",side);
  const ratio=field("ratio"); if(ratio){ratio.querySelector("input").disabled=p.page_shape!=="free"; ratio.title=p.page_shape==="free"?"":"已由整体比例决定";}
}
const SHAPES={"9:16":9/16,"2:3":2/3,"3:4":3/4,"4:5":4/5,"1:1":1,"a4":1/Math.SQRT2};
function posterSize(p) {
  // Mirrors poster_frame() in library.py.
  const s=p.width/2880,m=Math.round(p.margin*s),t=(p.heading||"").trim(),u=(p.subheading||"").trim();
  const side=p.heading_pos==="left" || p.heading_pos==="right";
  let band=0;
  if(t||u) {
    if(!side) band=Math.round(s*(2*p.heading_pad+(t?p.heading_size*1.2:0)+(u?p.subheading_size*1.4:0)+(t&&u?p.heading_size*.2:0)));
    else if(p.heading_width) band=Math.round(p.heading_width*s);
    else if(p.heading_dir==="vertical") band=Math.round(s*(2*p.heading_pad+(t?p.heading_size:0)+(u?p.subheading_size:0)+(t&&u?p.heading_size*.35:0)));
    else band=Math.round(p.width*.25);
  }
  const aspect=p.page_shape==="free"?null:p.page_shape==="custom"?p.page_ratio:SHAPES[p.page_shape];
  if(aspect) return [p.width,Math.round(p.width/aspect)];
  const gw=p.width-2*m-(side?band:0);
  return [p.width,2*m+(side?0:band)+Math.round(gw/p.cols/p.ratio*p.rows)];
}
const fonts=["title","credits","date","body"];
let fontKey=null;
function fontPanel() {
  const p=state.cfg.poster; p.songs ||= {};
  if(localKey) fontKey=localKey;
  if(!p.order.includes(fontKey)) fontKey=p.order[0] || null;
  $("fontSong").replaceChildren(...p.order.map(k=>option(k,songName(k)+(p.songs[k]?" · 已单独设置":""))));
  $("fontSong").value=fontKey || "";
  const box=$("fontParams"); box.replaceChildren();
  $("fontReset").hidden=!p.songs[fontKey];
  if(!fontKey) return;
  for(const k of fonts) {
    const [title,,min,max,step]=state.poster_fields[k],own=p.songs[fontKey]?.[k];
    const label=el("label"),input=el("input"); label.textContent=title+(own===undefined?"（跟随）":"");
    Object.assign(input,{type:"number",min,max,step,value:own ?? p[k]});
    input.oninput=()=>{if(!input.value || !input.validity.valid)return;
      const v=Number(input.value),own=(p.songs[fontKey] ||= {});
      if(v===p[k]) delete own[k]; else own[k]=v;
      if(!Object.keys(own).length) delete p.songs[fontKey];
      label.firstChild.textContent=title+(p.songs[fontKey]?.[k]===undefined?"（跟随）":"");
      $("fontReset").hidden=!p.songs[fontKey];
      [...$("fontSong").options].forEach(o=>o.textContent=songName(o.value)+(p.songs[o.value]?" · 已单独设置":""));
      changed();};
    label.append(input); box.append(label);
  }
}
$("fontSong").onchange=()=>{fontKey=$("fontSong").value;localKey=fontKey;key=fontKey;draw();};
$("fontReset").onclick=()=>{delete state.cfg.poster.songs[fontKey];changed();fontPanel();};
function posterSlots() {
  const p=state.cfg.poster,box=$("posterSlots");box.replaceChildren();
  box.style.gridTemplateColumns="repeat("+Math.min(p.cols,2)+",minmax(0,1fr))";
  let from=null;
  const swap=(a,b)=>{[p.order[a],p.order[b]]=[p.order[b],p.order[a]];changed();draw();};
  p.order.forEach((k,i)=>{
    const item=el("div"),select=el("select"),handle=el("span");item.className="slot";item.draggable=true;
    handle.textContent="⠿"+(i+1);handle.title="拖动交换位置";handle.setAttribute("aria-hidden","true");
    select.replaceChildren(...state.keys.map(s=>option(s,songName(s)))); select.value=k;
    select.setAttribute("aria-label","长图位置 "+(i+1));
    select.onchange=()=>{const j=p.order.indexOf(select.value);if(j>=0)swap(i,j);else{p.order[i]=select.value;changed();draw();}};
    item.ondragstart=e=>{from=i;e.dataTransfer.setData("text/plain",String(i));};
    item.ondragover=e=>e.preventDefault();item.ondrop=e=>{e.preventDefault();if(from!==null)swap(i,from);};
    const remove=el("button");remove.className="remove";remove.textContent="×";remove.title="移出长图";remove.setAttribute("aria-label","移出 "+songName(k));
    remove.onclick=()=>{p.order.splice(i,1);p.auto_add=false;changed();draw();};
    item.append(handle,select,remove);box.append(item);
  });
  const rest=state.keys.filter(k=>!p.order.includes(k));
  if(rest.length && p.order.length<p.rows*p.cols){
    const add=el("select");add.setAttribute("aria-label","加入长图");add.replaceChildren(option("","＋ 加入歌曲"),...rest.map(k=>option(k,songName(k))));
    add.onchange=()=>{if(add.value){p.order.push(add.value);changed();draw();}};box.append(add);
  }
}
$("mode").onchange=()=>{
  const p=state.cfg.poster;p.mode=$("mode").value;
  if(p.mode==="poster" && !p.order.length)p.order=state.cfg.groups[0].filter(Boolean);
  localKey=null;changed();draw();
};
$("detail").onchange=()=>{localKey=$("detail").value||null;if(localKey)key=localKey;draw();};
$("harmonize").onclick=async()=>{
  try {const n=serial,res=await api("/sort-poster",payload());if(n!==serial)return;
    state.cfg.poster.order=res.order;changed();draw();}catch(e){tell(e.message);}
};
async function load() {
  const initial=!state;
  state=await api("/state",{}); key=state.keys.includes(key)?key:state.keys[0];
  if(initial && state.cfg.poster.mode==="poster")group=0;
  edits={};commentEdits={};dirty=false;$("dirty").textContent=""; draw();
  tell(state.issues.join("\n"));
}
async function action(id) {
  // Freeze draft controls until the server acknowledges exactly this revision.
  document.querySelector(".desk").inert=true; document.querySelector("header").inert=true;
  try {
    if(id==="reload"){if(!dirty || confirm("读取磁盘配置会丢弃未保存的调整，继续吗？"))await load();return;}
    if(id==="import" && dirty){tell("请先保存当前调整，再导入链接。");return;}
    tell("处理中…");
    const res=await api("/"+id,id==="import"?{rev:state.rev,links:$("links").value}:payload());
    await load(); tell(res.message);
  }catch(err){tell(err.message);}
  finally{document.querySelector(".desk").inert=false;document.querySelector("header").inert=false;}
}
for(const id of ["save","reload","single","all","grids","import","poster"]) $(id).onclick=()=>action(id);
$("scope").onchange=parameters;
$("inherit").onclick=()=>{delete state.cfg.songs[key];changed();parameters();caption();};
document.querySelectorAll("[data-view]").forEach(b=>b.onclick=()=>{group=b.dataset.view==="single"?null:Number(b.dataset.view);draw();});
window.addEventListener("beforeunload",e=>{if(dirty){e.preventDefault();e.returnValue="";}});
$("all").before($("poster"));
load().catch(e=>tell(e.message));
