"""Search, inspect, download and import literature without claiming full-text access."""
import json
from datetime import date
from decision.online_literature import PROVIDERS,discover,links,stage_record


def options(st):
    return dict(providers=st.session_state.get('online_providers',['pubmed','europepmc']),
                start=st.session_state.get('online_start',2020),end=st.session_state.get('online_end',date.today().year),
                limit=st.session_state.get('online_limit',10),credentials={
                    'serpapi':st.session_state.get('online_serpapi',''),'wos':st.session_state.get('online_wos','')})


def render(root,st,tx):
    st.checkbox(tx('知识问答同时联网检索文献','Search online literature during Q&A'),key='knowledge_online_enabled')
    with st.expander(tx('联网找文献与入库（PubMed / Scholar / Web of Science / 知网）','Online literature discovery and import')):
        st.caption(tx('PubMed、Europe PMC可直接检索。Scholar和知网站内网页检索可配置SerpAPI，Web of Science需机构API key；未配置时仍可打开官方网页检索。搜索片段不冒充全文。',
                      'PubMed/Europe PMC work without keys. Scholar and CNKI web discovery use optional SerpAPI; Web of Science requires an API key. Official websites remain available.'))
        st.caption('PubMed / NLM 数据使用说明：https://www.ncbi.nlm.nih.gov/About/disclaimer.html')
        query=st.text_input(tx('检索式（英文数据库建议英文关键词）','Query (English keywords recommended for international databases)'),value='maize AND (density tolerance OR high density) AND yield',key='online_query')
        cols=st.columns(4)
        for col,(name,url) in zip(cols,links(query).items()):col.link_button(name,url,key="discovery-platform-"+name)
        st.multiselect(tx('自动返回结果的平台','Sources for automatic search'),list(PROVIDERS),default=['pubmed','europepmc'],format_func=PROVIDERS.get,key='online_providers')
        c1,c2,c3=st.columns(3)
        c1.number_input(tx('起始年份','From year'),min_value=1900,max_value=2200,value=2020,key='online_start')
        c2.number_input(tx('截止年份','Through year'),min_value=1900,max_value=2200,value=date.today().year,key='online_end')
        c3.number_input(tx('每个平台最多返回','Maximum results per source'),min_value=1,max_value=20,value=10,key='online_limit')
        with st.expander(tx('配置可选检索接口','Optional search credentials')):
            st.text_input('SerpAPI key',type='password',key='online_serpapi',help='仅本会话使用，或由管理员设置 SERPAPI_API_KEY')
            st.text_input('Web of Science API key',type='password',key='online_wos',help='仅本会话使用，或由管理员设置 WOS_API_KEY')
            st.caption(tx('密钥不写入文献、问答记录或导出文件。知网模式为公开网页的站内搜索；正式数据库检索和订阅全文请使用官方入口。Web of Science入口需在网站粘贴检索式。',
                          'Keys are excluded from saved records and exports. CNKI web search does not replace its subscription database. Paste the query into the Web of Science website.'))
        if st.button(tx('联网检索文献','Search online literature'),key='online_search'):
            try:
                if not options(st)['providers']:raise ValueError('请至少选择一个检索平台')
                with st.spinner(tx('正在向文献服务发送检索请求…','Searching literature services…')):
                    st.session_state['online_results']=discover(query,**options(st))
            except Exception as error:st.error(str(error))
        result=st.session_state.get('online_results')
        if not result:return
        st.caption(tx('结果对应检索式：','Results for: ')+result['query']+' · '+result['searched_at'])
        for provider,state in result['status'].items():
            if state['status']=='ok':st.caption(PROVIDERS[provider]+f" · {state['count']} 条")
            else:st.warning(PROVIDERS[provider]+' · '+state['message'])
        rows=result['records']
        st.download_button(tx('导出检索结果 JSON','Export search results (JSON)'),json.dumps(result,ensure_ascii=False,indent=2),file_name='literature_search.json',mime='application/json',on_click='ignore')
        if not rows:
            st.info(tx('没有返回可显示记录。请调整检索词、年份或检查接口状态；也可打开上方官方入口。','No records returned. Adjust the query/year range or check service status.'));return
        from decision.libraries import LIBRARIES,submit,preview_documents
        target=st.selectbox(tx('检索文献加入哪个库','Import destination'),list(LIBRARIES),index=1,format_func=LIBRARIES.get,key='online_target')
        for i,row in enumerate(rows):
            key=__import__('hashlib').sha256((row['title']+row.get('url','')).encode()).hexdigest()[:16]
            with st.expander(f"{i+1}. {row['title']} · {row.get('year','')}"):
                st.caption(row.get('author','')+' · '+row.get('journal','')+' · '+row['text_kind'])
                st.write(row.get('text') or tx('本接口仅提供题录，未取得摘要或全文。','Metadata only; no abstract/full text retrieved.'))
                if row.get('url'):st.link_button(tx('文献页面','Article page'),row['url'],key='discovery-article-'+key)
                if row.get('pdf_url'):st.link_button(tx('公开 PDF 链接（可用性以来源为准）','Public PDF link (availability depends on source)'),row['pdf_url'],key='discovery-pdf-'+key)
                c1,c2=st.columns(2)
                abstract=c1.button(tx('摘要加入文献库','Index abstract'),disabled=row['text_kind']!='abstract' or not row.get('text'),key='abstract_'+key)
                pdf=c2.button(tx('下载公开PDF并入库','Download public PDF and index'),disabled=not row.get('pdf_url'),key='pdf_'+key)
                if abstract or pdf:
                    try:
                        with st.spinner(tx('准备文献并检查重复…','Preparing document and checking duplicates…')):
                            doc=stage_record(root,row,'pdf' if pdf else 'abstract')
                            preview=preview_documents(root,target,[doc])[0]
                            if preview['status']=='already_here':st.info(tx('本库已有该文件，无需重复入库。','This file is already in this library.'))
                            else:
                                ident=submit(root,target,[doc]);st.success(tx('入库任务已提交：','Indexing submitted: ')+ident[:12])
                    except Exception as error:st.error(str(error))
        st.caption(tx('摘要入库会标注“仅摘要”。PDF链接返回登录页面或下载失败时，请通过机构入口获取后使用原有PDF上传功能。',
                      'Abstract imports are labeled abstract-only. If a PDF requires login, obtain it through your institution and upload it normally.'))
