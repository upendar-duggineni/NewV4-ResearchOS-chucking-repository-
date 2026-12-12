import React,{useState,useEffect} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';
const API=import.meta.env.VITE_API_URL||'http://localhost:8000';
let teamAuth='';
async function request(path,options){
 const r=await fetch(API+path,{...options,headers:{...options?.headers,...(teamAuth?{Authorization:teamAuth}:{})}});
 const data=await r.json();
 if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Request failed');
 return data;
}
function DocumentDashboard({kb}){
 const [files,setFiles]=useState([]),[records,setRecords]=useState([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[message,setMessage]=useState('');
 const refresh=()=>request('/documents?knowledge_base_id='+encodeURIComponent(kb)).then(setRecords);
 useEffect(()=>{if(!kb)return;let active=true;const poll=()=>request('/documents?knowledge_base_id='+encodeURIComponent(kb)).then(d=>{if(active)setRecords(d)}).catch(e=>{if(active)setError(e.message)});poll();const timer=setInterval(poll,3000);return()=>{active=false;clearInterval(timer)}},[kb]);
 async function openPdf(d){
  const tab=window.open('about:blank','_blank');
  if(!tab){setError('Allow pop-ups for ResearchOS to open PDFs in a new tab.');return;}
  tab.opener=null;
  try{const data=await request('/documents/'+encodeURIComponent(d.id)+'/file?knowledge_base_id='+encodeURIComponent(kb)+'&as_json=true');tab.location.replace(data.url)}catch(e){tab.close();setError(e.message)}
 }
 async function process(d){try{await request('/documents/'+encodeURIComponent(d.id)+'/process?knowledge_base_id='+encodeURIComponent(kb),{method:'POST'});await refresh()}catch(e){setError(e.message)}}
 async function upload(e){
  e.preventDefault();if(!files.length||busy)return;
  setBusy(true);setError('');setMessage('');
  let done=0;const failures=[];
  try{
   for(const file of files){
    try{
     if(file.size>25*1024*1024)throw Error('Maximum PDF size is 25 MB');
     const body=new FormData();body.append('file',file);body.append('knowledge_base_id',kb);
     await request('/documents/upload',{method:'POST',body});done++;
    }catch(err){failures.push(file.name+': '+err.message)}
   }
   setMessage(done+' of '+files.length+' documents stored or already present.');
   setError(failures.join(' | '));await refresh();
  }catch(err){setError(err.message)}finally{setBusy(false)}
 }
 const ready=records.filter(d=>d.processing_status==='ready').length;
 const failed=records.filter(d=>d.processing_status==='failed').length;
 const processing=records.filter(d=>['extracting','chunking','embedding'].includes(d.processing_status)).length;
 const pending=records.filter(d=>d.processing_status==='pending').length;
 const totalEmbeddings=records.reduce((sum,d)=>sum+(d.embedded_chunks||0),0);
 return <section className="ingestion-dashboard"><header><div><small>RESEARCH LIBRARY</small><h1>Document ingestion dashboard</h1></div><button disabled={busy} onClick={()=>refresh().catch(e=>setError(e.message))}>Refresh</button></header>
 <div className="conversation"><h2>Total publication overview</h2><div className="publication-overview">{[['Total publications',records.length],['Completed',ready],['Processing',processing],['Pending',pending],['Failed',failed],['Embeddings stored',totalEmbeddings]].map(([label,value])=><div className="overview-stat" key={label}><small>{label}</small><strong>{value.toLocaleString()}</strong></div>)}</div><form className="uploadpanel" onSubmit={upload}><h2>Upload research documents</h2><p>Choose PDF files to store in your research library. Maximum 25 MB per file.</p><input aria-label="Choose PDF files" type="file" accept=".pdf,application/pdf" multiple disabled={busy} onChange={e=>setFiles(Array.from(e.target.files))}/><button disabled={busy||!files.length||!kb}>{busy?'Uploading…':'Upload documents'}</button></form>
 {message&&<p role="status">{message}</p>}{error&&<p role="alert">{error}</p>}
 <h2>Uploaded documents ({records.length})</h2><p className="hint">New uploads are automatically extracted, chunked and embedded.</p>
 <div className="publication-table-wrap"><table className="publication-table"><thead><tr><th>Document name</th><th>S3 link</th><th>Chunks</th><th>Created on</th><th>Status</th></tr></thead><tbody>
 {records.map(d=><tr key={d.id}><td><strong>{d.filename}</strong><small>{d.pages} pages · {(d.size_bytes/1048576).toFixed(2)} MB</small></td><td><button type="button" onClick={()=>openPdf(d)}>Open PDF</button></td><td>{(d.total_chunks||0).toLocaleString()}{d.processing_status==='embedding'&&<small>{d.embedded_chunks||0} embedded</small>}</td><td>{new Date(d.uploaded_at).toLocaleString()}</td><td><span className={'ingestion-status status-'+d.processing_status}>{({pending:'Awaiting processing',extracting:'Extracting PDF text',chunking:'Creating research chunks',embedding:'Generating embeddings',ready:'Completed',failed:'Failed'})[d.processing_status]||d.processing_status}</span>{d.processing_status==='embedding'&&<progress max={d.total_chunks||1} value={d.embedded_chunks||0}/>}{d.error&&<small role="alert">{d.error}</small>}{['pending','failed'].includes(d.processing_status)&&<button type="button" onClick={()=>process(d)}>{d.processing_status==='failed'?'Retry processing':'Start processing'}</button>}</td></tr>)}
 {!records.length&&<tr><td colSpan={5}>No uploaded documents yet.</td></tr>}</tbody></table></div></div></section>
}
function App(){
 const [kb,setKb]=useState(''),[error,setError]=useState(''),[password,setPassword]=useState('');
 function login(e){e.preventDefault();teamAuth='Basic '+btoa('researchos:'+password);setPassword('');setError('');request('/ingestion/initialize',{method:'POST'}).then(b=>setKb(b.id)).catch(e=>setError(e.message))}
 useEffect(()=>{request('/ingestion/initialize',{method:'POST'}).then(b=>setKb(b.id)).catch(e=>setError(e.message))},[]);
 return <main className="ingestion-shell"><div className="brand">ResearchOS <small>DOCUMENT PROCESSING</small></div>{error?<form onSubmit={login}><p role="alert">{error}</p><label>Team password <input type="password" value={password} onChange={e=>setPassword(e.target.value)} required/></label><button>Connect</button></form>:kb?<DocumentDashboard kb={kb}/>:<p role="status">Connecting to research library…</p>}</main>
}
createRoot(document.getElementById('root')).render(<App/>);
