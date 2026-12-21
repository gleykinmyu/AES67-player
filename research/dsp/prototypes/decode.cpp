#include "decoder.hpp"
#include "chain.hpp"
#include <lsp-plug.in/dsp-units/meters/ILUFSMeter.h>
#include <lsp-plug.in/dsp-units/meters/TruePeakMeter.h>
#include <ebur128.h>
#include <sys/resource.h>
#include <chrono>
#include <random>
#include <unistd.h>
using namespace std::chrono;
int main(int argc,char **argv)try{
    if(argc<3)return 2;
    lsp::dsp::init();
    av_log_set_level(AV_LOG_ERROR);
    std::string mode=argv[1];
    auto start=steady_clock::now();auto cpu=clock();
    if((mode=="unlink"||mode=="truncate")&&std::string(argv[2])!="inputs/disposable.wav")return 2;
    Decoder d;d.open(argv[2]);
    auto length=d.length();
    if(mode=="seek"){
        std::mt19937 rng(7);int fail=0;int count=atoi(argv[3]);
        std::vector<float> ref;
        bool markers=length>48000*7200;
        if(!markers)while(d.next())ref.insert(ref.end(),d.pcm.begin(),d.pcm.end());
        for(int i=0;i<count;i++){
            long pos=markers?(rng()%7320)*48000L:rng()%ref.size();
            d.seek(pos);
            float expected=markers?(1+pos/48000)/8192.f:ref[pos];
            if(!d.next()||d.pcm.empty()||std::abs(d.pcm[0]-expected)>1e-6)fail++;
        }
        printf("%s,%d,%d,%.4f\n",argv[2],count,fail,duration<double>(steady_clock::now()-start).count());
        return 0;
    }
    bool e=mode=="ebu",l=mode=="lsp"||mode=="inf";
    lsp::dspu::ILUFSMeter il;
    lsp::dspu::TruePeakMeter tp;
    if(l){
        float period=mode=="inf"?0.f:std::min(7400.f,std::max(3.f,length/48000.f+1));
        ensure(!il.init(1,period)&&!il.set_sample_rate(48000)&&!il.set_active(0),"ILUFS");
        il.set_integration_period(period);
        ensure(tp.init(),"TP");tp.set_sample_rate(48000);
    }
    auto meter=e?ebur128_init(1,48000,EBUR128_MODE_I|EBUR128_MODE_LRA|EBUR128_MODE_TRUE_PEAK):nullptr;
    ensure(!e||meter,"ebu");
    double I=NAN,M=NAN,S=NAN,R=NAN,P=0,T=0,sum=0;
    std::vector<float> tmp;
    long n=0;
    while(d.next()){
        auto x=d.pcm.data();auto k=d.pcm.size();
        if(!n&&mode=="eio")d.file->pb->read_packet=[](void*,uint8_t*,int){return AVERROR(EIO);};
        if(!n&&mode=="unlink")ensure(unlink(argv[2])==0,"fixture unlink");
        if(!n&&mode=="truncate")ensure(truncate(argv[2],n)==0,"fixture truncate");
        if(mode=="raw")fwrite(x,4,k,stdout);
        if(e)ensure(!ebur128_add_frames_float(meter,x,k),"frames");
        if(l){
            ensure(!il.bind(0,x),"bind");il.process(nullptr,k);
            tmp.resize(k);tp.process(tmp.data(),x,k);
            for(float v:tmp)T=std::max(T,double(std::abs(v)));
        }
        for(float v:d.pcm){P=std::max(P,double(std::abs(v)));sum+=double(v)*v;}
        n+=k;
    }
    if(mode=="raw")return 0;
    if(e){
        ensure(!ebur128_loudness_global(meter,&I)&&!ebur128_loudness_momentary(meter,&M)
            &&!ebur128_loudness_shortterm(meter,&S)&&!ebur128_loudness_range(meter,&R)
            &&!ebur128_sample_peak(meter,0,&P)&&!ebur128_true_peak(meter,0,&T),"EBU");
        ebur128_destroy(&meter);
    }
    if(l)I=20*log10(il.loudness())-.691;
    rusage usage{};getrusage(RUSAGE_SELF,&usage);
    printf("%s,%s,%ld,%ld,%.8f,%.8f,%.5f,%.5f,%.5f,%.5f,%.8f,%.5f,%.5f,%ld\n",
        argv[2],argv[1],length,n,sqrt(sum/n),P,I,M,S,R,T,duration<double>(steady_clock::now()-start).count(),
        (clock()-cpu)*1./CLOCKS_PER_SEC,usage.ru_maxrss);
    return 0;
}catch(const std::exception &e){fprintf(stderr,"%s\n",e.what());return 3;}
