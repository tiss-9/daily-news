// Teste l'état du sélecteur avec un DOM simulé, sans connexion ni envoi.
const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const source = fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8');
function part(start, end) {
  const first = source.indexOf(start), last = source.indexOf(end, first + 1);
  assert(first >= 0 && last > first);
  return source.slice(first, last);
}
const code = part('let emailTemplates=[];', 'function fillTemplate(id)') +
             part('async function openCampaign(c=null){', "$('#campaign-create')");
const fields = {};
for (const id of ['template-select','template-preview-note','campaign-id','campaign-dialog-title',
  'campaign-name','campaign-subtitle','campaign-template','campaign-frequency','campaign-time',
  'campaign-recipients','campaign-enabled','campaign-weekdays','campaign-note','campaign-dialog',
  'campaign-activity-logs']) {
  fields['#'+id] = { value:'', textContent:'', checked:false, innerHTML:'',
    classList:{toggle(){}}, querySelectorAll(){return []},
    showModal(){this.open=true}, insertAdjacentHTML(_,html){this.innerHTML+=html} };
}
fields['#campaign-form'] = {reset(){}};
let currentTemplates = [
  {id:'brief-clean',name:'Briefing essentiel'},
  {id:'classic',name:'Classic — The Daily Briefing'},
  {id:'classic-design',name:'Classic Design'},
];
let filled = '', errors = [];
const context = {
  $:s => fields[s],
  api:async()=>({templates:currentTemplates}),
  toast:(message)=>errors.push(message),
  escapeHtml:s=>String(s??''),
  fillTemplate:id=>{filled=id},
  populateCampaignSources(){}, refreshActivityLogs(){},
};
vm.createContext(context);
vm.runInContext(code, context);
(async()=>{
  assert.equal(await context.loadTemplates(), true);
  assert.equal(fields['#template-select'].value,'classic-design');
  assert.equal(filled,'classic-design');
  fields['#template-select'].value='classic';
  await context.loadTemplates();
  assert.equal(fields['#template-select'].value,'classic');
  await context.openCampaign({id:3,name:'Ancienne campagne',template_id:'classic'});
  assert.equal(fields['#campaign-template'].value,'classic');
  assert(fields['#campaign-template'].innerHTML.includes('Classic Design'));
  await context.openCampaign();
  assert.equal(fields['#campaign-template'].value,'classic-design');
  await context.openCampaign({id:8,name:'Ancienne campagne',template_id:'missing'});
  assert.equal(fields['#campaign-template'].value,'missing');
  assert(fields['#campaign-template'].innerHTML.includes('Modèle indisponible'));
  currentTemplates=[];
  assert.equal(await context.loadTemplates(),false);
  assert(errors.some(message=>message.includes('Aucun template')));
  console.log('Sélecteurs de template : aperçu, campagnes existantes et erreur de chargement vérifiés.');
})().catch(err=>{console.error(err);process.exitCode=1});
