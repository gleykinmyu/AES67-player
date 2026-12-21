#include "chain.hpp"
#include "events.hpp"
#include "decoder.hpp"
#include <lsp-plug.in/dsp-units/util/Sidechain.h>
#include <lsp-plug.in/dsp-units/meters/LoudnessMeter.h>
#include <chrono>
#include <thread>
#include <sys/socket.h>
#include <unistd.h>
using namespace std::chrono;
using Clock=steady_clock;
void curves(){
    FILE *f=fopen("results/duck.csv","w");
    ensure(f,"duck.csv");fprintf(f,"kind,ms,gain\n");
    FILE *g=fopen("results/curves.csv","w");ensure(g,"curves.csv");
    fprintf(g,"kind,us_per_2s,max_step,at_100ms,at_1250ms,last\n");
    for(std::string kind:{"linear","db","sine","miniaudio","lsp"}){
        std::array<float,48> x{};
        Duck duck;double us=0;float last=1,jump=0,mid=0,rel=0;
        for(int ms=0;ms<2000;ms++){
            float from=ms<200?1:.1f,to=ms<200?.1f:1;
            auto start=Clock::now();
            auto initial=duck;
            for(int k=0;k<10;k++){
                x.fill(1);
                if(kind=="miniaudio"){
                    auto copy=initial;
                    copy.process(x.data(),48,ms<200);
                    if(!k)duck=copy;
                    continue;
                }
                int count=ms<200?200:1500;
                int pos=ms<200?ms:std::max(ms-500,0);
                if(ms>=200&&ms<500){x.fill(.1f);continue;}
                if(kind=="lsp")lsp::dsp::lramp_set1(x.data(),from+(to-from)*pos/count,from+(to-from)*(pos+1)/count,48);
                else for(int j=0;j<48;j++){
                    float p=(pos+j/48.f)/count;
                    if(kind=="sine")p=.5f-.5f*std::cos(M_PI*p);
                    x[j]=kind=="db"?amp(-20*(ms<200?p:1-p)):from+(to-from)*p;
                }
            }
            us+=duration<double,std::micro>(Clock::now()-start).count()/10;
            fprintf(f,"%s,%d,%.7f\n",kind.c_str(),ms,x.front());
            if(ms==100)mid=x[0];
            if(ms==1250)rel=x[0];
            for(float v:x){jump=std::max(jump,std::abs(last-v));last=v;}
        }
        fprintf(g,"%s,%.2f,%.8f,%.6f,%.6f,%.6f\n",kind.c_str(),us,jump,mid,rel,last);
    }
    fclose(f);fclose(g);
}
void manager(){
    auto cfg=ma_resource_manager_config_init();
    cfg.decodedFormat=ma_format_f32;cfg.decodedChannels=1;cfg.decodedSampleRate=48000;
    cfg.jobThreadCount=2;
    ma_resource_manager rm;
    ensure(ma_resource_manager_init(&cfg,&rm)==MA_SUCCESS,"rm");
    auto f=fopen("results/manager.csv","w");ensure(f,"manager.csv");
    fprintf(f,"format,open_code,init_ms,read_code,frames,read_us\n");
    for(auto ext:{"wav","flac","mp3","aac","m4a","ogg","opus","aiff"}){
        ma_resource_manager_data_source src{};
        auto t=Clock::now();
        auto rc=ma_resource_manager_data_source_init(&rm,(std::string("inputs/ref.")+ext).c_str(),MA_RESOURCE_MANAGER_DATA_SOURCE_FLAG_STREAM,nullptr,&src);
        auto open=Clock::now();
        float x[480];ma_uint64 n=0;
        auto code=rc?MA_ERROR:ma_resource_manager_data_source_read_pcm_frames(&src,x,480,&n);
        auto end=Clock::now();
        if(!rc)ma_resource_manager_data_source_uninit(&src);
        fprintf(f,"%s,%d,%.5f,%d,%lu,%.3f\n",ext,int(rc),duration<double,std::milli>(open-t).count(),int(code),(unsigned long)n,duration<double,std::micro>(end-open).count());
    }
    ma_resource_manager_uninit(&rm);fclose(f);
}
void control(){
    int pair[2];ensure(!socketpair(AF_UNIX,SOCK_STREAM,0,pair),"control");
    std::array<float,480> out{};
    std::vector<float> pos(24000,.3f),neg(24000,-.3f);
    Message m;
    char cmd='1';std::vector<double> reaction;
    for(int i=0;i<100;i++){
        auto start=Clock::now();
        ensure(write(pair[1],&cmd,1)==1,"send");
        char msg;ensure(read(pair[0],&msg,1)==1,"receive");
        if(msg=='1')m.play(pos);else m.play(neg);
        m.render(out.data(),480);
        reaction.push_back(duration<double,std::micro>(Clock::now()-start).count());
        cmd=cmd=='1'?'2':'1';
        for(int k=0;k<11;k++)m.render(out.data(),480);
    }
    close(pair[1]);ensure(!read(pair[0],&cmd,1),"lost");close(pair[0]);
    m.render(out.data(),480);ensure(out[40]<-.2,"preserve");
    std::sort(reaction.begin(),reaction.end());
    printf("{\"count\":100,\"p50_us\":%.3f,\"max_us\":%.3f,\"after_disconnect\":%.3f}\n",reaction[50],reaction.back(),out[40]);
}
void meters(){
    FILE *f=fopen("results/lsp-levels.csv","w");ensure(f,"lsp-levels.csv");
    fprintf(f,"file,side_peak,side_rms,M,S\n");
    for(auto name:{"ref","range","music0","speech0","silent","quiet","short"}){
        Decoder d;d.open(std::string("inputs/")+name+".wav");
        lsp::dspu::LoudnessMeter loud[2];
        lsp::dspu::Sidechain sc[2];
        float max[2]={},last[2]={};
        for(int i=0;i<2;i++){
            ensure(sc[i].init(1,400),"sc");sc[i].set_sample_rate(48000);
            sc[i].set_mode(i?lsp::dspu::SCM_RMS:lsp::dspu::SCM_PEAK);
            sc[i].set_reactivity(20);
            ensure(!loud[i].init(1,3000)&&!loud[i].set_sample_rate(48000),"loud");
            loud[i].set_period(i?3000:400);
        }
        while(d.next()){
            auto n=d.pcm.size();const float *x=d.pcm.data();std::vector<float> y(n);
            for(int i=0;i<2;i++){
                sc[i].process(y.data(),&x,n);
                max[i]=std::max(max[i],lsp::dsp::abs_max(y.data(),n));
                ensure(!loud[i].bind(0,nullptr,x),"bind");loud[i].process(y.data(),n,1);
                last[i]=y.back();
            }
        }
        fprintf(f,"%s,%.6f,%.6f,%.4f,%.4f\n",name,max[0],max[1],20*log10(last[0])-.691,20*log10(last[1])-.691);
    }
    fclose(f);
}
int main(){lsp::dsp::init();meters();curves();manager();control();}
