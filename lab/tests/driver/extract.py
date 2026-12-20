"""Compile the unmodified clock functions from two Git objects, outside the kernel."""
import re,subprocess as sp,sys,csv
from pathlib import Path

repo=Path('state/up/3rdparty/ravenna-alsa-lkm')
out=Path('state/research')
out.mkdir(parents=True,exist_ok=True)
for version,sha in [('20','b8dd5cd3a30e0d8c4cf999320379133e2674af1c'),('25','62e52d5db98b9da0de86dbe6d139eedd523f9366')]:
    def read(name):
        return sp.check_output(['git','-C',repo,'show',sha+':driver/'+name]).decode('latin1')
    c,h=read('PTP.c'),read('PTP.h')
    if '--patch' in sys.argv:
        test=out/'PTP.c'
        test.write_text(c)
        sp.run(['patch','-s',test,'patches/fraction.patch'],check=True)
        c=test.read_text()
    fields=re.findall(r'^\s*((?:volatile )?(?:u?int\d+_t|unsigned int|bool) m_\w+;)',h,re.M)
    defs=re.findall(r'^#define (?:PTP_LOCK_HYSTERESIS|PTP_WATCHDOG_ELAPSE|TIC_LOCK_HYSTERESIS|PS_2_REF_UNIT|NS_2_REF_UNIT)\s+\d+',c,re.M)
    parts=['''#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <assert.h>
#define spin_lock(...)
#define spin_unlock(...)
#define MTAL_DP(...)
#define printk(...)
#define IsLinkUp(...) 1
#define CW_ll_modulo(a,b) ((a)%(b))
#define min(a,b) ((a)<(b)?(a):(b))
#define max(a,b) ((a)>(b)?(a):(b))
#define abs(x) ((x)<0?-(x):(x))
typedef enum {PTPLS_UNLOCKED,PTPLS_LOCKING,PTPLS_LOCKED} EPTPLockStatus;
static uint64_t now;
#define get_clock_time(x) (*(x)=now)
#define MTAL_LK_GetCounterTime() (now/100)
typedef struct {''',*fields,'} TClock_PTP;',*defs]
    for f in ('GetLockStatus','ResetPTPLock','ProcessT1','computeNextAbsoluteTime','timerProcess'):
        parts.append(re.search(r'^(?:void|EPTPLockStatus) '+f+r'\(.*?^}',c,re.S|re.M)[0])
    r=read('RTP_audio_stream.c')
    expr=re.search(r'RTPHeader.ui32Timestamp = MTAL_SWAP32\((.*)\);',r)[1]
    parts.append('uint32_t packet(uint64_t ui64CurrentSAC){struct {uint32_t m_ui32RTPTimestampOffset;} info={0},*pRTP_stream_info=&info; return '+expr+';}')
    scenario=Path('tests/driver/scenarios.c').read_text()
    if '--long' in sys.argv:
        scenario=scenario.replace('int main(void){',Path('tests/driver/long.c').read_text()+'\nint main(void){')
        scenario=scenario.replace('    uint64_t horizons','    feedback();long_run();\n    uint64_t horizons')
        version+='-long'
    parts.append(scenario)
    version+=('-patched' if '--patch' in sys.argv else '')
    path=out/('clock'+version+'.c')
    path.write_text('\n'.join(parts))
    sp.run(['clang','-O2','-fwrapv',path,'-o',path.with_suffix('')],check=True)
    with (out/('clock'+version+'.csv')).open('w') as log:
        sp.run([path.with_suffix('')],stdout=log,check=True)

    with (out/('clock'+version+'.csv')).open() as f:
        rows=list(csv.reader(f))
    assert int(rows[-2][5])==int(rows[-1][5])==(0 if '--patch' in sys.argv else -100000000)
    if '--long' in sys.argv:
        for i,row in enumerate(rows):
            if row[0]=='ideal_full':
                n=int(row[2])
                assert int(row[4])==n//65536 and int(row[3])==((n+998)*48)//2**32
                rows[i]=row[:3]+['0','0','48','48']+row[3:5]
            elif row[0]=='feedback':
                assert row[3:5]==['0','0']
        rows[0]+=['timestamp_wraps','sequence_wraps']
        with (out/('clock'+version+'.csv')).open('w') as f:
            csv.writer(f,lineterminator='\n').writerows(r+['']*(9-len(r)) for r in rows)
    print('PASS reproduction',version)
