"""Distinguish a reply to one pending field from a new user question."""
import re


def inventory_question(text):
    text = str(text).strip()
    return bool(re.search(r'(?:哪些|什么|多少|几个).{0,16}(?:数据|附件|文件|批次)|'
                          r'(?:数据|附件|文件|批次).{0,16}(?:有哪些|有多少|有几个)|'
                          r'(?:列出|查看|检查|核对).{0,12}(?:已有|当前|本会话|所有|全部).{0,8}(?:数据|附件|文件|批次)', text))


def is_question(text):
    return inventory_question(text) or bool(re.search(
        r'什么|哪些|为何|为什么|怎么|如何|是否|能否|可不可以|能不能|吗[？?。!！]?$|[？?]$', str(text)))


def supplement_request(text):
    """Recognize authorization, not a canned reply or a tool plan."""
    text=str(text)
    if re.search(r'什么|哪些|为何|为什么|怎么|如何|是否|能否|可不可以|能不能|吗[？?。!！]?$|[？?]',text):return False
    if re.search(r'(?:不要|不进行|不做|暂不|先不|不能)(?:修改|追加|补齐|绑定|登记)|仅核对|只核对|仅检查|只检查',text):return False
    return bool(re.search(r'(?:追加|补齐|补登记|补充).*(?:数据|环境|天气|表型|关联)|(?:天气|环境|辅助|低密度).*(?:绑定|登记)|(?:绑定|登记).*(?:天气|环境|辅助|低密度)',text,re.S))


def label_reply(text, draft):
    """Only consume a plausible field answer; ordinary dialogue reaches the LLM."""
    text = str(text).strip().rstrip('。.!！')
    if not isinstance(draft, dict) or is_question(text):
        return False
    step = draft.get('step')
    if re.match(r'批次叫|批次名是|批次名为|命名为|重新选择表型|配对不对', text):
        return True
    if re.search(r'(?:现在|本次|刚|新).*(?:提交|上传)|(?:提交|上传).*(?:这|预测)', text):
        return bool(re.search(r'训练|验证|测试|预测|候选', text))
    if step == 'role':
        return bool(re.search(r'训练|验证|测试|待预测|用于预测|想要预测|预测集|候选|\b(?:train|test|validation|valid|predict)\b', text, re.I))
    if step == 'traits':
        value = re.sub(r'^(?:目标性状是|目标性状为|性状是|性状用|选择性状|预测性状是)\s*[:：]?\s*', '', text)
        return bool(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:[,，;；、和\s]+[A-Za-z][A-Za-z0-9_]*)*', value))
    if step in ('genotype', 'phenotype', 'parent'):
        return bool(re.fullmatch(r'(?:\d+\s*[,，;；、 ]*)+|\d+\s*(?:个)?样本(?:的那个)?', text)
                    or re.search(r'\.(?:vcf|gz|hmp|csv|tsv|txt|xlsx)\b|[a-f0-9]{8,}', text, re.I)
                    or re.fullmatch(r'[A-Za-z0-9_-]+', text)
                    or re.search(r'无表型|没有表型|只有基因型|^无$', text))
    if step in ('batch', 'site', 'id_column', 'source_batch'):
        return bool(re.fullmatch(r'[\w-]+', text) or re.match(r'地点列是|地点列为|地点字段是|列名前缀是地点|列名后缀是地点', text))
    return text in ('确认地点映射', '确认', '是', '确认地点映射并排除未映射列',
                    '先不转换', '取消转换', '作为缺失码', '保留数值', '按列合并')
