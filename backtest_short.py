import sys; sys.path.insert(0,".")
import pandas as pd
from bot import config as C, strategy, data

OPEN_FEE=0.0002; ROLL_DAY=0.0012   # Kraken-Margin: 0,02 % Eröffnung + 0,02 % je 4 h

def wants_short(r):
    if pd.isna(r["sma_slow"]) or pd.isna(r["atr"]): return None
    return bool(r["close"]<r["sma_slow"] and r["sma_fast"]<r["sma_slow"])

def run(frames, allow_short, roll=ROLL_DAY):
    frames={s:strategy.indicators(df) for s,df in frames.items()}
    idx=sorted(set.intersection(*(set(df.index) for df in frames.values())))
    cash=C.START_CAPITAL_EUR; pos={}; trades=[]; curve=[]; killed=False
    def eq(px):
        v=cash
        for s,p in pos.items():
            v+= p["units"]*px[s] if p["side"]=="L" else p["coll"]+p["units"]*(p["entry"]-px[s])
        return v
    for i in range(1,len(idx)):
        t,prev=idx[i],idx[i-1]
        bar={s:df.loc[t] for s,df in frames.items()}; sig={s:df.loc[prev] for s,df in frames.items()}
        o={s:b["open"] for s,b in bar.items()}
        def close(s,price,reason):
            nonlocal cash
            p=pos.pop(s)
            if p["side"]=="L":
                pr=p["units"]*price*(1-C.SLIPPAGE)*(1-C.FEE_RATE); cash+=pr; pnl=pr-p["cost"]
            else:
                fill=price*(1+C.SLIPPAGE); fee=p["units"]*fill*C.FEE_RATE
                g=p["units"]*(p["entry"]-fill)-fee; cash+=p["coll"]+g; pnl=g-p["paid"]
            trades.append((t,s,p["side"],pnl,reason))
        for s in list(pos):
            p=pos[s]
            if (p["side"]=="L" and strategy.wants_long(sig[s]) is False) or (p["side"]=="S" and wants_short(sig[s]) is False):
                close(s,o[s],"Trend vorbei")
        if not killed:
            for s in frames:
                if s in pos: continue
                e=eq(o)
                if strategy.wants_long(sig[s]) is True:
                    eur=strategy.position_size_eur(e,o[s],sig[s]["atr"],cash)
                    if eur>0:
                        fill=o[s]*(1+C.SLIPPAGE); cash-=eur*(1+C.FEE_RATE)
                        pos[s]=dict(side="L",units=eur/fill,cost=eur*(1+C.FEE_RATE),stop=o[s]-C.STOP_ATR_MULT*sig[s]["atr"])
                elif allow_short and wants_short(sig[s]) is True:
                    eur=strategy.position_size_eur(e,o[s],sig[s]["atr"],cash)  # Sicherheit = voller Betrag, kein Hebel
                    if eur>0:
                        fill=o[s]*(1-C.SLIPPAGE); fee=eur*(C.FEE_RATE+OPEN_FEE)
                        cash-=eur+fee
                        pos[s]=dict(side="S",units=eur/fill,entry=fill,coll=eur,paid=fee,stop=o[s]+C.STOP_ATR_MULT*sig[s]["atr"])
        for s in list(pos):
            p=pos[s]
            if p["side"]=="L" and bar[s]["low"]<=p["stop"]: close(s,min(p["stop"],o[s]),"Stop")
            elif p["side"]=="S" and bar[s]["high"]>=p["stop"]: close(s,max(p["stop"],o[s]),"Stop")
        cl={s:b["close"] for s,b in bar.items()}
        for s,p in pos.items():   # Finanzierung pro Tag
            if p["side"]=="S":
                f=p["units"]*cl[s]*roll; cash-=f; p["paid"]+=f
        if not killed and eq(cl)<=C.START_CAPITAL_EUR*(1-C.MAX_DRAWDOWN_KILL):
            for s in list(pos): close(s,cl[s],"NOT-AUS")
            killed=True
        for s,p in pos.items():
            a=frames[s].loc[t]["atr"]
            if p["side"]=="L": p["stop"]=max(p["stop"],cl[s]-C.STOP_ATR_MULT*a)
            else: p["stop"]=min(p["stop"],cl[s]+C.STOP_ATR_MULT*a)
        curve.append((t,eq(cl)))
    return pd.Series(dict(curve)),trades

def summ(n,c,tr):
    dd=(c/c.cummax()-1).min()
    L=[x for x in tr if x[2]=="L"]; S=[x for x in tr if x[2]=="S"]
    print(f"{n:<34} Ende {c.iloc[-1]:7.2f} €  {c.iloc[-1]/c.iloc[0]-1:+6.1%}  maxDD {dd:6.1%}  Trades L {len(L)} ({sum(x[3] for x in L):+.2f} €)  S {len(S)} ({sum(x[3] for x in S):+.2f} €, Gewinner {sum(1 for x in S if x[3]>0)})")

frames={sym:data.ohlc(pair,1440).iloc[:-1][["open","high","low","close"]] for pair,sym in C.PAIRS.items()}
c,tr=run(frames,False); print("Zeitraum",c.index[0].date(),"bis",c.index[-1].date()); summ("Nur Long (wie heute)",c,tr)
c2,tr2=run(frames,True); summ("Long + Short (Margin-Kosten)",c2,tr2)
c3,tr3=run(frames,True,roll=0.0); summ("Long + Short (ohne Finanzierung)",c3,tr3)
c4,tr4=run(frames,True,roll=0.0024); summ("Long + Short (doppelte Finanzierung)",c4,tr4)
for nm,cc in [("long",c),("ls",c2)]:
    y=cc.resample("YE").last(); print(nm, (y/y.shift(1).fillna(cc.iloc[0])-1).round(3).to_dict())
import collections
print("Short-Ausstiege",collections.Counter(x[4] for x in tr2 if x[2]=="S"))
# offene Positionen am Ende und Ergebnis bis Ende Okt 2026 (vor dem letzten Einbruch)
for nm,cc in [("long",c),("ls",c2),("ls0",c3)]:
    print(nm,"Stand 31.10.2026:",round(cc.loc[:"2026-10-31"].iloc[-1],2), " Stand 30.11.2026:",round(cc.loc[:"2026-11-30"].iloc[-1],2))
