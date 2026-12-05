"""Real tqdm when installed; transparent line-log fallback otherwise."""
import sys,time
try:
    from tqdm import tqdm
except ImportError:
    class tqdm:
        warned=False
        def __init__(self,iterable=None,total=None,desc='',unit='item',file=None,mininterval=2,**kwargs):
            self.iterable=iterable;self.total=total if total is not None else (len(iterable) if hasattr(iterable,'__len__') else None)
            self.desc=desc;self.file=file or sys.stdout;self.n=0;self.last=0;self.mininterval=mininterval
            if not tqdm.warned:
                print('[INFO] tqdm未安装，使用逐行进度日志；安装requirements.txt可启用tqdm进度条。',file=self.file,flush=True);tqdm.warned=True
        def update(self,n=1):
            self.n+=n
            if time.monotonic()-self.last>=self.mininterval:
                self.show();self.last=time.monotonic()
        def show(self):
            print(f'[PROGRESS] {self.desc}: {self.n}/{self.total if self.total is not None else "?"}',file=self.file,flush=True)
        def close(self):self.show()
        def __iter__(self):
            try:
                for item in self.iterable:
                    yield item
                    self.update()
            finally:self.close()
