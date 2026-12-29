# SPDX-License-Identifier: MPL-2.0
"""VFX_Wind_Ring: she turns once and the air turns with her. Played at her feet: thin bands of wind run round her at three heights, dust lifts at the floor."""
from vfxkit.primitives import *

def recipe():
 ice=(222,255,246,255); teal=(58,226,200,235); deep=(10,96,108,215); dust=(206,190,168,150)
 layers=[]
 for k,(y,r,w,lag) in enumerate(((.25,1.10,.34,0),(.75,.95,.24,3),(1.20,.80,.17,6))):
  for name,color,ww,life,blend in (('Deep',deep,w*1.5,22,'Blend'),('Teal',teal,w,18,'Add'),('Ice',ice,w*.4,13,'Add')):
   layers.append(slash_arc('%s %d'%(name,k),color,r,width=ww,sweep=(20+40*k,330+40*k),life=life,delay=lag,tilt=(84-6*k,0,0),blend=blend,position=[0,y,0],culling='Double',billboard='Fixed',emissive=1.3 if blend=='Add' else 1.0))
 layers+=[
  smoke('Lift',dust,count=9,size=(.22,.42),grow=1.8,life=(20,34),delay=3,interval=1,speed=(.010,.024),rise=.0009,radius=(.5,.9),position=[0,.08,0])]
 return effect('Wind_Ring','Wind Ring','element','wind',.9,layers,attach='caster_ground',peak=.12,impact=.3,light=(.6,1,.92),delivery=MELEE,
  design='Three thin bands of wind run round a turning fighter, one above the other, and dust lifts off the floor.')
