// Real ALSA test. Default device is null. The physical run requires a host gate.
#define MA_TRIAL
#include "../miniaudio/main.cpp"
#include <alsa/asoundlib.h>
#include <cmath>
#include <unistd.h>

static void check(int status) {
    if (status < 0) throw runtime_error(snd_strerror(status));
}
struct Output {
    snd_pcm_t *pcm=nullptr;
    ~Output(){if(pcm) snd_pcm_close(pcm);}
    void open(bool real,bool identify){
        if(real || identify){
            snd_ctl_t *ctl=nullptr;
            snd_ctl_card_info_t *info;
            snd_ctl_card_info_alloca(&info);
            check(snd_ctl_open(&ctl,"hw:2",0));
            int rc=snd_ctl_card_info(ctl,info);
            snd_ctl_close(ctl);
            check(rc);
            if(string(snd_ctl_card_info_get_id(info))!="RAVENNA") throw runtime_error("wrong card");
        }
        check(snd_pcm_open(&pcm,real?"hw:2,0":"null",SND_PCM_STREAM_PLAYBACK,0));
        snd_pcm_hw_params_t *h;
        snd_pcm_hw_params_alloca(&h);
        check(snd_pcm_hw_params_any(pcm,h));
        check(snd_pcm_hw_params_set_access(pcm,h,SND_PCM_ACCESS_MMAP_INTERLEAVED));
        check(snd_pcm_hw_params_set_format(pcm,h,SND_PCM_FORMAT_S24_3LE));
        check(snd_pcm_hw_params_set_channels(pcm,h,C));
        check(snd_pcm_hw_params_set_rate(pcm,h,48000,0));
        check(snd_pcm_hw_params_set_period_size(pcm,h,48,0));
        check(snd_pcm_hw_params_set_buffer_size(pcm,h,1920));
        check(snd_pcm_hw_params(pcm,h));
        snd_pcm_uframes_t buffer,period;
        check(snd_pcm_get_params(pcm,&buffer,&period));
        if(buffer!=1920 || period!=48) throw runtime_error("wrong geometry");
        snd_pcm_sw_params_t *s;
        snd_pcm_sw_params_alloca(&s);
        check(snd_pcm_sw_params_current(pcm,s));
        check(snd_pcm_sw_params_set_start_threshold(pcm,s,buffer));
        check(snd_pcm_sw_params_set_avail_min(pcm,s,period));
        check(snd_pcm_sw_params(pcm,s));
        check(snd_pcm_prepare(pcm));
        cout<<"buffer="<<buffer<<" period="<<period<<endl;
    }
    void write(const Block &b){
        array<unsigned char,N*C*3> bytes;
        size_t n=0;
        for(float x:b){
            if(!isfinite(x) || abs(x)>.032f) throw runtime_error("level guard");
            auto v=static_cast<uint32_t>(lround(x*8388607));
            for(int i=0;i<3;i++) bytes[n++]=v>>(i*8);
        }
        for(unsigned pos=0;pos<N;){
            auto a=snd_pcm_avail_update(pcm);
            check(a);
            if(a<N-pos){usleep(500);continue;}
            auto k=snd_pcm_mmap_writei(pcm,bytes.data()+pos*C*3,N-pos);
            check(k);
            if(!k) usleep(500);
            pos+=k;
        }
    }
};
int main(int argc,char **argv) try{
    bool real=argc==2 && string(argv[1])=="--approved";
    bool identify=argc==2 && string(argv[1])=="--identify";
    if(argc>1 && !real && !identify) return 2;
    Mixer mix(16);
    for(unsigned i=0;i<16;i++){
        if(mix.load(i,"work/"+to_string(i)+".wav")!=240000) throw runtime_error("bad fixture");
    }
    Output out;
    out.open(real,identify);
    Block zero{};
    if(real){
        unsigned w=0;
        while(access("/trial/go",F_OK)!=0){
            out.write(zero);
            if(++w>4500) throw runtime_error("no gate");
        }
    }
    // Two cycles. Each has an independent, shared and 16-voice section.
    unsigned blocks=0;
    constexpr float gain=0.0316227766f/0.125f;
    for(int round=0;round<2;round++){
        for(int phase=0;phase<3;phase++){
            for(int k=0;k<200;k++)out.write(zero);
            for(int i=0;i<16;i++){
                Gains v{};
                if(phase==0 && i<8)v[i]=gain;
                if(phase==1 && i==0)v.fill(gain);
                if(phase==2)v[i%8]=gain/2;
                mix.set(i,v);
            }
            cout<<"cycle="<<round<<" phase="<<phase<<endl;
            for(int k=0;k<800;k++){
                if(k%400==0)for(int i=0;i<16;i++)
                    if(!mix.seek(i,0))throw runtime_error("seek");
                Block b{};
                mix.render(b);
                if(k==0||k==799)for(unsigned f=0;f<N;f++){
                    float scale=.5f-.5f*cosf(3.14159265f*f/(N-1));
                    for(unsigned c=0;c<C;c++) b[f*C+c]*=k==0?scale:1-scale;
                }
                out.write(b);
                blocks++;
            }
        }
    }
    for(int k=0;k<150;k++)out.write(zero);
    check(snd_pcm_drain(out.pcm));
    cout<<"tone_blocks="<<blocks<<" completed without ALSA errors"<<endl;
    return 0;
}catch(const exception& e){cerr<<e.what()<<endl;return 1;}
