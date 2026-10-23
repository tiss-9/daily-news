const $ = (selector, root=document) => root.querySelector(selector);
const $$ = (selector, root=document) => [...root.querySelectorAll(selector)];
let allMedia = [];
let stats = {};
let expandedIds = new Set();
let activePage = 'sources';
const escapeHtml = (value='') => String(value).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
const icon = (name) => {
  const paths = {
    chevron:'<path d="m9 18 6-6-6-6"/>', link:'<path d="M10 13a5 5 0 0 0 7.1 0l3-3A5 5 0 0 0 13 2.9l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.1 0l-3 3A5 5 0 0 0 11 21.1l1.7-1.7"/>',
    save:'<path d="M5 3h12l4 4v14H3V3Z"/><path d="M7 3v6h10V3M7 21v-8h10v8"/>',
    trash:'<path d="M3 6h18M8 6V4h8v2m-9 0 1 15h8l1-15M10 10v7m4-7v7"/>',
    check:'<path d="m5 12 4 4L19 6"/>',
    plus:'<path d="M12 5v14M5 12h14"/>',
    external:'<path d="M14 3h7v7M10 14 21 3M19 13v7H4V5h7"/>',
  };
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${paths[name]||''}</svg>`;
};
async function api(path, options={}) {
  const response = await fetch(path, options);
  const type = response.headers.get('content-type') || '';
  const payload = type.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) throw new Error(payload?.detail || payload?.message || 'Une erreur est survenue.');
  return payload;
}
function toast(message, isError=false) {
  const el = document.createElement('div'); el.className = `toast${isError?' error':''}`; el.textContent = message;
  $('#toast-region').append(el); setTimeout(()=>el.remove(), 4300);
}
function statusClass(status) { return status === 'Validée' ? 'status-valid' : 'status-pending'; }
function updateStats() {
  const scope = $('#stats-type').value;
  const selected = allMedia.filter(m => scope === 'Toutes' || m.type === scope);
  const links = selected.flatMap(m => m.links || []);
  const verified = links.filter(l => l.status === 'Validée').length;
  const pending = links.length - verified;
  const percentVerified = links.length ? Math.round(verified / links.length * 100) : 0;
  const percentPending = links.length ? 100 - percentVerified : 0;
  $('#metric-media').textContent = selected.length;
  $('#metric-links').textContent = links.length;
  $('#metric-verified').textContent = verified;
  $('#metric-pending').textContent = pending;
  $('#verified-progress').style.width = `${percentVerified}%`;
  $('#pending-progress').style.width = `${percentPending}%`;
  $('#verified-percent').textContent = `${percentVerified}%`;
  $('#pending-percent').textContent = `${percentPending}%`;
  $('#nav-count').textContent = allMedia.length;
  $('#overview-france').textContent = stats.france ?? '—';
  $('#overview-intl').textContent = stats.international ?? '—';
  $('#overview-pending-media').textContent = stats.media_pending ?? '—';
}
function filteredMedia() {
  const type = $('#filter-type').value;
  const status = $('#filter-status').value;
  const search = $('#filter-search').value.trim().toLocaleLowerCase('fr');
  return allMedia.filter(m => {
    if (type !== 'Tous' && m.type !== type) return false;
    if (status !== 'Tous' && m.status !== status) return false;
    if (search) {
      const haystack = [m.media, ...m.links.flatMap(l => [l.url, l.topic || ''])].join(' ').toLocaleLowerCase('fr');
      if (!haystack.includes(search)) return false;
    }
    return true;
  });
}
function renderLink(link, media) {
  const topic = link.topic || 'Lien RSS';
  const check = link.check; const checkLabel = check ? `${check.message} · ${new Date(check.checked_at).toLocaleString('fr-FR')}` : 'Jamais contrôlé';
  return `<div class="link-editor" data-link-id="${link.id}">
    <div class="link-main"><span class="link-topic">${escapeHtml(topic)}</span><label class="url-field">${icon('link')}<input class="link-url" type="url" value="${escapeHtml(link.url)}" aria-label="URL RSS" required></label></div>
    <label class="verified-toggle"><input class="link-verified" type="checkbox" ${link.status === 'Validée'?'checked':''}> <span>Vérifiée</span></label>
    <input class="topic-input" type="text" value="${escapeHtml(link.topic || '')}" aria-label="Rubrique" placeholder="Rubrique / thème">
    <div class="rss-diagnostic" title="Dernier résultat du contrôle">${escapeHtml(checkLabel)}</div><div class="link-buttons"><button class="icon-button save save-link" type="button">${icon('save')} Enregistrer</button><button class="icon-button delete delete-link" type="button" aria-label="Supprimer le lien">${icon('trash')} Supprimer</button></div>
  </div>`;
}
function renderMedia(media) {
  const expanded = expandedIds.has(media.id);
  const pending = media.links.filter(l => l.status !== 'Validée').length;
  const verified = media.links.length - pending;
  const summary = pending ? `${pending} lien${pending>1?'s':''} à vérifier` : `${verified} lien${verified>1?'s':''} vérifié${verified>1?'s':''}`;
  const flag = media.type === 'France' ? '<span class="flag">●</span>' : '<span class="flag">◈</span>';
  return `<article class="media-card ${expanded?'expanded':''}" data-media-id="${media.id}">
    <div class="media-row">
      <button type="button" class="media-title toggle-media" aria-expanded="${expanded}">${icon('chevron')}<span class="media-name">${escapeHtml(media.media)}</span><span class="link-count">· ${media.links.length} lien${media.links.length>1?'s':''}</span></button>
      <div class="media-type">${flag}${escapeHtml(media.type)}<small>${media.links.length} URL${media.links.length>1?'(s)':'(s)'}</small></div>
      <div class="media-status"><span class="status-pill ${statusClass(media.status)}">${escapeHtml(media.status)}</span><span class="status-summary">${summary}</span></div>
      <div class="media-actions"><button type="button" class="button delete-media">${icon('trash')} Supprimer média</button></div>
    </div>
    <div class="media-details"><div class="media-details-head">Type : ${escapeHtml(media.type)} <span>·</span> ${media.links.length} source(s) associée(s)</div>
      <div class="links-grid">${media.links.map(link=>renderLink(link,media)).join('')}</div>
      <form class="inline-add" data-media-id="${media.id}"><label>Nouvelle URL RSS / Atom<input name="url" type="url" required placeholder="https://…"></label><label>Rubrique (facultatif)<input name="topic" placeholder="Ex. Économie"></label><button class="button button-primary" type="submit">${icon('plus')} Ajouter au média</button></form>
    </div>
  </article>`;
}
function renderMediaList() {
  const visible = filteredMedia();
  $('#result-count').textContent = `${visible.length} média${visible.length>1?'s':''} correspondant aux filtres`;
  const countLinks = visible.reduce((n,m)=>n+m.links.length,0);
  $('#result-links').textContent = `${countLinks} lien${countLinks>1?'s':''}`;
  $('#media-list').innerHTML = visible.length ? visible.map(renderMedia).join('') : '<div class="empty-state">Aucun média ne correspond aux filtres sélectionnés.</div>';
}
async function refresh() {
  try {
    const data = await api('/api/sources'); allMedia = data.media || []; stats = data.stats || {};
    $('#db-status').textContent = 'Connectée'; $('#db-status').style.color = '#25dba0';
    updateStats(); renderMediaList();
  } catch (error) {
    $('#db-status').textContent = 'Erreur de connexion'; $('#db-status').style.color = '#ff9cac';
    $('#media-list').innerHTML = `<div class="empty-state">Impossible de lire SQLite : ${escapeHtml(error.message)}. Vérifie que le serveur est lancé.</div>`;
    toast(error.message, true);
  }
}
function showPage(page) {
  activePage = page;
  $$('.nav-item').forEach(btn => btn.classList.toggle('active', btn.dataset.page === page));
  $('#sources-page').classList.toggle('hidden', page !== 'sources');
  $('#dashboard-page').classList.toggle('hidden', page !== 'dashboard');
  $('#settings-page').classList.toggle('hidden', page !== 'settings');
  $('#automation-page').classList.toggle('hidden', page !== 'automation');
  $('#templates-page').classList.toggle('hidden', page !== 'templates');
  const titles = {sources:['Sources','Gérez vos médias et leurs sources. Vérifiez la fiabilité et suivez le statut de chaque lien.'],dashboard:['Tableau de bord','Une vue synthétique de tes sources, directement issue de la base SQLite.'],settings:['Paramètres','Sauvegardez ou restaurez vos sources RSS en toute sécurité.'],automation:['Automatisation','Configurez l’horaire et lancez les contrôles de fiabilité.'],templates:['Templates e-mail','Personnalisez le rendu HTML de vos briefings.']};
  $('#page-title').textContent = titles[page][0]; $('#page-subtitle').textContent = titles[page][1];
  $('#head-actions').hidden = page === 'settings' || page === 'automation' || page === 'templates';
}
async function downloadBackup() {
  try { const response = await fetch('/api/backup'); if (!response.ok) {const d=await response.json().catch(()=>({}));throw new Error(d.detail||'Échec de la sauvegarde.');}
    const blob = await response.blob(); const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href=url; a.download='daily_briefing_sources_backup.db'; a.click(); URL.revokeObjectURL(url); toast('Sauvegarde SQLite téléchargée.');
  } catch(e) { toast(e.message,true); }
}
function resetFilters(){ $('#filter-type').value='Tous';$('#filter-status').value='Tous';$('#filter-search').value='';$('#stats-type').value='Toutes';updateStats();renderMediaList(); }
$$('.nav-item').forEach(btn=>btn.addEventListener('click',()=>showPage(btn.dataset.page)));
['filter-type','filter-status','filter-search'].forEach(id=>$('#'+id).addEventListener(id==='filter-search'?'input':'change',renderMediaList));
$('#stats-type').addEventListener('change',updateStats);
$('#reset-filters').addEventListener('click',resetFilters);
$('#open-add').addEventListener('click',()=>$('#add-dialog').showModal());
$$('[data-close]').forEach(btn=>btn.addEventListener('click',()=>$('#'+btn.dataset.close).close()));
$('#backup-top').addEventListener('click',downloadBackup); $('#backup-button').addEventListener('click',downloadBackup);
$('#add-form').addEventListener('submit',async e=>{e.preventDefault();const btn=$('button[type="submit"]',e.currentTarget);btn.disabled=true;
  try {const result=await api('/api/links',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:$('#add-url').value,source_type:$('#add-type').value,media:$('#add-media').value,topic:$('#add-topic').value})});$('#add-dialog').close();e.currentTarget.reset();await refresh();toast(`Lien ajouté à ${result.media} · statut initial : À vérifier.`);}
  catch(err){toast(err.message,true)}finally{btn.disabled=false;}
});
$('#media-list').addEventListener('click',async e=>{
  const toggle=e.target.closest('.toggle-media'); if(toggle){const card=toggle.closest('.media-card');const id=Number(card.dataset.mediaId);if(expandedIds.has(id))expandedIds.delete(id);else expandedIds.add(id);renderMediaList();return;}
  const save=e.target.closest('.save-link'); if(save){const editor=save.closest('.link-editor');const id=editor.dataset.linkId;save.disabled=true;
    try{await api(`/api/links/${id}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:$('.link-url',editor).value,topic:$('.topic-input',editor).value})});await refresh();expandedIds.add(Number(editor.closest('.media-card').dataset.mediaId));renderMediaList();toast('Lien enregistré.');}
    catch(err){toast(err.message,true)}finally{save.disabled=false;}return;}
  const delLink=e.target.closest('.delete-link');if(delLink){const editor=delLink.closest('.link-editor');if(!confirm('Supprimer ce lien RSS ? Si c’est le dernier lien du média, le média sera aussi supprimé.'))return;
    try{await api(`/api/links/${editor.dataset.linkId}`,{method:'DELETE'});await refresh();toast('Lien supprimé.');}catch(err){toast(err.message,true)}return;}
  const delMedia=e.target.closest('.delete-media');if(delMedia){const card=delMedia.closest('.media-card');const media=allMedia.find(m=>m.id===Number(card.dataset.mediaId));if(!confirm(`Supprimer « ${media?.media||'ce média'} » et tous ses liens ?`))return;
    try{await api(`/api/media/${card.dataset.mediaId}`,{method:'DELETE'});expandedIds.delete(Number(card.dataset.mediaId));await refresh();toast('Média et liens supprimés.');}catch(err){toast(err.message,true)}return;}
});
$('#media-list').addEventListener('change',async e=>{
  if(e.target.matches('.link-verified')){const editor=e.target.closest('.link-editor');const mediaId=Number(editor.closest('.media-card').dataset.mediaId);e.target.disabled=true;
    try{await api(`/api/links/${editor.dataset.linkId}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:e.target.checked?'Validée':'À vérifier'})});expandedIds.add(mediaId);await refresh();renderMediaList();toast(`Statut du lien mis à jour : ${e.target.checked?'Validée':'À vérifier'}.`);}
    catch(err){e.target.checked=!e.target.checked;toast(err.message,true)}finally{e.target.disabled=false;}}
});
$('#media-list').addEventListener('submit',async e=>{if(!e.target.matches('.inline-add'))return;e.preventDefault();const form=e.target;const mediaId=Number(form.dataset.mediaId);const data=new FormData(form);
  try{await api(`/api/media/${mediaId}/links`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:data.get('url'),topic:data.get('topic')})});expandedIds.add(mediaId);await refresh();renderMediaList();toast('Lien ajouté au média. Statut initial : À vérifier.');}
  catch(err){toast(err.message,true)}
});
$('#restore-file').addEventListener('change',e=>{const f=e.target.files[0];$('#restore-file-name').textContent=f?f.name:'Aucun fichier sélectionné';$('#restore-button').disabled=!f;});
$('#restore-button').addEventListener('click',async()=>{const file=$('#restore-file').files[0];if(!file)return;if(!confirm('La restauration va remplacer la base actuelle. Une copie de sécurité sera créée. Continuer ?'))return;
  const form=new FormData();form.append('file',file);$('#restore-button').disabled=true;
  try{const result=await api('/api/restore',{method:'POST',body:form});expandedIds.clear();await refresh();toast(result.message||'Base restaurée.');}
  catch(err){toast(err.message,true)}finally{$('#restore-button').disabled=false;}
});

async function runRssCheck(){
 const buttons=[$('#check-rss'),$('#check-rss-settings')].filter(Boolean);
 buttons.forEach(b=>{b.disabled=true;b.dataset.originalLabel=b.textContent;b.textContent='Contrôle en cours…'});
 const status=$('#rss-last-run'), resultsBox=$('#rss-check-results');
 if(resultsBox) resultsBox.innerHTML='<div class="rss-progress-wrap"><p class="rss-check-loading">Contrôle des flux en cours… Les statuts seront actualisés à la fin.</p><div class="rss-progress-track" role="progressbar" aria-label="Diagnostic RSS en cours"><i></i></div></div>';
 try{
  const r=await api('/api/rss/check',{method:'POST'});
  const summary=r.summary||{};
  if(status) status.textContent=`Terminé le ${new Date(r.finished_at||Date.now()).toLocaleString('fr-FR')} · ${r.checked??(r.results||[]).length} flux contrôlés · ${summary.ok||0} accessibles`;
  const labels={ok:'Accessible',http_error:'Erreur HTTP',invalid_feed:'XML invalide',timeout:'Délai dépassé',network_error:'Erreur réseau'};
  const rows=(r.results||[]).map(item=>`<div class="rss-result-row"><span class="rss-result-status ${item.valid?'is-ok':'is-error'}">${item.valid?'✓':'!' } ${escapeHtml(labels[item.result]||item.result||'Inconnu')}</span><span class="rss-result-message">${escapeHtml(item.message||'Aucun détail')}</span><span class="rss-result-code">${item.http_status?`HTTP ${item.http_status}`:''}</span></div>`).join('');
  if(resultsBox) resultsBox.innerHTML=`<div class="rss-result-summary"><strong>${r.checked??(r.results||[]).length} flux contrôlés</strong><span>${summary.ok||0} valides</span><span>${Object.entries(summary).filter(([k])=>k!=='ok').reduce((n,[,v])=>n+v,0)} à examiner</span></div><details class="rss-report-details"><summary>Afficher / masquer le rapport détaillé (${(r.results||[]).length} liens)</summary><div class="rss-report-rows">${rows||'<p>Aucun flux RSS trouvé dans la base.</p>'}</div></details>`;
  await refresh();
  toast(`Contrôle terminé : ${summary.ok||0}/${r.checked||0} flux valides.`);
 }catch(e){if(status)status.textContent='Le contrôle a échoué.';if(resultsBox)resultsBox.innerHTML=`<p class="rss-check-error">Impossible de terminer le diagnostic : ${escapeHtml(e.message||'Erreur inconnue')}. Vérifie que le serveur est lancé et consulte son terminal pour le détail.</p>`;toast(e.message,true)}
 finally{buttons.forEach(b=>{b.disabled=false;b.textContent=b.dataset.originalLabel||'Lancer un contrôle complet';delete b.dataset.originalLabel})}
}
$('#check-rss')?.addEventListener('click',runRssCheck);$('#check-rss-settings')?.addEventListener('click',runRssCheck);
async function loadSchedule(){try{const s=await api('/api/settings');$('#schedule-enabled').checked=s.schedule_enabled==='true';$('#schedule-time').value=s.schedule_time||'08:00';$('#schedule-note').textContent='Configuration enregistrée côté backend.'}catch(e){$('#schedule-note').textContent=e.message}}
$('#schedule-form')?.addEventListener('submit',async e=>{e.preventDefault();try{const r=await api('/api/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({schedule_enabled:$('#schedule-enabled').checked,schedule_time:$('#schedule-time').value})});$('#schedule-note').textContent=r.note;toast('Horaire enregistré.')}catch(err){toast(err.message,true)}});
let emailTemplates=[];
async function loadTemplates(){try{const d=await api('/api/templates');emailTemplates=d.templates||[];$('#template-select').innerHTML=emailTemplates.map(t=>`<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}</option>`).join('');if(emailTemplates.length)fillTemplate(emailTemplates[0].id)}catch(e){toast(e.message,true)}}
function fillTemplate(id){const t=emailTemplates.find(x=>x.id===id);if(!t)return;$('#template-name').value=t.name;$('#template-description').value=t.description||'';$('#template-html').value=t.html;$('#template-preview-box').classList.add('hidden')}
$('#template-select')?.addEventListener('change',e=>fillTemplate(e.target.value));
$('#template-save')?.addEventListener('click',async()=>{const id=$('#template-select').value;if(!id)return;const payload={id,name:$('#template-name').value.trim(),description:$('#template-description').value.trim(),html:$('#template-html').value};try{await api(`/api/templates/${encodeURIComponent(id)}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});await loadTemplates();$('#template-select').value=id;fillTemplate(id);toast('Template enregistré.')}catch(e){toast(e.message,true)}});
$('#template-preview')?.addEventListener('click',()=>{const sample=$('#template-html').value.replaceAll('{{ briefing_title }}','Votre briefing quotidien').replaceAll('{{ briefing_date }}',new Date().toLocaleDateString('fr-FR')).replaceAll('{{ briefing_content }}','<h2>À retenir</h2><p>Exemple de contenu du briefing pour prévisualiser le rendu.</p>');const box=$('#template-preview-box');box.innerHTML=sample;box.classList.remove('hidden')});
loadSchedule();loadTemplates();

showPage('sources');refresh();

async function loadEnvSettings(){
 try{
  const data=await api('/api/env'); const box=$('#env-fields'); if(!box)return;
  box.innerHTML=(data.fields||[]).map(f=>{
   const type=f.type==='secret'?'password':(f.type==='boolean'?'checkbox':f.type);
   const value=f.type==='boolean'?(f.value==='true'):(f.value||'');
   const secret = f.type==='secret';
   return `<label class="field env-field"><span>${escapeHtml(f.label)} <small>${escapeHtml(f.key)}</small></span><div class="env-input-wrap"><input data-env-key="${escapeHtml(f.key)}" type="${type}" ${f.type==='boolean'?(value?'checked':''):''} value="${f.type==='boolean'?'':escapeHtml(value)}" placeholder="${secret?(f.configured?'••••••••••••  (déjà configuré)':'À renseigner'):''}" ${secret?'autocomplete="new-password" spellcheck="false"':''}>${secret?'<button class="secret-toggle" type="button" aria-label="Afficher le secret" title="Afficher/masquer" data-secret-toggle><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg></button>':''}</div></label>`;
  }).join('');
 }catch(e){$('#env-note').textContent=e.message}
}
$('#env-fields')?.addEventListener('click',e=>{
 const button=e.target.closest('[data-secret-toggle]'); if(!button)return;
 const input=button.parentElement.querySelector('input[data-env-key]'); if(!input)return;
 input.type=input.type==='password'?'text':'password';
 button.setAttribute('aria-label',input.type==='password'?'Afficher le secret':'Masquer le secret');
 button.classList.toggle('is-visible',input.type==='text');
});
$('#env-form')?.addEventListener('submit',async e=>{
 e.preventDefault(); const values={};
 $('#env-fields').querySelectorAll('[data-env-key]').forEach(input=>{
  const key=input.dataset.envKey;
  if(input.type==='checkbox') values[key]=input.checked;
  else if(input.value.trim()!=='' || input.type!=='password') values[key]=input.value.trim();
 });
 try{await api('/api/env',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({values})});$('#env-note').textContent='Variables enregistrées dans le fichier .env. Elles seront prises en compte par les prochains lancements du script.';toast('Environnement enregistré.');await loadEnvSettings();}
 catch(err){toast(err.message,true);$('#env-note').textContent=err.message}
});
async function loadTestTemplateOptions(){
 try{const d=await api('/api/templates');const select=$('#test-template-select');if(select)select.innerHTML=(d.templates||[]).map(t=>`<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}</option>`).join('');}
 catch(e){const r=$('#template-test-result');if(r)r.textContent=e.message}
}
$('#template-send-test')?.addEventListener('click',async()=>{
 const button=$('#template-send-test'), result=$('#template-test-result'), id=$('#test-template-select')?.value;
 if(!id)return;button.disabled=true;button.textContent='Envoi en cours…';result.textContent='Connexion au serveur SMTP…';
 try{const r=await api('/api/templates/test-email',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({template_id:id})});result.textContent=`E-mail de test envoyé à ${r.recipient} avec le modèle « ${r.template} ».`;toast('E-mail de test envoyé.')}
 catch(e){result.textContent=e.message;toast(e.message,true)}
 finally{button.disabled=false;button.textContent='Envoyer le mail test'}
});
loadEnvSettings();loadTestTemplateOptions();
