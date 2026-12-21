#include <cstdio>
#include <iostream>
#include <string>
#include <vector>
#include <chrono>
#include <stdexcept>
#include <memory>
#include <array>
using namespace std;
constexpr unsigned C=8, N=480;
using Gains=array<float,C>;
using Block=array<float,C*N>;
static long long now_ns(){
    return chrono::duration_cast<chrono::nanoseconds>(chrono::steady_clock::now().time_since_epoch()).count();
}
template<class Mixer> int serve(int argc,char** argv){
    if(argc!=2) return 2;
    Mixer mix(stoul(argv[1]));
    cout<<"ready"<<endl;
    string op;
    unsigned i;
    while(cin>>op){
        auto t=now_ns();
        if(op=="render"){
            Block out{};
            mix.render(out);
            cout.write((char*)&t,sizeof(t)).write((char*)out.data(),sizeof(out)).flush();
            continue;
        }
        if(op=="quit") break;
        cin>>i;
        if(op=="loadFile"){
            string path; cin>>path;
            cout<<mix.load(i,path)<<endl;
        }else if(op=="playAt"){
            unsigned long long pos; cin>>pos;
            cout<<mix.seek(i,pos)<<endl;
        }else if(op=="drop"){
            mix.drop(i); cout<<1<<endl;
        }else if(op=="setRoute"){
            Gains g;
            for(auto &v:g) cin>>v;
            mix.set(i,g); cout<<t<<endl;
        }else return 2;
    }
    return 0;
}
