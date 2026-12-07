import React, {useEffect,useState} from "react";
const API="/api/marineguard/reporting";
const box={background:"#101c2c",color:"#e2e8f0",border:"1px solid #334155",borderRadius:12,padding:18,margin:"16px 0"};
const btn={background:"#087e9d",color:"white",border:0,borderRadius:8,padding:"10px 16px",cursor:"pointer",margin:"6px 6px 6px 0"};
const stages=["Register incident","Dispatch report","Officer acknowledgement","Initiate investigation","Assign response team","Begin response monitoring"];
async function request(path,body){
 const r=await fetch(API+path,{credentials:"same-origin",...(body!==undefined?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{})});
 if(!r.ok){const e=await r.json().catch(()=>({}));throw new Error(typeof e.detail==="string"?e.detail:`Request failed: ${r.status}`)}
 return r.json();
}
function Report({report,onUpdate}){
 const [busy,setBusy]=useState(false),[error,setError]=useState("");
 const e=report.evidence;
 async function advance(){setBusy(true);setError("");try{onUpdate(await request(`/reports/${report.id}/advance`,{}))}catch(err){setError(err.message)}finally{setBusy(false)}}
 return <div style={box}>
 <h3 style={{color:"#f1f5f9"}}>{report.id} | {report.status}</h3>
 <small style={{color:"#fbbf24"}}>Exercise mode · No external dispatch</small>
 <div style={{display:"grid",gridTemplateColumns:"repeat(auto-fit,minmax(190px,1fr))",gap:12,margin:"14px 0"}}>{[["Monitoring region",e.monitoring_region],["Nearest mapped country",e.nearest_country],["Suggested authority",e.authority],["Coordinates",`${e.latitude??"?"}, ${e.longitude??"?"}`],["Acquisition UTC",e.acquisition_time],["Estimated area (km²)",e.area_km2],["Pattern",e.pattern],["Nearest recorded vessel",e.nearest_vessel],["Responsible vessel","Not established"],["Verification",e.verification]].map(([k,v])=><div key={k}><small style={{color:"#94a3b8"}}>{k}</small><div style={{overflowWrap:"anywhere"}}>{v??"Unavailable"}</div></div>)}</div>
 <small>{e.jurisdiction}</small>
 <h4 style={{color:"#f1f5f9",marginTop:18}}>Response timeline</h4>
 {stages.map((s,i)=><div key={s} style={{padding:"7px 0",color:i<=report.stage?"#6ee7b7":"#94a3b8"}}>{i<=report.stage?"✓":"○"} {s}</div>)}
 <h4 style={{color:"#f1f5f9",marginTop:18}}>Communications log</h4>
 {report.events.map((v,i)=><div key={i} style={{...box,background:"#142437",padding:12}}><strong>{v.actor}</strong><div style={{fontSize:12,color:"#94a3b8"}}>{v.time}</div><p>{v.message}</p></div>)}
 {error&&<p role="alert" style={{color:"#fca5a5"}}>{error}</p>}
 <button style={btn} disabled={busy||report.stage>=5} onClick={advance}>{busy?"Processing...":report.stage===5?"Exercise workflow complete":`Simulate: ${stages[report.stage+1]}`}</button>
 <a style={{...btn,display:"inline-block",textDecoration:"none"}} href={`${API}/reports/${report.id}/pdf`} download>Download exercise PDF</a>
 </div>
}
export function ReportCandidate({scene,selected}){
 const [report,setReport]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 async function register(){setBusy(true);setError("");try{setReport(await request("/reports",{scene_id:scene,detection_id:selected.detection_id}))}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <div style={box}><h3 style={{color:"#f1f5f9"}}>Maritime Incident Reporting</h3><small style={{color:"#fbbf24"}}>Exercise mode</small>{!report?<><p>Register this suspected spill and prepare a simulated report for regional review.</p><button style={btn} disabled={busy||!selected?.detection_id} onClick={register}>{busy?"Preparing report...":"Report Suspected Spill"}</button></>:<Report report={report} onUpdate={setReport}/>} {error&&<p role="alert" style={{color:"#fca5a5"}}>{error}</p>}</div>
}
export default function MarineGuardReporting(){
 const [reports,setReports]=useState([]),[id,setId]=useState(""),[error,setError]=useState(""),[loading,setLoading]=useState(true);
 async function load(){setLoading(true);setError("");try{const r=await request("/reports");setReports(r);setId(old=>r.some(x=>x.id===old)?old:r[0]?.id||"")}catch(e){setError(e.message)}finally{setLoading(false)}}
 useEffect(()=>{load()},[]);
 const report=reports.find(r=>r.id===id);
 return <section style={box}><h2 style={{color:"#f1f5f9"}}>Emergency Response Centre</h2><p>Maritime incident reporting · Exercise mode</p><button style={btn} onClick={load}>Refresh reports</button>{loading&&<p>Loading reports...</p>}{error&&<p role="alert">{error}</p>}{!loading&&!reports.length&&!error&&<p>No reports yet. Select a candidate in Oil Spill Detection to register one.</p>}{reports.length>0&&<select style={{...btn,maxWidth:"100%"}} value={id} onChange={e=>setId(e.target.value)}>{reports.map(r=><option key={r.id} value={r.id}>{r.id} | {r.evidence.monitoring_region} | {r.status}</option>)}</select>}{report&&<Report key={report.id} report={report} onUpdate={r=>setReports(old=>old.map(x=>x.id===r.id?r:x))}/>}</section>
}
