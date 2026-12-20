/* Sequential ideal clock (one pass to day 30), then a closed feedback loop. */
static void long_run(void){
    uint64_t limits[]={60000,3600000,86400000,259200000,604800000,2592000000ULL};
    TClock_PTP c=initial(1000);
    uint32_t previous=0;
    uint16_t seq=0;
    uint64_t tswrap=0,seqwrap=0;
    int k=0;
    for(uint64_t i=0;i<limits[5];i++){
        if(i%125==0)c.m_wLastSyncSequenceId++;
        uint32_t stamp=step(&c,(1000+i)*1000000ULL);
        assert(stamp==(uint32_t)((999+i)*48ULL));
        if(i)assert((uint32_t)(stamp-previous)==48);
        tswrap+=stamp<previous;
        previous=stamp;
        if(++seq==0)seqwrap++;
        if(i+1==limits[k]){
            printf("ideal_full,0,%llu,%llu,%llu,48,48\n",(unsigned long long)(i+1),
                (unsigned long long)tswrap,(unsigned long long)seqwrap);
            fflush(stdout);
            k++;
        }
    }
}
static void feedback(void){
    const int drift[]={-304,-240,-100,-50,-10,-1,0,1,10,50,100,240,304};
    for(int p=0;p<13;p++){
        TClock_PTP c=initial(1000);
        uint32_t prev=0;
        int pos=0,neg=0,lo=48,hi=48;
        uint64_t t=1000000000ULL;
        uint64_t sync=t;
        uint64_t utc=17000000000000ULL;
        c.m_i64TIC_PTPToRTXClockOffset=10000LL-(int64_t)utc;
        for(int i=0;i<3600000;i++){
            if(t>=sync){
                c.m_wLastSyncSequenceId++;
                c.m_ui64DeltaT2=sync/100000-c.m_ui64T2;
                c.m_ui64T2=sync/100000;
                c.m_ui64TIC_LastRTXClockTimeAtT2=c.m_ui64TIC_LastRTXClockTime;
                ProcessT1(&c,utc);
                sync+=125ULL*(1000000+drift[p]);
                utc+=1250;
            }
            uint32_t s=step(&c,t);
            if(i){
                int32_t d=s-prev;
                hi=max(hi,d);lo=min(lo,d);pos+=d>48;neg+=d<48;
            }
            prev=s;
            t=c.m_ui64TIC_NextAbsoluteTime*100000;
        }
        printf("feedback,%d,3600000,%d,%d,%d,%d\n",drift[p],pos,neg,hi,lo);
    }
}
