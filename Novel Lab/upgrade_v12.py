"""Install or roll back program files after taking an SQLite online backup."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

TARGET = Path.home()/'Desktop'/'个人'/'AI 工作空间'/'AI stroy_new'/'Novel Lab'
FILES = ('novel_lab.py', 'lab_pipeline.py', 'lab_quality.py', 'lab_runtime.py',
         'index.html', 'README.md', '启动.command', 'test_novel_lab.py',
         'test_pipeline.py', 'test_v12.py', 'upgrade_v12.py',
         '升级到V1.2.command', '回滚V1.2.command')


def verify_stopped(target):
    found = subprocess.run(['/usr/sbin/lsof', '-Fpcn', '+d', str(target)],
                           capture_output=True, text=True, check=False)
    owner = None
    command = ''
    for line in found.stdout.splitlines():
        if line.startswith('p'):
            owner = int(line[1:])
        elif line.startswith('c'):
            command = line[1:].lower()
        elif line == 'n'+str(target) and owner!=os.getpid() and command.startswith('python'):
            raise RuntimeError('Novel Lab 仍在运行。请先停止程序。')


def backup(target, tag):
    root = target/'upgrade_backups'
    root.mkdir(exist_ok=True)
    path = Path(tempfile.mkdtemp(prefix=datetime.datetime.now().strftime('%Y%m%d_%H%M%S_')+tag+'_',
                                 dir=root))
    files = {}
    for name in FILES:
        src=target/name
        if src.is_file():
            shutil.copy2(src,path/name)
            files[name]=hashlib.sha256((path/name).read_bytes()).hexdigest()
    source=target/'data'/'novel_lab.sqlite'
    with sqlite3.connect(source.as_uri()+'?mode=ro',uri=True) as old:
        with sqlite3.connect(path/'novel_lab.sqlite') as snapshot:
            old.backup(snapshot)
            if snapshot.execute('PRAGMA quick_check').fetchone()!=('ok',):
                raise RuntimeError('SQLite 快照未通过完整性检查')
    (path/'program-files.json').write_text(json.dumps(files,ensure_ascii=False,indent=2),encoding='utf-8')
    return path


def apply(source, target, names, previous):
    with tempfile.TemporaryDirectory(prefix='.novel-lab-',dir=target) as temp:
        staging=Path(temp)
        for name in names:
            shutil.copy2(source/name,staging/name)
        changed=[]
        try:
            for name in FILES:
                if name in names:
                    os.replace(staging/name,target/name)
                    changed.append(name)
                elif (target/name).is_file():
                    (target/name).unlink()
                    changed.append(name)
        except BaseException:
            for name in reversed(changed):
                if (previous/name).is_file():
                    shutil.copy2(previous/name,staging/name)
                    os.replace(staging/name,target/name)
                else:
                    (target/name).unlink(missing_ok=True)
            raise


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('upgrade','rollback'))
    parser.add_argument('--target',type=Path,default=TARGET)
    parser.add_argument('--backup',type=Path)
    args=parser.parse_args()
    target=args.target.resolve()
    if not all((target/name).is_file() for name in ('novel_lab.py','data/novel_lab.sqlite')):
        raise SystemExit('未找到现有 Novel Lab 程序和数据库')
    source=Path(__file__).resolve().parent
    if args.action=='upgrade':
        if source==target:
            raise SystemExit('请在解压后的升级包中运行升级')
        names=set(FILES)
        for name in names:
            if not (source/name).is_file():
                raise SystemExit('升级包缺少 '+name)
        if all((target/name).is_file() and (source/name).read_bytes()==(target/name).read_bytes()
               for name in names):
            print('已安装此版本。原升级备份可继续用于回滚。')
            return
    else:
        backups=sorted((target/'upgrade_backups').glob('*_pre-v12_*'))
        if args.backup is None and not backups:
            raise SystemExit('找不到 V1.2 安装前的备份')
        source=args.backup.resolve() if args.backup else backups[-1]
        info=json.loads((source/'program-files.json').read_text(encoding='utf-8'))
        names=set(info)
        if not names<=set(FILES) or any(
                hashlib.sha256((source/name).read_bytes()).hexdigest()!=digest
                for name,digest in info.items()):
            raise SystemExit('备份文件与清单不符')
    # The wrapper runs from the extracted bundle or from the caller's directory.
    verify_stopped(target)
    previous=backup(target,'pre-v12' if args.action=='upgrade' else 'pre-rollback')
    print('备份已保存：'+str(previous),flush=True)
    apply(source,target,names,previous)
    print('操作完成。请双击目标目录内的 启动.command。')


if __name__=='__main__':
    main()
