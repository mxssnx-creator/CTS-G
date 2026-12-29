// Fast training pre-screen. All advancing paths replay again in Python.
#include <algorithm>
#include <cmath>
#include <tuple>
#include <vector>
struct Trade { int entry, exit, sym; double net; };
using Tape = std::vector<Trade>;
static void score(const Tape& tape, double *out) {
    long double g=0, l=0;
    int wins=0;
    for (auto r:tape) {
        if (r.net>0) { g+=r.net; ++wins; }
        else l-=r.net;
    }
    out[0]=tape.size(); out[1]=l ? double(g)/double(l) : -1;
    out[2]=double(g)-double(l); out[3]=wins;
}

static Tape advance(const Tape &in, const int *spec, double floor) {
    const auto n=spec[0];
    int wait=0;
    std::vector<unsigned char> open(in.size()+1);
    Tape out;
    using Fixed=__int128;
    constexpr double scale=0x1p110;
    Fixed gain=0, loss=0;
    auto update=[&](double v, int delta){
        if (v>0) gain+=Fixed(v*scale)*delta;
        else loss-=Fixed(v*scale)*delta;
    };
    for(int j=0;j<int(in.size());++j) {
        auto row=in[j];
        auto stop=std::lower_bound(in.begin(),in.begin()+j,row.entry,
            [](const Trade &r,int t){return r.exit<t;});
        if(open[stop-in.begin()]) out.push_back(row);
        update(row.net,1);
        if(j>=n) update(in[j-n].net,-1);
        if(wait) {open[j+1]=open[j]; --wait;}
        else if(j+1>=n) {
            open[j+1]=gain>0 && double(gain)>=floor*double(loss);
            wait=open[j+1]?spec[2]-1:spec[1];
        }
    }
    return out;
}

extern "C" void screen_fee_tiers(const double *bars, int symbols, int days, const int *events,
                            int count, int side, double tp, double sl, double entry_fee,
                            double tp_exit_fee, double stop_exit_fee, double time_exit_fee,
                            double floor, const int *paths, int num, double *out, int hold,
                            double stage_margin) {
    int length=days*1440;
    std::vector<int> busy(symbols,-1);
    Tape base;
    for(int i=0;i<count;++i) {
        int entry=events[2*i], sym=events[2*i+1];
        if(entry<=busy[sym]) continue;
        auto rows=bars+sym*length*4;
        double price=rows[entry*4];
        int end=std::min(length-1,entry+hold-1);
        double gross=side*(rows[end*4+3]/price-1);
        double exit_fee=time_exit_fee;
        for(int t=entry;t<=end;t++) {
            auto bar=rows+t*4;
            double gap=side*(bar[0]/price-1);
            if(gap>=tp) { gross=tp; exit_fee=tp_exit_fee; }
            else if(side*(bar[side>0?2:1]/price-1)<=-sl) {
                gross=std::min(-sl,gap); exit_fee=stop_exit_fee;
            }
            else if(side*(bar[side>0?1:2]/price-1)>=tp) { gross=tp; exit_fee=tp_exit_fee; }
            else continue;
            end=t;
            break;
        }
        busy[sym]=end;
        base.push_back({entry,end,sym,gross-(entry_fee+exit_fee*(1+side*gross))});
    }
    std::sort(base.begin(),base.end(),[](auto a,auto b){
        return std::tie(a.exit,a.sym)<std::tie(b.exit,b.sym);
    });
    for(int k=0;k<num;k++) {
        score(base,out); out+=4;
        Tape tape;
        for(int level=0;level<3;level++,paths+=3,out+=4) {
            tape=advance(level?tape:base,paths,floor+level*stage_margin);
            score(tape,out);
        }
    }
}

extern "C" void screen_fees(const double *bars, int symbols, int days, const int *events,
                       int count, int side, double tp, double sl, double cost, double floor,
                       const int *paths, int num, double *out, int hold, double exit_fee) {
    screen_fee_tiers(bars, symbols, days, events, count, side, tp, sl, cost, exit_fee,
                     exit_fee, exit_fee, floor, paths, num, out, hold, .05);
}

extern "C" void screen_hold(const double *bars, int symbols, int days, const int *events,
                       int count, int side, double tp, double sl, double cost, double floor,
                       const int *paths, int num, double *out, int hold) {
    screen_fees(bars, symbols, days, events, count, side, tp, sl, cost, floor, paths, num, out, hold, 0);
}

extern "C" void screen(const double *bars, int symbols, int days, const int *events,
                       int count, int side, double tp, double sl, double cost, double floor,
                       const int *paths, int num, double *out) {
    screen_hold(bars, symbols, days, events, count, side, tp, sl, cost, floor, paths, num, out, 240);
}

/* Re-score one settled tape through every factor/path combination. Floors are
 * [factor][Base, Main, Real, Exec], while each path is three (window,pause,next)
 * triples. This keeps the expensive lane replay in the same exact native
 * kernel as the other CTS-G screening scripts. */
extern "C" void screen_stage_grid(const int *entry, const int *exit, const int *sym,
                                  const double *net, int count, const int *paths,
                                  int num_paths, const double *floors, int num_factors,
                                  double *out) {
    Tape base;
    base.reserve(count);
    for (int i=0;i<count;i++) base.push_back({entry[i],exit[i],sym[i],net[i]});
    for (int f=0;f<num_factors;f++) {
        for (int p=0;p<num_paths;p++) {
            score(base,out); out+=4;
            Tape cur=base;
            for (int stage=0;stage<3;stage++,out+=4) {
                cur=advance(cur,paths+p*9+stage*3,floors[f*4+stage+1]);
                score(cur,out);
            }
        }
    }
}
