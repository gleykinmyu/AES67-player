#include "chain.hpp"
#include "events.hpp"
#include "source.hpp"
#include <lsp-plug.in/dsp-units/meters/TruePeakMeter.h>
#include <chrono>
#include <sys/resource.h>
#include <pthread.h>
#include <thread>
#include <filesystem>
using namespace std::chrono;
using Clock=steady_clock;
static bool rt=false;
static unsigned allocs=0,frees=0,locks=0;
extern "C"{
void *__real_malloc(size_t);
void *__real_realloc(void *,size_t);
void *__real_calloc(size_t,size_t);
void __real_free(void*);
int __real_pthread_mutex_lock(pthread_mutex_t*);
void *__wrap_malloc(size_t n){allocs+=rt;return __real_malloc(n);}
void *__wrap_realloc(void *p,size_t n){allocs+=rt;return __real_realloc(p,n);}
void *__wrap_calloc(size_t n,size_t m){allocs+=rt;return __real_calloc(n,m);}
void __wrap_free(void *p){frees+=rt;__real_free(p);}
int __wrap_pthread_mutex_lock(pthread_mutex_t *p){locks+=rt;return __real_pthread_mutex_lock(p);}
}
void *operator new(size_t n){if(auto p=__wrap_malloc(n))return p;throw std::bad_alloc();}
void operator delete(void *p)noexcept{__wrap_free(p);}
void operator delete(void *p,size_t)noexcept{__wrap_free(p);}
int main(int argc,char**argv){
    if(argc<5)return 2;
    auto begin=Clock::now();
    lsp::dsp::init();
    char mode=argv[1][0];int n=atoi(argv[2]),it=atoi(argv[3]),kind=atoi(argv[4]);
    ensure(n>0&&n<=1920&&it>0,"size");
    constexpr int channels=8;
    using Buffer=std::array<float,MAXB>;
    std::array<Buffer,channels> x{},y{},aux{};
    std::vector<std::unique_ptr<Chain>> dsp;
    std::vector<Source> streams(kind>=1?channels:0);
    std::vector<lsp::dspu::TruePeakMeter> tp(kind>=7?channels:0);
    Duck duck[channels];Ramp levels[channels];
    std::vector<unsigned char> bytes(n*3);
    for(int c=0;c<channels;c++){
        if(kind>=1){
            streams[c].paths[0]=streams[c].paths[1]="inputs/music0.flac";
            streams[c].fill();
        }
        if(kind>=7){ensure(tp[c].init(),"TP");tp[c].set_sample_rate(SR);}
        if(kind<0||kind>=5){
            auto &p=dsp.emplace_back(std::make_unique<Chain>(mode,n));
            p->guard=kind!=-3;
        }
        for(int j=0;j<n;j++)x[c][j]=kind==-2?(j%23?0.f:16.f):kind<0?4.f:.12f;
    }
    int threads=0;
    for(auto &p:std::filesystem::directory_iterator("/proc/self/task")){(void)p;++threads;}
    std::vector<double> us(it);
    double init=duration<double,std::milli>(Clock::now()-begin).count();
    auto cpu=clock();int slow=0;double sum=0;
    auto start=Clock::now();
    for(int b=0;b<it;b++){
        if(argc>5)std::this_thread::sleep_until(start+nanoseconds(1000000000LL*n*b/48000));
        // Synchronous replay for additive CPU only. Decoder cost outside render timer.
        for(auto &s:streams)s.fill();
        auto t=Clock::now();rt=true;
        for(int c=0;c<channels;c++){
            float *a=x[c].data(),*z=y[c].data(),*tmp=aux[c].data();
            if(kind<0){dsp[c]->process(a,z,n);}
            else{
                if(kind>=1&&streams[c].read(a,n))std::abort();
                std::fill_n(z,n,0.f);
                ma_mix_pcm_frames_f32(z,a,n,1,.95f);
                if(kind>=2)ma_mix_pcm_frames_f32(z,x[0].data(),n,1,.8f);
                if(kind>=3){
                    levels[c].set((b/20)%2?.2f:1.f,4800);levels[c].apply(z,n);
                }
                if(kind>=4)duck[c].process(z,n,(b/80)%2);
                if(kind>=5)dsp[c]->process(z,z,n);
                if(kind>=6)sum+=lsp::dsp::abs_max(z,n);
                if(kind>=7){tp[c].process(tmp,z,n);sum+=lsp::dsp::abs_max(tmp,n);}
                if(kind>=8){ma_pcm_f32_to_s24(bytes.data(),z,n,ma_dither_mode_none);sum+=bytes[0];}
            }
            sum+=z[b%n];
        }
        rt=false;
        us[b]=duration<double,std::micro>(Clock::now()-t).count();
        slow+=us[b]>n/0.048;
    }
    double pct=100.*(clock()-cpu)/CLOCKS_PER_SEC/(it*n/48000.);
    std::sort(us.begin(),us.end());
    rusage r{};getrusage(RUSAGE_SELF,&r);
    printf("%c,%d,%d,%d,%.4f,%d,%ld,%.4f,%.3f,%.3f,%.3f,%.3f,%.3f,%d,%u,%u,%u,%.4f\n",mode,n,it,kind,pct,threads,r.ru_maxrss,init,
        us[it/2],us[it*95/100],us[it*99/100],us[it*999/1000],us.back(),slow,allocs,frees,locks,sum);
}
