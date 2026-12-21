#include "chain.hpp"
#include "source.hpp"
#include "events.hpp"
#include <alsa/asoundlib.h>
#include <ebur128.h>
#include <thread>
#include <atomic>
#include <chrono>
#include <random>
#include <sys/resource.h>
using namespace std::chrono;
using Clock=steady_clock;
using Block=std::array<float,480>;
int main(int argc,char **argv){
    if(argc<4)return 2;
    auto init=Clock::now();
    int count=atoi(argv[1]),channels=atoi(argv[2]),secondsRun=atoi(argv[3]);
    if(count<1||channels<1||channels>64||count>128||secondsRun<1)return 2;
    int voices=count>channels?count/2:0, music=count-voices;
    int workers=std::min(music,argc>4?atoi(argv[4]):2);
    if(workers<1)return 2;
    lsp::dsp::init();
    std::vector<float> clips[2];
    for(int i=0;i<2;i++){
        Decoder d;d.open("inputs/speech"+std::to_string(i)+".wav");
        while(d.next())clips[i].insert(clips[i].end(),d.pcm.begin(),d.pcm.end());
    }
    std::vector<Source> sources(music);
    for(int i=0;i<music;i++){
        for(int j=0;j<2;j++)sources[i].paths[j]="inputs/music"+std::to_string((i+j)%3)+".flac";
        sources[i].fill();
    }
    std::vector<Message> messages(voices);
    std::vector<Duck> ducks(channels);
    std::vector<Ramp> levels(music);
    std::vector<Block> in(count),out(channels);
    std::vector<float> inter(480*channels),peaks(channels),reduction(channels);
    std::vector<unsigned char> bytes(inter.size()*3);
    std::vector<std::unique_ptr<Chain>> chains;
    for(int c=0;c<channels;c++){
        auto &p=chains.emplace_back(std::make_unique<Chain>(argc>5?argv[5][0]:'B',480));
        p->update(-1.2f);
    }
    snd_pcm_t *sink=nullptr;
    ensure(!snd_pcm_open(&sink,"null",SND_PCM_STREAM_PLAYBACK,0),"null");
    ensure(!snd_pcm_set_params(sink,SND_PCM_FORMAT_S24_3LE,SND_PCM_ACCESS_RW_INTERLEAVED,channels,48000,0,40000),"params");
    std::atomic<bool> done=false;
    std::atomic<int> scans=0;
    std::vector<std::thread> threads;
    for(int j=0;j<workers;j++)threads.emplace_back([&,j]{
        while(!done){
            for(int i=j;i<music;i+=workers)sources[i].fill();
            std::this_thread::sleep_for(milliseconds(5));
        }
    });
    threads.emplace_back([&]{
        while(!done){
            Decoder d;d.open("inputs/music0.flac");
            auto meter=ebur128_init(1,48000,EBUR128_MODE_I|EBUR128_MODE_TRUE_PEAK);
            ensure(meter,"meter");
            while(d.next())ensure(!ebur128_add_frames_float(meter,d.pcm.data(),d.pcm.size()),"analysis");
            double l;ensure(!ebur128_loudness_global(meter,&l)&&std::isfinite(l),"LUFS");
            ebur128_destroy(&meter);++scans;
            for(int j=0;j<300&&!done;j++)std::this_thread::sleep_for(milliseconds(100));
        }
    });
    std::mt19937 rng(67);
    std::vector<double> times(6000);
    auto begin=Clock::now();auto cpu=clock();
    int underrun=0,slow=0,late=0,writes=0,events=0,bad=0;
    float pre=0;
    puts("sources,channels,workers,seconds,wall_s,init_ms,cpu_pct,maxrss_kib,p50_us,p95_us,p99_us,p999_us,max_us,over_budget,late,missing_frames,write_errors,commands,starts,scans,pre_peak,peak,gr_fraction,invalid");
    for(long b=0;b<secondsRun*100L;b++){
        auto t=Clock::now();
        if(b%37==0){
            levels[rng()%music].set(.2f+(rng()%161)*.01f,2400);events++;
            if(voices){
                auto &m=messages[rng()%voices];
                if(rng()%6==0)m.stop();else m.play(clips[rng()%2]);
            }
        }
        for(int i=0;i<music;i++){
            underrun+=sources[i].read(in[i].data(),480);
            levels[i].apply(in[i].data(),480);
        }
        for(int i=0;i<voices;i++)messages[i].render(in[music+i].data(),480);
        for(int c=0;c<channels;c++){
            Block x{};
            unsigned active=0;
            for(int i=c;i<voices;i+=channels)active+=messages[i].active();
            for(int i=0;i<music;i++)if(i%channels==c||music==1||(voices&&i==0))
                ma_mix_pcm_frames_f32(x.data(),in[i].data(),480,1,.85f);
            ducks[c].process(x.data(),480,active);
            for(int i=c;i<voices;i+=channels)ma_mix_pcm_frames_f32(x.data(),in[music+i].data(),480,1,1.4f);
            for(float &v:x){v*=1.1f;pre=std::max(pre,std::abs(v));}
            auto &p=*chains[c];
            p.process(x.data(),out[c].data(),480);
            peaks[c]=std::max(peaks[c],p.peak);reduction[c]=std::max(reduction[c],p.gr);
            for(int i=0;i<480;i++){
                float v=out[c][i];bad+=!std::isfinite(v);inter[i*channels+c]=v;
            }
        }
        ma_pcm_f32_to_s24(bytes.data(),inter.data(),inter.size(),ma_dither_mode_none);
        writes+=snd_pcm_writei(sink,bytes.data(),480)!=480;
        auto end=Clock::now();
        slow+=(times[b%6000]=duration<double,std::micro>(end-t).count())>10000;
        auto deadline=begin+milliseconds((b+1)*10);
        late+=end>deadline;
        std::this_thread::sleep_until(deadline);
        if((b+1)%6000==0||b+1==secondsRun*100L){
            int n=b%6000+1;std::sort(times.begin(),times.begin()+n);
            rusage usage{};getrusage(RUSAGE_SELF,&usage);
            int starts=0;for(auto &m:messages)starts+=m.changes;
            double wall=duration<double>(Clock::now()-begin).count();
            printf("%d,%d,%d,%ld,%.4f,%.3f,%.3f,%ld,%.2f,%.2f,%.2f,%.2f,%.2f,%d,%d,%d,%d,%d,%d,%d,%.8f,%.8f,%.6f,%d\n",
                count,channels,workers,(b+1)/100,wall,duration<double,std::milli>(begin-init).count(),
                (clock()-cpu)*100./CLOCKS_PER_SEC/wall,usage.ru_maxrss,times[n/2],times[n*95/100],times[n*99/100],times[n*999/1000],times[n-1],
                slow,late,underrun,writes,events,starts,int(scans),pre,*std::max_element(peaks.begin(),peaks.end()),
                *std::max_element(reduction.begin(),reduction.end()),bad);fflush(stdout);
        }
    }
    done=true;for(auto &t:threads)t.join();snd_pcm_close(sink);snd_config_update_free_global();
    return (bad||writes||underrun)?1:0;
}
