"""Exercise all pages with no inputs and synthetic result files in a temp project."""
import shutil
import tempfile
from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]

def ensure(app, name):
    assert not app.exception, [(e.message) for e in app.exception]
    print('PASS: '+name)

app = AppTest.from_file(str(ROOT/'decision/app.py')).run()
ensure(app, 'knowledge home')
for page in ['运行设置', '任务监控', '结果总览', '证据智能体', '知识问答']:
    app.sidebar.radio[0].set_value(page).run()
    ensure(app, page)
    if page == '知识问答':
        app.chat_input[0].set_value('如何避免验证泄漏').run()
        ensure(app, 'local knowledge chat')
    if page == '证据智能体':
        app.chat_input[0].set_value('当前进度如何').run()
        ensure(app, 'local evidence chat')

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    shutil.copytree(ROOT/'decision', root/'decision', ignore=shutil.ignore_patterns('__pycache__'))
    prediction = root/'results/08_prediction'
    (prediction/'evaluation').mkdir(parents=True)
    (prediction/'selection').mkdir()
    metrics = 'batch\ttrait\tsite\tmodel\tevaluation_set\tpearson\trmse\n2024_v1\tYD_6500\tpooled\tG\tcommon\t0.5\t1.2\n'
    for name in ['external_prediction_metrics.tsv','train_cv_metrics.tsv']:
        (prediction/'evaluation'/name).write_text(metrics, encoding='utf-8')
    (prediction/'selection/cv_selected_strategy.tsv').write_text('batch\tsite\tmodel\n2024_v1\tpooled\tG\n', encoding='utf-8')
    (prediction/'selection/best_crosses.tsv').write_text('batch\tsite\toffspring_id\tfemale_id\tmale_id\tmodel\tprediction\trank\n2024_v1\tYaL\tA\tF\tM\tG\t12\t1\n', encoding='utf-8')
    app = AppTest.from_file(str(root/'decision/app.py')).run()
    app.sidebar.radio[0].set_value('结果总览').run()
    ensure(app, 'synthetic results overview')
    next(b for b in app.button if b.label == '准备关键结果压缩包').click().run()
    ensure(app, 'key result ZIP preparation')
    app.radio[0].set_value('训练验证').run()
    ensure(app, 'training metrics')
    app.radio[0].set_value('策略选择').run()
    ensure(app, 'strategy metrics')

import pipeline.selection as selection_module
original = selection_module.inventory
selection_module.inventory = lambda root: {batch: {'traits':['YD_6500', 'PH_6500'], 'sites':['YaL'], 'weather_pattern':'{root}/00_input/environment/daily/'+batch+'/weather_{site}.csv'} for batch in ['2023','2024_v1']}
try:
    app = AppTest.from_file(str(ROOT/'decision/app.py')).run()
    app.sidebar.radio[0].set_value('运行设置').run()
    ensure(app, 'populated run settings')
    next(b for b in app.button if b.label == '检查输入与环境').click().run()
    ensure(app, 'Windows deployment guidance')
finally:
    selection_module.inventory = original

print('All UI checks passed; no synthetic data retained.')
