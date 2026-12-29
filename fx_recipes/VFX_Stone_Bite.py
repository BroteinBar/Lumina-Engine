# SPDX-License-Identifier: MPL-2.0
"""VFX_Stone_Bite: the animal's own teeth do the biting. This is what bursts out of it: a white line where they meet, stone and splinters."""
from vfxkit.primitives import *
import math

def recipe():
 pale=(255,250,232,255); bone=(238,226,196,255); moss=(140,204,88,255); slate=(36,38,52,235)
 layers=[shadow('Dark between',slate,2.3,life=13,delay=1)]
 layers+=[
  flash('Snap',pale,2.9,life=4,delay=6),
  slice_line('Shut',pale,2.6,width=.06,life=9,delay=6),
  shock_ring('Ring',(240,232,206,220),1.7,life=11,delay=6,thickness=.26),
  distortion_ring('Pressure',1.6,life=11,delay=6,strength=1.0),
  debris('Shards',16,[[-1.4,1.8],[-.9,1.3],[-.7,.7]],color=(126,122,122,255),size=(.06,.19),life=(22,40),gravity=.0052,delay=6),
  *spark_burst('Splinters',26,pale,(128,184,78,255),distance=(1.1,3.2),life=(9,22),length=(.3,.9),delay=6,gravity=.0018),
  smoke('Dust',(200,184,152,180),count=7,size=(.45,.9),grow=1.9,life=(22,40),delay=7,speed=(.012,.034),rise=.0004,radius=(.1,.4))]
 return effect('Stone_Bite','Stone Bite','element','physical',.9,layers,attach='impact',peak=.10,impact=.9,light=(1,.95,.8),delivery=MELEE,
  design='A white line where the jaws meet, and stone and splinters burst out of it.')
