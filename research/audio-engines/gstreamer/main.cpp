#include "../common/main.hpp"
#include <gst/app/gstappsrc.h>
#include <gst/app/gstappsink.h>
#include <cstring>
const string mono="audio/x-raw,format=F32LE,layout=interleaved,rate=48000,channels=1";
struct Pipeline{
    GstElement *p;
    vector<GstElement*> refs;
    Pipeline(string desc){
        GError *err=nullptr;
        p=gst_parse_launch(desc.c_str(),&err);
        if(err) throw runtime_error(err->message);
    }
    GstElement* get(string name){
        auto *e=gst_bin_get_by_name(GST_BIN(p),name.c_str());
        if(!e) throw runtime_error(name);
        refs.push_back(e);
        return e;
    }
    ~Pipeline(){
        gst_element_set_state(p,GST_STATE_NULL);
        for(auto e:refs) gst_object_unref(e);
        gst_object_unref(p);
    }
};
struct Decoder:Pipeline{
    GstAppSink *sink;
    vector<unsigned char> data;
    size_t pos=0;
    Decoder():Pipeline("filesrc name=file ! decodebin ! queue ! audioconvert ! audioresample ! "+mono+" ! appsink sync=false max-buffers=3 name=pcm"){
        sink=GST_APP_SINK(get("pcm"));
    }
    void pull(GstBuffer* b){
        GstMapInfo m;
        gst_buffer_map(b,&m,GST_MAP_WRITE);
        size_t w=0;
        while(w<m.size){
            if(pos==data.size()){
                auto s=gst_app_sink_try_pull_sample(sink,2*GST_SECOND);
                if(!s) break;
                auto in=gst_sample_get_buffer(s);
                data.resize(gst_buffer_get_size(in));
                gst_buffer_extract(in,0,data.data(),data.size());
                gst_sample_unref(s);
                pos=0;
            }
            size_t n=min(data.size()-pos,m.size-w);
            memcpy(m.data+w,data.data()+pos,n); pos+=n; w+=n;
        }
        memset(m.data+w,0,m.size-w);
        gst_buffer_unmap(b,&m);
    }
};
struct Mixer{
    vector<unique_ptr<Decoder>> slots;
    unique_ptr<Pipeline> graph;
    vector<GstElement*> app,vol;
    GstAppSink *out;
    guint64 tick=0;
    Mixer(unsigned n):slots(n){
        string desc="audiointerleave name=join channel-positions-from-input=false ! appsink name=out sync=false ";
        for(unsigned j=0;j<C;j++)
            desc+="audiomixer name=m"+to_string(j)+" ! "+mono+" ! join.sink_"+to_string(j)+" ";
        for(unsigned i=0;i<n;i++){
            string k=to_string(i);
            desc+="appsrc format=time name=a"+k+" caps="+mono+" ! tee name=t"+k+" ";
            for(unsigned j=0;j<C;j++)
                desc+="t"+k+". ! volume volume=0 name=v"+to_string(i*C+j)+" ! m"+to_string(j)+". ";
        }
        graph=make_unique<Pipeline>(desc);
        for(unsigned i=0;i<n;i++) app.push_back(graph->get("a"+to_string(i)));
        for(unsigned i=0;i<C*n;i++) vol.push_back(graph->get("v"+to_string(i)));
        out=GST_APP_SINK(graph->get("out"));
        gst_element_set_state(graph->p,GST_STATE_PLAYING);
    }
    void drop(unsigned i){slots.at(i).reset();}
    long long load(unsigned i,string path){
        auto s=make_unique<Decoder>();
        g_object_set(s->get("file"),"location",path.c_str(),nullptr);
        if(gst_element_set_state(s->p,GST_STATE_PLAYING)==GST_STATE_CHANGE_FAILURE ||
           gst_element_get_state(s->p,nullptr,nullptr,3*GST_SECOND)!=GST_STATE_CHANGE_SUCCESS) return -1;
        gint64 ns=0;
        gst_element_query_duration(s->p,GST_FORMAT_TIME,&ns);
        slots.at(i)=move(s);
        return ns>0?gst_util_uint64_scale_round(ns,48000,GST_SECOND):0;
    }
    bool seek(unsigned i,unsigned long long frame){
        auto &d=*slots.at(i);
        d.data.clear(); d.pos=0;
        return gst_element_seek_simple(d.p,GST_FORMAT_TIME,GstSeekFlags(GST_SEEK_FLAG_FLUSH|GST_SEEK_FLAG_ACCURATE),gst_util_uint64_scale_ceil(frame,GST_SECOND,48000));
    }
    void set(unsigned i,Gains gains){
        for(unsigned j=0;j<C;j++) g_object_set(vol.at(i*C+j),"volume",double(gains[j]),nullptr);
    }
    void render(Block &b){
        for(unsigned i=0;i<slots.size();i++){
            auto buf=gst_buffer_new_allocate(nullptr,N*4,nullptr);
            if(slots[i]) slots[i]->pull(buf);
            else gst_buffer_memset(buf,0,0,N*4);
            GST_BUFFER_PTS(buf)=tick;
            GST_BUFFER_DURATION(buf)=10*GST_MSECOND;
            if(gst_app_src_push_buffer(GST_APP_SRC(app[i]),buf)!=GST_FLOW_OK) throw runtime_error("push");
        }
        tick+=10*GST_MSECOND;
        auto s=gst_app_sink_try_pull_sample(out,3*GST_SECOND);
        if(!s) throw runtime_error("mix timeout");
        auto buf=gst_sample_get_buffer(s);
        if(gst_buffer_get_size(buf)!=sizeof(b)) throw runtime_error("block size");
        gst_buffer_extract(buf,0,b.data(),sizeof(b));
        gst_sample_unref(s);
    }
};
int main(int argc,char** argv){gst_init(&argc,&argv);return serve<Mixer>(argc,argv);}
