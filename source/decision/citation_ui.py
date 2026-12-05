"""Stable in-answer citation anchors, persisted passages and local PDF highlighting."""
import hashlib
import html
from pathlib import Path
import re
from urllib.parse import urlsplit
from decision.knowledge import cited_sources


def anchor(ident,number):return 'cite-'+re.sub(r'[^A-Za-z0-9_-]','',ident)+'-'+str(number)


def linked_answer(answer,evidence,ident):
    valid={n for n,_ in cited_sources(answer,evidence)[0]}
    # Do not turn citation-like strings in code blocks or existing links into links.
    blocks=re.split(r'(```[\s\S]*?```|`[^`\n]+`|\[[^\]\n]+\]\([^\n)]+\))',str(answer))
    for i in range(0,len(blocks),2):
        blocks[i]=re.sub(r'\[P(\d+)\]',lambda m:f'[[P{m[1]}]](#{anchor(ident,int(m[1]))})' if int(m[1]) in valid else m[0],blocks[i])
    return ''.join(blocks)


def source_pdf(root,row):
    """Only immutable library objects or files inside the bundled papers directory."""
    from decision.libraries import storage
    ident=str(row.get('document_id',''))
    if re.fullmatch(r'[0-9a-f]{64}',ident):
        base=storage(root)/'objects';path=base/(ident+'.pdf')
        if path.is_file() and path.resolve().is_relative_to(base.resolve()):return path
    base=Path(root)/'knowledge/papers';source=str(row.get('source',''))
    if urlsplit(source).scheme:return None
    candidates=[base/source,Path(root)/source]
    for path in candidates:
        if path.is_file() and path.suffix.lower()=='.pdf' and path.resolve().is_relative_to(base.resolve()):return path
    if source and Path(source).name==source and base.is_dir():
        found=[p for p in base.rglob(source) if p.is_file() and p.resolve().is_relative_to(base.resolve())]
        if len(found)==1:return found[0]
    return None


def highlight_pdf(path,row):
    """Highlight exact phrases from the retrieved passage, never approximate words."""
    try:import pymupdf as fitz
    except ImportError:import fitz
    with fitz.open(path) as doc:
        section=re.search(r'\bPage\s+(\d+)\b',str(row.get('section','')),re.I)
        indices=[int(section[1])-1] if section and 1<=int(section[1])<=len(doc) else list(range(min(300,len(doc))))
        raw=str(row.get('text',''));raw=re.sub(r'^\[Abstract\]\s*','',raw)
        raw=re.sub(r'^Page\s+\d+\s*','',raw,flags=re.I)
        words=raw.split()
        phrases=[' '.join(words[i:i+14]) for i in range(0,len(words),14) if len(' '.join(words[i:i+14]))>=25]
        if not phrases and len(raw)>=15:phrases=[raw[:120]]
        best=None;best_quads=[]
        for i in indices:
            quads=[]
            for phrase in phrases[:40]:quads+=doc[i].search_for(phrase,quads=True)
            if len(quads)>len(best_quads):best=i;best_quads=quads
        page_number=best if best is not None else indices[0] if indices else 0
        for quad in best_quads:doc[page_number].add_highlight_annot(quad)
        png=doc[page_number].get_pixmap(matrix=fitz.Matrix(1.4,1.4)).tobytes('png')
        return {'page':page_number+1,'matched':len(best_quads),'png':png,'pdf':doc.tobytes(garbage=3,deflate=True)}


def safe_link(url):
    return isinstance(url,str) and urlsplit(url).scheme in ('http','https') and bool(urlsplit(url).hostname)


def render_message(root,st,message,ident):
    evidence=message.get('evidence') or []
    ident=message.get('citation_id') or ident
    st.markdown(linked_answer(message['content'],evidence,ident))
    cited,unknown=cited_sources(message['content'],evidence)
    if not evidence:return
    if unknown:st.warning('引用编号未对应本次证据：'+', '.join(f'[P{i}]' for i in unknown))
    if not cited:return
    st.markdown('**引用文献与原文片段 / Cited sources**')
    st.markdown('''<style>.literature-citation{scroll-margin-top:80px;border-left:3px solid #d0d8d5;padding:12px 16px;margin:8px 0;overflow-wrap:anywhere}.literature-citation:target{border-color:#138a65;background:#fff4c2;color:#202820}.literature-citation mark{background:transparent;color:inherit}.literature-citation:target mark{background:#ffe174;color:#202820}</style>''',unsafe_allow_html=True)
    for number,row in cited:
        key=anchor(ident,number)
        title=html.escape(str(row.get('title') or row.get('source') or 'Untitled'))
        detail=html.escape(' · '.join(str(row.get(x,'')) for x in ('author','year','journal','section','text_kind')))
        text=html.escape(str(row.get('text',''))).replace('\n','<br>')
        st.markdown(f'<section class="literature-citation" id="{key}"><b>[P{number}] {title}</b><p>{detail}</p><mark>{text}</mark></section>',unsafe_allow_html=True)
        if safe_link(row.get('url')):st.link_button('文献页面 / Article page',row['url'],key=key+'-article')
        if safe_link(row.get('pdf_url')):st.link_button('来源 PDF / Source PDF',row['pdf_url'],key=key+'-pdf-link')
        pdf=source_pdf(root,row)
        if pdf:
            if st.button(f'[P{number}] 查看 PDF 与高亮 / View PDF',key=key+'-view'):
                @st.dialog(f'[P{number}] PDF',width='large')
                def preview():
                    try:
                        result=highlight_pdf(pdf,row)
                        st.caption(f"Page {result['page']} · 精确匹配高亮 {result['matched']} 处")
                        if not result['matched']:st.info('PDF中未精确定位此片段；上方保留的是检索原文，不标记猜测位置。')
                        st.image(result['png'])
                        st.download_button('下载原始 PDF / Original PDF',pdf.read_bytes(),file_name=pdf.name,mime='application/pdf',key=key+'-original')
                        if result['matched']:st.download_button('下载高亮 PDF / Highlighted PDF',result['pdf'],file_name='highlighted_'+pdf.name,mime='application/pdf',key=key+'-highlight')
                    except ImportError:st.error('缺少PyMuPDF；请安装 requirements-rag.txt 后使用PDF预览。')
                    except Exception as error:st.error('PDF预览失败：'+type(error).__name__)
                preview()
        elif not safe_link(row.get('pdf_url')):st.caption('该条证据未附可访问的PDF；可打开文献页，或取得PDF后加入文献库。')
