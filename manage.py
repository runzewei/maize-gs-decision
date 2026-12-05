#!/usr/bin/env python3
from pathlib import Path
import sys
if sys.version_info<(3,9):raise SystemExit('管理脚本需要主机 Python 3.9 或更新版本')
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'source'))
from deployment.clean_workspace.manager import main
if __name__=='__main__':main(ROOT)
