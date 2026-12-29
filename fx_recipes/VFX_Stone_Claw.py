# SPDX-License-Identifier: MPL-2.0
"""VFX_Stone_Claw: a heavy paw rakes past. Three gashes side by side, the middle one longest, stone chips torn along with them."""
from vfxkit.primitives import *

def recipe():
 pale=(255,250,232,255); bone=(232,220,188,255); moss=(132,196,84,235); slate=(40,44,58,240)
 layers=[]
 for k,(dx,size,t) in enumerate(((-.34,.92,0),(0,1.12,1),(.34,.94,2))):      # side by side along the blow, each a bow from high behind to low in front
  at=[dx+.62,.42,0]
  for name,color,r,w,life,blend,z in (('Slate',slate,1.20,.46,19,'Blend',0),('Moss',moss,1.15,.34,15,'Add',.01),('Edge',pale,1.10,.17,11,'Add',.02)):
   layers.append(slash_arc('%s %d'%(name,k),color,r*size,width=w,sweep=(98,218),life=life,delay=t,blend=blend,position=[at[0],at[1],z],emissive=1.5 if blend=='Add' else 1.0))
 layers+=[
  flash('Contact',pale,1.7,life=4,delay=3,angle=28),
  distortion_ring('Pressure',1.0,life=9,delay=3,strength=.8),
  debris('Chips',14,[[.2,2.0],[-.9,.9],[-.5,.6]],color=(120,116,118,255),size=(.05,.15),life=(20,34),gravity=.0050,delay=3),
  *spark_burst('Splinters',14,pale,(120,170,74,255),distance=(.8,2.4),life=(8,17),length=(.22,.6),delay=3,gravity=.0018),
  smoke('Dust',(196,180,150,170),count=5,size=(.35,.7),grow=1.8,life=(18,32),delay=4,speed=(.010,.030),rise=.0004,radius=(.1,.4))]
 return effect('Stone_Claw','Stone Claw','slash','physical',.75,layers,attach='impact',peak=.06,impact=.6,light=(1,.95,.8),delivery=MELEE,
  design='Three parallel gashes, pale at the edge and moss green behind, with stone chips flying on in the direction of the blow.')
