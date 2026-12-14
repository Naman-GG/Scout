const $ = selector => document.querySelector(selector);
const all = selector => document.querySelectorAll(selector);
const paths = {
  plus:'M12 5v14M5 12h14', down:'m6 9 6 6 6-6', close:'m6 6 12 12M6 18 18 6',
  pin:'M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0ZM15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  calendar:'M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M7 3v4m10-4v4M3 10h18',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4',
  bag:'M4 7h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V9q0-2 2-2M8 7V5q0-2 2-2h4q2 0 2 2v2M2 12q10 5 20 0M12 13v3',
  building:'M3 21h18M5 21V4h10v17M15 10h5v11M8 8h1m2 0h1m-4 4h1m2 0h1m-4 4h1m2 0h1',
  money:'M2 5h20v14H2zM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0M5 12h.1M19 12h.1',
  trend:'M3 17l7-7 4 4 7-8M14 6h7v7', right:'m9 6 6 6-6 6'
};
function icon(name) {
  return '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[name]+'"/></svg>';
}
all('[data-icon]').forEach(i=>i.innerHTML=icon(i.dataset.icon));

// Draw contour lines in the banner at the actual aspect ratio.
function landscape() {
  const w=$('#terrain').clientWidth, h=$('#terrain').clientHeight;
  if (!w) return;
  const x=w*.665, y=h*.55;
  let art='<svg viewBox="0 0 '+w+' '+h+'" aria-hidden="true">';
  for (let j=0;j<3;j++) {
    for (let i=0;i<38;i++) {
      let d='';
      for(let p=0;p<=102;p++) {
        const u=p/100;
        const v=.55+j*.19+.12*Math.sin(10*u+j*1.7+i*.025)+.065*Math.cos(18*u-j*.65+i*.05)-.23*u+i*.016;
        d+=(p?'L':'M')+(u*w).toFixed(1)+' '+(v*h).toFixed(1);
      }
      art+='<path d="'+d+(i?'':'V'+h+'H0Z')+'" stroke="'+['#8bcac0','#60b2a5','#309989'][j]+'" stroke-opacity=".68" stroke-width=".8" fill="'+(i?'none':['#d1ede7','#bce5dc','#99d7ca'][j])+'"/>';
    }
  }
  art+='<g transform="translate('+x+' '+y+')"><ellipse rx="28" ry="9" fill="#e9fffa" stroke="#4fb6a8"/><ellipse rx="14" ry="4" fill="#63beae"/><path d="M0 0C-4-6-20-21-20-34a20 20 0 1 1 40 0C20-21 4-6 0 0" fill="#00786d" stroke="#fff" stroke-width="2.5"/><circle cy="-34" r="7" fill="white"/></g></svg>';
  $('#terrain').innerHTML=art;
}
new ResizeObserver(landscape).observe($('#terrain'));

let report;
const esc = value => String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const format = value => value.toLocaleString('en-US',{maximumFractionDigits:2});
const money = (value,currency) => currency==='INR' && value>=100000
  ? '₹'+format(value/100000)+'L'
  : value.toLocaleString('en-US',{style:'currency',currency,maximumFractionDigits:0});
function label(name) {
  const names={relevant_postings:'Relevant postings',distinct_employers:'Distinct employers',disclosure:'Pay disclosure',median:'Median salary',p25:'25th percentile',p75:'75th percentile'};
  if(name.startsWith('posted_within_')) return 'Posted in '+name.slice(14,-1)+' days';
  return Object.hasOwn(names,name)?names[name]:name.replace(/^employer:/,'');
}
function display(item) {
  if(item.unit.endsWith('/year')) return money(item.value,item.unit.split('/')[0]);
  return format(item.value)+(item.unit==='percent'?'%':'');
}
function showTab(tab) {
  all('[data-tab]').forEach(button=>{
    const active=button.dataset.tab===tab;
    button.setAttribute('aria-pressed',active);
    $('#'+button.dataset.tab).hidden=!active;
  });
}
function usageTable(usage) {
  if(!usage?.totals?.calls)return '';
  const rows=Object.entries(usage.nodes).sort((a,b)=>b[1].total-a[1].total);
  const row=([name,v])=>'<tr><th scope="row">'+esc(name)+'</th>'+
    [v.calls,v.input,v.output,v.total,v.limited].map(n=>'<td>'+format(n)+'</td>').join('')+'</tr>';
  const t=usage.totals;
  return '<h3>Groq usage for this run</h3><div class="usage"><table aria-label="Groq tokens by graph node">'+
    '<thead><tr><th>Node</th><th>Calls</th><th>Input</th><th>Output</th><th>Tokens</th><th>429s</th></tr></thead>'+
    '<tbody>'+rows.map(row).join('')+'</tbody><tfoot>'+row(['Total',t])+'</tfoot></table></div>'+
    '<p>Calls include retries. Tokens include only usage reported by Groq. 429s are rate-limited responses.'+
    (t.missing?' Missing usage for '+t.missing+' successful responses.':'')+
    (t.errors?' Other HTTP errors: '+t.errors+'.':'')+'</p>';
}
function render(data, sample) {
  if(!data?.brief?.run_notes || !Array.isArray(data.brief.insights) || !data.brief.recommendations){
    throw Error('Scout returned an incomplete brief. Please retry the search.');
  }
  report=data;
  const b=data.brief, n=b.run_notes, rec=b.recommendations, insights=b.insights;
  const find=name=>insights.find(i=>i.metric===name);
  const median=find('median'), employers=find('distinct_employers');
  $('#role').textContent=b.role;
  $('#city').textContent=b.location;
  $('#days').textContent=n.lookback_days+'-day window';
  all('[data-sample]').forEach(button=>button.setAttribute('aria-pressed',button.dataset.sample===sample));
  $('#sample').hidden=!sample;
  $('#sample').textContent=sample==='texas'?'Sample · Clarified to Austin':'Sample';
  $('main').hidden=false;
  const metrics=[
    ['bag','Job postings',n.postings_analysed,n.confirmed_postings+' confirmed '+(n.confirmed_postings===1?'match':'matches'),find('relevant_postings')],
    ['building','Hiring employers',employers?.value??0,(find('posted_within_7d')?.value??0)+' ads in last 7 days',employers],
    ['money','Median salary',median?display(median):'Unavailable',median?'Annual · '+median.supporting_count+' pay observations':'No comparable pay',median],
    ['trend','Hiring outlook',b.hiring_outlook.rating,'View reasoning',null]
  ];
  const colors=[['#e3edff','#3055a5'],['#fdebdc','#a34f21'],['#eee9ff','#6554ad'],['#ffe6e8','#bc303f'],['#e5f4ee','#17735c']];
  function panel(title,items,skill) {
    const peak=Math.max(...items.map(i=>i.value),1);
    return '<section class="panel"><div class="pair"><h2>'+title+'</h2><small>Postings</small></div>'+
      '<p class="caption">'+(skill?'Ads mentioning each skill, counted once per ad.':'Matching ads per employer in this sample.')+'</p>'+
      (items.map((i,j)=>{
        const name=esc(label(i.metric)),color=colors[j%5];
        const content=skill?'<span class="skill">'+name+'</span><span class="track"><span style="width:'+i.value*100/peak+'%"></span></span>':
          '<span class="logo" style="background:'+color[0]+';color:'+color[1]+'">'+esc(label(i.metric)[0])+'</span><span class="company">'+name+'</span>';
        return '<button class="line" data-source="'+insights.indexOf(i)+'">'+content+'<strong>'+i.value+'</strong></button>';
      }).join('')||'<p>Insufficient evidence in this sample.</p>')+'</section>';
  }
  const band=rec.salary_band;
  $('#overview').innerHTML='<div class="metrics">'+metrics.map(([ico,title,value,caption,item],j)=>
    '<button class="metric" data-source="'+(j===3?'outlook':item?insights.indexOf(item):'notes')+'"><span class="metric-label"><i>'+icon(ico)+'</i>'+title+'</span><span class="stat">'+esc(value)+'</span><span class="caption">'+esc(caption)+(j===3?'<i>'+icon('right')+'</i>':'')+'</span></button>'
  ).join('')+'</div><div class="grid">'+panel('Most requested skills',insights.filter(i=>i.dimension==='skills'),true)+panel('Top hiring employers',insights.filter(i=>i.metric.startsWith('employer:')),false)+'</div>'+
  '<section class="recs"><h2>Hiring recommendations</h2><p>Suggested title — <b>'+esc(rec.job_title)+'</b></p><p>Annual salary band — <b>'+
  (band?money(band.low,band.currency)+' – '+money(band.high,band.currency)+'</b> based on '+band.comparable_postings+' comparable postings':'Insufficient pay data</b>')+'</p><p>Lead skills — '+esc(rec.top_skills.join(', ')||'Insufficient evidence')+'</p><p>'+esc(b.hiring_outlook.reason)+'</p>'+
  (n.warnings.length?'<button data-source="notes">Review '+n.warnings.length+' sample limitations <i>'+icon('right')+'</i></button>':'')+'</section>';
  $('#evidence').innerHTML='<h2>Evidence</h2><p>Select a finding to inspect its confidence and source postings.</p>'+
    insights.map((i,k)=>'<button class="evidenceRow" data-source="'+k+'"><b>'+esc(label(i.metric))+'</b><span>'+esc(display(i))+'</span><span>'+i.confidence+' confidence</span><small>'+i.supporting_count+' ads</small><i>'+icon('right')+'</i></button>').join('');
  const list=items=>'<ul>'+items.map(item=>'<li>'+esc(item)+'</li>').join('')+'</ul>';
  $('#notes').innerHTML='<div class="reading"><h2>Run notes</h2><p>'+esc(b.summary.join(' '))+'</p><h3>Original request</h3><p>'+esc(n.original_request)+'</p>'+
    n.clarifications.map(t=>list(t.questions)+'<p>Answer — '+esc(t.answer)+'</p>').join('')+
    '<p>'+esc(n.resolved_details||'No further details supplied.')+'</p><h3>Search</h3><p>'+n.postings_screened+' screened · '+n.postings_analysed+' analysed · '+n.confirmed_postings+' confirmed</p><p>Search attempts — '+n.search_attempts+' · Target — '+n.target_postings+' postings</p>'+
    usageTable(data.token_usage)+(n.warnings.length?'<h3>Limitations</h3>'+list(n.warnings):'')+'<h3>Assumptions</h3>'+list(n.assumptions)+'</div>';
  showTab('overview');
  window.scrollTo(0,0);
}
function inspect(key) {
  if(key==='notes') {showTab('notes');$('.nav').scrollIntoView();return;}
  const b=report.brief,i=b.insights[Number(key)];
  if(key==='outlook') {
    $('#sources').innerHTML='<h2 id="finding">'+esc(b.hiring_outlook.rating)+'</h2><p>'+esc(b.hiring_outlook.reason)+'</p><p>'+esc(b.run_notes.assumptions[0]||'')+'</p>';
  } else {
    const links=i.posting_ids.map(id=>{
      const url=(i.dimension==='skills' && b.enriched_evidence_urls[id])||b.evidence_urls[id];
      if(!/^https?:\/\//i.test(url))return '<p>'+esc(id)+'</p>';
      return '<a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">'+esc(id)+' ↗</a>';
    }).join('');
    $('#sources').innerHTML='<h2 id="finding">'+esc(label(i.metric))+' · '+esc(display(i))+'</h2><b>'+i.confidence+' confidence</b><p>'+esc(i.rationale)+'</p><h3>Supporting ads ('+i.supporting_count+')</h3>'+links;
  }
  $('#detail').showModal();
}
async function api(path,body) {
  const response=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  const data=await response.json();
  if(!response.ok) throw Error(data.message||'Request failed.');
  return data;
}
let sampleRequest=0;
async function example(name) {
  const id=++sampleRequest;
  try {
    const data=await api('/sample/'+name);
    if(id!==sampleRequest)return;
    render(data,name);
    $('#notice').textContent='';
  }
  catch {$('#notice').textContent='Could not load the sample. Please reload Scout.';}
}
document.addEventListener('click',event=>{
  const btn=event.target.closest('button');
  all('.popup').forEach(box=>{
    const trigger=box.firstElementChild;
    const open=btn===trigger && box.lastElementChild.hidden;
    box.lastElementChild.hidden=!open;
    trigger.setAttribute('aria-expanded',open);
  });
  if(!btn)return;
  const {tab,source,file,sample}=btn.dataset;
  if(tab)showTab(tab);
  if(source)inspect(source);
  if(sample)example(sample);
  if(file){
    const blob=new Blob([file==='md'?report.markdown:JSON.stringify(report.brief,null,2)],{type:file==='md'?'text/markdown':'application/json'});
    const a=document.createElement('a');
    a.href=URL.createObjectURL(blob);
    a.download='Scout-'+report.brief.location+'.'+file;
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  }
  if(btn.classList.contains('close')){
    if(btn.closest('dialog')===dialog && reviewing && !busy)$('#cancel').click();
    else btn.closest('dialog').close();
  }
});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape')all('.popup').forEach(box=>{
    box.lastElementChild.hidden=true;
    box.firstElementChild.setAttribute('aria-expanded','false');
  });
});
const dialog=$('#request'),form=$('form'),query=$('#query');
const review=$('#review');
const currency=$('#currency');
let profile=Array.from(crypto.getRandomValues(new Uint8Array(16)), n=>n.toString(16).padStart(2,'0')).join('');
try {
  const saved=localStorage.getItem('scout.profile');
  if(/^[a-f0-9]{32}$/.test(saved))profile=saved;
  localStorage.setItem('scout.profile',profile);
  currency.value=localStorage.getItem('scout.currency')||'auto';
  if(!currency.value)currency.value='auto';
} catch { /* Storage disabled. Keep the preference for this tab only. */ }
let session=null, busy=false, reviewing=false;
function editMode(editing) {
  for(const field of review.querySelectorAll('textarea,input'))field.readOnly=!editing;
  $('#edit').textContent=editing?'Reset plan':'Edit plan';
  $('#approve').textContent=editing?'Approve changes':'Approve and search';
}
function showPlan(status) {
  reviewing=true;
  $('#heading').textContent='Review search plan';
  $('#scope').textContent=status.role+' · '+status.location+', '+status.country.toUpperCase();
  $('#constraints').textContent=status.details;
  $('#constraints').hidden=!status.details;
  $('#planError').textContent=status.error||'';
  function reset() {
    $('#titles').value=status.plan.titles.join('\n');
    $('#lookback').value=status.plan.days;
    $('#target').value=status.plan.target;
    editMode(false);
  }
  reset();
  $('#edit').onclick=()=>{
    $('#planError').textContent='';
    if($('#titles').readOnly) {
      editMode(true);
      $('#titles').focus();
    } else reset();
  };
  loading(false);
  if(!dialog.open)dialog.showModal();
  $('#edit').focus();
}
review.oninput=()=>{$('#planError').textContent='';};
review.onsubmit=event=>{
  event.preventDefault();
  if($('#titles').readOnly)return send('/review',{decision:'approve'});
  const titles=$('#titles').value.split('\n').map(t=>t.trim().replace(/\s+/g,' ')).filter(Boolean);
  if(!titles.length || titles.length>3 || titles.some(t=>t.length>150) ||
      new Set(titles.map(t=>t.toLowerCase())).size!==titles.length){
    $('#planError').textContent='Enter 1–3 distinct titles of up to 150 characters each.';
    return;
  }
  send('/review',{decision:{titles,days:$('#lookback').valueAsNumber,target:$('#target').valueAsNumber}});
};
$('#cancel').onclick=()=>send('/review',{decision:'cancel'});
dialog.addEventListener('cancel',event=>{
  if(reviewing && !busy) {
    event.preventDefault();
    $('#cancel').click();
  }
});
function loading(active) {
  busy=active;
  form.hidden=active||reviewing;
  $('#preference').hidden=!!session;
  review.hidden=active||!reviewing;
  $('#progress').hidden=!active;
  $('#request .close').setAttribute('aria-label',active?'Minimise':'Close');
  $('#new').lastChild.textContent=active?'View progress':'New brief';
}

$('#new').onclick=()=>{
  if(busy){dialog.showModal();return;}
  session=null;
  reviewing=false;
  loading(false);
  $('#heading').textContent='New market brief';
  $('#error').textContent=$('#questions').textContent=query.value='';
  $('label').textContent='Which role and location are you hiring for?';
  query.placeholder='e.g. Data Analyst in Bangalore, India';
  $('#submit').textContent='Create search plan';
  dialog.showModal();
  query.focus();
};
form.onsubmit=async e=>{
  e.preventDefault();
  if(!query.value.trim())return;
  if(session)return send('/resume',{text:query.value});
  send('/start',{text:query.value,profile,currency:currency.value});
};
async function send(path,payload) {
  if(busy)return;
  loading(true);
  refreshQuota();
  $('#error').textContent=$('#questions').textContent='';
  $('#heading').textContent=path==='/review'?'Search plan':'Preparing your plan';
  $('#progress').textContent=payload.decision==='cancel'?'Cancelling…':'Starting Scout…';
  try {
    const result=await api(path,{key:session||'',...payload});
    if(path==='/start'){
      try {
        if(payload.currency==='auto')localStorage.removeItem('scout.currency');
        else localStorage.setItem('scout.currency',payload.currency);
      } catch { /* Storage disabled. */ }
    }
    session=result.key;
    for(;;){
      const status=await api('/status',{key:session,planReview:true});
      if(status.state==='running'){
        if(path==='/review' && payload.decision!=='cancel')$('#heading').textContent='Creating your brief';
        $('#progress').textContent=status.stage+'…';
        await new Promise(resolve=>setTimeout(resolve,1200));
        continue;
      }
      if(status.state==='error')throw Error(status.message);
      if(status.state==='review')return showPlan(status);
      reviewing=false;
      if(status.state==='cancelled'){
        dialog.close();
        return;
      }
      if(status.state==='paused'){
        $('#heading').textContent='Clarify your request';
        $('#questions').innerHTML=status.questions.map(q=>'<p>'+esc(q)+'</p>').join('');
        $('label').textContent='Your answer';
        query.value='';
        query.placeholder='Answer the questions together';
        $('#submit').textContent='Create search plan';
        loading(false);
        if(!dialog.open)dialog.showModal();
        query.focus();
      } else if(status.state==='done'){
        sampleRequest++;
        render(status,false);
        dialog.close();
      } else {
        throw Error('Scout has changed. Refresh this tab to continue.');
      }
      break;
    }
  } catch(error) {
    reviewing=false;
    session=null;
    if(!dialog.open)dialog.showModal();
    $('#heading').textContent='Try another search';
    $('#error').textContent=error.message;
    $('label').textContent='Enter the full role and location';
    $('#submit').textContent='Create search plan';
  } finally {loading(false);refreshQuota();}
};
example('bangalore');

// Only Scout's local server is polled. Groq reports quota on actual model calls.
let quotaSnapshot={}, receivedAt=0;
function duration(seconds) {
  if(seconds<60)return seconds+'s';
  if(seconds<3600)return Math.floor(seconds/60)+'m '+seconds%60+'s';
  return Math.floor(seconds/3600)+'h '+Math.floor(seconds%3600/60)+'m';
}
function paintQuota() {
  const {tokens,requests,limited,retry_in,age}=quotaSnapshot;
  const elapsed=Math.floor((Date.now()-receivedAt)/1000);
  const since=age+elapsed;
  const retry=Math.max(0,(retry_in||0)-elapsed);
  const current=item=>item && since<(item.reset??60);
  const exhausted=[tokens,requests].find(item=>current(item)&&item.left===0);
  const blocked=retry>0 || exhausted || (limited && retry_in==null && since<60);
  const bar=$('.meter');
  const ratio=tokens?Math.min(100,100*tokens.left/tokens.limit):0;
  const stale=tokens && !current(tokens);
  let level='',balance='Usage pending',detail='Updates after a live request';
  if(age!==undefined) {
    balance=tokens?format(tokens.left)+' / '+format(tokens.limit)+' tokens/min left':'Quota unavailable';
    detail='Updated '+duration(since)+' ago';
    if(tokens && !stale && ratio<=20)level='low';
    if(stale)level='stale';
    if(requests)detail+=' · '+format(requests.left)+' daily requests left';
  }
  if(age!==undefined && !tokens && !requests)detail='Waiting for Groq quota headers';
  if(blocked) {
    level='limited';
    balance=exhausted===requests && requests?'Daily request limit':exhausted?'Token limit reached':'Rate limit reached';
    if(retry)detail='Retry in '+duration(retry);
    else if(exhausted?.reset)detail='Reset in '+duration(Math.ceil(exhausted.reset-since));
    else detail='Wait before retrying';
  } else if(limited || tokens?.left===0 || requests?.left===0) {
    balance='Retry available';
    detail='Quota updates on the next request';
  }
  const showBar=tokens && !limited && !exhausted;
  bar.firstElementChild.style.width=(showBar?ratio:0)+'%';
  bar.setAttribute('aria-valuenow',String(showBar?Math.round(ratio):0));
  bar.setAttribute('aria-valuetext',balance+' · '+detail);
  $('#quota').dataset.level=level;
  $('#quota').title='Shared Groq quota. Tokens per minute and requests per day, as of the last response.';
  $('#balance').textContent=balance;
  $('#freshness').textContent=detail;
  $('#quotaWarning').hidden=!blocked;
  $('#quotaWarning').textContent=blocked?'Groq · '+balance+' · '+detail:'';
}
let quotaTimer;
async function refreshQuota() {
  clearTimeout(quotaTimer);
  try {
    quotaSnapshot=await api('/quota');
    receivedAt=Date.now();
  } catch {
    quotaSnapshot={age:0};
    receivedAt=Date.now();
  }
  paintQuota();
  clearTimeout(quotaTimer);
  quotaTimer=setTimeout(refreshQuota,busy?1500:10000);
}
refreshQuota();
setInterval(paintQuota,1000);
