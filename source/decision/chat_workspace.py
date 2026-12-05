"""Conversation-scoped file workspace; no arbitrary server directory access."""
import gzip,json
from pathlib import Path,PurePosixPath

def attachment_index(base,ident,state):
    scope=(Path(base)/ident).resolve();out=[]
    for fid,row in state.get('files',{}).items():
        raw=Path(base)/str(row.get('relative',''))
        path=raw.resolve()
        available=path.is_relative_to(scope) and path.is_file()
        origin=str(row.get('origin') or row.get('name') or fid).replace('\\','/')
        logical=PurePosixPath(origin)
        if logical.is_absolute() or '..' in logical.parts:logical=PurePosixPath(str(row.get('name') or fid))
        out.append({'id':fid,'name':row.get('name',fid),'logical':str(logical),'folder':str(logical.parent) if str(logical.parent)!='.' else '',
                    'upload_version':row.get('upload_version',fid[-8:]),'derived':bool(row.get('derived')),'bytes':path.stat().st_size if available else None,'available':available,'path':path})
    return out

def text_preview(path,limit=65536):
    path=Path(path)
    if path.suffix.lower() not in {'.txt','.csv','.tsv','.vcf','.hmp','.json','.md','.log','.gz'}:return None
    opener=gzip.open if path.suffix.lower()=='.gz' else open
    with opener(path,'rb') as stream:raw=stream.read(limit+1)
    return raw[:limit].decode('utf8',errors='replace'),len(raw)>limit

def render_workspace(st,root,base,state,ident):
    from decision.chat_submission import readiness
    from decision.dataset_manifest import rows
    index=attachment_index(base,ident,state);raw=sum(not r['derived'] for r in index)
    st.caption('当前会话 · 原始文件 '+str(raw)+' 个 · 派生文件 '+str(len(index)-raw)+' 个 · 上传组 '+str(len(state.get('upload_groups',[])))+' 个')
    files,batches,reports=st.tabs(['文件','批次','核对报告'])
    with files:
        if not index:st.info('尚无会话文件。点击聊天输入框回形针添加附件。')
        else:
            show=st.checkbox('显示转换与派生文件',key='mg_ws_derived_'+ident)
            visible=[r for r in index if show or not r['derived']]
            folders=sorted({r['folder'] for r in visible if r['folder']})
            options=['全部文件','根目录',*folders]
            folder=st.selectbox('文件夹',options,key='mg_ws_folder_'+ident)
            visible=[r for r in visible if folder=='全部文件' or r['folder']==('' if folder=='根目录' else folder)]
            st.dataframe([{'文件名':r['name'],'上传版本':r['upload_version'],'文件夹':r['folder'] or '根目录','类型':'派生' if r['derived'] else '原始','大小 MB':round(r['bytes']/1024**2,3) if r['bytes'] is not None else None,'状态':'可用' if r['available'] else '文件缺失 / 不属于本会话','附件ID':r['id']} for r in visible],hide_index=True,use_container_width=True)
            available=[r for r in visible if r['available']]
            if available:
                by_id={r['id']:r for r in available}
                selected=st.selectbox('选择文件',list(by_id),format_func=lambda i:by_id[i]['logical']+' · 版本 '+by_id[i]['upload_version'],key='mg_ws_file_'+ident)
                item=by_id[selected]
                st.caption('附件ID：'+selected+' · 每次上传独立保存；同名文件按上传版本区分，已登记批次可重复分析。')
                with st.expander('预览所选文件'):
                    try:
                        result=text_preview(item['path'])
                        if result is None:st.caption('该格式请下载后查看。')
                        else:
                            text,truncated=result;st.code(text,language='text')
                            if truncated:st.caption('仅预览前64KB，完整内容请下载。')
                    except (OSError,EOFError):st.warning('文件预览未完成，请核对文件是否完整。')
                with st.expander('移除所选附件'):
                    st.caption('移除后可以重新上传。请核对文件名和附件ID。')
                    confirmed=st.checkbox('确认移除 '+item['name']+' · '+item['upload_version'],key='mg_remove_confirm_'+ident+'_'+selected)
                    if st.button('移除所选附件',disabled=not confirmed,key='mg_remove_'+ident+'_'+selected):
                        try:
                            from decision.attachment_remove import remove
                            remove(root,base,state,selected)
                            st.rerun()
                        except ValueError as error:st.warning(str(error))
                if item['bytes']<=100*1024**2:
                    st.download_button('下载所选文件',item['path'].read_bytes(),file_name=item['name'],key='mg_ws_download_'+ident)
                else:st.caption('文件超过100MB，请使用服务器SFTP下载，避免占用过多网页内存。')
        for note in state.get('upload_notices',[]):st.warning(note)
        st.caption('这里只浏览当前会话已保存的文件，不开放服务器任意目录。上传组不自动等于训练或测试批次。')
    with batches:
        result=readiness(root,state);tags={r['batch']:r for r in rows(root,ident)}
        for warning in state.get('batch_identity_warnings',[]):st.warning(warning)
        if state.get('batch_reconciliation'):st.caption('已按同一来源复用重复标签，原文件、亲本绑定和已登记数据保留。')
        if result['issue']:st.warning(result['issue'])
        if not result['batches']:st.info('尚无批次标签。可在聊天中说“开始数据标注”。')
        else:
            st.dataframe([{'批次':r['name'],'用途':r['role'],'唯一样本数':r['samples'],'登记状态':r['registration_state'],
                           '基因型':tags[r['batch']].get('genotype_name',''),'表型':tags[r['batch']].get('phenotype_name','')} for r in result['batches']],hide_index=True,use_container_width=True)
            from decision.chat_registration import MATERIALS,ORIGINS
            for r in result['batches']:
                meta=state.get('batch_metadata',{}).get(r['batch'],{})
                if meta:st.caption(r['name']+' · 材料类型：'+MATERIALS.get(meta.get('material_type'),'暂未知')+' · 基因型获得方式：'+ORIGINS.get(meta.get('genotype_origin'),'暂未知（允许登记）'))
            from pipeline.selection import inventory
            try:cohorts=inventory(root)
            except (ValueError,OSError,KeyError):cohorts={}
            for r in result['batches']:
                cohort=cohorts.get(r['batch'],{})
                if cohort:
                    with st.expander(r['name']+' · 已登记的数据'):
                        from decision.batch_inputs import receipt
                        try:
                            details=receipt(root,r['batch'],cohort)
                            control=state.get('batch_controls',{}).get(r['batch'],{})
                            details['本会话田间对照']=control.get('name','未绑定')
                            parent=state.get('batch_parents',{}).get(r['batch'])
                            details['本会话亲本对应表']=state.get('files',{}).get(parent,{}).get('name','未绑定')
                            st.json(details)
                        except (OSError,ValueError,KeyError) as error:
                            st.warning('无法读取登记明细：'+str(error))
                    with st.expander(r['name']+' · 登记来源与坐标'):
                        st.write('源坐标版本：'+str(cohort.get('coordinate_version') or '未知'))
                        st.write('天气模式：'+str(cohort.get('weather_mode') or '未记录'))
                        st.write('版本来源说明：'+str(cohort.get('coordinate_evidence') or '未记录'))
                        st.caption('来源声明不是跨版本转换或FASTA验证。目标注释版本不能直接替换源坐标版本。')
        st.caption('更正标签或登记数据仍在聊天中说明；这里的查看操作不会启动计算或修改批次。')
    with batches:
        from decision.data_assets import catalog as data_catalog, owned as data_owned
        assets=data_catalog(state,base)['assets']
        st.markdown('**追加数据与自定义标签**')
        if not assets:
            st.caption('可在对话中保存任意表格、多组学、图像或元数据，指定仅保存或稍后分析；无需先登记基因型。')
        else:
            st.dataframe([{'名称':r['name'],'版本':r['version'],'批次':r.get('batch') or '本会话','数据类型':r['role'],'用途':r['usage'],'文件':r.get('original_name') or '仅元数据','数据编号':r['data_id']} for r in assets],hide_index=True,use_container_width=True)
            selected_data=st.selectbox('选择追加数据版本',[r['data_id'] for r in assets],format_func=lambda key:next(r['name']+' · v'+str(r['version']) for r in assets if r['data_id']==key),key='mg_data_asset_'+ident)
            row,path=data_owned(state,base,selected_data)
            with st.expander('查看字段、标签与来源'):
                st.json({key:row.get(key) for key in ('data_id','batch','role','usage','metadata','tags','keys','provenance','sha256')})
            if path and path.stat().st_size<=100*1024**2:
                st.download_button('下载此数据版本',path.read_bytes(),file_name=row['original_name'],key='mg_data_download_'+selected_data)
    with reports:
        result=state.get('data_preflight')
        if not result:st.info('尚无样本核对报告。可在聊天中说“核对所有附件的样本ID和配对关系”。')
        else:
            from decision.data_preflight import report
            st.download_button('下载完整JSON报告（含差异ID）',json.dumps(result,ensure_ascii=False,indent=2),file_name='sample_audit.json',mime='application/json',key='mg_sample_json_'+ident)
            st.download_button('下载Markdown核对报告',report(result),file_name='sample_audit.md',mime='text/markdown',key='mg_sample_md_'+ident)
            with st.expander('查看核对报告'):st.markdown(report(result))
    st.caption('开启新会话时，附件和标签从空状态开始；返回旧会话仍可查看原文件。')
