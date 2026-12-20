// Original instrumental miniature in 6/8. Render 432 bars at 72 dotted quarters per minute.
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define RATE 48000
#define TOTAL (720*RATE)
static float pcm[TOTAL];
static double osc[65536];
static inline double sine(double cycles){
    return osc[(uint16_t)(uint32_t)(cycles*65536.)];
}
static void note(double t,int pitch,double dur,double amp,int kind){
    const double f=440*pow(2.,(pitch-69)/12.);
    const double rise=kind==1?.58:kind==2?.042:.009;
    const double decay=kind==1?0:kind==2?.82:.56;
    const double fade=kind==1?1.65:kind==2?.48:1.1;
    int start=(int)(RATE*t);
    int end=fmin(TOTAL,start+dur*RATE);
    double env=1, step=exp(-decay/RATE);
    for(int i=start;i<end;i++){
        double x=(i-start)/(double)RATE, p=x*f;
        double a=fmin(1,x/rise)*fmin(1,(dur-x)/fade);
        a=a*a*(3-2*a);
        double y;
        if(kind==1){
            y=.43*sine(p)+.31*sine(1.002*p)+.26*sine(.998*p)+.08*sine(2*p);
            y*=.8+.2*sine(.12*t+.19*x);
        }else if(kind==2){
            y=sine(p)+.31*sine(p*2)+.09*sine(p*3);
        }else{
            y=.65*sine(p)+.35*sine(p*1.0008)+env*(.34*sine(p*2.001)+.14*sine(p*3.003))
              +env*env*env*.065*sine(p*5.01);
        }
        pcm[i]+=amp*a*env*y;
        env*=step;
    }
}
int main(void){
    for(int i=0;i<65536;i++)osc[i]=sin(2*M_PI*i/65536.);
    // Bass, four upper voices. D major, relative minor and suspended chords.
    const int chord[][5]={{38,57,61,66,76},{35,54,57,62,73},{31,54,59,62,69},
      {33,52,59,62,69},{42,57,61,64,73},{40,55,59,62,69},{33,55,59,61,76},
      {38,54,57,62,73},{35,57,62,66,76},{31,55,59,64,74},{42,57,61,66,69},
      {33,57,61,64,71}};
    const int form[][8]={{0,4,1,8,2,5,3,6},{2,0,5,11,10,1,9,6},
      {8,10,2,7,5,1,3,11},{9,2,4,8,5,6,7,0}};
    const int pattern[][6]={{1,-1,3,2,-1,4},{2,3,-1,4,3,-1},{1,-1,2,-1,3,2},{3,2,1,-1,2,-1}};
    const int theme[][8]={{2,3,4,-1,3,2,1,-1},{4,-1,3,2,1,-1,2,3},
      {3,4,-1,3,2,1,-1,2},{1,2,3,4,-1,3,2,-1}};
    for(int bar=0;bar<432;bar++){
        double t=bar*5./3.;
        int phrase=bar/16, k=(bar/2)%8, part=(phrase+phrase/4)%4;
        const int *c=chord[form[part][k]];
        double intensity=.84+.14*cos(2*M_PI*bar/48.);
        if(bar%2==0){
            note(t,c[0],3.7,.26*intensity,2);
            for(int j=1;j<=3;j++)note(t+.018*j,c[j],5.2,.115*intensity,1);
        }else if(phrase%3==1)note(t+.82,c[0]+12,1.5,.11,2);
        const int *p=pattern[(phrase/2+bar%2)%4];
        for(int j=0;j<6;j++){
            if(p[j]<0 || (phrase%5==0 && j%2) || (bar%16==15 && j>2))continue;
            double touch=(j==0?.21:.14)*(.95+.09*sin(bar*1.73+j));
            note(t+j*5./18.+.009*(1+sin(bar+j*1.8)),c[p[j]],2.8,touch*intensity,0);
        }
        int m=theme[(phrase+part)%4][k];
        if(m>0 && phrase%5 && bar%2==1){
            int pitch=c[m]+(c[m]<69?12:0);
            note(t+.035,pitch,3.3,.21*intensity,0);
            if(k%3==1)note(t+.86,c[3]+12,2,.135,0);
        }
    }
    double peak=0;
    for(int i=0;i<TOTAL;i++){
        double x=pcm[i];
        if(i>=14213)x+=.18*pcm[i-14213];
        if(i>=22727)x+=.13*pcm[i-22727];
        if(i>=6347)x+=.10*pcm[i-6347];
        pcm[i]=x*fmin(1.,i/(2.*RATE))*fmin(1.,(TOTAL-1-i)/(6.*RATE));
        peak=fmax(peak,fabs(pcm[i]));
    }
    for(int i=0;i<TOTAL;i++){
        int16_t sample=lrint(19660.*pcm[i]/peak);
        if(fwrite(&sample,2,1,stdout)!=1)return 1;
    }
    return 0;
}
