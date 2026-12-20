"""Validate the independent capture summary on real-sized synthetic frames."""
import sys
import tempfile
from pathlib import Path
sys.path[:0]=['tools','tests']
from inspect_rtp import observe
from fixture import fixture

with tempfile.TemporaryDirectory() as temp:
    path=Path(temp)/'record.pcap'
    for mode in ('none','duplicate','loss','step','silence','tagged'):
        fixture(path,mode)
        d=observe(path)
        if mode=='duplicate':
            assert d['classes']['Duplicate']==1
        if mode=='loss':
            assert d['classes']['PacketLoss']==22
            assert not d['classes'].get('TimestampForwardJump')
        if mode=='step':
            assert d['classes']['TimestampForwardJump']==1099
        if mode=='tagged':
            assert d['vid']=={'20':1100}
        if mode=='silence':
            assert d['active']==0
        if mode=='none':
            assert d['classes']['SequenceWrap']==d['classes']['TimestampWrap']==1
    print('PASS independent pcap summary')
