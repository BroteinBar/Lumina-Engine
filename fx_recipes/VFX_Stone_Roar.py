# SPDX-License-Identifier: MPL-2.0
"""VFX_Stone_Roar: sound one can see. Rings of pressed air leave the mouth toward +X, wider and wider, and drag dust along."""
from vfxkit.primitives import *

def recipe():
 pale=(226,240,204,120); moss=(170,214,130,105)
 layers=[]
 for k in range(6):
  t=k*6; far=1.9+.10*k
  layers+=[
   sprite('Wave %d'%k,'T_DistortRing01',WHITE,material='BackDistortion',distortion=.9-.08*k,life=32,delay=t,size=1.7,size_curve=[[0,.16],[60,.8],[100,1]],billboard='Fixed',rotation=[0,72,0],
    travel=dict(end=[[far,far],[-.10,-.10],[0,0]],easing='Linear'),fade_in=0,fade_out=12),
   shock_ring('Ring %d'%k,pale if k%2==0 else moss,.78,life=32,delay=t,thickness=.13,billboard='Fixed',rotation=[0,72,0],
    travel=dict(end=[[far,far],[-.10,-.10],[0,0]],easing='Linear'))]
 layers+=[
  radial_sparks('Spit',10,(240,246,240,200),distance=(.6,1.8),life=(12,22),length=(.10,.24),width=.03,delay=3,gravity=.0022)]
 return effect('Stone_Roar','Stone Roar','element','physical',1.2,layers,attach='caster',peak=.05,impact=.4,light=(1,.97,.88),delivery=SELF,
  design='Rings of pressed air leave the mouth one after another, bend what is behind them and fade.')
