import numpy as np, subprocess as sp
for m in "ABCDZ":
    x=np.zeros(10000,"f");x[[0,479,480,2999,7000]]=16
    y=np.frombuffer(sp.check_output(["release/render",m,"1","480"],input=x.tobytes()),"f")
    print(m,y.max(),np.flatnonzero(y)[:10])
