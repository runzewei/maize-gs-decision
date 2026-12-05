"""Export exact published source, then apply a hash-guarded development update."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def apply_update(source, payload, manifest):
    entries = json.loads(manifest.read_text())
    for name, record in entries.items():
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise RuntimeError(f'非法更新路径：{name}')
        item, target = payload/name, source/name
        if sha256(item) != record['new_sha256']:
            raise RuntimeError(f'更新包校验失败：{name}')
        if not target.resolve().is_relative_to(source.resolve()):
            raise RuntimeError(f'更新目标超出源码目录：{name}')
        actual = sha256(target) if target.is_file() else None
        if actual not in (record['old_sha256'], record['new_sha256']):
            raise RuntimeError(f'源码与预期基线不同，不覆盖：{name}')
    # All preimages were checked before writing; retain exact originals for rollback.
    previous = {name:(source/name).read_bytes() if (source/name).is_file() else None for name in entries}
    try:
        for name in entries:
            target = source/name
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name+'.p0-update.tmp')
            temporary.write_bytes((payload/name).read_bytes())
            temporary.replace(target)
    except Exception:
        for name, content in previous.items():
            target = source/name
            if content is None:
                target.unlink(missing_ok=True)
            else:
                target.write_bytes(content)
        raise
    print(f'PASS: {len(entries)} 个开发文件已核验并应用。')


def bootstrap(root, image):
    source = root/'source'
    if not source.exists():
        subprocess.run(['docker','image','inspect',image], stdout=subprocess.DEVNULL, check=True)
        staging = Path(tempfile.mkdtemp(prefix='.export-',dir=root))
        container = None
        try:
            container = subprocess.check_output(['docker','create','--entrypoint','/bin/true',image],text=True).strip()
            (staging/'source').mkdir()
            # No -L: large resources remain links to /opt/bundle inside the image.
            subprocess.run(['docker','cp',container+':/opt/app/.',str(staging/'source')],check=True)
            (staging/'source').rename(source)
        finally:
            if container:
                subprocess.run(['docker','rm',container], stdout=subprocess.DEVNULL, check=True)
            shutil.rmtree(staging)
    apply_update(source,root/'payload',root/'update_manifest.json')
    env = root/'.env'
    if not env.exists():
        with env.open('x') as handle:
            handle.write(f'GS_IMAGE={image}\nGS_UID={os.getuid()}\nGS_GID={os.getgid()}\nGS_DEV_PORT=18507\n')
        env.chmod(0o600)
    for relative in ('dev-home/vector_db','dev-home/conversations','dev-data/00_input','dev-data/runs','dev-data/results','dev-data/inbox'):
        (root/relative).mkdir(parents=True,exist_ok=True)
    print('PASS: 开发环境准备好；没有启动/停止原发布容器。')


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image',default='runzewei/maize-gs-decision:1.0.0-beta.2-full-v3')
    args=parser.parse_args()
    try:
        bootstrap(Path(__file__).resolve().parent,args.image)
    except (OSError,RuntimeError,ValueError,subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))
