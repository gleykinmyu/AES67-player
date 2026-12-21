#pragma once
extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libswresample/swresample.h>
}
#include <vector>
#include <string>
#include <stdexcept>
#include <algorithm>
struct Decoder{
    AVFormatContext *file=nullptr;
    AVCodecContext *codec=nullptr;
    AVPacket *pkt=nullptr;
    AVFrame *frame=nullptr;
    SwrContext *swr=nullptr;
    int stream=-1;
    bool draining=false,positioned=false;
    int64_t decoded=0;
    int64_t target=0,discard=0;
    std::string name;
    std::vector<float> pcm;
    Decoder()=default;
    Decoder(const Decoder&)=delete;
    ~Decoder(){
        swr_free(&swr); av_frame_free(&frame); av_packet_free(&pkt);
        avcodec_free_context(&codec); avformat_close_input(&file);
    }
    static int ck(int n){
        if(n<0){char s[128];av_strerror(n,s,128);throw std::runtime_error(s);}
        return n;
    }
    void open(const std::string &path){
        name=path;
        ck(avformat_open_input(&file,path.c_str(),nullptr,nullptr));
        ck(avformat_find_stream_info(file,nullptr));
        const AVCodec *c=nullptr;
        stream=ck(av_find_best_stream(file,AVMEDIA_TYPE_AUDIO,-1,-1,&c,0));
        codec=avcodec_alloc_context3(c);
        if(!codec)throw std::bad_alloc();
        ck(avcodec_parameters_to_context(codec,file->streams[stream]->codecpar));
        codec->pkt_timebase=file->streams[stream]->time_base;
        codec->thread_count=1;
        ck(avcodec_open2(codec,c,nullptr));
        AVChannelLayout mono=AV_CHANNEL_LAYOUT_MONO;
        ck(swr_alloc_set_opts2(&swr,&mono,AV_SAMPLE_FMT_FLT,48000,&codec->ch_layout,codec->sample_fmt,codec->sample_rate,0,nullptr));
        if(codec->ch_layout.nb_channels==2){
            const double mix[2]={.5,.5}; ck(swr_set_matrix(swr,mix,2));
        }
        ck(swr_init(swr));
        frame=av_frame_alloc();pkt=av_packet_alloc();
        if(!frame||!pkt)throw std::bad_alloc();
    }
    int64_t length(){
        auto st=file->streams[stream];
        return st->duration==AV_NOPTS_VALUE?-1:av_rescale_q(st->duration,st->time_base,{1,48000});
    }
    void seek(int64_t sample){
        positioned=true;
        if(sample<0)throw std::invalid_argument("position");
        // For short AAC clips reset codec history, priming and PNS state together.
        if(codec->codec_id==AV_CODEC_ID_AAC && length()>0 && length()<=30*48000){
            auto path=name;
            swr_free(&swr);av_frame_free(&frame);av_packet_free(&pkt);
            avcodec_free_context(&codec);avformat_close_input(&file);
            open(path);draining=false;target=0;discard=sample;return;
        }
        auto st=file->streams[stream];
        auto offset=st->start_time==AV_NOPTS_VALUE?0:st->start_time;
        int64_t preroll=std::max<int64_t>(0,sample-48000);
        // Align the 160:147 polyphase origin after resetting swr.
        if(codec->sample_rate==44100)preroll-=preroll%160;
        ck(av_seek_frame(file,stream,offset+av_rescale_q(preroll,{1,48000},st->time_base),AVSEEK_FLAG_BACKWARD));
        avcodec_flush_buffers(codec);swr_close(swr);ck(swr_init(swr));
        draining=false;target=sample;
    }
    bool next(){
        for(;;){
            int rc=avcodec_receive_frame(codec,frame);
            if(rc==AVERROR(EAGAIN)){
                if(draining)throw std::runtime_error("decoder stalled");
                for(;;){
                    int r=av_read_frame(file,pkt);
                    if(r==AVERROR_EOF){
                        if(file->pb && file->pb->error<0)ck(file->pb->error);
                        ck(avcodec_send_packet(codec,nullptr));draining=true;break;
                    }
                    ck(r);
                    bool ok=pkt->stream_index==stream;
                    if(ok)ck(avcodec_send_packet(codec,pkt));
                    av_packet_unref(pkt);
                    if(ok)break;
                }
                continue;
            }
            bool end=rc==AVERROR_EOF;
            if(!end)ck(rc);
            int count=end?0:frame->nb_samples;
            auto delay=swr_get_delay(swr,48000);
            pcm.resize(std::max(64,ck(swr_get_out_samples(swr,count))));
            auto dst=reinterpret_cast<uint8_t*>(pcm.data());
            int got=ck(swr_convert(swr,&dst,int(pcm.size()),end?nullptr:(const uint8_t**)frame->extended_data,count));
            pcm.resize(got);
            decoded+=got;
            if(end){
                // A truncated PCM WAV may signal normal EOF. Do not compare AAC padding.
                if(!got&&!positioned&&codec->sample_rate==48000&&
                   codec->codec_id==AV_CODEC_ID_PCM_S16LE && decoded<length())
                    throw std::runtime_error("premature PCM EOF");
                return got>0;
            }
            auto pts=frame->best_effort_timestamp;
            av_frame_unref(frame);
            if(discard){
                auto skip=std::min<int64_t>(discard,got);
                discard-=skip;pcm.erase(pcm.begin(),pcm.begin()+skip);
                if(pcm.empty())continue;
            }
            if(target && pts!=AV_NOPTS_VALUE){
                auto st=file->streams[stream];
                auto start=st->start_time==AV_NOPTS_VALUE?0:st->start_time;
                auto pos=av_rescale_q(pts-start,st->time_base,{1,48000})-delay;
                if(pos+got<=target)continue;
                if(pos<target)pcm.erase(pcm.begin(),pcm.begin()+target-pos);
                target=0;
            }
            if(!pcm.empty())return true;
        }
    }
};
