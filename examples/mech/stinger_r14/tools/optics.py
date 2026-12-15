import math, json
lam=0.00055 # mm
def row(name, pix_um, nx, f, WD, N):
    m=f/(WD-f); obj=pix_um/m; fov=nx*obj/1000
    coc=max(2*pix_um/1000, 0)                          # blur allowed on the sensor: 2 pixels (mm)
    dof=2*N*coc*(1+m)/m**2
    airy=2.44*lam*N*(1+m)/m*1000                       # Airy disc diameter projected to the object, um
    return dict(setup=name, mag=round(m,3), um_per_px=round(obj,1), fov_mm=round(fov,1), dof_mm=round(dof,2), airy_um=round(airy,1), smallest_feature_um=round(max(2*obj,airy),0))
C=[("Pi Camera 3 now: f=4.74, f/1.8, 155 mm",1.4,4608,4.74,155,1.8),
   ("IMX477 HQ + 16 mm lens, f/2, 155 mm",1.55,4056,16,155,2.0),
   ("IMX477 HQ + 16 mm lens, f/2.8, 155 mm",1.55,4056,16,155,2.8),
   ("IMX477 HQ + 25 mm lens, f/2.8, 155 mm",1.55,4056,25,155,2.8),
   ("IMX477 HQ + 35 mm lens, f/4, 155 mm",1.55,4056,35,155,4.0),
   ("IMX477 HQ + 35 mm lens, f/4, 120 mm",1.55,4056,35,120,4.0)]
R=[row(*c) for c in C]
for r in R: print(r)
json.dump(R,open('/tmp/w/optics.json','w'),indent=1)
