"""PDF/Markdown preparation shared by the offline RAG indexer and its tests."""
from __future__ import annotations
import re
from pathlib import Path

DOI = re.compile(r'\b10\.\d{4,9}/[-._;()/:A-Z0-9]+', re.I)
YEAR = re.compile(r'\b(?:19|20)\d{2}\b')
HEADING = re.compile(r'^#{1,6}\s+(.+)$')
REFERENCES = re.compile(r'^#{1,6}\s*(?:references|bibliography|参考文献|文献目录)\s*$', re.I)
CAPTION = re.compile(r'^(?:figure|fig\.|table|图|表)\s*(?:\d+|[A-Z])\s*[.:：-]', re.I)


def clean_markdown(text: str) -> str:
    """Remove low-value standalone noise while retaining scientific discussion."""
    text = re.sub(r'\r\n?', '\n', text).replace('\x00', '')
    text = re.sub(r'(?s)\$\$.{0,4000}?\$\$', ' ', text)
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if REFERENCES.match(line):
            break
        if not line or line.startswith('![') or re.fullmatch(r'\d{1,4}', line):
            if not line:
                lines.append('')
            continue
        if CAPTION.match(line) and len(line) < 240:
            continue
        if len(line) < 140 and re.fullmatch(r'(?:doi:)?\s*https?://\S+', line, re.I):
            continue
        lines.append(re.sub(r'[ \t]+', ' ', line))
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip()


def metadata(text: str, source: Path) -> dict[str, str]:
    lines = [line.strip(' #') for line in text.splitlines() if line.strip()]
    title = next((line for line in lines[:20] if 12 <= len(line) <= 250
                  and not re.search(r'https?://|doi\.org/|\bdoi\s*:', line, re.I)
                  and not line.lower().startswith(('abstract', 'journal:', 'authors:'))), source.stem)
    first_page = '\n'.join(lines[:80])
    year = YEAR.search(source.stem) or YEAR.search(first_page)
    doi = DOI.search(first_page)
    journal = next((line.split(':', 1)[1].strip() for line in lines[:30] if line.lower().startswith('journal:')), '')
    author = next((line.split(':', 1)[1].split(',')[0].strip() for line in lines[:30] if line.lower().startswith('authors:')), '')
    article_type = 'review' if re.search(r'\breview\b|综述', title, re.I) else 'research'
    return {'title': title, 'first_author': author, 'year': year.group() if year else '',
            'journal': journal, 'doi': doi.group().rstrip('.,;') if doi else '',
            'article_type': article_type}


def split_sections(text: str) -> list[tuple[str, str]]:
    sections = []
    heading = 'Introduction'
    current = []
    for line in clean_markdown(text).splitlines():
        match = HEADING.match(line)
        if match:
            body = '\n'.join(current).strip()
            if body:
                sections.append((heading, body))
            heading = match.group(1).strip()
            current = []
        else:
            current.append(line)
    body = '\n'.join(current).strip()
    if body:
        sections.append((heading, body))
    return sections


def chunks(text: str, max_words: int = 512, overlap: int = 50) -> list[dict[str, object]]:
    """Keep headings and abstract boundaries; overlap long sections by words."""
    if not 0 <= overlap < max_words:
        raise ValueError('overlap must be smaller than max_words')
    result = []
    for heading, body in split_sections(text):
        words = body.split()
        if not words:
            continue
        abstract = bool(re.search(r'^(?:abstract|摘要)\b', heading, re.I))
        if abstract and len(words) <= max_words:
            result.append({'section': heading, 'is_abstract': True, 'text': f'[Abstract] {body}'})
            continue
        for start in range(0, len(words), max_words - overlap):
            part = words[start:start + max_words]
            if not part:
                break
            if len(part) < 80 and result and result[-1]['section'] == heading:
                result[-1]['text'] += ' ' + ' '.join(part)
            else:
                result.append({'section': heading, 'is_abstract': abstract,
                               'text': f'{heading}\n' + ' '.join(part)})
            if start + max_words >= len(words):
                break
    return result
