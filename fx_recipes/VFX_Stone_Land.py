# SPDX-License-Identifier: MPL-2.0
"""VFX_Stone_Land: something heavy leaves the floor or comes down on it. No light and no rings, nothing magical happens: the floor cracks, bits of it
jump, and dust rolls away low over the ground."""
from vfxkit.primitives import *

def recipe():
 stone=(92,82,78,255); dust=(150,130,112,150)
 roll=lambda name,count,out,**kw: smoke(name,dust,count=count,size=(.35,.7),grow=2.2,life=(26,46),delay=1,radius=(.1,.35),rise=.0002,position=[0,.16,0],
  velocity=[[-out,out],[.001,.006],[-out*.7,out*.7]],**kw)
 layers=[
  shadow('Weight',(16,13,14,170),1.9,life=14,delay=0,billboard='Fixed',rotation=[-90,0,0],position=[0,.03,0]),
  decal('Crack','T_Crack01',(24,20,20,225),1.9,life=70,blend='Blend',position=[0,.04,0],fade_out=30),
  roll('Dust rolls',13,.046),
  roll('Dust stays',6,.014),
  debris('Bits',13,[[-1.2,1.2],[.4,1.1],[-.8,.8]],color=stone,size=(.04,.12),life=(20,34),gravity=.006,floor=.03,delay=0)]
 return effect('Stone_Land','Stone Land','element','physical',1.2,layers,attach='ground',peak=.10,impact=.8,delivery=MELEE,
  design='Under a heavy landing the floor cracks, bits of it jump, and dust rolls away low over the ground.')
