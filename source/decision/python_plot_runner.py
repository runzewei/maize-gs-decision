"""Runtime compatibility for saved scripts; original script bytes stay intact."""
import functools
import inspect
import runpy
import sys
from pathlib import Path


def enable_excel_runtime():
    """Prefer installed packages and supply the release's offline XLSX engine."""
    bundle = str(Path(__file__).with_name('excel_runtime.zip'))
    if bundle not in sys.path:
        sys.path.append(bundle)


def excel_self_test():
    from io import BytesIO
    enable_excel_runtime()
    import openpyxl
    import pandas as pd
    workbook = openpyxl.Workbook()
    workbook.active.append(['YaL', 86.5])
    stream = BytesIO()
    workbook.save(stream)
    stream.seek(0)
    values = pd.read_excel(stream, header=None, dtype=str)
    if values.iloc[0].tolist() != ['YaL', '86.5']:
        raise RuntimeError('Excel 回读结果不一致')
    print('Excel 读写通过', sys.executable, openpyxl.__version__, openpyxl.__file__)


def install_boxplot_compat():
    try:
        from matplotlib.axes import Axes
    except ImportError:return False
    original=Axes.boxplot
    if getattr(original,'_maizegs_boxplot_compat',False):return True
    signature=inspect.signature(original).parameters
    # Only bridge the documented rename, never change plotted data/statistics.
    if 'labels' in signature:return False
    @functools.wraps(original)
    def boxplot(self,*args,**kwargs):
        if 'labels' in kwargs:
            if 'tick_labels' in kwargs:raise TypeError('boxplot cannot specify both labels and tick_labels')
            labels=kwargs.pop('labels')
            if 'tick_labels' in signature:kwargs['tick_labels']=labels
            else:raise TypeError('This Matplotlib boxplot has neither labels nor tick_labels')
        return original(self,*args,**kwargs)
    boxplot._maizegs_boxplot_compat=True;Axes.boxplot=boxplot
    return True


def main(script='/code/script.py'):
    enable_excel_runtime()
    install_boxplot_compat()
    sys.argv=[script,*sys.argv[1:]]
    try:
        runpy.run_path(script,run_name='__main__')
    except KeyError as error:
        # Report labels from the failing pandas object, never the table values.
        frame = error.__traceback__
        while frame:
            obj = frame.tb_frame.f_locals.get('self')
            cls = type(obj)
            if cls.__module__.startswith('pandas.') and cls.__name__ in ('Series', 'DataFrame'):
                labels = obj.index if cls.__name__ == 'Series' else obj.columns
                print('缺少字段 %s；可用标签（最多60项）：%s' %
                      (str(error)[:120], ', '.join(str(v)[:100] for v in labels[:60])), file=sys.stderr)
                break
            frame = frame.tb_next
        raise


if __name__=='__main__':
    if sys.argv[1:] == ['--excel-self-test']:
        excel_self_test()
    else:
        main()
