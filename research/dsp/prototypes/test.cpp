#include "chain.hpp"
#include "source.hpp"
#include "events.hpp"
#include <sys/socket.h>
#include <unistd.h>
#include <random>
#include <chrono>
int main(){
    lsp::dsp::init();
    std::array<float,480> out{},a{},b{};
    std::vector<float> pos(24000,1.f),neg(24000,-1.f);
    Message first,other;
    auto t=std::chrono::steady_clock::now();
    for(int k=0;k<10000;k++){
        first.play(pos);
        first.render(out.data(),48);
        ensure(out[0]==0&&out[47]>0,"fade in");
        first.stop();
        for(int j=0;j<10;j++)first.render(out.data(),480);
        ensure(!first.active(),"stop during fade");
    }
    double cycle=std::chrono::duration<double,std::micro>(std::chrono::steady_clock::now()-t).count()/10000;
    first.play(pos);first.render(a.data(),480);other.play(neg);
    float jump=0,last=1;
    Duck route,neighbour;
    for(int k=0;k<1000;k++){
        first.play(pos);first.play(neg);
        for(int j=0;j<11;j++){
            if(j==3)first.play(k%2?pos:neg);
            first.render(out.data(),480);
            ensure(first.active(),"gap in state");
            for(float v:out){
                jump=std::max(jump,std::abs(last-v));last=v;
                if(j<10)ensure(k%2?v<=0:v>=0,"old sign");
                else ensure(k%2?v>=0:v<=0,"new sign");
            }
            a.fill(.3f);b=a;
            route.process(a.data(),480,first.active()+other.active());
            neighbour.process(b.data(),480,0);
            if(k>=2)ensure(std::abs(a.back()-.03f)<.00001f,"duck gap");
            ensure(b.back()==.3f,"neighbour");
            other.render(out.data(),480);
        }
    }
    ensure(jump<.0022&&first.changes==11001,"switch");
    ensure(!first.play({})&&first.active(),"missing new clip");
    Message edge;edge.play(std::span(pos).first(520));edge.render(out.data(),480);
    edge.play(neg);edge.render(out.data(),480);
    ensure(out[39]<.003&&out[40]==0&&out.back()<-.8,"EOF handoff");
    for(int k=0;k<30;k++){a.fill(1);route.process(a.data(),480,0);ensure(a[0]<.101,"hold");}
    a.fill(1);route.process(a.data(),480,0);ensure(a[479]>.1,"release");
    for(int k=0;k<20;k++){a.fill(1);route.process(a.data(),480,2,.25);}
    ensure(std::abs(a.back()-.25)<1e-4,"depth");
    for(int k=0;k<150;k++){a.fill(1);route.process(a.data(),480,1,.25,false);}
    ensure(route.gain.value==1,"disable");
    for(int k=0;k<1000;k++){
        Source s;
        ensure(s.read(out.data(),480)==480&&out.back()==0,"zero on underrun");
        s.paths[0]=s.paths[1]="inputs/music0.flac";s.fill();
        ensure(!s.read(out.data(),480)&&std::abs(out[90])>0,"restart");
    }
    int pair[2];ensure(!socketpair(AF_UNIX,SOCK_STREAM,0,pair),"socket");
    close(pair[1]);char c;ensure(read(pair[0],&c,1)==0,"disconnect");close(pair[0]);
    first.render(out.data(),480);ensure(first.active(),"after disconnect");
    unsigned catches=0;float peak=0;
    std::mt19937 gen(67);
    for(char m:std::string("ABCDP")){
        Chain p(m,480);
        for(int k=0;k<10000;k++){
            for(float &v:a)v=std::uniform_real_distribution<float>(-16,16)(gen);
            if(k%5==0)a[19]=NAN;
            p.update(k%2?-6.f:(m=='P'?-1.2f:-1.f));
            p.process(a.data(),out.data(),480,m!='P'&&k%2);
            for(float v:out)ensure(std::isfinite(v),"nonfinite");
            if(m=='P')peak=std::max(peak,p.peak);
        }
        catches+=p.catches;
        p.reset();a.fill(0);a.front()=.2;
        p.process(a.data(),out.data(),480,true);
        ensure(out[240]==.2f,"bypass delay");
        a.fill(0);
        for(int i=0;i<(m=='P'?60000:1000);i++){
            p.process(a.data(),out.data(),480);
            ensure(p.peak==0,"silence");
        }
    }
    ensure(peak<=amp(-1),"cap");
    a.fill(1.f);b.fill(1.f);
    ma_mix_pcm_frames_f32(a.data(),b.data(),480,1,1.f);ensure(a[0]==2,"early clip");
    unsigned different=0;double error[2]={};
    unsigned char d[2][1440];
    for(int i=0;i<100;i++){
        for(int k=0;k<480;k++)a[k]=.00001f*sin(2*M_PI*997*(i*480+k)/48000.);
        for(int j=0;j<2;j++){
            ma_pcm_f32_to_s24(d[j],a.data(),480,j?ma_dither_mode_triangle:ma_dither_mode_none);
            for(int k=0;k<480;k++){
                auto ptr=d[j]+3*k;
                int val=ptr[0]+256*ptr[1]+65536*int(int8_t(ptr[2]));
                error[j]+=pow(val/8388608.-a[k],2);
            }
        }
        for(int k=0;k<1440;k++)different+=d[0][k]!=d[1][k];
    }
    printf("{\"cycles\":10000,\"cycle_us\":%.4f,\"replacements\":1000,\"jump\":%.7f,\"sources\":1000,\"updates_per_mode\":10000,\"protected_peak\":%.8f,\"catches\":%u,\"different_bytes\":%u,\"error_none_db\":%.3f,\"error_triangle_db\":%.3f}\n",
        cycle,jump,peak,catches,different,10*log10(error[0]/48000),10*log10(error[1]/48000));
}
