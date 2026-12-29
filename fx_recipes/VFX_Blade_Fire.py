# SPDX-License-Identifier: MPL-2.0
"""VFX_Blade_Fire: a blade wreathed in fire. The flames stay in the air where the blade was, so a swing draws itself."""
from vfxkit.primitives import *

def recipe():
 hot=(255,214,120,255); orange=(255,104,16,255)
 def lick(name,size,life,inter,alpha=255):
  return sustain(billow(name,[(0,(255,226,140,alpha)),(15,(255,140,34,alpha)),(48,(226,52,8,int(alpha*.9))),(100,(70,10,6,0))],size=size,life=life,count=1,blend='Blend',
   velocity=[[-.002,.002],[.004,.013],0],spin=[0,0,[-1.4,1.4]],position=[[-.03,.03],[-.03,.03],[-.03,.03]],
   alpha_texture='T_NoiseTile01',cutoff=dict(start=.05,end=.95,easing='EaseInQuadratic'),edge=dict(color=[255,120,24,255],threshold=.08,scaling=2)),inter)|dict(inherit=TRAIL)
 return effect('Blade_Fire','Blade Fire','projectile','fire',1.2,[
  lick('Fire left in the air',[.17,.30],[11,17],1),
  lick('Fire left in the air 2',[.12,.22],[9,14],1),
  held(glow('Blade heat',(255,96,16,120),.34,life=8),4),
  sustain(motes('Embers',1,orange,color_end=(200,20,0,255),life=(16,30),distance=(.05,.35),rise=.0008,radius=(0,.05)),3)|dict(inherit=TRAIL),
 ],attach='projectile',flight=.6,delivery=dict(kind='projectile'),light=(1,.5,.2),design='Small licking flames shed along the blade; a fast swing leaves a ribbon of fire hanging that curls up and dies.')
