#include <alsa/asoundlib.h>
#include <cstdio>
#include <initializer_list>
#include <cstdlib>
static void check(int rc){if(rc<0){fprintf(stderr,"%s\n",snd_strerror(rc));exit(1);}}
int main(int argc,char**){
    for(int ms: {40,10,20,80,100}){
        snd_pcm_t *p;
        check(snd_pcm_open(&p,"null",SND_PCM_STREAM_PLAYBACK,0));
        snd_pcm_hw_params_t *hw;
        snd_pcm_hw_params_alloca(&hw);
        check(snd_pcm_hw_params_any(p,hw));
        check(snd_pcm_hw_params_set_access(p,hw,SND_PCM_ACCESS_MMAP_INTERLEAVED));
        check(snd_pcm_hw_params_set_format(p,hw,SND_PCM_FORMAT_S24_3LE));
        check(snd_pcm_hw_params_set_channels(p,hw,8));
        check(snd_pcm_hw_params_set_rate(p,hw,48000,0));
        check(snd_pcm_hw_params_set_period_size(p,hw,48,0));
        check(snd_pcm_hw_params_set_buffer_size(p,hw,ms*48));
        check(snd_pcm_hw_params(p,hw));
        snd_pcm_uframes_t buf,period;
        check(snd_pcm_get_params(p,&buf,&period));
        char silence[48*24]={};
        for(int i=0;i<1000;i++){
            if(argc>1 && fread(silence,1,sizeof(silence),stdin)!=sizeof(silence)) return 2;
            if(snd_pcm_mmap_writei(p,silence,48)!=48) return 1;
        }
        printf("%d,%lu,%lu\n",ms,buf,period);
        snd_pcm_close(p);
    }
}
