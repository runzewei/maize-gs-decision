"""Safe Streamlit preview helpers for local analysis figures.

Never embed server-local PDF paths in an iframe. Browsers cannot access those paths
and Edge/Chromium may show a blocked-page placeholder. Prefer raster/web-native
previews and keep the vector PDF as a download artifact.
"""
from __future__ import annotations
from pathlib import Path
import streamlit as st

IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg'}


def matching_preview(path: Path) -> Path | None:
    """Return a same-stem web preview if one exists."""
    for suffix in ('.png', '.jpg', '.jpeg', '.webp'):
        candidate = path.with_suffix(suffix)
        if candidate.is_file():
            return candidate
    return None


def display_figure(path: Path, *, width='stretch') -> None:
    """Display local figures without trying to iframe a local PDF path."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        st.image(str(path), width=width)
        return
    if suffix == '.pdf':
        preview = matching_preview(path)
        if preview is not None:
            st.image(str(preview), width=width)
            st.caption(f'网页预览：{preview.name}；下方可下载原始 PDF。')
        else:
            st.info('该结果只有 PDF。浏览器不直接嵌入服务器本地 PDF，以避免 Edge/Chromium 的“页面被阻止”。请下载 PDF，或重跑新版绘图步骤生成 PNG 网页预览。')
        return
    st.info(f'暂不支持直接预览 {suffix or "该格式"}；请下载文件查看。')
