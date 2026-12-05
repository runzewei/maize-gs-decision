"""Session-only connection readiness; a successful test belongs to exact credentials."""
import hashlib,json
PRESETS={'DeepSeek':'https://api.deepseek.com','Kimi':'https://api.moonshot.cn/v1','千问':'https://dashscope.aliyuncs.com/compatible-mode/v1','自定义':''}
def signature(config):
    return hashlib.sha256(json.dumps([str(config.get(k,'')).strip() for k in ('base_url','model','api_key')],ensure_ascii=False).encode()).hexdigest()
def complete(config):return all(str(config.get(k,'')).strip() for k in ('base_url','model','api_key'))
def ready(config,verified):return complete(config) and signature(config)==verified

def render(st,config):
    from decision.agent import test_llm_connection
    st.markdown('### 连接你的大模型')
    st.markdown('MaizeGS 通过大模型理解需求并调度分析工具。请先配置接口，测试成功后即可开始对话。')
    current_provider=next((name for name,url in PRESETS.items() if url and url==config.get('base_url')),'自定义')
    for key,field in [('mg_api_base','base_url'),('mg_api_model','model'),('mg_api_key','api_key')]:
        st.session_state.setdefault(key,config.get(field,''))
    with st.form('mg_api_setup'):
        provider=st.selectbox('服务商',list(PRESETS),index=list(PRESETS).index(current_provider),key='mg_api_provider')
        st.caption('选择服务商后点击“使用服务商地址”填入地址；模型 ID 和 Key 请使用该服务商实际支持的配置。')
        use_preset=st.form_submit_button('使用服务商地址')
        base=st.text_input('Base URL',key='mg_api_base')
        model=st.text_input('模型 ID',placeholder='填写账号实际可用的模型 ID',key='mg_api_model')
        key=st.text_input('API Key',type='password',key='mg_api_key')
        st.caption('密钥仅保存在当前网页会话中；刷新或重新连接后可从服务器 .env 读取。不会写入对话、结果或方法报告。')
        test=st.form_submit_button('测试连接并开始使用',type='primary')
    if use_preset:
        # Widget keys cannot be changed after instantiation; use a next-render seed.
        st.session_state['mg_api_pending_provider']=provider
        return config
    if test:
        candidate=dict(base_url=base.strip(),model=model.strip(),api_key=key.strip(),temperature=0,language='zh')
        st.session_state['mg_api_config']=candidate
        st.session_state.pop('mg_api_verified',None)
        if not complete(candidate):st.warning('请完整填写 Base URL、模型 ID 和 API Key。');return candidate
        try:
            with st.spinner('正在验证连接…'):test_llm_connection(candidate)
            st.session_state['mg_api_verified']=signature(candidate)
            st.session_state['mg_view']='chat';st.rerun()
        except Exception as error:
            # Do not expose API response bodies or credentials.
            code=getattr(error,'code',None)
            from decision.chat_diagnostics import explain
            st.error(explain(error,'api'))
        return candidate
    return config
