"""Compact library totals, explicit duplicate preview and background ingestion."""
from decision.libraries import (LIBRARIES, catalog, current, recent_jobs, stage_upload,
                                storage, submit, versions, rollback, library_totals,
                                preview_documents, folder_batch)

STATUS = {'queued': ('等待处理', 'Queued'), 'running': ('正在入库', 'Indexing'),
          'succeeded': ('已完成', 'Completed'), 'failed': ('失败', 'Failed'),
          'interrupted': ('已中断', 'Interrupted')}


def render_library_panel(root, st, tx):
    selected = st.multiselect(tx('回答时使用哪些文献库？', 'Libraries to use for answers'),
                             list(LIBRARIES), default=list(LIBRARIES),
                             format_func=lambda ident: LIBRARIES[ident], key='knowledge_library_scope')
    from decision.online_ui import render as render_online
    render_online(root,st,tx)
    jobs = recent_jobs(root, 5)
    active = any(job['status'] in ('queued', 'running') for job in jobs)

    @st.fragment(run_every=5 if active else None)
    def summary():
        if active and not any(job['status'] in ('queued','running') for job in recent_jobs(root,5)):
            st.rerun()
        totals = library_totals(root)
        left, right = st.columns(2)
        left.metric(tx('已入库文献总数（按文件去重）', 'Indexed documents (unique files)'), totals['documents'])
        right.metric(tx('知识库数量', 'Libraries'), len(LIBRARIES))
        st.caption(tx('总数包含原有 GS 文献；同一 PDF 加入多个库只计一次。不同 PDF 版本暂按不同文件统计。',
                      'Includes bundled GS papers. Identical PDFs in several libraries count once; different PDF versions count separately.'))
        with st.expander(tx('查看各文献库数量','Counts by library')):
            rows=catalog(root)
            st.dataframe([{'知识库 / Library':r['name'],'总文献 / Total':r['documents'],
                           '原有文献 / Bundled':r['base_documents'],'后续加入 / Managed':r['managed_documents'],
                           '片段 / Chunks':r['chunks']} for r in rows],hide_index=True,use_container_width=True)
            st.caption(tx('同一论文可以属于多个库，各行不能直接相加作为去重总数；正在处理的文件尚不计入。',
                          'A paper can belong to several libraries; row counts are not unique totals. Pending files are excluded.'))
        for job in recent_jobs(root, 3):
            label = STATUS.get(job['status'], (job['status'],job['status']))
            message = f"{LIBRARIES[job['library']]} · {tx(*label)} · {job.get('message','')}"
            if job['status'] in ('failed', 'interrupted'):
                st.warning(message)
            elif job['status'] in ('queued', 'running'):
                st.info(message)
            else:
                st.caption(message)
    summary()
    with st.expander(tx('管理文献：查看总量、添加与更新', 'Manage literature: totals, additions and updates')):
        target = st.selectbox(tx('添加到哪个文献库？', 'Destination library'), list(LIBRARIES),
                              index=1, format_func=lambda ident: LIBRARIES[ident], key='library_upload_target')
        mode = st.radio(tx('文献从哪里来？', 'Literature source'), ['upload','folder'], horizontal=True,
                        format_func=lambda value: tx('上传 PDF', 'Upload PDFs') if value=='upload' else
                                                  tx('服务器已有 PDF 文件夹', 'Existing server PDF folder'), key='library_input_mode')
        files = []
        folder = ''
        if mode == 'upload':
            files = st.file_uploader(tx('选择 PDF（每次最多20篇；每篇100 MiB，合计500 MiB）',
                                        'Choose PDFs (20 maximum; 100 MiB each, 500 MiB total)'),
                                     type=['pdf'], accept_multiple_files=True, key='literature_files')
            signature = (target, mode, tuple((getattr(f,'file_id',id(f)),f.name,f.size) for f in files))
        else:
            st.caption(tx('已有 PDF 放入服务器 dev-data/inbox 下的文件夹，无需逐篇上传。填写相对于 inbox 的文件夹名，例如 papers。',
                          'Place PDFs under dev-data/inbox on the server; enter a folder relative to inbox, such as papers.'))
            folder = st.text_input(tx('文献文件夹', 'PDF folder'), placeholder='papers', key='library_folder')
            signature = (target, mode, folder)
            st.caption(tx('如果已有的是其他系统的向量数据库，请先导出原始 PDF；本版不直接导入未知嵌入模型的数据库。',
                          'For a vector database from another system, export its source PDFs first. Unknown embedding indexes are not imported directly.'))
        saved = st.session_state.get('library_ingest_preview', {})
        if saved.get('signature') != signature:
            saved = {}
        if st.button(tx('先检查文献是否已存在', 'Check for existing papers first'), disabled=not (files or folder)):
            try:
                if mode == 'upload':
                    if len(files)>20 or sum(f.size for f in files)>500*1024*1024:
                        raise ValueError('每次最多20篇、合计500 MiB')
                    documents=[]
                    for item in files:
                        item.seek(0)
                        documents.append(stage_upload(root,item.name,item))
                else:
                    batch=folder_batch(root,folder,target)
                    documents=batch['documents']
                    st.info(tx(f"已检查 {batch['scanned']} 个PDF，跳过本库已有 {batch['skipped']} 个，准备下一批 {len(documents)} 个。",
                               f"Checked {batch['scanned']} PDFs, skipped {batch['skipped']}; prepared {len(documents)}."))
                saved={'signature':signature,'documents':documents}
                st.session_state['library_ingest_preview']=saved
            except Exception as error:
                st.error(str(error))
        if saved:
            preview=preview_documents(root,target,saved['documents'])
            labels={'new':tx('新文献','New file'), 'already_here':tx('本库已有，将跳过','Already here; skipped'),
                    'other_library':tx('其他库已有，可加入本库','In another library; can add here'),
                    'batch_duplicate':tx('本批重复，将跳过','Duplicate in batch; skipped')}
            st.dataframe([{'文件 / File':r['filename'],'检查结果 / Result':labels[r['status']],
                           '已有位置 / Existing libraries':', '.join(LIBRARIES[i] for i in r['libraries']) or '—'}
                          for r in preview], hide_index=True, use_container_width=True)
            pending=[doc for doc,row in zip(saved['documents'],preview) if row['status'] in ('new','other_library')]
            st.caption(tx('同一文件不会在本库重复入库。加入其他主题库属于新归属，兼容的已有向量可直接复用。不同PDF内容不自动当作同一论文。',
                          'Identical files are skipped in this library. Cross-library membership may reuse compatible vectors. Different PDF contents are not automatically merged as one paper.'))
            if not pending:
                st.success(tx('没有需要新增的文献。', 'No new documents to add.'))
            if st.button(tx(f'确认将 {len(pending)} 篇加入此库',f'Add {len(pending)} documents to this library'),
                         disabled=not pending or active, type='primary'):
                try:
                    ident=submit(root,target,pending)
                    st.session_state.pop('library_ingest_preview',None)
                    st.session_state['library_notice']=tx('入库任务已提交：','Indexing submitted: ')+ident[:12]
                    st.rerun()
                except Exception as error:
                    st.error(str(error))
        if st.session_state.get('library_notice'):
            st.success(st.session_state.pop('library_notice'))
        if st.button(tx('刷新文献数量与状态','Refresh totals and status')):
            st.rerun()
        state=current(root,target)
        documents=state.get('documents',{})
        with st.expander(tx('文献清单与版本管理','Document list and release management')):
            if target=='gs':
                baseline=root/'knowledge/vector_db/build_manifest.json'
                from decision.libraries import read_json
                base=read_json(baseline)
                st.caption(tx('原有GS文献（只读）：','Bundled GS papers (read-only): ')+str(base.get('indexed_documents',0)))
                st.dataframe([{'文件 / File':name,'片段 / Chunks':doc.get('chunks','—')}
                              for name,doc in base.get('documents',{}).items()], hide_index=True,use_container_width=True)
            if documents:
                st.dataframe([{'文件 / File':doc['filename'],'片段 / Chunks':doc['chunks'],'文件ID / ID':sha}
                              for sha,doc in documents.items()],hide_index=True,use_container_width=True)
                removed=st.multiselect(tx('从本库移除','Remove from this library'), list(documents),
                                       format_func=lambda sha:documents[sha]['filename']+' · '+sha[:8],key='remove_documents_'+target)
                if st.button(tx('提交移除任务','Submit removal'),disabled=not removed or active):
                    try:
                        submit(root,target,[],remove=removed)
                        st.rerun()
                    except Exception as error:
                        st.error(str(error))
                st.caption(tx('移除后旧版本与原文件保留，以便回退；不等于物理删除。','Old versions and files remain for rollback; removal is not physical erasure.'))
            previous=[v for v in versions(root,target) if v['version']!=state.get('version')]
            if previous:
                choice=st.selectbox(tx('恢复已有版本','Restore a previous release'),[v['version'] for v in previous],
                                    format_func=lambda ident:next(v['published_at']+' · '+ident[:12] for v in previous if v['version']==ident),
                                    key='rollback_version_'+target)
                if st.button(tx('恢复该版本','Restore release'),disabled=active):
                    try:
                        rollback(root,target,choice)
                        st.rerun()
                    except Exception as error:
                        st.error(str(error))
            st.caption(tx('存储目录：','Storage: ')+str(storage(root)))
        st.caption(tx('扫描PDF需先OCR；检索文献可通过上方联网入口添加。文件按内容去重；不同PDF版本不自动合并。',
                      'Scanned PDFs need OCR. Use online discovery above to add papers. Files are deduplicated by content; different PDF versions remain separate.'))
    return selected


def source_label(row):
    return '；'.join(f"{item['name']}@{item['version']}" for item in row.get('library_sources',[]))
