# SPDX-License-Identifier: MPL-2.0
"""VFX_Gale_Wake: the floor under a passing gust. It travels along the ground and leaves a furrow of dust that rolls out to both sides."""
from vfxkit.primitives import *

def recipe():
 dust=(214,196,178,170); pale=(240,232,220,130)
 def left(layer,every):return sustain(layer,every)|dict(inherit=TRAIL)
 layers=[
  left(smoke('Furrow',dust,size=(.24,.46),grow=2.2,life=(22,38),speed=(.004,.014),rise=.0006,radius=(0,.12),position=[[-.10,.10],.08,0]),1),
  left(smoke('Rolls out',pale,size=(.16,.32),grow=2.4,life=(18,30),rise=.0004,radius=(0,.05),position=[0,.06,0])|dict(velocity=[[-.034,.034],[.002,.010],[.010,.034]]),1),
  left(sprite('Skims','T_Spark01',(232,255,248,220),life=[8,13],billboard='DirectionalBillboard',position=[[-.4,.4],[.04,.22],0],velocity=[0,0,[-.06,-.03]],
   scale_start=[.03,.7,1],scale_end=[.012,1.2,1],fade_in=1,fade_out=5,emissive=1.4),2)]
 return effect('Gale_Wake','Gale Wake','projectile','wind',1.2,layers,attach='projectile',flight=.42,light=(.8,.9,.85),delivery=dict(kind='projectile'),
  design='A furrow of dust torn along the floor by a passing gust.')
