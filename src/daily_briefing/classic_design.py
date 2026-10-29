"""Rendu du template Classic Design à partir des données éditoriales existantes."""
from __future__ import annotations
import html
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from . import storage

ROOT=storage.PROJECT_ROOT
TEMPLATE_ID='classic-design'
ASSET_DIR=ROOT/'web'/'assets'/'classic-design'
INLINE_ASSETS={f'design_icon_{i}':(f'classic-design-metric-{i}@dailybriefing',f'metric-{i}.jpg') for i in range(1,4)}
TAG_RE=re.compile(r'{{\s*([a-zA-Z][a-zA-Z0-9_]*)\s*}}')


def supported_tags() -> set[str]:
    tags={'briefing_title','briefing_subtitle','briefing_date','hero_image_block'} | set(INLINE_ASSETS)
    for i in range(1,4):tags.update({f'metric_{i}_number',f'metric_{i}_label'})
    for i in range(1,6):tags.update({f'article_{i}_{field}' for field in ('image_block','media','topic','title','summary','url')})
    for i in range(1,16):tags.update({f'brief_{i}_{field}' for field in ('media','text','url')})
    return tags


def required_tags() -> set[str]:
    return supported_tags()-set(INLINE_ASSETS)


def validate_template(template: str) -> None:
    found=set(TAG_RE.findall(template or ''))
    remainder=TAG_RE.sub('',template or '')
    if '{{' in remainder or '}}' in remainder:
        raise ValueError('Une balise est mal formée ; utilise la forme {{ nom_de_balise }}.')
    missing=sorted(required_tags()-found)
    unknown=sorted(found-supported_tags())
    if missing:
        shown=', '.join('{{ '+x+' }}' for x in missing[:6])
        suffix=f' et {len(missing)-6} autre(s)' if len(missing)>6 else ''
        raise ValueError(f'Balises requises manquantes : {shown}{suffix}.')
    if unknown:
        raise ValueError('Balises inconnues : '+', '.join('{{ '+x+' }}' for x in unknown[:8])+'.')


def _text(value: object) -> str:
    return html.escape(str(value if value is not None else ''),quote=True)


def _rich(value: object) -> str:
    # Accepte uniquement le gras Markdown, après échappement de tout HTML brut.
    text=_text(value).replace('\r\n','\n').replace('\r','\n')
    text=re.sub(r'\*\*([^*\n]+)\*\*',r'<strong style="font-weight:700;color:#151515;">\1</strong>',text)
    return text.replace('\n','<br>')


def _http_url(value: object, *, required: bool=False) -> str:
    raw=str(value or '').strip()
    try:parsed=urlparse(raw)
    except ValueError:parsed=None
    valid=bool(parsed and parsed.scheme.lower() in ('http','https') and parsed.hostname and not re.search(r'[\s\x00-\x1f]',raw))
    if not valid:
        if required:raise ValueError('Une URL de source ou d’image est absente ou invalide.')
        return ''
    return html.escape(raw,quote=True)


def _image_url(value: object, mode: str, *, required: bool=False) -> str:
    raw=str(value or '').strip()
    # Local demo assets are used only in the sandboxed preview, never in email.
    if mode=='preview-web' and raw.startswith('/assets/classic-design/') and '..' not in raw:return _text(raw)
    if mode=='preview-file' and raw.startswith('web/assets/classic-design/') and '..' not in raw:return _text(raw)
    return _http_url(raw,required=required)


def render(template: str, data: dict, campaign: dict, *, mode: str='email', date_text: str | None=None) -> str:
    if mode not in ('email','preview-web','preview-file'):raise ValueError('Mode de rendu inconnu.')
    validate_template(template)
    metrics=data.get('metrics') or []
    articles=data.get('top_5') or []
    briefs=data.get('flashs') or []
    if len(metrics)!=3 or len(articles)!=5 or len(briefs)!=15:
        raise ValueError('Classic Design attend 3 chiffres, 5 analyses et 15 brèves.')
    photo=data.get('photo') or {}
    image=_image_url(photo.get('image'),mode,required=True)
    photo_link=_http_url(photo.get('link')) or image
    # get_artwork_image fournit déjà une légende échappée dans l'ancien pipeline.
    caption=_text(html.unescape(str(photo.get('caption') or '')))
    label=_text(html.unescape(str(photo.get('label') or 'Œuvre du jour')))
    hero=f'''<tr><td style="padding:0 0 6px;"><a href="{photo_link}" style="text-decoration:none;"><img src="{image}" width="600" alt="{caption}" style="display:block;width:100%;max-width:600px;height:auto;border:0;"></a></td></tr><tr><td class="section-pad" style="padding:8px 40px 0;font-family:'Fira Sans',Arial,sans-serif;font-size:11px;line-height:17px;color:#66716a;"><strong style="color:#288e50;text-transform:uppercase;">{label}</strong>{' · '+caption if caption else ''}</td></tr>'''
    values={'briefing_title':_text(campaign.get('name') or 'THE DAILY BRIEFING'),
            'briefing_subtitle':_text(campaign.get('subtitle') or ''),
            'briefing_date':_text(date_text or datetime.now().astimezone().strftime('%d/%m/%Y')),
            'hero_image_block':hero}
    for key,(cid,filename) in INLINE_ASSETS.items():
        values[key]=f'cid:{cid}' if mode=='email' else ('/assets/classic-design/' if mode=='preview-web' else 'web/assets/classic-design/')+filename
    for i,metric in enumerate(metrics,1):
        if not isinstance(metric,dict) or not str(metric.get('number') or '').strip() or not str(metric.get('label') or '').strip():raise ValueError(f'Chiffre {i} incomplet.')
        values[f'metric_{i}_number']=_text(metric['number'])
        values[f'metric_{i}_label']=_text(metric['label'])
    for i,item in enumerate(articles,1):
        if not isinstance(item,dict) or not str(item.get('title') or '').strip() or not str(item.get('summary') or '').strip():raise ValueError(f'Analyse {i} incomplète.')
        url=_http_url(item.get('url'),required=True)
        img=_image_url(item.get('image'),mode)
        title=_text(item['title'])
        values.update({f'article_{i}_media':_text(item.get('media') or 'Source'),f'article_{i}_topic':_text(item.get('topic') or 'Actualité'),f'article_{i}_title':title,f'article_{i}_summary':_rich(item['summary']),f'article_{i}_url':url})
        values[f'article_{i}_image_block']=(f'''<tr><td><a href="{url}" style="text-decoration:none;"><img src="{img}" width="520" alt="{title}" style="display:block;width:100%;max-width:520px;height:auto;border:0;"></a></td></tr>''' if img else '')
    for i,item in enumerate(briefs,1):
        if not isinstance(item,dict) or not str(item.get('text') or '').strip():raise ValueError(f'Brève {i} incomplète.')
        values.update({f'brief_{i}_media':_text(item.get('media') or 'Source'),f'brief_{i}_text':_rich(item['text']),f'brief_{i}_url':_http_url(item.get('url'),required=True)})
    return TAG_RE.sub(lambda match:values[match.group(1)],template)


def sample_data(mode: str='preview-web') -> tuple[dict,dict]:
    prefix='/assets/classic-design/' if mode=='preview-web' else 'web/assets/classic-design/'
    data={
        'photo':{'image':prefix+'demo-hero.jpg','link':'https://example.com/oeuvre','label':'Image de démonstration','caption':'La photo ou l’œuvre du jour apparaîtra ici.'},
        'metrics':[{'number':n,'label':'Chiffre de démonstration'} for n in ('+3,7 %','1,4 Md€','700+')],
        'top_5':[{'media':'Média exemple','topic':'Actualité','title':f'Exemple d’analyse n°{i}','summary':'Un résumé de démonstration : le fait essentiel, son contexte et son impact. **Les éléments importants peuvent apparaître en gras.**','url':f'https://example.com/analyses/{i}','image':prefix+'demo-news.jpg'} for i in range(1,6)],
        'flashs':[{'media':'Source exemple','text':f'Brève de démonstration n°{i} : le fait principal en une phrase.','url':f'https://example.com/breves/{i}'} for i in range(1,16)]}
    return data,{'name':'Votre briefing quotidien','subtitle':'Édition de démonstration'}
