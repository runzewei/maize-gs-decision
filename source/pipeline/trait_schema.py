"""Shared field-name rules; numeric suffixes describe density only when present."""
import re

TRAIT_PATTERN = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
METADATA = {'year', 'batch', 'site', 'offspring_id', 'female_id', 'male_id',
            'source_file', 'row_in_input'}


def valid_trait(name):
    return bool(TRAIT_PATTERN.fullmatch(name)) and name not in METADATA


def split_trait(code):
    match = re.fullmatch(r'(.+)_([1-9][0-9]*)', code)
    return (match[1], int(match[2])) if match else (code, None)


