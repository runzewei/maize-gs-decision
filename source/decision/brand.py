"""The MaizeGS MG/kernels mark shared by the app and browser tab."""
from pathlib import Path


ICON_PATH = Path(__file__).resolve().parent / 'assets' / 'maizegs_mg_f.png'


def mark() -> str:
    return '<span class="maizegs-mark" role="img" aria-label="MaizeGS"></span>'
