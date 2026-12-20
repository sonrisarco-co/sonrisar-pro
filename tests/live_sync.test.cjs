const vm = require('node:vm');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const scripts = {
  agenda: fs.readFileSync('core/static/core/js/agenda_live.js','utf8'),
  list: fs.readFileSync('core/static/core/js/list_live.js','utf8'),
};
async function run(kind, options={}) {
  let now = 10000, revision = '1:1', reloads = 0, currentTimer;
  let listeners = {}, docListeners = {}, storage = new Map();
  let query = options.query || null;
  let checked = !!options.checked, dirty = !!options.dirty, busy = !!options.busy, modal = !!options.modal;
  let message = {textContent:''}, refresh = {hidden:true,disabled:false,addEventListener(){}};
  let status = {dataset:{revision:'1:1',url:'/changes/',root:'main',anchors:'tr',manual:String(!!options.manual)},querySelector(s){return s.includes('message')?message:refresh}};
  let field = {disabled:false,tagName:'INPUT',type:'text',value:'edited',defaultValue:'original',getAttribute(){return null}};
  const root = {
    querySelector(s) { if(s.includes('button:disabled')) throw Error('unrelated disabled controls must not block'); return s.includes('aria-busy')&&busy?{}:null;},
    querySelectorAll(s) { if(s.startsWith('input')) return [...(query?[query]:[]),...(dirty?[field]:[])]; return [];},
    contains(){return true}
  };
  const document = {
    readyState:'complete',hidden:false,activeElement:null,
    querySelector(s) {
      if(s.includes('live-status')) return status;
      if(s.includes('agenda-day-fullbleed')||s==='main') return root;
      if(s.includes('input[name="cita"]')) return checked?{}:null;
      if(s.includes('.modal.show'))return modal?{}:null;
      return null;
    },
    getElementById(id){ if(id==='agendaLiveStatus')return status; if(id==='agendaPatientQuery')return query; return null; },
    addEventListener(n,f){docListeners[n]=f}
  };
  const context = {
    document, navigator:{onLine:true}, location:{origin:'https://app.test',href:'https://app.test/agenda',pathname:'/agenda',search:'',reload(){reloads++}},
    fetch:async()=>({ok:true,redirected:false,status:200,json:async()=>({revision})}),
    Date:class extends Date{static now(){return now}}, URL,AbortController,Event,Element:class{},
    setTimeout(fn,ms){ if(ms===3000)currentTimer=fn; return 1;},clearTimeout(){},
    sessionStorage:{getItem(k){return storage.get(k)},setItem(k,v){storage.set(k,v)},removeItem(k){storage.delete(k)}},
    requestAnimationFrame(f){f()},scrollX:0,scrollY:100,innerHeight:900,scrollTo(){},
    addEventListener(n,f){listeners[n]=f},dispatchEvent(){},
  };
  context.window=context;
  vm.runInNewContext(scripts[kind], context);
  const flush=()=>new Promise(resolve=>setImmediate(resolve));
  await flush(); assert.equal(reloads,0,'no change must not reload');
  revision='2:2'; now+=3000; assert.equal(typeof currentTimer,'function'); currentTimer();await flush();
  assert.equal(reloads,options.expected, kind+' '+JSON.stringify(options));
  if(options.expected===0 && !options.manual) {
    checked=dirty=busy=modal=false;
    if(query)query.expanded='false';
    now+=3000; currentTimer(); await flush();
    assert.equal(reloads,1,'must update once protections end');
  }
}
const query = (expanded,value,defaultValue='')=>({id:'agendaPatientQuery',type:'search',tagName:'INPUT',value,defaultValue,expanded,disabled:false,getAttribute(){return this.expanded}});
(async()=>{
  await run('agenda',{expected:1});
  await run('agenda',{checked:true,expected:0});
  await run('agenda',{query:query('false','García'),expected:1});
  await run('agenda',{query:query('true','García'),expected:0});
  await run('agenda',{busy:true,expected:0});
  await run('list',{expected:1});
  await run('list',{dirty:true,expected:0});
  await run('list',{manual:true,expected:0});
  await run('list',{modal:true,expected:0});
  await run('list',{query:query('false','García'),expected:1});
  await run('list',{query:query(null,'García','García'),expected:1});
  await run('list',{query:query('true','García'),expected:0});
  console.log('12 escenarios de sincronización OK');
})().catch(e=>{console.error(e);process.exitCode=1});
