"""Separate decision validation from model fitting and phenotype description."""
import re


def goal(text):
    s=str(text)
    return bool(re.search(r'亲本|母本|父本',s) and re.search(r'真实|实测|真值|观测',s) and re.search(r'推荐|筛选|入选|排名|决策|验证|对比|比较',s))


def truth_only(text):
    s=str(text).rsplit('\n\n用户补充信息：',1)[-1]
    if re.search(r'自己对比|不用(?:你)?对比|不要(?:你)?对比|不需要(?:你)?对比',s):return True
    if re.search(r'(?:并|再|同时|然后|与|和).{0,12}(?:对比|比较)|(?:对比|比较).{0,18}预测|预测.{0,18}(?:对比|比较)',s):return False
    return bool(re.search(r'仅(?:输出|生成|分析|评价)?.{0,8}(?:真实|实测)|只(?:给|看|输出|分析|评价|生成)?.{0,8}(?:真实|实测)',s))
