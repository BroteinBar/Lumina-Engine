# SPDX-License-Identifier: MPL-2.0
"""VFX_Blade_Heat: what a searing blade gives off while it is held still. The steel glows by itself; these are the sparks it sheds."""
from vfxkit.primitives import *

def recipe():
 return effect('Blade_Heat','Blade Heat','projectile','fire',1.2,[
  sustain(motes('Falling sparks',1,(255,214,130,255),color_end=(220,30,0,255),size=(.008,.018),life=(16,34),distance=(.02,.12),rise=-.0011,radius=(0,.04)),6)|dict(inherit=TRAIL),
 ],attach='projectile',flight=.6,delivery=dict(kind='projectile'),light=(1,.5,.2),design='A few sparks that drop off the metal.')
