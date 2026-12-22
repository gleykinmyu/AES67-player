"""Read-only external check for an existing player, with no Docker subprocess."""
import argparse
import http.client
import json
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request


def transport(opener,alsa):
    result={}
    try:
        with opener.open('http://127.0.0.1:18067/api/ptp/status',timeout=2) as response:
            result['ptp']=json.load(response)['status']
    except (OSError,ValueError,TypeError,KeyError,http.client.HTTPException):
        result['ptp']='unavailable'
    try:
        result['alsa']=alsa.read_text().split()[1]
    except (OSError,IndexError):
        result['alsa']='unavailable'
    return result


def check(panel,opener,alsa):
    result=transport(opener,alsa)
    try:
        with opener.open(panel,timeout=2) as response:
            result['panel']=response.status
            response.read(65536)
    except OSError:
        result['panel']=0
    if result['panel']==200:
        # A static page can still be healthy when the API is offline.
        try:
            probe=urllib.request.Request(panel.rstrip('/')+'/api',data=b'')
            with opener.open(probe,timeout=2) as response:
                result['api']=response.status
        except urllib.error.HTTPError as error:
            result['api']=error.code
            error.close()
        except OSError:
            result['api']=0
    result['ready']=result==dict(ptp='locked',alsa='RUNNING',panel=200,api=401)
    return result


def check_v1(panel, context, opener, alsa):
    # A single TLS connection, no credentials, no redirects and no Docker API.
    result = dict(transport(opener, alsa), profile='v1', panel=0, api=0)
    conn = http.client.HTTPSConnection(panel.hostname, panel.port, timeout=2, context=context)
    try:
        conn.request('GET', '/')
        response = conn.getresponse()
        body = response.read()
        result['panel'] = response.status
        if response.status == 200:
            if isinstance(body,bytes) and b'data-api="v2"' in body:
                result['profile']='v2'
            conn.request('GET', '/api/'+result['profile']+'/state')
            response = conn.getresponse()
            result['api'] = response.status
            response.read()
    except (OSError, http.client.HTTPException):
        result['api'] = 0
    finally:
        conn.close()
    result['ready'] = (result['ptp'] == 'locked' and result['alsa'] == 'RUNNING'
                       and result['panel'] == 200 and result['api'] == 401)
    return result


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('panel',help='local HTTP endpoint of the published panel')
    parser.add_argument('--watch',action='store_true')
    parser.add_argument('--v1-ca', help='Trusted certificate for the v1 HTTPS endpoint')
    args=parser.parse_args()
    if args.v1_ca:
        panel = urllib.parse.urlsplit(args.panel)
        if panel.scheme != 'https' or not panel.hostname or panel.username is not None:
            parser.error('v1 requires an HTTPS origin without credentials')
        context = ssl.create_default_context(cafile=args.v1_ca)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    path=Path('/proc/asound/RAVENNA/pcm0p/sub0/status')
    last=None
    next_log=0
    while True:
        status=(check_v1(panel,context,opener,path) if args.v1_ca else check(args.panel,opener,path))
        if last!=status or time.monotonic()>=next_log:
            print(json.dumps({**status,'time':time.time()}),flush=True)
            next_log=time.monotonic()+300
            last=status
        if not args.watch:
            return 0 if status['ready'] else 1
        time.sleep(10)


if __name__=='__main__':
    raise SystemExit(main())
