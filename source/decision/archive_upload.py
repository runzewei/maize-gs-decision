"""Extract only bounded data attachments from a ZIP, never arbitrary files."""
import stat,zipfile
from pathlib import PurePosixPath
from decision.chat_files import store_upload
SUFFIXES=('.vcf','.vcf.gz','.hmp','.hmp.txt','.hmp.txt.gz','.csv','.tsv','.txt','.xlsx')
def expand_zip(upload,base,ident,state):
    upload.seek(0)
    with zipfile.ZipFile(upload) as archive:
        items=archive.infolist()
        if len(items)>2000:raise ValueError('ZIP条目超过2000，请拆分上传')
        selected=[];total=0;seen=set()
        for item in items:
            p=PurePosixPath(item.filename)
            if item.is_dir() or '__MACOSX' in p.parts:continue
            if p.is_absolute() or '..' in p.parts or '\\' in item.filename or stat.S_ISLNK(item.external_attr>>16) or item.flag_bits&1:raise ValueError('ZIP含越界路径、软链接或加密文件')
            if item.filename in seen:raise ValueError('ZIP中存在重复路径')
            seen.add(item.filename)
            mode=stat.S_IFMT(item.external_attr>>16)
            if mode not in (0,stat.S_IFREG):raise ValueError('ZIP只接受普通文件，不接受设备或其他特殊条目')
            if item.file_size>300*1024*1024 or item.file_size/max(item.compress_size,1)>2000:raise ValueError('ZIP中单个文件过大或压缩比例异常')
            total+=item.file_size;selected.append(item)
        if total>1024*1024*1024 or len(selected)>100:raise ValueError('ZIP数据展开超过1GB或100文件，请分批')
        if not selected:raise ValueError('ZIP内没有可保存的普通附件')
        # Validate every member before writing any content. A later I/O failure
        # may leave already extracted session-local files available for retry.
        result=[]
        for item in selected:
            with archive.open(item) as source:
                class Upload:
                    name=PurePosixPath(item.filename).name
                    def seek(self,n):return source.seek(n)
                    def read(self,n=-1):return source.read(n)
                result.append(store_upload(Upload(),base,ident,state,source_path=upload.name+'/'+item.filename))
        return result
