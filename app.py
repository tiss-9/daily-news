from __future__ import annotations
import io
import re
from urllib.parse import urlparse, parse_qs, unquote
import streamlit as st
import source_store as store

st.set_page_config(page_title="Daily Briefing · Sources", page_icon="🗞️", layout="wide")
store.initialize_db()

st.markdown("""
<style>
.block-container {padding-top: 1.35rem; padding-bottom: 2rem; max-width: 1500px;}
.hero {padding: 1.15rem 1.35rem; border-radius: 18px; color: white; background: linear-gradient(115deg,#172554 0%,#1d4ed8 55%,#0f766e 100%); margin-bottom: 1.1rem;}
.hero h1 {color:white; margin:0; font-size:1.8rem;}
.hero p {color:#dbeafe; margin:.35rem 0 0 0;}
.metric-card {padding: 1rem 1.1rem; border-radius: 16px; min-height: 120px; color:white; box-shadow: 0 4px 15px rgba(15,23,42,.10);}
.metric-card .label {font-size:.88rem; opacity:.95;}
.metric-card .number {font-size:2.2rem; font-weight:750; line-height:1.35;}
.metric-card .hint {font-size:.8rem; opacity:.92;}
.card-blue {background:linear-gradient(135deg,#2563eb,#1e40af);}
.card-green {background:linear-gradient(135deg,#059669,#065f46);}
.card-amber {background:linear-gradient(135deg,#f59e0b,#b45309);}
.card-violet {background:linear-gradient(135deg,#8b5cf6,#5b21b6);}
.media-card {border:1px solid rgba(128,128,128,.28);border-radius:14px;padding: .6rem .85rem;margin:.35rem 0 .75rem 0;}
.small-muted {font-size:.83rem; opacity:.75;}
</style>
<div class="hero"><h1>🗞️ The Daily Briefing — Sources</h1><p>Gestion des médias, des flux RSS, des statuts et des sauvegardes locales.</p></div>
""", unsafe_allow_html=True)

# State-backed actions are intentionally persisted immediately to SQLite.
media_rows = store.get_media()
all_links = [link for media in media_rows for link in media["links"]]
all_count = len(all_links)
valid_links = sum(link["status"] == "Validée" for link in all_links)
check_links = sum(link["status"] == "À vérifier" for link in all_links)
check_media = sum(media["status"] == "À vérifier" for media in media_rows)

with st.sidebar:
    st.header("Filtres du tableau")
    table_type = st.selectbox("Type", ["Tous", "France", "International"], key="table_type")
    table_status = st.selectbox("Statut global du média", ["Tous", "Validée", "À vérifier"], key="table_status")
    search = st.text_input("Rechercher média / URL", key="table_search")
    st.divider()
    st.caption("Ces filtres ne changent pas les statistiques du dashboard.")

head_left, head_right = st.columns([5, 1.5])
with head_left:
    st.subheader("Dashboard")
    dash_type = st.radio("Statistiques pour", ["Toutes", "France", "International"], horizontal=True, key="dash_type")
with head_right:
    st.write("")
    st.write("")
    db_bytes = store.get_database_bytes()
    st.download_button("⬇️ Sauvegarder la base", data=db_bytes, file_name="daily_briefing_sources_backup.db", mime="application/x-sqlite3", use_container_width=True, help="Télécharge une copie complète de la base SQLite sur ton ordinateur.")

selected_media = [m for m in media_rows if dash_type == "Toutes" or m["type"] == dash_type]
selected_links = [l for m in selected_media for l in m["links"]]
metric_cols = st.columns(4)
metrics = [
    ("Médias", len(selected_media), f"{sum(m['status']=='À vérifier' for m in selected_media)} à vérifier", "card-blue"),
    ("Liens RSS", len(selected_links), f"{sum(l['status']=='À vérifier' for l in selected_links)} à vérifier", "card-violet"),
    ("Liens validés", sum(l["status"] == "Validée" for l in selected_links), "Statut individuel des URL", "card-green"),
    ("Liens à vérifier", sum(l["status"] == "À vérifier" for l in selected_links), "Statut individuel des URL", "card-amber"),
]
for col, (label, number, hint, color) in zip(metric_cols, metrics):
    with col:
        st.markdown(f'<div class="metric-card {color}"><div class="label">{label}</div><div class="number">{number}</div><div class="hint">{hint}</div></div>', unsafe_allow_html=True)

st.caption(f"Dashboard filtré sur : {dash_type}. {check_media} média(s) à vérifier au total ; les cartes respectent le filtre de type.")
st.divider()

def infer_media_from_url(raw_url: str) -> str:
    """Infer a readable media label from a URL, including Google News site: searches."""
    parsed = urlparse(raw_url.strip())
    host = (parsed.hostname or "").lower()
    known = {
        "www.francetvinfo.fr": "Franceinfo", "francetvinfo.fr": "Franceinfo",
        "www.lemonde.fr": "Le Monde", "lemonde.fr": "Le Monde",
        "www.lesechos.fr": "Les Échos", "lesechos.fr": "Les Échos",
        "www.reuters.com": "Reuters", "reuters.com": "Reuters",
        "www.bbc.co.uk": "BBC News", "feeds.bbci.co.uk": "BBC News", "bbc.com": "BBC News",
        "www.ft.com": "Financial Times", "ft.com": "Financial Times",
        "www.economist.com": "The Economist", "economist.com": "The Economist",
        "www.theguardian.com": "The Guardian", "theguardian.com": "The Guardian",
        "www.bfmtv.com": "BFM", "bfmtv.com": "BFM",
        "www.lefigaro.fr": "Le Figaro", "lefigaro.fr": "Le Figaro",
        "www.latribune.fr": "La Tribune", "latribune.fr": "La Tribune",
    }
    if host in {"news.google.com", "news.google.fr"}:
        query = parse_qs(parsed.query).get("q", [""])[0]
        decoded = unquote(query).lower()
        match = re.search(r"site:([^ +&]+)", decoded)
        if match:
            site = match.group(1).split("/")[0].removeprefix("www.")
            aliases = {"reuters.com":"Reuters", "francetvinfo.fr":"Franceinfo", "lesechos.fr":"Les Échos", "lemonde.fr":"Le Monde", "boursorama.com":"Boursorama", "latribune.fr":"La Tribune", "independent.co.uk":"The Independent", "economist.com":"The Economist", "contrepoints.org":"Contrepoints", "lalettreliberale.fr":"La Lettre Libérale", "lepoint.fr":"Le Point"}
            if site in aliases: return aliases[site]
            return site.split(".")[0].replace("-", " ").title()
    if host in known: return known[host]
    domain = host.removeprefix("www.").split(":")[0]
    label = domain.split(".")[0].replace("-", " ").title()
    return label or "Nouveau média"

with st.expander("➕ Ajouter un lien RSS", expanded=False):
    with st.form("add_link_form", clear_on_submit=True):
        url = st.text_input("URL du flux", placeholder="Colle ici l'URL RSS/Atom…")
        source_type = st.selectbox("Édition", ["France", "International"], help="Choisis l'édition qui utilisera ce flux.")
        submitted = st.form_submit_button("Détecter le média et ajouter le lien", type="primary")
        if submitted:
            try:
                inferred_media = infer_media_from_url(url)
                parsed_url = urlparse(url.strip())
                path_topic = parsed_url.path.rstrip("/").split("/")[-1].replace("_", " ").replace("-", " ").strip()
                topic = path_topic.title() if path_topic and "." not in path_topic else "Flux RSS"
                store.add_link(inferred_media, source_type, url, topic)
                st.success(f"Lien ajouté à {inferred_media}. Statut initial : « À vérifier ».")
                st.rerun()
            except Exception as exc:
                st.error(f"Impossible d'ajouter ce lien : {exc}")

with st.expander("♻️ Restaurer une sauvegarde", expanded=False):
    st.warning("La restauration remplacera la base actuelle. Une copie de la base en place sera créée automatiquement avant le remplacement.")
    uploaded = st.file_uploader("Choisir une sauvegarde SQLite (.db)", type=["db", "sqlite", "sqlite3"], key="restore_upload")
    confirm_restore = st.checkbox("Je confirme vouloir remplacer la base actuelle par cette sauvegarde.", key="confirm_restore")
    if st.button("Valider et restaurer", disabled=not (uploaded and confirm_restore), type="secondary"):
        try:
            store.restore_database(uploaded.getvalue())
            st.success("Sauvegarde restaurée. Une copie de sécurité de l'ancienne base a été conservée à côté de la base active.")
            st.rerun()
        except Exception as exc:
            st.error(f"Restauration refusée : {exc}")

st.subheader("Médias et liens")
st.caption("Le tableau possède ses propres filtres (AND entre Type et Statut global), indépendants du filtre du dashboard.")
visible = []
for m in media_rows:
    haystack = " ".join([m["media"]] + [l["url"] + " " + l.get("topic", "") for l in m["links"]]).lower()
    if table_type != "Tous" and m["type"] != table_type: continue
    if table_status != "Tous" and m["status"] != table_status: continue
    if search.strip() and search.strip().lower() not in haystack: continue
    visible.append(m)
st.write(f"**{len(visible)} média(s)** · **{sum(len(m['links']) for m in visible)} lien(s)** correspondant aux filtres.")

if not visible:
    st.info("Aucun média ne correspond aux filtres sélectionnés.")
for media in visible:
    with st.container(border=True):
        top = st.columns([4, 1.4, 1.8, 1.4])
        with top[0]:
            with st.expander(f"**{media['media']}** · {len(media['links'])} lien(s)", expanded=False):
                st.caption(f"Type : {media['type']}")
                new_global = st.selectbox("Statut global du média", ["Validée", "À vérifier"], index=["Validée", "À vérifier"].index(media["status"]), key=f"media_status_{media['id']}")
                if new_global != media["status"]:
                    store.update_media_status(media["id"], new_global)
                    st.rerun()
                for link in media["links"]:
                    st.markdown("---")
                    st.markdown(f"**{link.get('topic') or 'Lien RSS'}**  \n`{link['url']}`")
                    lc1, lc2, lc3 = st.columns([2.2, 1.2, 1.6])
                    with lc1:
                        new_url = st.text_input("URL", value=link["url"], key=f"url_{link['id']}", label_visibility="collapsed")
                        new_topic = st.text_input("Rubrique", value=link.get("topic", ""), key=f"topic_{link['id']}", label_visibility="collapsed", placeholder="Rubrique")
                    with lc2:
                        new_status = st.selectbox("Statut du lien", ["Validée", "À vérifier"], index=["Validée", "À vérifier"].index(link["status"]), key=f"link_status_{link['id']}")
                    with lc3:
                        if st.button("💾 Enregistrer", key=f"save_{link['id']}", use_container_width=True):
                            try:
                                store.update_link(link["id"], url=new_url, topic=new_topic, status=new_status)
                                st.success("Lien enregistré.")
                                st.rerun()
                            except Exception as exc: st.error(f"Modification refusée : {exc}")
                        if st.button("🗑️ Supprimer le lien", key=f"delete_link_{link['id']}", use_container_width=True):
                            st.session_state[f"confirm_delete_link_{link['id']}"] = True
                        if st.session_state.get(f"confirm_delete_link_{link['id']}"):
                            st.warning("Supprimer uniquement ce lien ?")
                            yes, no = st.columns(2)
                            if yes.button("Confirmer", key=f"yes_link_{link['id']}"):
                                store.delete_link(link["id"]); st.session_state.pop(f"confirm_delete_link_{link['id']}", None); st.rerun()
                            if no.button("Annuler", key=f"no_link_{link['id']}"):
                                st.session_state.pop(f"confirm_delete_link_{link['id']}", None); st.rerun()
        with top[1]:
            st.markdown(f"**{media['type']}**")
            st.caption(f"{len(media['links'])} URL(s)")
        with top[2]:
            color = "🟢" if media["status"] == "Validée" else "🟠"
            st.markdown(f"{color} **{media['status']}**")
            pending_links = sum(l["status"] == "À vérifier" for l in media["links"])
            st.caption(f"{pending_links} lien(s) à vérifier")
        with top[3]:
            if st.button("🗑️ Supprimer média", key=f"delete_media_{media['id']}", use_container_width=True):
                st.session_state[f"confirm_delete_media_{media['id']}"] = True
            if st.session_state.get(f"confirm_delete_media_{media['id']}"):
                st.error(f"Supprimer {media['media']} et tous ses liens ?")
                yes, no = st.columns(2)
                if yes.button("Confirmer", key=f"yes_media_{media['id']}"):
                    store.delete_media(media["id"]); st.session_state.pop(f"confirm_delete_media_{media['id']}", None); st.rerun()
                if no.button("Annuler", key=f"no_media_{media['id']}"):
                    st.session_state.pop(f"confirm_delete_media_{media['id']}", None); st.rerun()

st.divider()
st.caption("La base SQLite est partagée avec le pipeline via source_store.py. Les statuts sont des métadonnées de gestion ; ils ne modifient pas le contenu des flux collectés.")
