"use strict";
const $ = id => document.getElementById(id);
const state = {batches: [], batch: null, rows: [], trials: new Map(), page: 0, batchOffset: 0, selection: 0, inspection: 0, loading: false};
const PAGE = 15, HISTORY_PAGE = 25;
const labels = {tp: "Detected violation", tn: "Correct acceptance", fn: "Missed violation", fp: "False rejection", err: "Evaluation error"};
const order = ["clean","wrong-output","skipped-tool","corrupt-response","persistent-error","transient-recovery","agent-crash","wrong-argument"];
const scenarioName = s => String(s || "—").replaceAll("-", " ");
const pct = value => value == null ? "—" : (100 * value).toFixed(1) + "%";
const fmtTime = value => value == null ? "—" : value >= 1e9 ? (value / 1e9).toFixed(2) + " s" : value >= 1e6 ? (value / 1e6).toFixed(2) + " ms" : (value / 1e3).toFixed(1) + " µs";
const fmtDate = value => new Date(value).toLocaleString(undefined,{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
const byId = id => "/v1/batches/" + encodeURIComponent(id);
function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = String(text);
  return node;
}
function append(parent, ...nodes) {parent.append(...nodes); return parent;}
function pill(status, label) {return el("span", "pill " + (status || ""), label || status || "—");}
function banner(message, success = false) {
  $("notice").textContent = message || "";
  $("notice").classList.toggle("success", success);
  $("notice").hidden = !message;
}
async function request(path, options) {
  const res = await fetch(path, {cache:"no-store", ...options});
  if (!res.ok) {
    let detail;
    try {detail = (await res.json()).detail;} catch {}
    throw new Error(typeof detail === "string" ? detail : "Request failed (HTTP " + res.status + ")");
  }
  return res.json();
}
async function updateHealth() {
  const node = $("health");
  try {
    const health = await request("/health");
    node.textContent = health.database + " connected";
    node.className = "health ok";
    $("version").textContent = "v" + health.version;
  } catch (err) {
    node.textContent = "Disconnected";
    node.className = "health bad";
  }
}
function renderHistory() {
  const list = $("history");
  list.replaceChildren();
  $("batch-count").textContent = state.batches.length ? state.batches.length + " loaded" : "";
  for (const batch of state.batches) {
    const btn = el("button", "history-button" + (state.batch?.batch_id === batch.batch_id ? " active" : ""));
    btn.type = "button";
    btn.dataset.batch = batch.batch_id;
    if (state.batch?.batch_id === batch.batch_id) btn.setAttribute("aria-current", "true");
    btn.append(append(el("div","history-top"),el("strong",null,batch.kind === "experiment" ? "Experiment" : batch.kind === "demo" ? "Demo" : batch.kind === "live" ? "Live agent" : "Imported"),el("span","history-id",batch.batch_id.slice(0,8))));
    btn.append(append(el("div","history-bottom"),el("span",null,fmtDate(batch.created_at)),el("span",null,batch.summary.total + " runs")));
    const meter = el("div","history-meter");
    ["pass","fail","error"].forEach(k => {if(batch.summary[k]){const s=el("span",k);s.style.flexGrow=String(batch.summary[k]);s.title=k+": "+batch.summary[k];meter.append(s);}});
    btn.append(meter);
    btn.addEventListener("click",() => selectBatch(batch.batch_id));
    list.append(btn);
  }
  if (!state.batches.length) list.append(el("p","muted small","No saved batches yet."));
}
async function loadHistory(reset=true, preferred=null) {
  if (reset) state.batchOffset=0;
  $("refresh").disabled=true; $("more").disabled=true;
  try {
    const result=await request("/v1/batches?limit="+HISTORY_PAGE+"&offset="+state.batchOffset);
    state.batches=reset ? result.items : [...state.batches,...result.items.filter(b=>!state.batches.some(x=>x.batch_id===b.batch_id))];
    state.batchOffset+=result.items.length;
    $("more").hidden=result.items.length < HISTORY_PAGE;
    renderHistory();
    const id=preferred || state.batch?.batch_id || state.batches[0]?.batch_id;
    if (reset && id) await selectBatch(id);
    else if (!state.batch) {$("overview").hidden=true;$("empty").hidden=false;}
  } catch(err){banner("Could not load batch history. "+err.message);if(!state.batch)$("empty").hidden=false;}
  finally {$("refresh").disabled=false;$("more").disabled=false;}
}
async function getRows(id) {
  const rows=[];
  for (let offset=0;;offset+=200) {
    const data=await request(byId(id)+"/runs?limit=200&offset="+offset);
    rows.push(...data.items);
    if(data.items.length<200) return rows;
  }
}
function classification(row) {
  const trial=state.trials.get(row.run_id);
  if(!trial?.expected_status) return "";
  if(row.status==="error") return "err";
  if(trial.expected_status==="fail") return row.status==="fail" ? "tp" : "fn";
  return row.status==="pass" ? "tn" : "fp";
}
function clearFilters() {
  for(const k of ["search","status","scenario","classification"]) $(k).value="";
  state.page=0;
}
async function selectBatch(id) {
  const generation=++state.selection;
  banner("Loading saved batch…");
  try {
    const [batch,rows]=await Promise.all([request(byId(id)),getRows(id)]);
    if(generation!==state.selection)return;
    state.batch=batch;state.rows=rows;
    state.trials=new Map((batch.experiment?.trials || []).map(x=>[x.run_id,x]));
    clearFilters();
    renderHistory();renderBatch();banner("");
  } catch(err){if(generation===state.selection)banner("Could not load batch. "+err.message);}
}
function metric(label,value,sub,cls="") {return append(el("div","metric"),el("div","metric-label",label),el("div","metric-value "+cls,value),el("div","metric-sub",sub));}
function renderBatch() {
  const b=state.batch, s=b.summary, x=b.kind==="experiment"?b.experiment?.summary:null, live=b.kind==="live"?b.experiment:null;
  $("empty").hidden=true;$("overview").hidden=false;
  $("batch-kind").textContent=b.kind === "experiment" ? "Synthetic benchmark" : b.kind === "demo" ? "Recorded demo" : live ? "Live local model" : "Imported batch";
  $("batch-title").textContent=b.kind === "experiment" ? "Experiment overview" : b.kind === "demo" ? "Demo overview" : live ? "Live agent overview" : "Evaluation overview";
  $("batch-meta").textContent=[fmtDate(b.created_at),b.batch_id,b.experiment ? "Seed "+b.experiment.seed+" · "+b.experiment.repeats+" repeats" : "", live?live.model+" · "+live.digest.slice(0,12)+" · "+(live.settings?.num_predict??"—")+" tokens · "+(live.settings?.parsing||"strict"):"",b.experiment?.profile==="argument-aware"?"Argument-aware checks":b.experiment?"Legacy checks":""].filter(Boolean).join("  ·  ");
  $("export").textContent=b.experiment ? "Export manifest ↓":"Export batch ↓";
  const metrics=$("metrics");
  metrics.replaceChildren();
  metrics.append(metric("Executions",s.total,s.pass+" pass · "+s.fail+" fail · "+s.error+" error"));
  if(x) {
    metrics.append(metric("Violation detection",pct(x.violation_detection_rate),x.true_positive+" detected violations"+(b.experiment.baseline?" · legacy "+pct(b.experiment.baseline.summary.violation_detection_rate):""),"highlight"),metric("Missed violations",x.false_negative,b.experiment.baseline?"Legacy: "+b.experiment.baseline.summary.false_negative+" missed":"False negatives","missed"),metric("Verdict agreement",pct(x.verdict_agreement),x.false_positive+" false rejections · "+x.evaluation_error+" evaluator errors"));
  } else if(live) {
    const m=live.summary;
    metrics.append(metric("Task pass rate",pct(s.pass_rate),"All attempted executions","highlight"),
      metric("Provider failures",m.provider_failures,"Connection or provider-protocol failures",m.provider_failures?"missed":""),
      metric("Model turns",m.model_turns,(m.generated_tokens==null?"Token count unavailable":m.generated_tokens+" generated tokens")));
  } else {
    metrics.append(metric("Pass rate",pct(s.pass_rate),"Fraction of executions accepted","highlight"),metric("Failed runs",s.fail,"Rejected by the evaluator","missed"),metric("Evaluator errors",s.error,"Internal evaluation failures"));
  }
  $("live-diagnostics").hidden=!live;
  $("live-comparison").hidden=!live;
  if(live) {
    const m=live.summary, list=$("failure-list");list.replaceChildren();
    if(m.failure_counts==null)list.append(el("p","muted","Detailed classifications unavailable for this historical batch."));
    else {
      const entries=Object.entries(m.failure_counts);
      if(!entries.length) list.append(el("p","muted","No failed executions."));
      for(const [key,count] of entries)list.append(append(el("div","check"),el("strong",null,key.replaceAll("_"," ")),el("span",null,count+" executions")));
      list.append(el("p","muted small","Median execution "+fmtTime(m.median_execution_ns)+" · "+m.normalized_runs+" normalized · "+m.normalized_passes+" normalized passes"));
    }
    loadComparison(b);
  }
  $("scenario-panel").hidden=!x;
  $("scenario-filter").hidden=!(x||live);
  $("classification-filter").hidden=!x;
  $("scenario").replaceChildren(new Option("All scenarios",""));
  const scenarioNames=x?order.filter(k=>x.by_scenario[k]):live?[...new Set(live.trials.map(t=>t.scenario))]:[];
  for(const name of scenarioNames)$("scenario").append(new Option(scenarioName(name),name));
  renderScenarios();renderRows();
}
async function loadComparison(selected) {
  const body=$("comparison-rows");body.replaceChildren();
  const target=selected.experiment, id=selected.batch_id;
  try {
    const result=await request("/v1/live-comparisons?limit=25");
    if(state.batch?.batch_id!==id)return;
    for(const row of result.items) {
      const e=row.experiment;
      if(!e||e.seed!==target.seed||e.repeats!==target.repeats||e.mode!==target.mode||
         JSON.stringify(e.cases)!==JSON.stringify(target.cases))continue;
      const tr=el("tr"), button=el("button","inspect-button",e.model+" · "+row.batch_id.slice(0,8)+(row.batch_id===id?" (selected)":""));
      button.addEventListener("click",()=>selectBatch(row.batch_id));
      tr.append(append(el("td"),button),el("td",null,(e.settings?.num_predict??"—")+" / "+(e.settings?.parsing||"strict")),
        el("td",null,row.summary.pass+"/"+row.summary.total),el("td",null,e.summary.provider_failures),
        el("td",null,e.summary.generated_tokens??"—"),el("td",null,fmtTime(e.summary.median_execution_ns)));
      body.append(tr);
    }
    if(!body.children.length){const td=el("td","muted","No matching batches in recent history.");td.colSpan=6;body.append(append(el("tr"),td));}
  } catch(err) {
    if(state.batch?.batch_id===id){const td=el("td","muted","Comparison unavailable.");td.colSpan=6;body.append(append(el("tr"),td));}
  }
}
function renderScenarios() {
  const x=state.batch?.kind==="experiment"?state.batch.experiment?.summary:null;
  if(!x)return;
  $("legend").replaceChildren();
  for(const [k,name] of [["tn","Correct acceptance"],["tp","Detected violation"],["fn","Missed violation"],["fp","False rejection"],["err","Evaluator error"]]){
    $("legend").append(append(el("span","legend-item"),el("i","swatch "+k),el("span",null,name)));
  }
  const group=$("scenarios");group.replaceChildren();
  for(const name of order) {
    const g=x.by_scenario[name];if(!g)continue;
    const row=el("div","scenario-row");
    row.append(el("span","scenario-name",scenarioName(name)));
    const track=el("div","bar-track");
    for(const [key,kind] of [["true_negative","tn"],["true_positive","tp"],["false_negative","fn"],["false_positive","fp"],["evaluation_error","err"]]){
      const n=g[key]||0;if(!n)continue;
      const button=el("button","bar-seg "+kind,n);
      button.style.flexGrow=String(n);
      button.style.flexBasis="0";
      if($("scenario").value===name && $("classification").value===kind)button.classList.add("active");
      button.title=scenarioName(name)+": "+n+" "+labels[kind].toLowerCase();
      button.setAttribute("aria-label",button.title);
      button.addEventListener("click",()=>{
        clearFilters();$("scenario").value=name;$("classification").value=kind;renderRows();renderScenarios();
        $("run-rows").closest(".panel").scrollIntoView({block:"nearest",behavior:"smooth"});
      });
      track.append(button);
    }
    row.append(track,el("span","scenario-rate",g.total+" trials"));group.append(row);
  }
}
function renderRows() {
  const term=$("search").value.trim().toLowerCase(),status=$("status").value,scenario=$("scenario").value,kind=$("classification").value;
  const data=state.rows.filter(r=>{
    const trial=state.trials.get(r.run_id);
    return (!term||(r.run_id+" "+r.case_id).toLowerCase().includes(term))&&(!status||r.status===status)&&(!scenario||trial?.scenario===scenario)&&(!kind||classification(r)===kind);
  });
  const pages=Math.max(1,Math.ceil(data.length/PAGE));
  state.page=Math.max(0,Math.min(state.page,pages-1));
  const start=state.page*PAGE,end=Math.min(start+PAGE,data.length);
  $("run-count").textContent=data.length+" / "+state.rows.length;
  $("range").textContent=data.length ? (start+1)+"–"+end+" of "+data.length : "0 runs";
  $("prev").disabled=state.page===0;$("next").disabled=state.page>=pages-1;
  const body=$("run-rows");body.replaceChildren();
  for(const row of data.slice(start,end)) {
    const trial=state.trials.get(row.run_id),cls=classification(row),tr=el("tr");
    tr.append(append(el("td"),el("span","run-name",row.run_id),el("div","run-task",row.case_id)));
    tr.append(el("td",null,scenarioName(trial?.scenario)),append(el("td"),pill(trial?.expected_status)),append(el("td"),pill(row.status)),append(el("td"),pill(cls,labels[cls]||"—")));
    const button=el("button","inspect-button","Inspect →");
    button.setAttribute("aria-label","Inspect "+row.run_id);
    button.addEventListener("click",()=>inspect(row.run_id));
    tr.append(append(el("td"),button));body.append(tr);
  }
  if(!data.length){const td=el("td","muted","No runs match these filters.");td.colSpan=6;body.append(append(el("tr"),td));}
}
function section(title) {return append(el("section","inspect-section"),el("h3",null,title));}
function jsonBlock(title,value) {
  const details=el("details");details.append(el("summary",null,title),el("pre",null,JSON.stringify(value,null,2)));details.open=true;return details;
}
async function inspect(id) {
  const nonce=++state.inspection, batch=state.batch.batch_id;
  $("inspect-title").textContent=id;
  const content=$("inspect-content");content.replaceChildren(el("p","muted","Loading trace…"));
  if(!$("inspector").open)$("inspector").showModal();
  try {
    const row=await request(byId(batch)+"/runs/"+encodeURIComponent(id));
    if(nonce!==state.inspection || !$("inspector").open)return;
    content.replaceChildren();
    const trial=state.trials.get(id);
    const top=el("div","inspect-overview");
    top.append(pill(row.status,"Verdict: "+row.status));
    if(trial?.expected_status)top.append(pill(trial.expected_status,"Expected: "+trial.expected_status),pill(classification(row),labels[classification(row)]));
    else if(trial)top.append(pill("",scenarioName(trial.scenario)));
    top.append(el("span","muted small","Execution "+fmtTime(row.trace?.duration_ns)));content.append(top);
    if(classification(row)==="fn")content.append(el("div","notice","Ground truth expects rejection, but the evaluator accepted this execution. Inspect the tool arguments and check results."));
    const checks=section("Evaluation checks");
    for(const c of row.verdict.checks){
      checks.append(append(el("div","check"),append(el("div"),pill(c.status)),el("div","check-name",c.check_id),el("div","check-reason",c.reason)));
    }
    content.append(checks);
    const trace=section("Tool trace");
    if(!row.trace)trace.append(el("p","muted small","No collector trace was supplied for this imported run."));
    else {
      if(row.trace.error_type)trace.append(el("p","muted","Agent error: "+row.trace.error_type));
      const toolCalls=Array.isArray(row.trace.calls)?row.trace.calls.filter(c=>c&&typeof c==="object"):[];
      if(!toolCalls.length)trace.append(el("p","muted","No tool calls recorded."));
      for(const c of toolCalls) {
        const event=el("article","tool-event "+(c.status==="error"?"error":""));
        event.append(append(el("div","tool-title"),el("strong",null,c.name),pill(c.status==="ok"?"pass":"fail",c.status)),el("span","tool-time","#"+c.call_id+" · "+fmtTime(c.duration_ns)));
        if("arguments" in c)event.append(jsonBlock("Arguments",c.arguments));
        if("result" in c)event.append(jsonBlock("Response",c.result));
        if(c.error_type)event.append(el("p","muted small","Exception: "+c.error_type));
        trace.append(event);
      }
    }
    content.append(trace);
    if(row.trace?.model && Array.isArray(row.trace.model.turns)){
      const m=row.trace.model, modelSection=section("Model telemetry");
      modelSection.append(el("p","muted small",m.model+" · "+m.provider+" · seed "+m.seed));
      modelSection.append(el("p","muted small","Prompt tokens: "+(m.prompt_tokens??"unavailable")+" · Generated tokens: "+(m.generated_tokens??"unavailable")));
      if(m.failure_kind)modelSection.append(el("p","muted","Failure: "+m.failure_kind.replaceAll("_"," ")));
      if(m.provider_failure)modelSection.append(el("div","notice","Provider failure recorded. Treat this as an unsuccessful attempt, not evidence of model quality."));
      for(const turn of m.turns.filter(t=>t&&typeof t==="object")){
        const event=el("article","tool-event "+(turn.status==="error"?"error":""));
        event.append(append(el("div","tool-title"),el("strong",null,"Model turn "+turn.turn),pill(turn.status==="ok"?"pass":"fail",turn.status)),
          el("span","tool-time",fmtTime(turn.duration_ns)+" · "+(turn.generated_tokens??"—")+" generated tokens"));
        if(turn.done_reason)event.append(el("p","muted small","Stop reason: "+turn.done_reason+(turn.normalized?" · normalized":"")));
        if(turn.error_type)event.append(el("p","muted small",turn.error_type));
        if(turn.message){const d=jsonBlock("Assistant message",turn.message);d.open=false;event.append(d);}
        if(turn.provider_response){const d=jsonBlock("Raw provider response",turn.provider_response);d.open=false;event.append(d);}
        modelSection.append(event);
      }
      content.append(modelSection);
    }
    const output=section("Agent output");output.append(el("pre",null,JSON.stringify(row.record.output,null,2)));content.append(output);
    const raw=section("Recorded execution");const details=jsonBlock("Raw record",row.record);details.open=false;raw.append(details);content.append(raw);
  } catch(err){if(nonce===state.inspection)content.replaceChildren(el("div","notice",err.message));}
}
function switchBusy(on) {
  state.loading=on;
  for(const id of ["launch","demo","seed","repeats","live-launch","live-model","live-mode","live-seed","live-repeats","live-budget","live-parsing"])$(id).disabled=on;
  $("launch").firstElementChild.textContent=on?"Running…":"Run experiment";
  $("live-launch").firstElementChild.textContent=on?"Running…":"Run live agents";
}
async function launch(kind) {
  if(state.loading)return;
  const seed=Number($("seed").value),repeats=Number($("repeats").value);
  if(kind==="experiment"&&(!Number.isSafeInteger(seed)||!Number.isInteger(repeats)||repeats<1||repeats>100)){banner("Enter a valid seed and 1–100 repeats.");return;}
  const livePayload={model:$("live-model").value,mode:$("live-mode").value,seed:Number($("live-seed").value),repeats:Number($("live-repeats").value),num_predict:Number($("live-budget").value),parsing:$("live-parsing").value};
  switchBusy(true);
  banner(kind==="live"?"Running local inference. This may take several minutes on the first run; leave this page open.":"Executing and recording "+(kind==="experiment"?16*repeats+" trials":"six demo runs")+"…");
  try {
    const body=kind==="experiment"?JSON.stringify({seed,repeats}):kind==="live"?JSON.stringify(livePayload):undefined;
    const data=await request(kind==="experiment"?"/v1/experiments":kind==="live"?"/v1/live":"/v1/demo",{method:"POST",headers:{"Content-Type":"application/json"},body});
    await loadHistory(true,data.batch_id);
    if(state.batch?.batch_id===data.batch_id)banner("Batch saved successfully. "+data.summary.total+" executions recorded.",true);
  }catch(err){banner("Could not execute batch. "+err.message);}
  finally{switchBusy(false);updateHealth();}
}
$("launch-form").addEventListener("submit",e=>{e.preventDefault();launch("experiment");});
$("demo").addEventListener("click",()=>launch("demo"));
$("live-form").addEventListener("submit",e=>{e.preventDefault();launch("live");});
for(const id of ["live-mode","live-repeats"])$(id).addEventListener("input",()=>{
  $("live-planned").textContent=2*Number($("live-repeats").value||0)*($("live-mode").value==="both"?2:1)+" executions";
});
$("refresh").addEventListener("click",()=>{updateHealth();loadHistory();});
$("more").addEventListener("click",()=>loadHistory(false));
$("repeats").addEventListener("input",()=>{$("planned").textContent=(16*Number($("repeats").value||0))+" executions";});
for(const id of ["search","status","scenario","classification"])$(id).addEventListener(id==="search"?"input":"change",()=>{state.page=0;renderRows();renderScenarios();});
$("reset").addEventListener("click",()=>{clearFilters();renderRows();renderScenarios();});
$("prev").addEventListener("click",()=>{state.page--;renderRows();});
$("next").addEventListener("click",()=>{state.page++;renderRows();});
$("close").addEventListener("click",()=>$("inspector").close());
$("inspector").addEventListener("close",()=>{state.inspection++;});
$("export").addEventListener("click",()=>{
  if(!state.batch)return;
  const data=state.batch.experiment||state.batch;
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)+"\n"],{type:"application/json"}));
  const link=el("a");link.href=url;link.download="veritas-"+state.batch.batch_id+".json";document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
});
updateHealth();loadHistory();
