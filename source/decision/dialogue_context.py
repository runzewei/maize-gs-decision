"""Resolve short replies only against one durable, current pending question."""
import re


def operation_text(question):
    """An explanatory side question must not veto an independent command.

    Explicit negative clauses are always retained. This is a compatibility guard,
    not an attempt to infer arbitrary user goals with regular expressions.
    """
    text = str(question)
    parts = re.split(r'[。；;\n！？!?]|(?:另外|同时)', text)
    actionable = [part for part in parts if re.search(r'请|帮我|现在执行|现在写入|直接|开始|继续', part)
                  and not re.search(r'如何|怎么|怎样|是否|能否|假设|假如', part)]
    if not actionable:
        return text
    return '。'.join(part for part in parts
                    if not re.search(r'如何|怎么|怎样|是否|能否|假设|假如', part)
                    or re.search(r'不要|不许|禁止|只读|暂不|先不|未经', part))


def natural_reply(pending, text):
    """Return a canonical response or None; never execute a new instruction."""
    if not isinstance(pending, dict) or not pending.get('id'):
        return None
    value = str(text).strip().rstrip('。.!！')
    if re.match(r'^(?:同意本次操作|跳过本次操作|补充信息[：:])',value):
        return None
    if re.search(r'换个|新话题|取消待办|取消这项|不继续了|另一个任务|重新开始', value):
        return None
    if pending.get('operation'):
        if re.fullmatch(r'(?:好的?[，,\s]*)?(?:同意|确认|确认执行|同意执行|允许本次操作|可以执行|执行吧|开始吧|继续)', value):
            return '同意本次操作 ' + pending['id']
        if value in ('不同意', '跳过', '不执行了', '取消本次操作'):
            return '跳过本次操作 ' + pending['id']
        return None
    from decision.chat_turn_intent import is_question
    if not value or len(value) > 600 or is_question(value):
        return None
    # Separate new tasks from answers such as a filename, version, unit or range.
    if re.search(r'^(?:请|帮我|现在|另请|另外).{0,20}(?:运行|执行|提交|登记|训练|预测|生成|绘制|删除|写入)', value):
        return None
    return '补充信息：' + pending['id'] + '：' + value


def abandons_pending(text):
    return bool(re.search(r'换个(?:问题|话题)|新话题|取消待办|取消这项|不继续了|另一个任务|重新开始', str(text)))
