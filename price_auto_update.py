"""網站補更新：資料落後時非同步執行，30分鐘內不重複啟動。"""
import json
import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from market_clock import TW,market_cutoff

_gate=threading.Lock()
_last={}

def maybe_update(folder,now=None):
    folder=Path(folder).resolve();now=now or datetime.now(TW)
    with _gate:
        key=str(folder)
        if key in _last and (now-_last[key]).total_seconds()<1800 and market_cutoff(_last[key])==market_cutoff(now):return False
        path=folder/'price_job_status.json'
        try:
            status=json.loads(path.read_text(encoding='utf-8-sig'))
            last=datetime.fromisoformat(status.get('finished_at') or status['started_at'])
            # 跨進14:00截止日改變時，允許立即更新，不受早晨紀錄阻擋。
            if (now-last).total_seconds()<1800 and market_cutoff(last)==market_cutoff(now):return False
        except (OSError,ValueError,KeyError,TypeError):pass
        _last[key]=now
        try:
            env=dict(os.environ,PYTHONIOENCODING='utf-8',PYTHONUTF8='1')
            with (folder/'price_auto_launch.log').open('a',encoding='utf-8') as log:
                subprocess.Popen([sys.executable,str(folder/'update_prices_job.py')],cwd=folder,
                    env=env,stdout=log,stderr=subprocess.STDOUT,
                    creationflags=0x08000000 if os.name=='nt' else 0)
            return True
        except OSError:
            return False
