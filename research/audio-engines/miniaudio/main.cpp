#include "../common/main.hpp"
#include "miniaudio.h"
// The graph sums sources. This node only expands a mono route vector.
struct Matrix {ma_node_base base; Gains gains;};
static void route(ma_node* p,const float** in,ma_uint32*,float** out,ma_uint32* count){
    auto *m=(Matrix*)p;
    for(unsigned i=0;i<*count;i++)
        for(unsigned j=0;j<C;j++) out[0][C*i+j]=in[0][i]*m->gains[j];
}
static ma_node_vtable vt={route,nullptr,1,1,0};
struct Source {
    ma_decoder decoder{};
    ma_data_source_node src{};
    Matrix matrix{};
    bool open=false,attached=false,created=false;
    ~Source(){
        if(attached) ma_data_source_node_uninit(&src,nullptr);
        if(created) ma_node_uninit(&matrix,nullptr);
        if(open) ma_decoder_uninit(&decoder);
    }
};
struct Mixer{
    ma_engine engine{};
    vector<unique_ptr<Source>> slots;
    Mixer(unsigned n):slots(n){
        auto c=ma_engine_config_init();
        c.noDevice=MA_TRUE; c.channels=C; c.sampleRate=48000;
        if(ma_engine_init(&c,&engine)!=MA_SUCCESS) throw runtime_error("engine");
    }
    ~Mixer(){slots.clear(); ma_engine_uninit(&engine);}
    void drop(unsigned i){slots.at(i).reset();}
    long long load(unsigned i,string path){
        auto s=make_unique<Source>();
        auto dc=ma_decoder_config_init(ma_format_f32,1,48000);
        if(ma_decoder_init_file(path.c_str(),&dc,&s->decoder)) return -1;
        s->open=true;
        auto *graph=ma_engine_get_node_graph(&engine);
        auto cfg=ma_data_source_node_config_init(&s->decoder);
        if(ma_data_source_node_init(graph,&cfg,nullptr,&s->src)) return -1;
        s->attached=true;
        auto mc=ma_node_config_init();
        ma_uint32 mono=1,channels=C;
        mc.vtable=&vt; mc.pInputChannels=&mono; mc.pOutputChannels=&channels;
        if(ma_node_init(graph,&mc,nullptr,&s->matrix)) return -1;
        s->created=true;
        if(ma_node_attach_output_bus(&s->src,0,&s->matrix,0) ||
           ma_node_attach_output_bus(&s->matrix,0,ma_engine_get_endpoint(&engine),0)) return -1;
        ma_uint64 frames=0;
        ma_decoder_get_length_in_pcm_frames(&s->decoder,&frames);
        slots.at(i)=move(s);
        return frames;
    }
    bool seek(unsigned i,ma_uint64 frame){
        return ma_decoder_seek_to_pcm_frame(&slots.at(i)->decoder,frame)==MA_SUCCESS;
    }
    void set(unsigned i,Gains g){slots.at(i)->matrix.gains=g;}
    void render(Block& b){
        ma_uint64 n=0;
        auto rc=ma_engine_read_pcm_frames(&engine,b.data(),N,&n);
        if(rc!=MA_SUCCESS && rc!=MA_AT_END) throw runtime_error("read");
    }
};
#ifndef MA_TRIAL
int main(int argc,char**argv){return serve<Mixer>(argc,argv);}
#endif
