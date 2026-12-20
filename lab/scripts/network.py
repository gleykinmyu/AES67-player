"""Read-only checks on the transmitting Linux host."""
import json
import os
import subprocess
import sys


def ip(*args):
    return json.loads(subprocess.check_output(['ip','-j',*args]))


def require(condition,message):
    if not condition:
        sys.exit('FAIL '+message)


def route(peer,nic,src=None):
    r=ip('route','get',peer)[0]
    require(r.get('dev')==nic and (not src or r.get('prefsrc')==src),str(r))


def check(e):
    parent=e['PARENT_IF']
    ctrl=e['CONTROL_IF']
    if e.get('SSH_CONNECTION'):
        route(e['SSH_CONNECTION'].split()[0],e['WIFI_IF'])
    if e['MODE']!='baseline':
        require(not ip('address','show','dev',parent)[0]['addr_info'],'address on trunk')
    for key,peer in [('AUDIO','RECEIVER_IP'),('CONTROL','CONTROL_PEER')]:
        nic=e[key+'_IF']
        if not nic:
            continue
        link=ip('-d','link','show','dev',nic)[0]
        require('LOWER_UP' in link['flags'],nic+' carrier')
        if nic!=parent:
            info=link['linkinfo']
            data=info['info_data']
            require(link.get('link')==parent and info['info_kind']=='vlan' and
                    data['id']==int(e[key+'_VLAN_ID']) and data['protocol']=='802.1Q',nic+' tag')
        addrs=ip('addr','show','dev',nic)[0]['addr_info']
        require([f"{a['local']}/{a['prefixlen']}" for a in addrs if a['family']=='inet']==[e[key+'_CIDR']],nic+' address')
        route(e[peer],nic,e[key+'_IP'])
    for family in ('-4','-6'):
        for r in ip(family,'route','show','default'):
            require(r.get('dev') in (ctrl or None,e['WIFI_IF']) and 'dev' in r,str(r))
    for group in (e['MULTICAST_ADDRESS'],'239.255.255.255','224.0.1.129'):
        r=ip('route','get',group,'oif',e['AUDIO_IF'])[0]
        require(r['dev']==e['AUDIO_IF'] and r.get('prefsrc')==e['AUDIO_IP'],str(r))
    print('PASS network',e['MODE'])


if __name__=='__main__':
    check(os.environ)
