#pragma once
#include "decoder.hpp"
#include <miniaudio.h>
#include <memory>
#include <array>
struct Source{
    ma_pcm_rb rb{};
    std::unique_ptr<Decoder> dec;
    std::string paths[2];
    unsigned index=0,offset=0;
    static constexpr unsigned capacity=48000;
    Source(){
        if(ma_pcm_rb_init(ma_format_f32,1,capacity,nullptr,nullptr,&rb))throw std::bad_alloc();
    }
    ~Source(){ma_pcm_rb_uninit(&rb);}
    void fill(){
        for(int j=0;j<32 && ma_pcm_rb_available_write(&rb)>12000;j++){
            if(!dec){dec=std::make_unique<Decoder>();dec->open(paths[index++%2]);}
            if(offset==dec->pcm.size()){
                offset=0;
                if(!dec->next()){dec.reset();continue;}
            }
            ma_uint32 k=dec->pcm.size()-offset;
            void *p=nullptr;
            if(ma_pcm_rb_acquire_write(&rb,&k,&p)||!k)return;
            std::copy_n(dec->pcm.data()+offset,k,(float*)p);
            ma_pcm_rb_commit_write(&rb,k);offset+=k;
        }
    }
    unsigned read(float *dst,unsigned n){
        for(int i=0;i<2&&n;i++){
            void *p=nullptr;ma_uint32 k=n;
            if(ma_pcm_rb_acquire_read(&rb,&k,&p)||!k)break;
            std::copy_n((float*)p,k,dst);ma_pcm_rb_commit_read(&rb,k);dst+=k;n-=k;
        }
        std::fill_n(dst,n,0.f);return n;
    }
};
