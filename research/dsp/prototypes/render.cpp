#include "chain.hpp"
int main(int argc,char**argv){
    if(argc<4)return 2;
    lsp::dsp::init();
    unsigned channels=std::stoul(argv[2]),size=std::stoul(argv[3]);
    const char mode=argv[1][0];
    std::vector<std::unique_ptr<Chain>> processors;
    for(unsigned i=0;i<channels;i++){
        auto &p=processors.emplace_back(std::make_unique<Chain>(mode,size));
        if(argc>4){std::string opt=argv[4]; if(opt=="raw")p->guard=false;
            if(opt=="knee"&&p->ls)p->ls->set_knee(amp(-12));}
    }
    std::vector<float> b(size*channels),x(size),y(size);
    size_t k=0;
    while(size_t n=fread(b.data(),sizeof(float)*channels,size,stdin)){
        for(unsigned c=0;c<channels;c++){
            for(unsigned i=0;i<n;i++)x[i]=b[i*channels+c];
            if(argc>4 && std::string_view(argv[4])=="change")processors[c]->update(k%2?-6:-1);
            processors[c]->process(x.data(),y.data(),n,argc>4&&std::string_view(argv[4])=="toggle"&&k%2);
            for(unsigned i=0;i<n;i++)b[i*channels+c]=y[i];
        }
        k++;
        if(fwrite(b.data(),sizeof(float)*channels,n,stdout)!=n)return 3;
    }
}
