#pragma once
#include <algorithm>
#include <cmath>
#include <stdexcept>
#include <vector>
#include <memory>
#include <array>
#include <string>
#include <cstdio>
#include <lsp-plug.in/dsp/dsp.h>
#include <lsp-plug.in/dsp-units/dynamics/Limiter.h>
#include <lsp-plug.in/dsp-units/dynamics/Compressor.h>
#include <lsp-plug.in/dsp-units/util/Delay.h>
#include <signalsmith-basics/limiter.h>
constexpr unsigned SR=48000, MAXB=1920, L=240;
inline float amp(float db){return std::pow(10.f,db*.05f);}
inline void ensure(bool ok,const char *what){if(!ok) throw std::runtime_error(what);}
struct Chain {
    using SS=signalsmith::basics::LimiterFloat;
    std::unique_ptr<SS> ss;
    std::unique_ptr<lsp::dspu::Limiter> ls;
    lsp::dspu::Compressor comp;
    lsp::dspu::Delay delay;
    char mode;
    unsigned catches=0;
    float ceiling=amp(-1),peak=0,gr=0;
    unsigned limit;
    bool guard=true;
    std::array<float,MAXB> buffer{},gain{},dry{};
    explicit Chain(char m,unsigned size=MAXB):mode(m),limit(size){
        ensure(size<=MAXB && size>0,"block");
        ensure(delay.init(L+MAXB),"delay");
        delay.set_delay(L);
        if(m=='A'||m=='C'){
            ls=std::make_unique<lsp::dspu::Limiter>();
            ensure(ls->init(SR,20),"limiter");
            ls->set_sample_rate(SR);
            ls->set_mode(lsp::dspu::LM_HERM_THIN);
            ls->set_attack(5); ls->set_release(100); ls->set_lookahead(5);
            ls->set_alr(false); ls->set_knee(amp(-3)); ls->set_threshold(ceiling,true);
            ls->update_settings();
            ensure(ls->get_latency()==L,"limiter latency");
        }
        if(m=='B'||m=='D'||m=='Z'||m=='P'){
            if(m=='P')ceiling=amp(-1.2);
            ss=std::make_unique<SS>(30);
            ss->attackMs=5; ss->holdMs=(m=='Z'?0:1); ss->releaseMs=100;
            ss->outputLimit=ceiling; ss->inputGain=1; ss->linkChannels=0; ss->smoothingStages=1;
            ensure(ss->configure(SR,size,1),"SS configure"); ss->reset();
            ensure(ss->latencySamples()==L,"SS latency");
        }
        if(m=='C'||m=='D'){
            if(m=='C'){ensure(pre.init(L+MAXB),"pre");pre.set_delay(L);}
            comp.set_sample_rate(SR); comp.set_mode(lsp::dspu::CM_DOWNWARD);
            comp.set_threshold(amp(-3),amp(-3)); comp.set_ratio(2);
            comp.set_knee(amp(-1.5)); comp.set_timings(.1f,100); comp.set_hold(5);
            comp.update_settings();
        }
    }
    unsigned latency() const {return L;}
    void update(float cap){
        ceiling=amp(std::clamp(cap,-20.f,0.f));
        if(ls)ls->set_threshold(ceiling,true);
        if(ss)ss->outputLimit=ceiling;
    }
    // Control-thread only. Reconstruct to reset all vendor state.
    void reset(){char m=mode;unsigned n=limit;this->~Chain();new(this) Chain(m,n);}
    void process(const float *in,float *out,unsigned n,bool bypass=false){
        if(n>limit||!n)std::abort();
        auto x=buffer.data(),g=gain.data();
        for(unsigned i=0;i<n;i++)x[i]=(guard && (!std::isfinite(in[i])||std::abs(in[i])<1e-30f||std::abs(in[i])>32.f))?0.f:in[i];
        delay.process(dry.data(),x,n);
        if(mode=='C'||mode=='D'){
            for(unsigned i=0;i<n;i++)g[i]=std::abs(x[i]);
            comp.process(g,nullptr,g,n);
            for(unsigned i=0;i<n;i++)x[i]*=g[i];
        }
        if(ls){
            ls->process(g,x,n);
            if(mode=='C')pre.process(out,x,g,n);
            else for(unsigned i=0;i<n;i++)out[i]=dry[i]*g[i];
        } else if(ss)ss->process(&x,&out,n);
        else for(unsigned i=0;i<n;i++){
            float v=dry[i];
            out[i]=mode=='H'?std::clamp(v,-ceiling,ceiling):mode=='S'?ceiling*std::tanh(v/ceiling):v;
        }
        if(mode=='P'){
            constexpr float cap=.8912509f;
            for(unsigned i=0;i<n;i++){
                if(!std::isfinite(out[i])){out[i]=0;++catches;}
                else if(std::abs(out[i])>cap){out[i]=std::copysign(cap,out[i]);++catches;}
            }
        }
        if(bypass)std::copy_n(dry.data(),n,out);
        peak=0;gr=0;
        for(unsigned i=0;i<n;i++){
            peak=std::max(peak,std::abs(out[i]));
            if(std::abs(dry[i])>1e-5f)gr=std::max(gr,1-std::abs(out[i]/dry[i]));
        }
    }
    lsp::dspu::Delay pre;
};
