"""Result browser: all reads are constrained to a verified run and allowlisted files."""
import io,zipfile,hashlib,os,uuid
from pathlib import Path
from decision.chat_runtime import result_files,save_state

def resolve_run(root,name):
    base=(Path(root)/'runs').resolve()
    if not isinstance(name,str) or not name or Path(name).name!=name:raise ValueError('运行名称无效')
    path=base/name
    if path.is_symlink() or not path.is_dir() or not path.resolve().is_relative_to(base):raise ValueError('运行目录无效')
    from decision.run_paths import output_directory
    return output_directory(path)

def available_runs(root):
    base=Path(root)/'runs'
    return sorted([p.name for p in base.iterdir() if p.is_dir() and not p.is_symlink() and ((p/'selection.json').exists() or (p/'ui_job.json').exists())],reverse=True) if base.is_dir() else []

def file_index(target):
    return {str(p.relative_to(target)):p for p in result_files(target)}

def read_result(target,relative,limit=65536):
    index=file_index(target)
    if relative not in index:raise ValueError('只能读取此运行的结果文件')
    p=index[relative]
    if p.suffix.lower() not in {'.txt','.md','.csv','.tsv','.json','.log'}:raise ValueError('该文件不支持文本预览')
    with p.open('rb') as stream:data=stream.read(limit+1)
    return {'file':relative,'text':data[:limit].decode('utf-8',errors='replace'),'truncated':len(data)>limit}

def zip_selection(target,selected,limit=200*1024*1024):
    selected=list(dict.fromkeys(selected));index=file_index(target)
    if not selected or any(n not in index for n in selected):raise ValueError('请选择允许下载的结果文件')
    if sum(index[n].stat().st_size for n in selected)>limit:raise ValueError('所选文件合计超过200MB，请分批下载或使用SFTP')
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w',zipfile.ZIP_DEFLATED) as z:
        from decision.chat_names import export_names,download_content
        labels=export_names(index)
        for n in selected:z.writestr(labels[n],download_content(target,index[n]))
    return data.getvalue()

def store_upload(upload,base,ident,state,source_path=None):
    name=Path(upload.name).name
    if name in ('','.','..') or '\\' in name:raise ValueError('文件名无效')
    base=Path(base);stage=base/ident/'staging';stage.mkdir(parents=True,exist_ok=True)
    temp=stage/(uuid.uuid4().hex+'.part');digest=hashlib.sha256();upload.seek(0)
    try:
        with temp.open('wb') as out:
            while True:
                chunk=upload.read(1024*1024)
                if not chunk:break
                digest.update(chunk);out.write(chunk)
        sha=digest.hexdigest();fileid=sha[:16]+'_'+hashlib.sha256((source_path or name).encode()).hexdigest()[:8]+'_'+uuid.uuid4().hex[:12]
        folder=base/ident/'files'/fileid;folder.mkdir(parents=True,exist_ok=True);target=folder/name
        if not target.exists():os.replace(temp,target)
        state.setdefault('files',{})[fileid]={'name':name,'relative':str(target.relative_to(base)),'sha256':sha,'origin':source_path or name,'upload_version':fileid.rsplit('_',1)[-1]}
        return fileid
    finally:
        temp.unlink(missing_ok=True)

def render_browser(st,root,state,ident):
    import pandas as pd
    name=state.get('run')
    if not name:
        st.info('本会话尚未选择任务。')
        return
    target=resolve_run(root,name);index=file_index(target)
    if not index:st.info('此运行还没有生成可下载文件。');return
    from decision.chat_names import export_names,FOLDERS,clean,task_label,safe_name,download_content
    labels=export_names(index)
    folder_key='folder_'+ident+'_'+name
    folder=st.session_state.get(folder_key,'')
    prefix=folder+'/' if folder else ''
    st.caption('结果目录 / '+(' / '.join(FOLDERS.get(p,clean(p)) for p in Path(folder).parts) if folder else '根目录'))
    if folder and st.button('← 上一级目录'):
        st.session_state[folder_key]=folder.rsplit('/',1)[0] if '/' in folder else '';st.rerun()
    dirs=sorted({n[len(prefix):].split('/')[0] for n in index if n.startswith(prefix) and '/' in n[len(prefix):]})
    if dirs:
        cols=st.columns(min(3,len(dirs)))
        for i,d in enumerate(dirs):
            if cols[i%len(cols)].button('📁 '+FOLDERS.get(d,clean(d)),key='dir_'+name+'_'+prefix+d,use_container_width=True):
                st.session_state[folder_key]=prefix+d;st.rerun()
    rows=[{'选择':False,'文件名':labels[n],'大小 KB':round(p.stat().st_size/1024,1),'类型':p.suffix.lstrip('.').upper() or 'FILE','路径':n} for n,p in index.items() if n.startswith(prefix) and '/' not in n[len(prefix):]]
    bucket_key='basket_'+ident+'_'+name
    basket=set(st.session_state.get(bucket_key,[]))&set(index)
    if rows:
        for row in rows:row['选择']=row['路径'] in basket
        frame=st.data_editor(pd.DataFrame(rows),hide_index=True,use_container_width=True,disabled=['文件名','大小 KB','类型','路径'],column_config={'路径':None},key='grid_'+ident+'_'+name+'_'+folder)
        visible={r['路径'] for r in rows};basket-=visible;basket.update(frame.loc[frame['选择'],'路径'].tolist())
        st.session_state[bucket_key]=sorted(basket)
        preview=st.selectbox('预览文件',[r['路径'] for r in rows],format_func=labels.get)
        p=index[preview]
        with st.expander('查看内容'):
            if p.suffix.lower() in {'.png','.jpg','.jpeg'}:st.image(str(p),use_container_width=True)
            elif p.suffix.lower() in {'.txt','.md','.csv','.tsv','.json','.log'}:
                view=read_result(target,preview)
                from decision.chat_names import readable_methods
                if p.name=='chat_methods.md':st.markdown(readable_methods(target,view['text']))
                else:st.code(view['text'][:16000])
                st.caption('最多预览16000字符；完整内容请下载。')
            else:st.caption('此格式请下载后查看。')
        if p.stat().st_size<=100*1024*1024:st.download_button('↓ 下载当前文件',download_content(target,p),file_name=labels[preview],key='file_'+ident+'_'+name+'_'+preview)
        else:st.info('单文件超过100MB，请使用SFTP下载：'+str(p))
    else:st.caption('选择文件夹查看文件。')
    st.divider();st.caption('已勾选 '+str(len(basket))+' 个文件（跨目录保留选择）')
    if basket:
        with st.expander('所选文件清单'):st.write('\n\n'.join(labels[n] for n in sorted(basket)))
        if st.button('打包所选文件',type='primary'):
            try:
                data=zip_selection(target,sorted(basket))
                st.session_state['archive_'+ident]=(name,sorted(basket),data)
            except ValueError as e:st.warning(str(e))
        archive=st.session_state.get('archive_'+ident)
        if archive and archive[:2]==(name,sorted(basket)):st.download_button('↓ 下载所选文件 ZIP',archive[2],file_name=safe_name(task_label(target))+'_结果.zip')
    st.caption('只浏览此工作区的分析结果及复现记录。运行中的文件可能不完整；最终结论需核对阶段状态。')
