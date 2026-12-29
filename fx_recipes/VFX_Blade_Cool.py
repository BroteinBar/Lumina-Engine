# SPDX-License-Identifier: MPL-2.0
"""VFX_Blade_Cool: a thread of smoke off steel that was searing a moment ago."""
from vfxkit.primitives import *

def recipe():
 return effect('Blade_Cool','Blade Cool','projectile','fire',1.7,[
  sustain(glow('Thread of smoke',(206,198,196,34),.075,life=44),1)|dict(inherit=TRAIL,blend='Blend',velocity=[[-.0006,.0006],[.003,.0045],0]),
 ],attach='projectile',flight=.7,delivery=dict(kind='projectile'),design='A thin grey thread that climbs straight up and fades.')
