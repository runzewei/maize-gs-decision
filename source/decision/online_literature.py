"""Explicit online discovery, bounded public downloads, and traceable library import."""
from __future__ import annotations
from datetime import datetime,timezone
from html import unescape
from io import BytesIO
import hashlib
import ipaddress
import json
import os
import re
import socket
import time
from urllib.parse import urlencode,urlsplit,urljoin
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
import xml.etree.ElementTree as ET

PROVIDERS={'pubmed':'PubMed','europepmc':'Europe PMC','scholar':'Google Scholar（SerpAPI）','wos':'Web of Science','cnki':'知网站内网页检索（SerpAPI）'}
_last_ncbi=0.


def clean(text):return unescape(re.sub('<[^>]+>',' ',str(text or ''))).strip()

def public_url(url):
    parts=urlsplit(str(url))
    if parts.scheme not in ('https','http') or not parts.hostname or parts.username or parts.password or parts.port not in (None,80,443):
        raise ValueError('文献链接必须是公开的 HTTP/HTTPS 地址')
    addresses=socket.getaddrinfo(parts.hostname,parts.port or (443 if parts.scheme=='https' else 80),type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(x[4][0]).is_global for x in addresses):
        raise ValueError('文献下载不允许访问本机或内网地址')
    return url


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*unused,**kwargs):return None


def get_bytes(url,headers=None,limit=4*1024*1024):
    """Check every redirect; never use model-generated links as download authority."""
    opener=build_opener(NoRedirect)
    for _ in range(6):
        public_url(url)
        request=Request(url,headers={'User-Agent':'MaizeGS-Literature/1.0',**(headers or {})})
        try:
            response=opener.open(request,timeout=15)
        except HTTPError as error:
            if error.code in (301,302,303,307,308):
                destination=urljoin(url,error.headers.get('Location',''))
                if urlsplit(url).netloc!=urlsplit(destination).netloc:headers=None
                url=destination;continue
            raise ValueError(f'文献服务返回 HTTP {error.code}，请稍后重试或打开官方入口') from None
        with response:
            data=response.read(limit+1)
            if len(data)>limit:raise ValueError('文献响应超过下载大小限制')
            return data
    raise ValueError('文献链接重定向次数过多')


def get_json(base,params,headers=None):
    return json.loads(get_bytes(base+'?'+urlencode(params),headers))


def links(query):
    q=urlencode({'q':query})
    return {'PubMed':'https://pubmed.ncbi.nlm.nih.gov/?'+urlencode({'term':query}),
            'Google Scholar':'https://scholar.google.com/scholar?'+q,
            'Web of Science':'https://www.webofscience.com/wos/woscc/basic-search',
            '知网':'https://kns.cnki.net/kns8s/defaultresult/index?'+urlencode({'kw':query})}


def _record(provider,**fields):
    row=dict(provider=provider,title='',author='',year='',journal='',doi='',pmid='',pmcid='',url='',pdf_url='',text='',text_kind='metadata',**{})
    row.update(fields)
    row['retrieved_at']=datetime.now(timezone.utc).isoformat()
    return row


def europepmc(query,limit,start,end):
    term=f'({query}) AND FIRST_PDATE:[{start}-01-01 TO {end}-12-31] sort_date:y'
    data=get_json('https://www.ebi.ac.uk/europepmc/webservices/rest/search',dict(query=term,format='json',resultType='core',pageSize=limit))
    rows=[]
    for r in data.get('resultList',{}).get('result',[]):
        pmid=r.get('id','') if r.get('source')=='MED' else '';pmcid=r.get('pmcid','')
        pdf=next((x.get('url','') for x in r.get('fullTextUrlList',{}).get('fullTextUrl',[]) if x.get('documentStyle')=='pdf' and x.get('availability')=='Open access'),'')
        rows.append(_record('europepmc',title=r.get('title',''),author=r.get('authorString',''),year=r.get('pubYear',''),
                    journal=r.get('journalInfo',{}).get('journal',{}).get('title',''),doi=r.get('doi',''),pmid=pmid,pmcid=pmcid,
                    url='https://europepmc.org/article/'+r.get('source','MED')+'/'+r.get('id',''),pdf_url=pdf,
                    text=clean(r.get('abstractText','')),text_kind='abstract' if r.get('abstractText') else 'metadata'))
    return rows


def pubmed(query,limit,start,end):
    global _last_ncbi
    def ncbi(endpoint,params):
        global _last_ncbi
        time.sleep(max(0.,.36-(time.monotonic()-_last_ncbi)));_last_ncbi=time.monotonic()
        params={**params,'db':'pubmed','tool':'MaizeGS'}
        if os.getenv('NCBI_API_KEY'):params['api_key']=os.environ['NCBI_API_KEY']
        return get_bytes('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'+endpoint+'?'+urlencode(params))
    found=json.loads(ncbi('esearch.fcgi',dict(term=query,retmode='json',retmax=limit,sort='pub_date',mindate=str(start),maxdate=str(end),datetype='pdat')))
    if 'error' in found:raise ValueError('PubMed 检索式无效或接口暂不可用')
    ids=found.get('esearchresult',{}).get('idlist',[])
    if not ids:return []
    xml=ET.fromstring(ncbi('efetch.fcgi',dict(id=','.join(ids),retmode='xml')))
    rows=[]
    for node in xml.findall('.//PubmedArticle'):
        article=node.find('.//Article')
        if article is None:continue
        text=lambda item:''.join(item.itertext()).strip() if item is not None else ''
        ident={i.get('IdType'):text(i) for i in node.findall('.//ArticleId')}
        pmid=text(node.find('.//PMID'))
        abstract='\n'.join((x.get('Label','')+': ' if x.get('Label') else '')+text(x) for x in article.findall('.//AbstractText'))
        author=', '.join(' '.join(filter(None,[a.findtext('LastName'),a.findtext('Initials')])) or a.findtext('CollectiveName','') for a in article.findall('./AuthorList/Author'))
        rows.append(_record('pubmed',title=text(article.find('ArticleTitle')),author=author,year=article.findtext('.//PubDate/Year','') or article.findtext('.//PubDate/MedlineDate',''),
                    journal=article.findtext('./Journal/Title',''),doi=ident.get('doi',''),pmid=pmid,pmcid=ident.get('pmc',''),
                    url=f'https://pubmed.ncbi.nlm.nih.gov/{pmid}/',text=abstract,text_kind='abstract' if abstract else 'metadata'))
    # Resolve OA links through the public PMC catalogue, separately from PubMed metadata.
    try:
        oa=europepmc(' OR '.join('EXT_ID:'+r['pmid'] for r in rows)+' AND SRC:MED',limit,start,end)
        pdfs={r['pmid']:r['pdf_url'] for r in oa}
        for row in rows:row['pdf_url']=pdfs.get(row['pmid'],'')
    except Exception:pass  # Abstract retrieval remains usable when the OA catalogue is down.
    return rows


def scholar(query,limit,start,end,key,cnki=False):
    if not key:raise ValueError('未配置 SerpAPI key；可点击平台官方入口自行检索')
    params={'api_key':key,'engine':'google' if cnki else 'google_scholar','q':('site:cnki.net '+query) if cnki else query,'num':min(20,limit)}
    if not cnki:params.update(as_ylo=start,as_yhi=end)
    else:params['tbs']=f'cdr:1,cd_min:1/1/{start},cd_max:12/31/{end}'
    data=get_json('https://serpapi.com/search.json',params)
    if data.get('error'):raise ValueError('SerpAPI 查询失败，请检查配额和密钥')
    rows=[]
    for r in data.get('organic_results',[])[:limit]:
        if cnki and not ((urlsplit(r.get('link','')).hostname or '')=='cnki.net' or (urlsplit(r.get('link','')).hostname or '').endswith('.cnki.net')):continue
        summary=r.get('publication_info',{}).get('summary','')
        pdf=next((x.get('link','') for x in r.get('resources',[]) if x.get('file_format')=='PDF'),'')
        year=re.search(r'\b(?:19|20)\d{2}\b',summary)
        rows.append(_record('cnki' if cnki else 'scholar',title=r.get('title',''),author=summary,year=year.group() if year else '',url=r.get('link',''),
                    pdf_url=pdf,text=r.get('snippet',''),text_kind='search_snippet'))
    return rows


def wos(query,limit,start,end,key):
    if not key:raise ValueError('未配置 Web of Science API key；可点击官方入口使用机构账号检索')
    data=get_json('https://api.clarivate.com/apis/wos-starter/v1/documents',dict(q=f'TS=({query}) AND PY=({start}-{end})',limit=limit,page=1,sortField='PY+D'),{'X-ApiKey':key})
    rows=[]
    for r in data.get('hits',[]):
        rows.append(_record('wos',title=r.get('title',''),author=', '.join(a.get('displayName','') for a in r.get('names',{}).get('authors',[])),
            year=str(r.get('source',{}).get('publishYear','')),journal=r.get('source',{}).get('sourceTitle',''),doi=r.get('identifiers',{}).get('doi',''),
            url=r.get('links',{}).get('record',''),text_kind='metadata'))
    return rows


def discover(query,providers=('pubmed',),limit=10,start=2020,end=None,credentials=None):
    end=end or datetime.now(timezone.utc).year;query=query.strip();credentials=credentials or {}
    if not query or len(query)>1500 or not 1<=int(limit)<=20 or not 1900<=int(start)<=int(end)<=2200:raise ValueError('请检查检索词、年份范围及结果数量（1—20）')
    if not providers:raise ValueError('请至少选择一个检索平台')
    rows=[];status={}
    for provider in dict.fromkeys(providers):
        try:
            if provider=='pubmed':found=pubmed(query,limit,start,end)
            elif provider=='europepmc':found=europepmc(query,limit,start,end)
            elif provider in ('scholar','cnki'):found=scholar(query,limit,start,end,credentials.get('serpapi') or os.getenv('SERPAPI_API_KEY'),provider=='cnki')
            elif provider=='wos':found=wos(query,limit,start,end,credentials.get('wos') or os.getenv('WOS_API_KEY'))
            else:raise ValueError('未知检索平台')
            status[provider]={'status':'ok','count':len(found)};rows.extend(found)
        except Exception as error:
            status[provider]={'status':'unavailable','message':str(error) if isinstance(error,ValueError) else '网络连接或响应解析失败，请检查服务器联网和代理设置'}
    dedup={}
    for row in rows:
        key=(row.get('doi') or '').lower() or row.get('pmid') or row['title'].strip().lower()
        if not key:continue
        if key in dedup:
            old=dedup[key];old['providers']=list(dict.fromkeys(old['providers']+[row['provider']]))
            for field in ('pdf_url','text','doi','pmid','pmcid'):
                if not old.get(field):old[field]=row.get(field,'')
        else:dedup[key]={**row,'providers':[row['provider']]}
    return {'query':query,'start':start,'end':end,'status':status,'records':list(dedup.values()),'searched_at':datetime.now(timezone.utc).isoformat()}


def evidence_rows(result,limit=6):
    """Titles and snippets are discovery metadata, never full-text evidence."""
    return [dict(r,source=r['url'],section='Online abstract',score=0.,reranker='online search',library_name='联网检索',
                 text='[Online abstract; not full text] '+r['text']) for r in result.get('records',[]) if r.get('text_kind')=='abstract' and r.get('text')][:limit]


def stage_record(root,row,kind='abstract'):
    from decision.libraries import stage_upload,storage,_write_json
    if kind=='pdf':
        if not row.get('pdf_url'):raise ValueError('该记录未提供可下载的公开 PDF，请打开文献页面获取后上传')
        data=get_bytes(row['pdf_url'],limit=50*1024*1024)
        if not data.lstrip().startswith(b'%PDF-'):raise ValueError('下载地址未返回 PDF，可能需要登录；请使用官方入口')
        doc=stage_upload(root,(row.get('pmid') or hashlib.sha256(row['title'].encode()).hexdigest()[:12])+'.pdf',BytesIO(data))
    else:
        if row.get('text_kind')!='abstract' or not row.get('text'):raise ValueError('只有题录或搜索摘要片段，不能作为论文摘要入库；请上传原文 PDF')
        text=f"# {row['title']}\n\nAuthors: {row.get('author','')}\nJournal: {row.get('journal','')}\nYear: {row.get('year','')}\n\n# Abstract\n{row['text']}\n\nSource: {row.get('url','')}\nEvidence scope: abstract only, not full text.\n"
        doc=stage_upload(root,'online_abstract_'+hashlib.sha256(row['title'].encode()).hexdigest()[:12]+'.md',BytesIO(text.encode()))
    provenance={k:v for k,v in row.items() if k not in ('text',)};provenance['import_kind']=kind
    _write_json(storage(root)/'provenance'/(doc['id']+'.json'),provenance)
    return doc
