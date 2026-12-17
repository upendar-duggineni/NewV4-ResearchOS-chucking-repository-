import React,{useState,useEffect,useRef} from 'react';

const SECTIONS=[['established','Established evidence'],['emerging','Emerging / experimental evidence'],['contradictions_limitations','Contradictions and limitations']];

function Refs({nums,citations,t}){
 return <>{nums.map(n=>{const c=citations.find(x=>x.ref===n);return <a key={n} className="cite" href={'#cite-'+t+'-'+n} title={c?((c.metadata&&c.metadata.title?c.metadata.title+' — ':'')+'PMID '+c.pmid):''}>[{n}]</a>})}</>
}

function plain(r){
 const sec=Object.fromEntries(SECTIONS);let out=r.question+'\n';
 for(const [k,title] of SECTIONS){const it=(r.claims||[]).filter(c=>c.section===k);if(it.length)out+='\n'+title+'\n'+it.map(c=>'- '+c.text+' '+c.citations.map(n=>'['+n+']').join('')+(c.evidence_type?' ('+c.evidence_type+')':'')+(c.evidence||[]).map(e=>'\n    > "'+e.quote+'"').join('')).join('\n')+'\n'}
 out+='\nSources\n'+(r.citations||[]).map(c=>'['+c.ref+'] '+(c.metadata?authorsText(c.metadata.authors)+'. '+c.metadata.title+'. '+c.metadata.journal+', '+c.metadata.year+'. '+(c.metadata.doi?'DOI '+c.metadata.doi+'. ':''):'')+'PMID '+c.pmid).join('\n');return out}
function authorsText(a){if(!a||!a.length)return '';return a.length>3?a.slice(0,3).join(', ')+', et al.':a.join(', ')}
function Source({c}){
 const m=c.metadata;
 return <>
  {m?<><div className="src-title">{m.title}</div>
   <div className="src-meta">{authorsText(m.authors)}{m.authors&&m.authors.length?' · ':''}{m.journal}{m.year?', '+m.year:''}</div></>
   :<div className="src-meta">Bibliographic details unavailable</div>}
  <div className="src-ids"><a href={'https://pubmed.ncbi.nlm.nih.gov/'+c.pmid+'/'} target="_blank" rel="noreferrer">PMID {c.pmid}</a>
   {m&&m.pmcid?<> · <a href={'https://pmc.ncbi.nlm.nih.gov/articles/'+m.pmcid+'/'} target="_blank" rel="noreferrer">{m.pmcid}</a></>:null}
   {m&&m.doi?<> · DOI <a href={'https://doi.org/'+m.doi} target="_blank" rel="noreferrer">{m.doi}</a></>:null}
   <small> · {c.passages.length} passage{c.passages.length>1?'s':''} used</small></div>
 </>
}
function Result({r,t}){
 if(!r)return null;
 if(r.status==='not_a_question'||r.status==='not_relevant')return <div className="answer"><p>{r.answer}</p></div>;
 const cites=r.citations||[];
 return <div className="answer">
  <div className="meta"><span className={'badge '+(r.status==='supported'?'ok':'warn')}>{r.status==='supported'?'Evidence-grounded answer':'Insufficient verified evidence'}</span>
   <small>{r.evidence_count} passages retrieved from {(r.retrieved_pmids||[]).length} publications · {(r.claims||[]).length} verified claims · {r.dropped_claims||0} rejected</small>
   {r.usage&&<small className="usage"> · {r.usage.cached?'saved answer · 0 tokens':((r.usage.total_tokens||0).toLocaleString()+' tokens · '+r.usage.seconds+'s')}</small>}</div>
  {r.standalone_question&&r.standalone_question!==r.question&&<p className="hint">Interpreted as: {r.standalone_question}</p>}
  {r.status!=='supported'&&<p>{r.answer}</p>}
  {SECTIONS.map(([key,title])=>{const items=(r.claims||[]).filter(c=>c.section===key);if(!items.length)return null;
   return <section key={key}><h3>{title}</h3><ul className="claims">{items.map((c,i)=><li key={i}>
    {c.text} {c.evidence_type&&<span className="etype">{c.evidence_type}</span>} <Refs nums={c.citations} citations={cites} t={t}/>
    <details><summary>Supporting quotes ({(c.evidence||[]).length})</summary>{c.evidence.map((e,j)=><blockquote key={j}>{e.quote}</blockquote>)}</details></li>)}</ul></section>})}
  {cites.length>0&&<section><h3>Sources</h3><ol className="sources">{cites.map(c=><li key={c.ref} id={'cite-'+t+'-'+c.ref} value={c.ref}>
   <Source c={c}/>
   <details><summary>Passages</summary><ul className="passages">{c.passages.map((p,i)=><li key={i}><small>{p.kind.replace(/_/g,' ')}{p.section?' · '+p.section:''}{p.page_candidates?' · page ≈ '+p.page_candidates.join(', ')+' (unverified)':''}</small></li>)}</ul></details></li>)}</ol></section>}
  <div className="actions"><button onClick={()=>navigator.clipboard.writeText(plain(r))}>Copy answer</button><button onClick={()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(r,null,2)],{type:'application/json'}));a.download='answer.json';a.click()}}>Download JSON</button></div>
  <details><summary>How this was retrieved</summary><p className="hint">Search queries:</p><ul>{(r.queries||[]).map((q,i)=><li key={i}>{q}</li>)}</ul></details>
 </div>
}

export default function Ask({request}){
 const [question,setQuestion]=useState(''),[busy,setBusy]=useState(false),[turns,setTurns]=useState([]),[secs,setSecs]=useState(0);
 const endRef=useRef(null);
 useEffect(()=>{if(!busy)return;setSecs(0);const t=setInterval(()=>setSecs(s=>s+1),1000);return()=>clearInterval(t)},[busy]);
 useEffect(()=>{endRef.current?.scrollIntoView({behavior:'smooth',block:'end'})},[turns,busy]);
 async function ask(){
  const q=question.trim();if(!q||busy)return;
  // earlier answered turns give context for follow-up questions ("what about in women?")
  const history=turns.filter(t=>t.result?.status==='supported').slice(-3).map(t=>({question:t.q,answer:(t.result.claims||[]).map(c=>c.text).join(' ')}));
  setQuestion('');setBusy(true);
  const idx=turns.length;
  setTurns(ts=>[...ts,{q,result:null,error:''}]);
  try{
   const result=await request('/v4/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({question:q,history:history.length?history:null})});
   setTurns(ts=>ts.map((t,i)=>i===idx?{...t,result}:t));
  }catch(e){setTurns(ts=>ts.map((t,i)=>i===idx?{...t,error:e.message}:t))}
  finally{setBusy(false)}
 }
 return <div className="askgrid">
  <section className="chat">
   <div className="conversation">
    {!turns.length&&<div className="empty"><h2>Ask a research question</h2><p>Answers come only from the loaded publications, with verbatim quotes and PubMed links. Type your question in the box below. Earlier answers stay on screen, and follow-up questions can refer to them.</p></div>}
    {turns.map((t,i)=><div key={i} className="turn"><div className="question">{t.q}</div>
     {t.error&&<p role="alert">{t.error}</p>}
     {!t.result&&!t.error&&<p role="status">Searching publications and verifying evidence… <span className="timer">{secs}s</span></p>}
     <Result r={t.result} t={i}/></div>)}
    <div ref={endRef}/>
   </div>
   <form onSubmit={e=>{e.preventDefault();ask()}}>
    <textarea value={question} onChange={e=>setQuestion(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();ask()}}} placeholder="Ask about PAH, HFpEF, cardiac fibrosis, atrial fibrillation…  (Enter to send, Shift+Enter for a new line)" maxLength={4000}/>
    <div className="formfooter"><small>Answers are drawn only from the loaded publications.</small>
     <span>{turns.length>0&&<button type="button" className="ghost" disabled={busy} onClick={()=>setTurns([])}>Clear conversation</button>} <button disabled={busy||!question.trim()}>{busy?'Working…':'Ask'}</button></span></div>
   </form>
  </section>
 </div>
}
