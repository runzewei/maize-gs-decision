"""Render generated report images from their own run directory."""
from pathlib import Path
import re


def render(st,path):
    path=Path(path);buffer=[]
    for line in path.read_text().splitlines():
        m=re.fullmatch(r'!\[[^\]]*\]\(([^)]+)\)',line.strip())
        image=(path.parent/m[1]).resolve() if m else None
        if image and image.is_relative_to(path.parent.resolve()) and image.is_file():
            if buffer:st.markdown('\n'.join(buffer));buffer=[]
            st.image(str(image))
        else:buffer.append(line)
    if buffer:st.markdown('\n'.join(buffer))
