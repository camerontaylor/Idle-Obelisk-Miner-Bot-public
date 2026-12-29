"""Set cycle under each click rule. Times in ms. Measured: P, R, NAT (death without clicks). Assumed: tag delay, click-to-kill."""
import random,statistics as st
F=16.7
def run(P,R,NAT,rule,predict,TAG=52,KILL=62,n=6000,seed=3):
    r=random.Random(seed); t=0.0; both=pl=tg=0; T0=None; dead=None
    land=lambda x:(int(x//P)+1)*P
    for i in range(n):
        refill=t; seen=refill+4+r.uniform(0,3)+(r.random()<.05)*20
        react=seen-4+TAG+r.gauss(0,8)
        if predict and dead is not None:
            hit=dead+R0+predict+r.gauss(0,8)               # when the predicted tap lands
            tag=hit if hit>=refill else max(react,hit+100)   # too early: marks nothing, react catches it
        else: tag=react
        L=land(refill); nat=refill+NAT
        if rule=='off': die=nat
        elif rule=='tag': die=min(nat,tag+F/2+KILL)
        elif rule=='both':                                  # click after tag and Plenty; Plenty not due in this life: after the tag
            die=min(nat,(max(tag,L) if L<nat else tag)+F/2+KILL)
        a=tag<die; b=L<die; tg+=a; pl+=b; both+=a and b
        dead=die; R0=R; t=die+R+r.gauss(0,6)
    return 60000*n/t, tg/n, pl/n, both/n
for name,P,R,N in(('84/87 (2.31x)',541,430,183),('89-92 (1.73x)',722,575,234),('World 1/2 (3.3x)',379,303,127)):
    print(name)
    for rule in('off','tag','both'):
        for p in(0,20):
            s,a,b,c=run(P,R,N,rule,p); print(f"   clicks {rule:5} {'predict+20' if p else 'react     '} sets/min {s:4.0f} tag {a:4.0%} Plenty {b:4.0%} both {c:4.0%} | both/min {s*c:4.0f}")
