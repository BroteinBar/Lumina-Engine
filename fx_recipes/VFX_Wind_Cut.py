# SPDX-License-Identifier: MPL-2.0
"""VFX_Wind_Cut: one light cut of air. Thin, cool and gone at once: nothing burns, only a few warm sparks say that steel was in it.
It slants from high left to low right; `roll` in the staging turns it to the way the blade really went."""
from vfxkit.primitives import *

def recipe():
 ice=(214,255,246,235); teal=(40,214,188,235); deep=(6,62,78,215); orange=(255,150,60,255)
 at=dict(sweep=(20,160),tilt=(-14,0,0),position=[.86,0,.25])       # the middle of the arc (90) goes through the target
 arcs=[slash_arc('Dark edge',deep,.90,width=.26,life=15,delay=1,blend='Blend',**at),
  slash_arc('Air',teal,.88,width=.15,life=12,delay=1,blend='Add',emissive=1.0,flow=-.04,**at),
  slash_arc('Steel edge',ice,.89,width=.045,life=8,delay=1,blend='Add',emissive=1.2,**at)]
 return effect('Wind_Cut','Wind Cut','slash','wind',.6,[
  dict(name='Slant',renderer='None',life=24,rotation=[0,-20,-38],children=arcs),
  flash('Bite',(190,255,240,255),.42,life=3,delay=2),
  radial_sparks('Steel',7,orange,color_end=(255,84,20,255),distance=(.4,1.2),life=(8,14),length=(.16,.36),width=.028,delay=2,gravity=.0008),
 ],peak=.05,impact=.3,light=(.6,1,.92),delivery=MELEE,design='A thin slanting teal crescent with a dark edge and a few warm sparks of steel.')
