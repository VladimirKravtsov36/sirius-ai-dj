// Run from night/ with node export-recipes.mjs. No GPU or audio required.
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs'
import {runInNewContext} from 'node:vm'
import assert from 'node:assert/strict'
const html=readFileSync('index.html','utf8')
const script=html.split('<script id="recipes">')[1].split('</script>')[0]
const recipeFor=runInNewContext(script+'\nrecipeFor')
const rows=JSON.parse(readFileSync('report/progress.json','utf8'))
const byId=new Map(rows.map(r=>[r.id,r]))
const variants=rows.map(r=>{
  const x=recipeFor(r)
  if(x.reuse) assert.equal(x.code,recipeFor(byId.get(x.reuse)).code)
  if(r.group===7)assert.equal(r.actual_steps,x.params.inference_steps)
  assert(!x.code.includes('undefined')&&!x.prep.includes('undefined'))
  return {id:r.id,track:r.t,mode:r.mode,call:x.reuse?'reuse '+x.reuse:'generate_music',
    input:x.source,window:x.clip,ref:r.ref,refpath:x.prep,actual_steps:r.actual_steps,
    ...x.params,...x.config,mix:x.mix}
})
const keys=[...new Set(variants.flatMap(Object.keys))]
const cell=v=>'"'+String(v===null?'None':Array.isArray(v)?JSON.stringify(v):v??'').replaceAll('"','""')+'"'
mkdirSync('recipes',{recursive:true})
for(const group of new Set(rows.map(r=>r.group))){
  const data=variants.filter(x=>byId.get(x.id).group===group)
  writeFileSync('recipes/'+group+'.csv',[keys.join(','),...data.map(x=>keys.map(k=>cell(x[k])).join(','))].join('\n')+'\n')
}
console.log(rows.length,'variants,',variants.filter(x=>x.call==='generate_music').length,'calls')
