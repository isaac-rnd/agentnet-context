// Shared by the review page and the app. Each page defines key, $, data and current first.
// Page text is untrusted. It is only ever added as text, never as markup.
const el=(tag,props={},...kids)=>{const n=document.createElement(tag);for(const[k,v]of Object.entries(props)){if(k==="class")n.className=v;else if(k in n&&k!=="list")n[k]=v;else n.setAttribute(k,v)}n.append(...kids.filter(k=>k!=null&&k!==""));return n};
const call=async(path,body)=>{const r=await fetch(path,{method:body?"POST":"GET",headers:{"X-AgentNet-Key":key,...(body?{"Content-Type":"application/json"}:{})},body:body?JSON.stringify(body):undefined});const j=await r.json();if(!r.ok)throw Error(j.error||"Request failed");return j};
const words={required:"Required",forbidden:"Not allowed",allowed:"Allowed",limit:"Limit"},kinds={reason:"Reason",owner:"Owner",date:"Date",replaces:"Status"};
const signs={">=":"at least","<=":"at most",">":"more than","<":"less than","==":"exactly","!=":"not"};
const name=p=>p.section.split(" > ").pop()||p.title||p.source;
function list(){const nav=$("list");nav.replaceChildren();$("count").textContent=data.proposals.length+(data.waiting>data.proposals.length?" of "+data.waiting:"")+" to review";
 for(const p of data.proposals){const differs=p.checks.some(c=>c.status==="different");
  nav.append(el("button",{"aria-current":String(p===current),onclick:()=>show(p)},el("strong",{},name(p)),el("small",{},p.title||p.source),differs||p.changed?el("div",{},el("span",{class:"tag warn"},p.changed?"Page changed":"Code differs")):""))}}
function show(p){current=p;list();const box=$("detail");
 if(!p){box.replaceChildren(el("h1",{},"All done"),el("p",{class:"dim"},DONE));return}
 const facts=p.facts.map(f=>el("div",{class:"fact"},el("span",{class:"tag "+f.kind},f.kind==="rule"?words[f.strength]:kinds[f.kind]),el("p",{},f.lead?el("span",{class:"dim"},f.lead+" "):"",f.quote)));
 const differ=p.checks.map((c,i)=>el("div",{class:"box"},el("div",{class:"diff"},el("div",{},el("span",{class:"dim"},"The page says"),el("b",{},signs[c.operator]+" "+c.expected)),el("div",{},el("span",{class:"dim"},"The code says"),el("b",{},signs[c.observed[0]]+" "+c.observed[1])),
  el("span",{class:"tag "+(c.status==="match"?"rule":"warn")},c.status==="match"?"Match":"Different")),el("p",{class:"dim"},c.variable+" in "+c.target+", line "+c.line),
  el("label",{class:"pick"},el("input",{type:"checkbox",name:"check",value:String(i),checked:i===0,onchange:e=>{for(const o of document.getElementsByName("check"))if(o!==e.target)o.checked=false}}),"Keep checking this number")));
 const code=p.code.map((c,i)=>el("label",{class:"pick"},el("input",{type:"checkbox",name:"target",value:c.target,checked:p.checks.some(x=>x.target===c.target)||(i===0&&(c.score>=3||c.score>=2&&p.code.length===1))}),el("span",{},el("code",{},c.target.replace(/^repo\//,"")),el("br"),el("small",{class:"dim"},"Suggested because: "+c.basis+(c.words?" ("+c.words.join(", ")+")":"")))));
 const other=p.disagrees.map(d=>el("div",{class:"fact"},el("span",{class:"tag warn"},d.outdated?"Outdated":"Disagrees"),el("p",{},d.quote," ",el("span",{class:"dim"},(d.title||d.id)+(d.section?", "+d.section:"")))));
 const field=(id,text,value,type="text")=>el("div",{},el("label",{htmlFor:id},text),el("input",{id,type,value:value||"",autocomplete:"off"}));
 const old=(p.notes||[]).map(n=>el("label",{class:"pick"},el("input",{type:"checkbox",name:"keep",value:n.id}),el("span",{},n.text,el("br"),el("small",{class:"dim"},n.by+", "+n.at))));
 box.replaceChildren(el("span",{class:"dim"},p.section.split(" > ").slice(0,-1).join(" > ")||p.title||p.source),el("h1",{},name(p)),
  el("p",{class:"dim"},p.source,p.url?" · ":"",p.url?el("a",{href:p.url,target:"_blank",rel:"noreferrer noopener"},"Open the original"):""),
  p.changed?el("p",{},el("span",{class:"tag warn"},"Page changed"),"This rule is paused until you review the new text."):"",p.outdated?el("p",{},el("span",{class:"tag warn"},"Outdated"),"The page says it is no longer current."):"",
  el("h2",{},"What the page says"),el("div",{class:"box"},...facts,el("details",{},el("summary",{},"Read the exact text you are approving"),el("pre",{},p.text))),
  ...(other.length?[el("h2",{},"Another page says something different"),el("div",{class:"box"},...other)]:[]),
  ...(differ.length?[el("h2",{},"Compared with the code"),...differ]:[]),
  el("h2",{},"Which code does this govern?"),el("div",{class:"box"},...(code.length?code:[el("p",{class:"dim"},"No likely code was found. You can still approve the rule.")]),el("label",{class:"pick"},el("input",{type:"checkbox",id:"anywhere",checked:!code.length}),el("span",{},"Approve without code",el("br"),el("small",{class:"dim"},"Agents then get this rule when a request uses its words.")))),
  el("h2",{},"Approve this rule"),el("div",{class:"box"},el("div",{class:"row"},field("field","Short name",p.field),field("owner","Rule owner",p.owner),field("from","Applies from",data.today,"date"),field("until","Review again by",data.until,"date")),
   el("div",{style:"margin-top:16px"},field("tickets","Tickets, separated by commas (optional)",p.tickets.filter(t=>data.tickets.includes(t)||/-\d+$/.test(t)).slice(0,3).join(", ")))),
  ...(old.length?[el("h2",{},"Which notes are still true?"),el("div",{class:"box"},...old)]:[]),
  el("h2",{},"Leave a note (optional)"),el("div",{class:"box"},el("label",{htmlFor:"note"},"What should the next person know?"),el("textarea",{id:"note",rows:3,maxLength:600,placeholder:"For example, why the number was chosen"}),el("label",{class:"pick"},el("input",{type:"checkbox",id:"share"}),el("span",{},"Share with my team",el("br"),el("small",{class:"dim"},"Saves the note in your repository for you to commit. Otherwise it stays on this computer."))),el("p",{class:"dim"},"Agents see it as background with this rule. It never changes the rule.")),
  el("div",{class:"actions"},el("button",{class:"main",id:"approve",disabled:!p.bindable,onclick:()=>decide(p,"approve")},"Approve rule"),el("button",{class:"plain",onclick:()=>decide(p,"dismiss")},"Not a rule")),
  el("p",{id:"say",role:"alert"},p.bindable?"":"This section is too long to approve. Split it on the page first."));scrollTo(0,0);box.closest("#reviewing")?.scrollIntoView()}
async function decide(p,action){const picked=n=>[...document.getElementsByName(n)].filter(x=>x.checked).map(x=>x.value),body={id:p.id,action};
 if(action==="approve"){const check=picked("check")[0];Object.assign(body,{field:$("field").value,owner:$("owner").value,from:$("from").value,until:$("until").value,targets:picked("target"),anywhere:$("anywhere").checked,note:$("note").value.trim(),share:$("share").checked,keep:picked("keep"),tickets:$("tickets").value.split(",").map(x=>x.trim()).filter(Boolean)});if(check!==undefined)body.check=Number(check)}
 try{await call("/api/decide",body);const at=data.proposals.indexOf(p);data.proposals.splice(at,1);data.waiting--;show(data.proposals[Math.min(at,data.proposals.length-1)])}catch(e){$("say").textContent=e.message}}
