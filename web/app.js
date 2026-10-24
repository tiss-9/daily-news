const $ = (selector, root=document) => root.querySelector(selector);
const $$ = (selector, root=document) => [...root.querySelectorAll(selector)];
let allMedia = [];
let stats = {};
let expandedIds = new Set();
let activePage = 'sources';
let campaignItems = [];
function campaignsForMedia(media){return campaignItems.filter(c=>(c.media_ids||[]).includes(media.id)||(c.link_ids||[]).some(id=>(media.links||[]).some(l=>l.id===id)));}
function refreshAutomationFilter(){const el=$('#filter-automation');if(!el)return;const old=el.value;el.innerHTML='<option value="Toutes">Toutes les automatisations</option>'+campaignItems.map(c=>`<option value="${c.id}">${escapeHtml(c.name)}</option>`).join('');if([...el.options].some(o=>o.value===old))el.value=old;}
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
  const selected = allMedia;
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
  $('#overview-total-media').textContent = allMedia.length;
  $('#overview-total-links').textContent = allMedia.reduce((n,m)=>n+(m.links||[]).length,0);
  $('#overview-pending-media').textContent = stats.media_pending ?? '—';
}
function filteredMedia() {
  const automation = $('#filter-automation').value;
  const status = $('#filter-status').value;
  const search = $('#filter-search').value.trim().toLocaleLowerCase('fr');
  return allMedia.filter(m => {
    if (automation !== 'Toutes' && !campaignsForMedia(m).some(c=>String(c.id)===automation)) return false;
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
  const assigned = campaignsForMedia(media).map(c=>c.name);
  const assignmentLabel = assigned.length ? assigned.map(escapeHtml).join(' · ') : 'Aucune automatisation';
  const flag = assigned.length ? '<span class="flag">✦</span>' : '<span class="flag">○</span>'; 
  return `<article class="media-card ${expanded?'expanded':''}" data-media-id="${media.id}">
    <div class="media-row">
      <button type="button" class="media-title toggle-media" aria-expanded="${expanded}">${icon('chevron')}<span class="media-name">${escapeHtml(media.media)}</span><span class="link-count">· ${media.links.length} lien${media.links.length>1?'s':''}</span></button>
      <div class="media-type">${flag}${assignmentLabel}<small>${media.links.length} URL${media.links.length>1?'(s)':'(s)'}</small></div>
      <div class="media-status"><span class="status-pill ${statusClass(media.status)}">${escapeHtml(media.status)}</span><span class="status-summary">${summary}</span></div>
      <div class="media-actions"><button type="button" class="button delete-media">${icon('trash')} Supprimer média</button></div>
    </div>
    <div class="media-details" aria-hidden="${!expanded}" ${expanded ? '' : 'inert'}>
      <div class="media-details-inner">
        <div class="media-details-head">Automatisations : ${assignmentLabel} <span>·</span> ${media.links.length} source(s) associée(s)</div>
        <div class="links-grid">${media.links.map(link=>renderLink(link,media)).join('')}</div>
        <form class="inline-add" data-media-id="${media.id}"><label>Nouvelle URL RSS / Atom<input name="url" type="url" required placeholder="https://…"></label><label>Rubrique (facultatif)<input name="topic" placeholder="Ex. Économie"></label><button class="button button-primary" type="submit">${icon('plus')} Ajouter au média</button></form>
      </div>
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
    updateStats(); renderMediaList(); if(typeof renderDashboardCampaigns==='function') renderDashboardCampaigns(); if(typeof refreshCampaignSourceCounts==='function') refreshCampaignSourceCounts();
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
  $('#head-actions').hidden = page === 'settings' || page === 'automation' || page === 'templates'; if(page==='automation' && typeof loadCampaigns==='function') loadCampaigns();
}
async function downloadBackup() {
  try { const response = await fetch('/api/backup'); if (!response.ok) {const d=await response.json().catch(()=>({}));throw new Error(d.detail||'Échec de la sauvegarde.');}
    const blob = await response.blob(); const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href=url; a.download='daily_briefing_sources_backup.db'; a.click(); URL.revokeObjectURL(url); toast('Sauvegarde SQLite téléchargée.');
  } catch(e) { toast(e.message,true); }
}
function resetFilters(){ $('#filter-automation').value='Toutes';$('#filter-status').value='Tous';$('#filter-search').value='';updateStats();renderMediaList(); }
$$('.nav-item').forEach(btn=>btn.addEventListener('click',()=>showPage(btn.dataset.page)));
['filter-automation','filter-status','filter-search'].forEach(id=>$('#'+id).addEventListener(id==='filter-search'?'input':'change',renderMediaList));
$('#reset-filters').addEventListener('click',resetFilters);
$('#open-add').addEventListener('click',()=>$('#add-dialog').showModal());
$$('[data-close]').forEach(btn=>btn.addEventListener('click',()=>$('#'+btn.dataset.close).close()));
$('#backup-top').addEventListener('click',downloadBackup); $('#backup-button').addEventListener('click',downloadBackup);
$('#add-form').addEventListener('submit',async e=>{e.preventDefault();const btn=$('button[type="submit"]',e.currentTarget);btn.disabled=true;
  try {const result=await api('/api/links',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url:$('#add-url').value,source_type:'France',media:$('#add-media').value,topic:$('#add-topic').value})});$('#add-dialog').close();e.currentTarget.reset();await refresh();toast(`Lien ajouté à ${result.media} · statut initial : À vérifier.`);}
  catch(err){toast(err.message,true)}finally{btn.disabled=false;}
});
$('#media-list').addEventListener('click',async e=>{
  const toggle=e.target.closest('.toggle-media');
  if(toggle){
    // Garder la carte dans le DOM : la hauteur peut ainsi s'animer sans saut.
    const card=toggle.closest('.media-card');
    const details=$('.media-details',card);
    const id=Number(card.dataset.mediaId);
    const expanded=!expandedIds.has(id);
    if(expanded)expandedIds.add(id);else expandedIds.delete(id);
    card.classList.toggle('expanded',expanded);
    toggle.setAttribute('aria-expanded',String(expanded));
    details.setAttribute('aria-hidden',String(!expanded));
    details.inert=!expanded;
    return;
  }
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
 const buttons=[$('#check-rss'),$('#check-rss-settings')].filter(Boolean);const originalLabels=buttons.map(b=>b.textContent);buttons.forEach(b=>{b.disabled=true;b.textContent='Contrôle en cours…'});
 const wrap=$('#rss-progress-wrap');wrap?.classList.remove('hidden');
 try{
   await api('/api/rss/check',{method:'POST'});
   let state;
   do {
     await new Promise(resolve=>setTimeout(resolve,700));
     state=await api('/api/rss/check-progress');
     const total=Number(state.total||0), completed=Number(state.completed||0), pct=total?Math.round(completed/total*100):0;
     $('#rss-progress-label').textContent=state.running?'Vérification des flux RSS…':(state.error?'Contrôle interrompu':'Contrôle terminé');
     $('#rss-progress-count').textContent=`${completed} / ${total}`;
     $('#rss-progress-bar').style.width=`${pct}%`;
     $('#rss-progress-detail').textContent=total?`${pct}% · ${Math.max(0,total-completed)} source(s) restante(s). Les statuts sont synchronisés avec la liste et le tableau de bord.`:'Préparation de la liste des flux…';
     await refresh();
   } while(state.running);
   if(state.error)throw new Error(state.error);
   const summary=state.summary||{};
   $('#rss-last-run').textContent=`Dernier contrôle : ${state.finished_at?new Date(state.finished_at).toLocaleString('fr-FR'):'—'} · ${state.completed} flux vérifiés · ${summary.ok||0} accessibles`;
   await refresh();toast(`Contrôle terminé : ${summary.ok||0}/${state.completed} flux accessibles.`);
 }catch(e){toast(e.message,true)}finally{buttons.forEach((b,i)=>{b.disabled=false;b.textContent=originalLabels[i]});}
}
$('#check-rss')?.addEventListener('click',runRssCheck);$('#check-rss-settings')?.addEventListener('click',runRssCheck);
let emailTemplates=[];
async function loadTemplates(){try{const d=await api('/api/templates');emailTemplates=d.templates||[];$('#template-select').innerHTML=emailTemplates.map(t=>`<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}</option>`).join('');if(emailTemplates.length)fillTemplate(emailTemplates[0].id)}catch(e){toast(e.message,true)}}
function fillTemplate(id){const t=emailTemplates.find(x=>x.id===id);if(!t)return;$('#template-name').value=t.name;$('#template-description').value=t.description||'';$('#template-html').value=t.html;renderTemplatePreview()}
$('#template-select')?.addEventListener('change',e=>fillTemplate(e.target.value));
$('#template-save')?.addEventListener('click',async()=>{const id=$('#template-select').value;if(!id)return;const payload={id,name:$('#template-name').value.trim(),description:$('#template-description').value.trim(),html:$('#template-html').value};try{await api(`/api/templates/${encodeURIComponent(id)}`,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});await loadTemplates();$('#template-select').value=id;fillTemplate(id);toast('Template enregistré.')}catch(e){toast(e.message,true)}});
function renderTemplatePreview(){const frame=$('#template-preview-frame');if(!frame)return;const sample=$('#template-html').value.replaceAll('{{ briefing_title }}','Votre briefing quotidien').replaceAll('{{ briefing_date }}',new Date().toLocaleDateString('fr-FR')).replaceAll('{{ briefing_content }}','<h2>À retenir</h2><p>Exemple de contenu du briefing pour prévisualiser le rendu.</p><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p><img src="https://placehold.co/600x180/e8edf5/243247?text=The+Daily+Briefing" alt="Illustration de démonstration" style="max-width:100%;height:auto">');frame.srcdoc=sample;}
$('#template-preview')?.addEventListener('click',renderTemplatePreview);$('#template-html')?.addEventListener('input',renderTemplatePreview);

function campaignPayloadFromForm(){
  // Media entier -> media_ids ; selection partielle -> link_ids.
  // Evite d'inclure des liens decochés via le media parent cote serveur.
  const checkedMedia=[];
  const checkedLinks=[];
  $$('.campaign-source', $('#campaign-sources')).forEach(source=>{
    const mediaCheckbox=$('.campaign-media-check',source);
    const links=$$('.campaign-link-check',source);
    const selected=links.filter(box=>box.checked);
    if(links.length && selected.length===links.length){
      checkedMedia.push(Number(mediaCheckbox.value));
    }else{
      checkedLinks.push(...selected.map(box=>Number(box.value)));
    }
  });
  const weekdays=$$('#campaign-weekdays input:checked').map(x=>Number(x.value));
  return {name:$('#campaign-name').value.trim(),subtitle:$('#campaign-subtitle').value.trim(),template_id:$('#campaign-template').value,frequency:$('#campaign-frequency').value,send_time:$('#campaign-time').value,weekdays,recipients:$('#campaign-recipients').value,media_ids:checkedMedia,link_ids:checkedLinks,enabled:$('#campaign-enabled').checked};
}
// Compter les flux selectionnes via leur media parent ET via leurs IDs individuels.
// Une campagne peut stocker 24 media_ids et 0 link_ids : cela ne signifie
// jamais qu'elle dispose de zero flux RSS.
function campaignSourceCounts(c){
  const selectedMedia=new Set((c.media_ids||[]).map(Number));
  const selectedLinks=new Set((c.link_ids||[]).map(Number));
  const effectiveLinks=new Set();
  let effectiveMediaCount=0;
  for(const media of allMedia){
    let included=false;
    for(const link of media.links||[]){
      if(selectedMedia.has(Number(media.id))||selectedLinks.has(Number(link.id))){
        effectiveLinks.add(Number(link.id));
        included=true;
      }
    }
    if(included||selectedMedia.has(Number(media.id)))effectiveMediaCount++;
  }
  return {
    mediaCount: allMedia.length?effectiveMediaCount:selectedMedia.size,
    linkCount: allMedia.length?effectiveLinks.size:selectedLinks.size
  };
}
function refreshCampaignSourceCounts(){
  $$('.campaign-card [data-campaign-source-count]').forEach(label=>{
    const c=campaignItems.find(c=>c.id===Number(label.dataset.campaignSourceCount));
    if(!c)return;
    const {mediaCount,linkCount}=campaignSourceCounts(c);
    label.textContent=`${mediaCount} média(s) · ${linkCount} lien(s)`;
  });
}
function campaignCard(c){const {mediaCount,linkCount}=campaignSourceCounts(c);const status=c.last_status||'Aucun test effectué';return `<article class="campaign-card glass"><div class="campaign-card-head"><div class="campaign-icon">✦</div><div><h3>${escapeHtml(c.name)}</h3><div class="campaign-card-sub">${escapeHtml((emailTemplates.find(t=>t.id===c.template_id)||{}).name||c.template_id)}</div></div><span class="campaign-state ${c.enabled?'enabled':''}">${c.enabled?'Activée':'Désactivée'}</span></div><div class="campaign-meta"><div><span>Fréquence</span><strong>${({daily:'Tous les jours',weekdays:'Jours ouvrés',weekly:'Chaque semaine',custom:'Jours choisis'})[c.frequency]||c.frequency}</strong></div><div><span>Heure</span><strong>${escapeHtml(c.send_time)}</strong></div><div><span>Sources sélectionnées</span><strong data-campaign-source-count="${c.id}">${mediaCount} média(s) · ${linkCount} lien(s)</strong></div><div><span>Destinataires</span><strong>${(c.recipients||'').split(',').filter(x=>x.trim()).length||0}</strong></div></div><div class="campaign-last-status">${escapeHtml(status)}</div><div class="campaign-actions"><button class="button button-secondary campaign-edit" data-id="${c.id}">Configurer</button><button class="button button-primary campaign-send" data-id="${c.id}">▶ Lancer manuellement</button><button class="button button-ghost campaign-delete" data-id="${c.id}" aria-label="Supprimer">Supprimer</button></div><div class="campaign-send-progress" data-send-progress="${c.id}" aria-live="polite"><div class="campaign-send-progress-inner"></div></div></article>`}
// Maçonnerie : chaque campagne reste dans sa colonne indépendante.
// Une carte allongée ne réserve jamais une ligne vide sous sa voisine.
const campaignMobileLayout = window.matchMedia('(max-width: 760px)');
function renderCampaignColumns(items){
  const count = campaignMobileLayout.matches ? 1 : 2;
  const columns = Array.from({length: count}, () => []);
  items.forEach((campaign, index) => {
    columns[index % count].push(campaignCard(campaign));
  });
  return columns.map((cards, index) => `<div class="campaign-masonry-column" data-campaign-column="${index}">${cards.join('')}</div>`).join('');
}
function refreshCampaignColumns(){
  const grid = $('#campaign-grid');
  if (!grid || !campaignItems.length) return;
  grid.innerHTML = renderCampaignColumns(campaignItems);
  renderSendJob();
}
campaignMobileLayout.addEventListener('change', refreshCampaignColumns);
async function loadCampaigns(){try{const d=await api('/api/campaigns');campaignItems=d.campaigns||[];refreshAutomationFilter();renderMediaList();$('#campaign-grid').innerHTML=campaignItems.length?renderCampaignColumns(campaignItems):'<div class="settings-card glass"><h2>Aucune automatisation</h2><p>Crée ta première campagne avec le bouton +.</p></div>';renderDashboardCampaigns();renderSendJob();}catch(e){$('#campaign-grid').innerHTML=`<div class="settings-card glass">${escapeHtml(e.message)}</div>`}}
function renderDashboardCampaigns(){const box=$('#dashboard-campaign-metrics');if(!box)return;box.innerHTML=campaignItems.length?campaignItems.map(c=>{const selectedMedia=new Set(c.media_ids||[]);const selectedLinks=new Set(c.link_ids||[]);const campaignLinks=allMedia.flatMap(m=>(m.links||[]).filter(l=>selectedLinks.has(l.id)||selectedMedia.has(m.id)));const mediaCount=allMedia.filter(m=>selectedMedia.has(m.id)||(m.links||[]).some(l=>selectedLinks.has(l.id))).length;const linkCount=campaignLinks.length;const verifiedCount=campaignLinks.filter(l=>l.status==='Validée').length;const verifiedPercent=linkCount?Math.round(verifiedCount/linkCount*100):0;const recipientCount=(c.recipients||'').split(',').filter(x=>x.trim()).length;return `<article class="campaign-card glass dashboard-campaign-card"><div class="campaign-card-head"><div class="campaign-icon">✦</div><div><h3>${escapeHtml(c.name)}</h3><div class="campaign-card-sub">${c.enabled?'Automatisation activée':'Automatisation désactivée'}</div></div><span class="campaign-state ${c.enabled?'enabled':''}">${c.enabled?'Activée':'Désactivée'}</span></div><div class="dashboard-campaign-stats"><div><span>Médias sources</span><strong>${mediaCount}</strong></div><div><span>Liens RSS</span><strong>${linkCount}</strong></div><div><span>Destinataires</span><strong>${recipientCount}</strong></div><div><span>Envois effectués</span><strong>${Number(c.sent_count||0)}</strong></div></div><div class="campaign-verification"><div class="campaign-verification-label"><span>Sources vérifiées par l’automatisation</span><strong>${verifiedPercent}% <small>(${verifiedCount}/${linkCount})</small></strong></div><div class="campaign-verification-track"><i style="width:${verifiedPercent}%"></i></div></div><div class="campaign-last-status">${escapeHtml(c.last_status||'Aucun envoi enregistré')}</div></article>`}).join(''):'<div class="settings-card glass"><h2>Aucune campagne</h2><p>Crée une automatisation pour afficher ses indicateurs ici.</p></div>'}
function syncCampaignMediaCheckbox(source){
  const mediaCheckbox=$('.campaign-media-check',source);
  const links=$$('.campaign-link-check',source);
  const checkedCount=links.filter(input=>input.checked).length;
  mediaCheckbox.disabled=links.length===0;
  mediaCheckbox.checked=links.length>0 && checkedCount===links.length;
  mediaCheckbox.indeterminate=checkedCount>0 && checkedCount<links.length;
}
function populateCampaignSources(campaign=null){
  const selectedMedia=new Set(campaign?.media_ids||[]);
  const selectedLinks=new Set(campaign?.link_ids||[]);
  const host=$('#campaign-sources');
  host.innerHTML=allMedia.map(m=>{
    const entireMedia=selectedMedia.has(m.id);
    return `<div class="campaign-source" data-media-id="${m.id}"><div class="campaign-source-head"><input class="campaign-media-check" type="checkbox" value="${m.id}" ${entireMedia?'checked':''} aria-label="Sélectionner tous les liens de ${escapeHtml(m.media)}"><span>${escapeHtml(m.media)} <small>· ${m.links.length} lien(s)</small></span><button class="source-expand" type="button" data-source="${m.id}">⌄</button></div><div class="campaign-link-options hidden" data-options="${m.id}">${m.links.map(l=>`<label class="campaign-link-option"><input class="campaign-link-check" type="checkbox" value="${l.id}" ${entireMedia||selectedLinks.has(l.id)?'checked':''}><span>${escapeHtml(l.topic||l.url)}<br><small>${escapeHtml(l.url)}</small></span></label>`).join('')}</div></div>`;
  }).join('')||'<p>Aucun média disponible.</p>';
  $$('.campaign-source',host).forEach(syncCampaignMediaCheckbox);
}
function openCampaign(c=null){$('#campaign-form').reset();$('#campaign-id').value=c?.id||'';$('#campaign-dialog-title').textContent=c?'Configurer '+c.name:'Nouvelle automatisation';$('#campaign-name').value=c?.name||'';$('#campaign-subtitle').value=c?.subtitle||'';$('#campaign-template').innerHTML=emailTemplates.map(t=>`<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}</option>`).join('');$('#campaign-template').value=c?.template_id||emailTemplates[0]?.id||'classic';$('#campaign-frequency').value=c?.frequency||'daily';$('#campaign-time').value=c?.send_time||'08:00';$('#campaign-recipients').value=c?.recipients||'';$('#campaign-enabled').checked=!!c?.enabled;$('#campaign-weekdays').classList.toggle('hidden',!['custom','weekly'].includes($('#campaign-frequency').value));$('#campaign-weekdays').querySelectorAll('input').forEach(x=>x.checked=(c?.weekdays||[]).includes(Number(x.value)));populateCampaignSources(c);$('#campaign-note').textContent='';$('#campaign-dialog').classList.toggle('campaign-is-new',!c);$('#campaign-dialog').showModal();if(c)refreshActivityLogs();else $('#campaign-activity-logs').innerHTML='';}
$('#campaign-create')?.addEventListener('click',()=>openCampaign());
$('#campaign-frequency')?.addEventListener('change',e=>$('#campaign-weekdays').classList.toggle('hidden',!['custom','weekly'].includes(e.target.value)));
// Le parent selectionne tous ses flux ; les liens individuels synchronisent
// le parent (coché, décoché ou état indéterminé).
$('#campaign-sources')?.addEventListener('change',e=>{
  const source=e.target.closest('.campaign-source');
  if(!source)return;
  if(e.target.matches('.campaign-media-check')){
    $$('.campaign-link-check',source).forEach(link=>{link.checked=e.target.checked;});
  }
  if(e.target.matches('.campaign-media-check, .campaign-link-check')){
    syncCampaignMediaCheckbox(source);
  }
});
$('#campaign-sources')?.addEventListener('click',e=>{const b=e.target.closest('.source-expand');if(!b)return;const box=$(`#campaign-sources [data-options="${b.dataset.source}"]`);box.classList.toggle('hidden');b.textContent=box.classList.contains('hidden')?'⌄':'⌃'});
$('#campaign-form')?.addEventListener('submit',async e=>{e.preventDefault();const id=$('#campaign-id').value;const payload=campaignPayloadFromForm();try{const r=await api(id?`/api/campaigns/${id}`:'/api/campaigns',{method:id?'PUT':'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});$('#campaign-dialog').close();await loadCampaigns();toast('Automatisation enregistrée.');}catch(err){$('#campaign-note').textContent=err.message;toast(err.message,true)}});
$('#campaign-grid')?.addEventListener('click',async e=>{const edit=e.target.closest('.campaign-edit'),send=e.target.closest('.campaign-send'),del=e.target.closest('.campaign-delete');if(edit){openCampaign(campaignItems.find(c=>c.id===Number(edit.dataset.id)));return}if(send){const campaign=campaignItems.find(c=>c.id===Number(send.dataset.id));const count=(campaign?.recipients||'').split(',').filter(x=>x.trim()).length;if(!count){toast('Configure au moins un destinataire avant l’envoi.',true);return}send.disabled=true;try{await api(`/api/campaigns/${send.dataset.id}/send`,{method:'POST'});await pollSendJobs()}catch(err){toast(err.message,true)}finally{if(!lastSendJobs[String(send.dataset.id)]?.running)send.disabled=false}return}if(del&&confirm('Supprimer cette automatisation ?')){try{await api(`/api/campaigns/${del.dataset.id}`,{method:'DELETE'});await loadCampaigns();toast('Automatisation supprimée.')}catch(err){toast(err.message,true)}}});

async function refreshActivityLogs(){const box=$('#campaign-activity-logs');if(!box)return;try{const campaignId=$('#campaign-id')?.value;if(!campaignId)return;const data=await api(`/api/activity-logs?campaign_id=${encodeURIComponent(campaignId)}`);if($('#campaign-id')?.value!==campaignId)return;box.innerHTML=(data.logs||[]).length?data.logs.map(log=>{const details=log.details||{};const trace=details.traceback||'';const extra=Object.entries(details).filter(([k])=>k!=='traceback').map(([k,v])=>`${k}: ${typeof v==='string'?v:JSON.stringify(v)}`).join('\n');return `<article class="activity-log terminal-log ${String(log.kind||'').startsWith('error')?'terminal-error':''}"><time>${escapeHtml(log.time||'')}</time><strong>[${escapeHtml(log.kind||'INFO')}]</strong><pre>${escapeHtml(log.message||'')}</pre>${extra?`<pre class="terminal-details">${escapeHtml(extra)}</pre>`:''}${trace?`<details><summary>Traceback Python complet</summary><pre class="terminal-trace">${escapeHtml(trace)}</pre></details>`:''}</article>`}).join(''):'<p class="activity-empty">Aucun log enregistré. Lance une action pour capturer les diagnostics.</p>';}catch(e){box.innerHTML=`<pre class="terminal-trace">Erreur de lecture des logs: ${escapeHtml(e.message)}</pre>`}}
$('#activity-refresh')?.addEventListener('click',refreshActivityLogs);
$('#env-test-email')?.addEventListener('click',async()=>{const b=$('#env-test-email'),note=$('#env-test-email-note');b.disabled=true;b.textContent='Envoi en cours…';note.textContent='Connexion au serveur SMTP…';try{const r=await api('/api/env/test-email',{method:'POST'});note.textContent=r.message;toast(r.message);await refreshActivityLogs()}catch(e){note.textContent=e.message;toast(e.message,true);await refreshActivityLogs()}finally{b.disabled=false;b.textContent='Envoyer un e-mail de test'}});
const campaignDialog=$('#campaign-dialog');if(campaignDialog){const observer=new MutationObserver(()=>{if(campaignDialog.open && $('#campaign-id')?.value)refreshActivityLogs()});observer.observe(campaignDialog,{attributes:true,attributeFilter:['open']});campaignDialog.addEventListener('close',()=>{});}
setInterval(()=>{if($('#campaign-dialog')?.open && $('#campaign-id')?.value)refreshActivityLogs()},5000);
loadTemplates().then(()=>{loadCampaigns();});

showPage('sources');refresh();

// Configuration des variables d'environnement (les secrets ne sont jamais renvoyés au navigateur).
async function loadEnvSettings(){const host=$('#env-fields');if(!host)return;try{const data=await api('/api/env');host.innerHTML=Object.entries(data.fields).map(([key,f])=>`<label class="field env-field"><span>${escapeHtml(f.label)} <small>${escapeHtml(key)}</small></span>${f.type==='boolean'?`<input type="checkbox" name="${key}" ${String(f.value).toLowerCase()==='true'?'checked':''}>`: `<input name="${key}" type="${f.type==='secret'?'password':f.type==='number'?'number':'text'}" value="${escapeHtml(f.value||'')}" placeholder="${f.type==='secret'?(f.configured?'Déjà configuré — vide pour conserver':'Saisir une clé'):'Valeur'}" ${f.type==='secret'?'autocomplete="new-password"':''}>`}</label>`).join('');}catch(e){host.textContent=e.message;}}
$('#env-form')?.addEventListener('submit',async e=>{e.preventDefault();const values={};$('#env-fields').querySelectorAll('[name]').forEach(el=>values[el.name]=el.type==='checkbox'?el.checked:el.value);try{const r=await api('/api/env',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({values})});$('#env-note').textContent=r.message;toast('Environnement enregistré.');}catch(err){$('#env-note').textContent=err.message;toast(err.message,true)}});
loadEnvSettings();

// Suivi global : la tâche continue sur le serveur lors des changements d’onglet.
// La reduction est independante pour chaque campagne et ne stoppe aucun traitement.
const collapsedCampaignRuns=new Set();
let lastSendJobs = {};
let sendJobsInitialized = false;
function showSendJobDialog(){const d=$('#send-job-dialog');if(d&&!d.open)d.showModal()}
// Un run termine ne doit jamais relancer les effets geometriques, meme si
// une ancienne entree de suivi contient encore running=true.
function isCampaignJobRunning(job){
 return Boolean(job && job.running === true && job.done !== true && !job.finished_at && !job.cancelled && !job.error);
}
function renderSendJob(){
 const jobs=Object.values(lastSendJobs);
 // Un suivi par campagne, uniquement dans sa propre carte.
 document.querySelectorAll('[data-send-progress]').forEach(panel=>{
   const id=Number(panel.dataset.sendProgress),job=lastSendJobs[String(id)];
   const card=panel.closest('.campaign-card');
   const sendButton=card?.querySelector('.campaign-send');
   const running=isCampaignJobRunning(job);
   if(sendButton){sendButton.disabled=running;sendButton.textContent=running?'◈ Envoi en cours':'▶ Lancer manuellement';}
   const inner=panel.querySelector('.campaign-send-progress-inner');
   if(!job){
     panel.classList.remove('expanded','is-running','is-collapsed');
     panel.removeAttribute('data-run-state');inner.innerHTML='';
     return;
   }
   const collapsed=collapsedCampaignRuns.has(id);
   panel.classList.toggle('expanded',true);
   panel.classList.toggle('is-running',running);
   panel.classList.toggle('is-collapsed',collapsed);
   panel.dataset.runState=running?'running':'finished';
   const pct=Math.max(0,Math.min(100,Number(job.progress||0)));
   const state=job.cancelled?'Annulé':job.cancel_requested&&running?'Annulation demandée':running?'En cours':job.error?'Échec':'Terminé';
   const stage=job.error||job.stage||'Préparation…';
   const runTime=job.started_at?new Date(job.started_at).toLocaleString('fr-FR'):'Date inconnue';
   const origin=job.origin==='scheduled'?'Automatique':'Manuel';
   const glyph=running?'✦':job.cancelled?'−':job.error?'×':'✓';
   // Ne pas recreer l'animation a chaque polling : mise a jour seulement en cas de changement.
   const key=JSON.stringify([state,stage,pct,runTime,origin,Boolean(job.cancel_requested),job.finished_at||'',job.name||'']);
   if(inner.dataset.renderKey!==key){
     inner.dataset.renderKey=key;
     inner.innerHTML=`<div class="campaign-progress-summary"><span class="campaign-progress-summary-status">${escapeHtml(state)} · ${pct}%</span><button type="button" class="campaign-progress-toggle" data-progress-toggle="${id}" aria-expanded="${!collapsed}" aria-label="${collapsed?'Développer':'Réduire'} le suivi de ${escapeHtml(job.name||'la campagne')}">${collapsed?'Afficher le suivi ▾':'Réduire ▴'}</button></div><div class="campaign-progress-body"><div class="campaign-progress-content"><div class="campaign-progress-meta">Dernier lancement : ${escapeHtml(runTime)} · ${escapeHtml(origin)}</div><div class="campaign-progress-head"><span class="campaign-progress-orbit" aria-hidden="true">${glyph}</span><span class="campaign-progress-stage">${escapeHtml(stage)}</span><strong>${pct}%</strong></div><div class="campaign-progress-line"><div class="campaign-progress-track" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100" aria-label="Progression de ${escapeHtml(job.name||'la campagne')}"><i style="width:${pct}%"></i></div>${running?`<button type="button" class="button button-danger campaign-progress-cancel" ${job.cancel_requested?'disabled':''}>${job.cancel_requested?'Arrêt demandé':'Stop'}</button>`:''}</div><div class="campaign-progress-foot"><span>${escapeHtml(state)}</span><span>${escapeHtml(job.finished_at?'Fin : '+new Date(job.finished_at).toLocaleString('fr-FR'):'Traitement en arrière-plan')}</span></div></div></div>`;
   }
   // Le contenu peut avoir ete rerendu a cause de l'etape courante.
   // Le bouton se synchronise sans remonter/cacher les autres cartes.
   const toggle=inner.querySelector('.campaign-progress-toggle');
   if(toggle){
     toggle.setAttribute('aria-expanded',String(!collapsed));
     toggle.textContent=collapsed?'Afficher le suivi ▾':'Réduire ▴';
     toggle.setAttribute('aria-label',`${collapsed?'Développer':'Réduire'} le suivi de ${job.name||'la campagne'}`);
   }
 });
 const widget=$('#send-job-widget');const active=jobs.filter(isCampaignJobRunning);
 if(widget){widget.classList.toggle('hidden',!active.length);if(active.length){widget.innerHTML=`<button class="send-job-chip" type="button">◈ ${active.length} envoi${active.length>1?'s':''} en cours · ${escapeHtml(active.map(j=>j.name).join(', '))}</button>`;widget.querySelector('button').onclick=()=>{document.querySelector('[data-page="automation"]')?.click();};}}
 for(const job of jobs){if(sendJobsInitialized&&job.done&&!job._notified){job._notified=true;if(job.error)toast(`Échec de ${job.name} : ${job.error}`,true);else if(job.cancelled)toast(`Envoi annulé : ${job.name}`);else toast(job.result?.message||`Envoi terminé : ${job.name}`);loadCampaigns();}}
}
// Event delegation : les panneaux sont reconstruits apres certains rafraichissements.
$('#campaign-grid')?.addEventListener('click',e=>{
  const toggle=e.target.closest('[data-progress-toggle]');
  if(toggle){
    const id=Number(toggle.dataset.progressToggle);
    if(collapsedCampaignRuns.has(id))collapsedCampaignRuns.delete(id);
    else collapsedCampaignRuns.add(id);
    renderSendJob();
    return;
  }
  const stop=e.target.closest('.campaign-progress-cancel');
  if(stop){
    const id=Number(stop.closest('[data-send-progress]')?.dataset.sendProgress);
    if(Number.isFinite(id))requestSendCancel(id);
  }
});
async function pollSendJobs(){try{const data=await api('/api/campaigns/send-jobs');for(const [id,j] of Object.entries(data.jobs||{})){if(lastSendJobs[id]?._notified)j._notified=true;}lastSendJobs=data.jobs||{};renderSendJob();sendJobsInitialized=true}catch(e){console.warn('Suivi des envois:',e.message)}}
async function requestSendCancel(id){try{await api(`/api/campaigns/${id}/cancel`,{method:'POST'});await pollSendJobs()}catch(e){toast(e.message,true)}}
$('#send-job-close')?.addEventListener('click',()=>$('#send-job-dialog').close());
$('#send-job-minimize')?.addEventListener('click',()=>$('#send-job-dialog').close());
setInterval(pollSendJobs,1600);pollSendJobs();
