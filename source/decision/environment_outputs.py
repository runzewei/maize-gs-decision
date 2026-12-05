"""Human-readable environment progress, logs and reproducibility downloads."""
import json
from decision.environment_jobs import root,owned,cancel
from decision.code_common import read,digest

LABELS={'queued':'等待构建','building':'正在安装依赖','ready':'已验证，可使用','failed':'构建失败','cancelled':'已取消','interrupted':'构建中断'}

def render(st,state,key):
    rows=[]
    for path in root().glob('*/request.json'):
        req=read(path)
        if req.get('session_id')==state.get('_session_id'):rows.append(req)
    rows.sort(key=lambda r:r.get('created_epoch',0),reverse=True)
    if not rows:st.caption('自定义脚本缺少依赖时，智能体会在这里准备独立环境。');return
    for row in rows[:12]:
        path,request=owned(state,row['id']);record=read(path/'status.json')
        with st.expander(request['title']+' · '+LABELS.get(record.get('state'),str(record.get('state'))),expanded=record.get('state') in ('building','failed')):
            st.write('依赖：'+('；'.join(p['manager']+': '+p['name']+(' '+p['version'] if p['version'] else '') for p in request['packages']) or '基础环境验证'))
            if record.get('error'):st.error(record['error'])
            if (path/'build.log').is_file():st.code((path/'build.log').read_text(errors='replace')[-12000:],language='text')
            if record.get('state')=='ready' and (path/'manifest.json').is_file():
                if digest(path/'manifest.json')!=record.get('manifest_sha256'):
                    st.error('环境版本清单校验失败，暂停提供下载');continue
                data=(path/'manifest.json').read_bytes();manifest=json.loads(data)
                st.json({'Python':manifest.get('python'),'实际安装版本':manifest.get('resolved_versions',{})})
                st.download_button('下载完整环境版本清单',data,file_name=request['title']+'_环境版本.json',key=key+'_'+row['id']+'_manifest')
            elif record.get('state') in ('queued','building'):
                st.info('安装在后台继续。聊天暂停不代表安装失败；无需重复请求安装。')
                if st.button('停止此环境构建',key=key+'_'+row['id']+'_cancel'):cancel(state,{'environment_id':row['id']})
