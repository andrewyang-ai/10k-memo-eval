"""Resample filings and their items with replacement, and compare paired binary scores."""
from math import comb
import numpy as np


def interval(rows, key, success):
    buckets={}
    for r in rows:
        buckets.setdefault(r[key],[]).append(int(success(r)))
    if not buckets:return None,None
    means=np.array([np.mean(v) for v in buckets.values()])
    sizes=np.array([len(v) for v in buckets.values()])
    rng=np.random.default_rng(20261201)
    # Within a sampled filing, sampling binary outcomes with replacement is a
    # binomial draw. Each copy of a repeated filing gets an independent draw.
    draw=rng.integers(0,len(sizes),(10000,len(sizes)))
    n=sizes[draw]
    boot=rng.binomial(n,means[draw]).sum(axis=1)/n.sum(axis=1)
    return tuple(np.quantile(boot,[.025,.975]))


def paired_stats(better,worse,n):
    discord=better+worse
    tail=sum(comb(discord,k) for k in range(min(better,worse)+1))
    p=min(1.,2*tail/(2**discord))
    # Conditional on the observed number of discordant pairs, find the
    # smallest directional imbalance with 80% power for the exact test.
    critical=[k for k in range(discord//2+1)
              if 2*sum(comb(discord,i) for i in range(k+1))/2**discord<=.05]
    if not critical or not n:return p,None
    cutoff=max(critical)
    rejection=[k for k in range(discord+1) if k<=cutoff or k>=discord-cutoff]
    low,high=.5,1.
    for _ in range(45):
        mid=(low+high)/2
        power=sum(comb(discord,k)*mid**k*(1-mid)**(discord-k) for k in rejection)
        if power>=.8:high=mid
        else:low=mid
    return p,discord*(2*high-1)/n
