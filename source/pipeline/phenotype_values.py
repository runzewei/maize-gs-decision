"""Numeric phenotype parsing shared by field discovery and batch normalization."""
import math
import re

MISSING = {'', '-', '--', '.', '/', 'na', 'n/a', 'nan', 'null', 'none', '未测', '缺失', '无'}
NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
THOUSANDS = re.compile(r'[+-]?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?')


def parse_phenotype(value):
    """Return a canonical numeric string or NA, plus an auditable classification."""
    text = str(value).strip() if value is not None else ''
    if text.lower() in MISSING:
        return 'NA', 'missing_token'
    normalized = text.replace(',', '') if THOUSANDS.fullmatch(text) else text
    if NUMBER.fullmatch(normalized):
        return (normalized, 'numeric') if math.isfinite(float(normalized)) else ('NA', 'non_finite')
    if text.lower() in {'inf', '+inf', '-inf', 'infinity', '+infinity', '-infinity'}:
        return 'NA', 'non_finite'
    return 'NA', 'unrecognized_text'
