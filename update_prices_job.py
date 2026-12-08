"""排程共用入口：實際執行下載、核對這次報告與資料庫日期，不只看程序退出碼。"""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from market_clock import TW,market_cutoff

ROOT=Path(__file__).resolve().parent

def save_job(folder,data):
    p=Path(folder)/'price_job_status.json'
    tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    os.replace(tmp,p)


def inspect_result(folder,started,child_code):
    folder=Path(folder).resolve()
    report=json.loads((folder/'stock_price_update_status.json').read_text(encoding='utf-8-sig'))
    actual_start=datetime.fromisoformat(report['started_at'])
    finished=datetime.fromisoformat(report['finished_at'])
    if actual_start<started or finished<started:
        raise ValueError('下載程式沒有產生本次更新報告；目前看到的是舊報告')
    if Path(report['database']).resolve()!=folder/'stock_prices.db':
        raise ValueError('下載程式寫入的資料庫不是目前專案的 stock_prices.db')
    with sqlite3.connect(f'file:{(folder/"stock_prices.db").as_posix()}?mode=ro',uri=True) as c:
        actual=c.execute('SELECT MAX(trade_date) FROM stock_daily_cache WHERE trade_date<=?',(market_cutoff(started).isoformat(),)).fetchone()[0]
    result={'report_state':report['state'],'target_date':report.get('target_date'),
            'actual_data_date':actual,'updated':report.get('updated',0),'total':report.get('total',0),
            'errors':report.get('errors',[]),'source_error':report.get('error'),'child_exit_code':child_code}
    if child_code==0 and report.get('state')=='success' and actual and actual==report.get('target_date'):
        if actual<market_cutoff(started).isoformat():
            result.update(state='waiting_for_market',message='尚未取得截止日行情，可能休市或來源尚未發布；保留實際日期')
            return result,2
        result.update(state='success',message='下載報告及資料庫日期核對成功')
        return result,0
    result.update(state='partial' if report.get('updated',0) else 'failed',
                  message='部分資料尚未更新，請查看來源錯誤；不會把舊行情日期改成今天')
    return result,2 if result['state']=='partial' else 1


def _main(folder=ROOT):
    folder=Path(folder).resolve();started=datetime.now(TW)
    job={'state':'running','started_at':started.isoformat(),'project':str(folder),
         'python':sys.executable,'database':str(folder/'stock_prices.db')}
    save_job(folder,job)
    print('Updating real market data... Please wait; do not close this window.',flush=True)
    print('Project:',folder,flush=True)
    try:
        env=dict(os.environ,PYTHONIOENCODING='utf-8',PYTHONUTF8='1')
        with (folder/'price_job_console.log').open('a',encoding='utf-8') as log:
            log.write('\n'+started.isoformat()+' '+str(folder)+'\n');log.flush()
            child=subprocess.run([sys.executable,str(folder/'download_daily_prices.py')],cwd=folder,
                env=env,stdout=log,stderr=subprocess.STDOUT,timeout=1200)
        # 股價與月營收各自更新；營收來源失敗不影響已取得的股價。
        try:
            from refresh_financial_data import refresh_official_revenues
            job['monthly_revenue_update']=refresh_official_revenues(folder)
        except Exception as exc:
            job['monthly_revenue_update']={'errors':[str(exc)],'count':0}
        detail,code=inspect_result(folder,started,child.returncode)
        job.update(detail)
    except Exception as exc:
        code=1;job.update(state='failed',message=str(exc))
    job['finished_at']=datetime.now(TW).isoformat();save_job(folder,job)
    print('Update job:',job['state'])
    print('Data date:',job.get('actual_data_date','not confirmed'))
    print('Report:',folder/'price_job_status.json')
    if job.get('message'):print(job['message'])
    return code

def main(folder=ROOT):
    folder=Path(folder).resolve()
    lock=(folder/'price_job.lock').open('a+b')
    try:
        if os.name=='nt':
            import msvcrt
            lock.seek(0);lock.write(b'0');lock.flush();lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        lock.close();print('An update job is already running.');return 3
    try:return _main(folder)
    finally:lock.close()

if __name__=='__main__':sys.exit(main())
