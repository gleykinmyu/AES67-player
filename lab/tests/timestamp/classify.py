"""Bounded RTP observation. A gap is provisional until the reordering window closes."""
from collections import Counter,deque
import struct

NORMAL={'Continuous','SequenceWrap','TimestampWrap'}


class Track:
    def __init__(self,window=64):
        self.window=window
        self.total=Counter()
        self.high=None
        self.seen={}
        self.pending=set()
        self.jitter=self.peak=0.
        self.history=deque(maxlen=16)
        self.last=None

    def finish(self):
        self.total['PacketLoss']+=len(self.pending)
        self.pending.clear()

    def add(self,t,p,restart=False):
        v,pt,s,ts,ssrc=struct.unpack('!BBHII',p[:12])
        if v!=128 or pt&127!=98 or len(p)!=588:
            raise ValueError('not the selected L24 profile')
        kinds=[]
        gap=False
        if self.last and (ssrc!=self.last[3] or restart):
            kinds.append('StreamRestart' if restart else 'SSRCChange')
            self.finish()
            self.high=None
            self.seen.clear()
            self.jitter=0.
        if self.high is None:
            index=s
        else:
            when,seq,stamp,_=self.last
            advance=(s-seq+32768)%65536-32768
            index=self.high+advance
            if index in self.seen:
                kinds.append('Duplicate' if self.seen[index]==ts else 'UnknownDiscontinuity')
            elif index in self.pending:
                self.pending.remove(index)
                kinds.append('Reordered')
                self.seen[index]=ts
            elif advance<=0 or advance>4096:
                kinds.append('UnknownDiscontinuity')
                self.finish()
                self.seen.clear()
                self.high=None
            else:
                if s<seq:
                    kinds.append('SequenceWrap')
                gap=advance>1
                self.pending.update(range(self.high+1,index))
                missing={i for i in self.pending if index-i>=self.window}
                if missing:
                    self.pending-=missing
                    self.total['PacketLoss']+=len(missing)-1
                    kinds.append('PacketLoss')
                expected=stamp+advance*48
                err=(ts-expected+2**31)%2**32-2**31
                if err:
                    kinds.append('TimestampForwardJump' if err>0 else 'TimestampBackwardJump')
                elif expected>=2**32:
                    kinds.append('TimestampWrap')
                self.jitter+=(abs((t-when)*1000-advance)-self.jitter)/16
                self.peak=max(self.peak,self.jitter)
        if self.high is None or index>self.high:
            self.high=index
            self.last=(t,s,ts,ssrc)
            self.seen[index]=ts
            if len(self.seen)>2*self.window:
                self.seen={k:v for k,v in self.seen.items() if index-k<self.window}
        if not kinds:
            kinds=['GapPending' if gap else 'Continuous']
        self.history.append((t,s,ts,ssrc,kinds))
        self.total.update(kinds)
        return kinds

    def capture_drops(self,n):
        # Capture statistics cannot attribute individual RTP gaps.
        self.total['CaptureDrop']+=n
