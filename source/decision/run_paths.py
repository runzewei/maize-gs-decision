"""Resolve historical launcher directories to their recorded output directory."""
import json
from pathlib import Path


def output_directory(folder):
    folder = Path(folder).resolve()
    if (folder/'selection.json').is_file():
        return folder
    try:
        with (folder/'launcher.log').open() as stream:
            data, _ = json.JSONDecoder().raw_decode(stream.read(65536).lstrip())
        candidate = folder.parent/Path(data['root']).name
        if candidate.is_dir() and not candidate.is_symlink() and candidate.parent == folder.parent:
            selection = json.loads((candidate/'selection.json').read_text())
            if selection == data.get('selection'):
                return candidate
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return folder


def launcher_directory(folder):
    folder = Path(folder).resolve()
    if (folder/'ui_job.json').is_file():
        return folder
    if not folder.parent.is_dir():
        return folder
    for candidate in sorted(folder.parent.iterdir()):
        if candidate.is_dir() and not candidate.is_symlink() and (candidate/'ui_job.json').is_file():
            if output_directory(candidate) == folder:
                return candidate
    return folder
