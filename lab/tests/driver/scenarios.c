static TClock_PTP initial(uint64_t ms){
    TClock_PTP c={0};
    c.m_bAudioFrameTICTimerStarted=true;
    c.m_ui32FrameSize=48;
    c.m_ui32SamplingRate=48000;
    c.m_dTIC_CurrentPeriod=c.m_dTIC_BasePeriod=1000000000;
    c.m_ui64TIC_NextAbsoluteTime=ms*10;
    c.m_ui64LastTIC_Count=ms;
    c.m_ui64LastWatchDogTime=ms*10;
    return c;
}
static uint32_t step(TClock_PTP *c,uint64_t ns){
    now=ns;
    uint64_t next=0;
    timerProcess(c,&next,now);
    return packet(c->m_ui64GlobalSAC-48);
}
int main(void){
    puts("scenario,parameter,ticks,forward,backward,max_delta,min_delta");
    uint64_t horizons[]={60000,3600000,86400000,259200000,604800000,2592000000ULL};
    int ppm[]={0,1,-1,10,-10,50,-50,100,-100};
    for(int h=0;h<6;h++) for(int p=0;p<9;p++){
        uint64_t start=horizons[h]-60000+100000;
        // Align the initial counter to the local whole millisecond at window entry.
        TClock_PTP c=initial(start*(1000000LL+ppm[p])/1000000);
        uint32_t prev=(uint32_t)((start-2)*48);
        int pos=0,neg=0,hi=48,lo=48;
        for(uint64_t i=start;i<start+60000;i++){
            if(i%125==0)c.m_wLastSyncSequenceId++;
            uint32_t ts=step(&c,i*(1000000LL+ppm[p]));
            int d=(int32_t)(ts-prev);
            if(i>0 && (p==0 || i>start+10000)){
                pos+=d>48;neg+=d<48;hi=max(hi,d);lo=min(lo,d);
                if(!p)assert(ts==(uint32_t)((i-1)*48));
            }
            prev=ts;
        }
        printf("window_%llu,%d,%d,%d,%d,%d,%d\n",(unsigned long long)horizons[h],ppm[p],p?49999:60000,pos,neg,hi,lo);
    }
    uint32_t seed=67048;
    for(int test=0;test<2;test++){
        TClock_PTP j=initial(10000);
        int hi=48,lo=48,pos=0,neg=0;
        uint32_t prev=0;
        for(int i=0;i<60000;i++){
            seed=1664525u*seed+1013904223u;
            if(i%125==0)j.m_wLastSyncSequenceId++;
            uint64_t delay=test ? (i%500==499?1000000:0) : seed%200000;
            uint32_t stamp=step(&j,(10000ULL+i)*1000000+delay);
            int32_t d=stamp-prev;
            if(i>0){hi=max(d,hi);lo=min(d,lo);pos+=d>48;neg+=d<48;}
            prev=stamp;
        }
        printf("%s,67048,60000,%d,%d,%d,%d\n",test?"periodic":"jitter",pos,neg,hi,lo);
    }
    int skip[]={1,2,5,10,100};
    for(int i=0;i<5;i++){
        TClock_PTP c=initial(1000);
        uint32_t a=step(&c,1000000000);
        int32_t d=step(&c,(1001ULL+skip[i])*1000000)-a;
        assert(d==48*(skip[i]+1));
        printf("skip,%d,1,1,0,%d,%d\n",skip[i],d,d);
    }
    for(int n=-2;n<=2;n++){
        TClock_PTP c=initial(1000);
        uint32_t a=step(&c,1000000000);
        c.m_ui64T2=10010;c.m_ui64TIC_LastRTXClockTimeAtT2=10010;
        ProcessT1(&c,10010+10*n);
        int32_t d=step(&c,1001000000)-a;
        assert(d==48*(1+n));
        printf("correction,%d,1,%d,%d,%d,%d\n",n,n>0,n<0,d,d);
    }
    TClock_PTP c=initial(1000);
    step(&c,3000000000ULL);
    assert(GetLockStatus(&c)==PTPLS_UNLOCKED);
    for(int i=1;i<=8;i++){
        c.m_ui64T2=c.m_ui64TIC_LastRTXClockTimeAtT2=30000+1250*i;
        c.m_ui64DeltaT2=1250;
        ProcessT1(&c,c.m_ui64T2);
    }
    assert(GetLockStatus(&c)==PTPLS_LOCKED);
    ResetPTPLock(&c,true);
    assert(GetLockStatus(&c)==PTPLS_UNLOCKED);
    c=initial(1000);c.m_dTIC_CurrentPeriod+=50000;
    for(int i=0;i<2000;i++)computeNextAbsoluteTime(&c,1);
    printf("fraction_50ppm_ps,50,2000,0,0,%lld,0\n",((long long)c.m_ui64TIC_NextAbsoluteTime-30001)*100000000LL);
    c=initial(1000);c.m_dTIC_CurrentPeriod+=50000000;
    computeNextAbsoluteTime(&c,2);
    printf("fraction_error_ps,0,2,0,0,%lld,0\n",(long long)(c.m_ui64TIC_NextAbsoluteTime-10021)*100000000LL);
}
