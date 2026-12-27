"""Bounded retry of lock contention only; the frozen input builder is unchanged."""
from pathlib import Path
import argparse,subprocess,sys,time
BUSY='Context refresh already running; refusing concurrent publication'

def refresh(root, budget=230, lock_wait=120):
    start=time.monotonic()
    while True:
        remaining=budget-(time.monotonic()-start)
        if remaining <= 0:
            print('Context refresh time budget exceeded; retaining last validated inputs.');return 124
        try:
            result=subprocess.run([sys.executable,str(root/'scripts/tennis_pricing_context.py'),'--root',str(root)],
                capture_output=True,text=True,timeout=remaining)
        except subprocess.TimeoutExpired:
            print('Context refresh timed out; retaining last validated inputs.');return 124
        if result.returncode==1 and result.stdout.strip()==BUSY and not result.stderr.strip():
            if time.monotonic()-start >= lock_wait:
                print('Another context refresh still owns the input lock; bounded wait expired.');return 1
            time.sleep(.5)
            continue
        print(result.stdout,end='')
        if result.stderr:print(result.stderr,end='',file=sys.stderr)
        return result.returncode

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    p.add_argument('--budget',type=float,default=230,help='Seconds allowed for the build, waiting included')
    a=p.parse_args(argv)
    return refresh(a.root,budget=a.budget)

if __name__=='__main__':
    raise SystemExit(main())
