// Usage: node golden.js <page.html> -> JSON snapshot of every rendered region across regression scenarios
const fs=require('fs'),vm=require('vm');
const src=fs.readFileSync(process.argv[2],'utf8');
const els={};const mk=id=>els[id]??=({id,innerHTML:'',textContent:'',clientWidth:900,children:[],append(c){this.children.push(c)},setAttribute(k,v){this[k]=v}});
const ctx={document:{getElementById:mk,createElement:()=>({setAttribute(k,v){this[k]=v}})},ResizeObserver:class{observe(){}},Date,Math,Set,Object,String,Number};
vm.createContext(ctx);
for(const s of src.match(/<script>([\s\S]*?)<\/script>/g))vm.runInContext(s.replace(/<\/?script>/g,''),ctx);
const n=h=>h.replace(/>\s+</g,'><').trim();
const grab=(re)=>n((src.match(re)||[])[1]||'');
const stat={
 lede:els.lede?.innerHTML||grab(/<p class="lede"[^>]*>([\s\S]*?)<\/p>/),
 call:els.call?.innerHTML||grab(/<div class="call"[^>]*>([\s\S]*?)<\/div>/),
 key:els.key?.innerHTML||grab(/<div class="key"[^>]*>([\s\S]*?)<\/div>/),
 notice:els.notice?.innerHTML||grab(/How we would notice[^<]*<\/h2><ul class="gl"[^>]*>([\s\S]*?)<\/ul>/),
 assume:els.assume?.innerHTML||grab(/Assumptions<\/h2><ul class="gl"[^>]*>([\s\S]*?)<\/ul>/)};
for(const k in stat)stat[k]=n(stat[k]);
const btn=t=>els.ctl.children.find(b=>b.textContent===t);
const snap=()=>({head:els.head.textContent,figs:els.figs.innerHTML,gantt:els.gantt.innerHTML,tbody:els.tbody.innerHTML,gates:els.gates.innerHTML});
const out={static:stat,buttons:els.ctl.children.map(b=>b.textContent),base:snap()};
for(const b of els.ctl.children.filter(b=>b.id)){b.onclick();out[b.textContent]=snap();b.onclick()}
btn('Every stage').onclick();out.every=snap();btn('Baseline').onclick();out.back=snap();
console.log(JSON.stringify(out,null,1));
