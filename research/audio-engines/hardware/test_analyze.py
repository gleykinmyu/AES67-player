import io, struct
from analyze import np,pattern,packets,measure

def synthetic(corrupt):
    hdr=struct.pack("<IHHIIII",0xa1b2c3d4,2,4,0,0,65535,1)
    blocks={}
    for k in range(3):
        x=pattern(k)
        ramp=(.5-.5*np.cos(np.linspace(0,np.pi,480)))[:,None]
        for j,y in enumerate([x*ramp,x,x*ramp[::-1]]):
            blocks[k,j]=np.rint(y*8388608).astype(">i4").view("u1").reshape(-1,4)[:,1:].tobytes()
    for i in range(62000):
        phase,ms=divmod(i-3000,10000)
        a=(ms%10)*1152
        tone=0<=phase<6 and ms<8000
        p=blocks[phase%3,0 if ms<10 else 2 if ms>=7990 else 1][a:a+1152] if tone else bytes(1152)
        if corrupt and i==18000:p=bytes(1152)
        j=i+(corrupt and i==47000)
        r=struct.pack("!BBHII",128,98,(60000+j)%65536,(4294967290+48*j)%4294967296,1)
        packet=bytearray(42)+r+p
        packet[12:15]=b"\x08\x00\x45"
        packet[23]=17
        packet[36:38]=struct.pack("!H",5004)
        record=struct.pack("<IIII",i//1000,(i%1000)*1000,len(packet),len(packet))
        yield from packets(io.BytesIO(hdr+record+packet))

good=measure(synthetic(False))
bad=measure(synthetic(True))
assert good["status"]=="PASS",good
assert bad["status"]=="FAIL" and not bad["pcm_ok"]
assert bad["seq_errors"]==bad["timestamp_errors"]==2
print("PASS clean stream, phase discontinuity, sequence and timestamp faults")
