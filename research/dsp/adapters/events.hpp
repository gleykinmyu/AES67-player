#pragma once
#include <miniaudio.h>
#include <algorithm>
#include <span>
#include <cmath>
struct Ramp {
    ma_fader f{};
    float value=1,target=1;
    unsigned left=0;
    explicit Ramp(float x=1):value(x),target(x){
        auto cfg=ma_fader_config_init(ma_format_f32,1,48000);
        ma_fader_init(&cfg,&f);
    }
    void set(float to,unsigned frames){
        if(to==target)return;
        target=to;left=frames;
        ma_fader_set_fade(&f,value,to,frames);
    }
    void apply(float *x,unsigned n){
        if(left){
            ma_fader_process_pcm_frames(&f,x,x,n);
            left-=std::min(left,n);
            value=left?ma_fader_get_current_volume(&f):target;
        }else if(value!=1)for(unsigned i=0;i<n;i++)x[i]*=value;
    }
};
struct Message {
    using Clip=std::span<const float>;
    Clip current{},pending{};
    Ramp fade{0};
    unsigned changes=0;
    bool active()const{return !current.empty();}
    void start(){
        current=pending;pending={};fade=Ramp(0);
        if(active()){fade.set(1,480);++changes;}
    }
    void stop(){pending={};if(active())fade.set(0,4800);}
    bool play(Clip c){
        if(c.empty())return false;
        pending=c;
        if(active())fade.set(0,4800);else start();
        return true;
    }
    void render(float *dst,unsigned n){
        // At most two clips in one block; a pending clip cannot queue another.
        for(int i=0;i<2 && n && active();i++){
            auto k=std::min<unsigned>(n,current.size());
            if(fade.target==0)k=std::min(k,fade.left);
            std::copy_n(current.data(),k,dst);fade.apply(dst,k);
            // Shorten the tail even if EOF precedes the scheduled fade-out.
            if(current.size()<k+480){
                unsigned len=std::min<size_t>(480,current.size()),skip=current.size()-len;
                ma_fader tail{};
                auto cfg=ma_fader_config_init(ma_format_f32,1,48000);
                ma_fader_init(&cfg,&tail);
                ma_fader_set_fade(&tail,len/480.f,0,len);
                ma_fader_process_pcm_frames(&tail,dst+skip,dst+skip,k-skip);
            }
            current=current.subspan(k);dst+=k;n-=k;
            if(!active()||(!fade.left && !fade.target))start();
        }
        std::fill_n(dst,n,0.f);
    }
};
struct Duck {
    Ramp gain;
    unsigned hold=0;
    void process(float *x,unsigned n,unsigned voices,float depth=.1f,bool enabled=true){
        if(!enabled){voices=0;hold=0;}
        if(voices){gain.set(depth,9600);hold=14400;}
        else if(hold){
            unsigned k=std::min(n,hold);
            gain.apply(x,k);x+=k;n-=k;hold-=k;
        }
        if(!voices&&!hold)gain.set(1,72000);
        if(n)gain.apply(x,n);
    }
};
