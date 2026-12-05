"""Shared on-disk contract for isolated, generated-code jobs."""
import hashlib,json,os,re,time,uuid
from pathlib import Path,PurePosixPath

SUFFIXES={'.png','.jpg','.jpeg','.webp','.svg','.pdf','.csv','.tsv','.json','.txt','.md','.xlsx','.html'}
TERMINAL={'completed','failed','timed_out','cancelled','interrupted'}

def read(path):
    try:
        value=json.loads(Path(path).read_text());return value if isinstance(value,dict) else {}
    except (ValueError,OSError):return {}

def write(path,value,owner=None):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name('.'+path.name+'.'+uuid.uuid4().hex)
    try:
        with temp.open('w') as stream:
            os.chmod(temp,0o600);json.dump(value,stream,ensure_ascii=False,indent=2)
        if owner:os.chown(temp,*owner)
        os.replace(temp,path)
    finally:temp.unlink(missing_ok=True)

def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()

def job_id(value):
    if not isinstance(value,str) or not re.fullmatch('[0-9a-f]{32}',value):raise ValueError('脚本任务编号无效')
    return value

def relative(value):
    path=PurePosixPath(str(value))
    if not str(value) or path.is_absolute() or any(part in ('..','.') for part in str(value).split('/')) or '\\' in str(value) or '\x00' in str(value):raise ValueError('文件路径必须位于任务目录内')
    return str(path)

def folder(queue,ident):
    queue=Path(queue).resolve();path=queue/job_id(ident)
    if path.is_symlink() or not path.resolve().is_relative_to(queue):raise ValueError('脚本任务路径异常')
    return path

def artifacts(output,owner=None):
    output=Path(output);items=[];total=0
    if not output.is_dir():return items
    for path in sorted(output.rglob('*')):
        if path.is_symlink():raise ValueError('脚本产物不能为链接：'+str(path.relative_to(output)))
        if not path.is_file():continue
        # Data artifacts may use arbitrary formats (HDF5, RDS, NPZ, Parquet...).
        # They are downloaded as bytes; active content is never auto-executed.
        size=path.stat().st_size
        if not size:continue
        metadata={}
        if path.suffix.lower() in ('.png','.jpg','.jpeg','.webp'):
            from PIL import Image
            with Image.open(path) as picture:
                if picture.width*picture.height>25000000:raise ValueError('图片超过2500万像素，请降低尺寸')
                metadata={'width':picture.width,'height':picture.height,'format':picture.format}
                picture.verify()
            from PIL import ImageStat
            with Image.open(path) as picture:
                if max(ImageStat.Stat(picture.convert('RGB').resize((64,64))).stddev)<.1:raise ValueError('图片为纯色或空白，未形成可用结果图')
        elif path.suffix.lower()=='.pdf':
            with path.open('rb') as stream:
                if stream.read(5)!=b'%PDF-':raise ValueError('PDF产物格式校验失败')
        elif path.suffix.lower()=='.json':json.loads(path.read_text())
        total+=size
        if size>64*1024*1024 or total>256*1024*1024 or len(items)>=100:raise ValueError('脚本产物超过大小或数量上限')
        if owner:os.chown(path,*owner)
        items.append({'path':str(path.relative_to(output)),'bytes':size,'sha256':digest(path),**metadata})
    return items
