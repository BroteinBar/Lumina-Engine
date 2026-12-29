# SPDX-License-Identifier: MPL-2.0
"""VFX_Blade_Flash: the moment the heat reaches the tip. One hard glint and a spray of sparks; the blade itself does the rest."""
from vfxkit.primitives import *

def recipe():
 return effect('Blade_Flash','Blade Flash','hit','fire',.7,[
  slice_line('Glint',(255,236,190,255),1.15,width=.022,life=9,delay=0,fade_out=6,emissive=2.0),
  flash('Point',WHITE,.42,life=5,delay=0),
  glow('Warmth',(255,120,30,150),.62,life=12,delay=0),
  radial_sparks('Sparks',9,(255,226,150,255),color_end=(255,60,6,255),distance=(.25,.7),life=(12,22),length=(.05,.13),width=.012,delay=1,gravity=.0016),
 ],peak=.03,impact=.1,light=(1,.7,.4),delivery=MELEE,design='A long thin glint across the tip, gone in a sixth of a second, and sparks that fall.')
