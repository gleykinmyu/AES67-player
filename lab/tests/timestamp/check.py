import struct
from classify import Track


def pkt(s,t,src=1):
    return struct.pack('!BBHII',128,98,s&65535,t&0xffffffff,src)+bytes(576)


a=Track()
a.add(0,pkt(65535,-48))
assert a.add(.001,pkt(0,0))==['SequenceWrap','TimestampWrap']
assert a.add(.003,pkt(2,96))==['GapPending']
assert a.add(.004,pkt(1,48))==['Reordered']
assert a.add(.005,pkt(1,48))==['Duplicate']
assert a.add(.006,pkt(3,192))==['TimestampForwardJump']
assert a.add(.007,pkt(4,192))==['TimestampBackwardJump']
assert a.add(.008,pkt(4,222))==['UnknownDiscontinuity']
assert a.add(.009,pkt(0,0,2))==['SSRCChange']
assert a.add(.010,pkt(0,0,2),restart=True)==['StreamRestart']
a.add(.011,pkt(3,144,2))
a.finish()
a.capture_drops(1)
assert a.total['PacketLoss']==2 and a.total['CaptureDrop']==1
for n in [1,65536,89478485,259200000,2592000000]:
    a=Track()
    for i in range(n-5,n+6):
        a.add(i/1000,pkt(i,48*i))
    assert not set(a.total)-{'Continuous','TimestampWrap','SequenceWrap'}
print('PASS RTP classes, wraps, sequence-aware gaps')
