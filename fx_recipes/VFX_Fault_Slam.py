# SPDX-License-Identifier: MPL-2.0
"""VFX_Fault_Slam: a maul's head comes down on paving. The floor gives where it lands: a crack opens and stays, warm light deep in it, flags jump, dust runs out low.
Broad and low: the weapon and his hands above it must stay in sight."""
from vfxkit.primitives import *

def recipe():
 pale=(255,244,214,255); brass=(255,186,84,255); ember=(255,120,34,255); sand=(214,196,160,255); rock=(128,122,118,255); dark=(48,44,46,255)
 return effect('Fault_Slam','Fault Slam','element','physical',1.6,[
  shadow('Dark ground',(28,24,24,200),2.6,life=14,billboard='Fixed',rotation=[-90,0,0],position=[0,.03,0]),
  decal('Crack','T_Crack01',(30,26,26,255),2.9,life=94,blend='Blend',position=[0,.07,0],fade_out=30),
  decal('Light in the crack','T_Crack01',brass,2.8,life=20,delay=0,position=[0,.08,0],fade_out=14),
  decal('Glow left in it','T_Crack01',ember,2.75,life=70,delay=8,position=[0,.075,0],fade_out=40),
  flash('Bite',pale,1.5,life=4,position=[0,.18,0]),
  shock_ring('Ground wave',(240,224,190,225),2.4,life=14,delay=1,thickness=.24,ground=True,position=[0,.07,0]),
  distortion_ring('Pressure',2.0,life=12,delay=0,strength=.9,ground=True,position=[0,.10,0]),
  debris('Flags',12,[[-1.3,1.7],[.35,1.35],[-1.1,1.1]],color=rock,size=(.10,.24),life=(28,46),gravity=.0066,floor=.05,delay=1),
  debris('Grit',16,[[-1.0,1.4],[.2,1.0],[-1.0,1.0]],color=dark,size=(.04,.10),life=(20,34),gravity=.0062,floor=.04,delay=1),
  *spark_burst('Steel on stone',16,pale,ember,distance=(.7,2.1),life=(8,18),length=(.20,.55),delay=0,gravity=.0022,floor=.04),
  smoke('Low dust',(206,190,160,150),count=12,size=(.30,.62),grow=1.9,life=(24,42),delay=1,speed=(.024,.058),rise=.0002,radius=(.2,.6),position=[0,.14,0])],
  attach='ground',peak=.03,impact=1.0,light=(1,.82,.5),delivery=TARGETED,design='The floor cracks under a maul: warm light in the crack, jumping flags, low dust.')
