"""CAD DXFs (make_cutfiles.py with STINGER_BLANKS=1) -> SendCutSend-safe DXFs, drill table for the holes the laser should not cut, xTool acrylic spotting
jigs for those, acrylic drawers.
usage: make_package.py <cut dir> <out dir>
A hole stays in the DXF when it is at least SendCutSend's recommended minimum for that sheet (its plain minimum where no recommended one is listed) and
its edge keeps their hole-to-edge distance. Until 27 Dec 2026 the rule was hole >= sheet thickness, from their general guidance, which sent 88 holes to
hand drilling."""
import ezdxf, glob, re, os, csv, math, json, shutil
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import polygonize, unary_union
IN=25.4
SRC,OUT=os.sys.argv[1],os.sys.argv[2]
for d in ('scs','jigs','laser'): os.makedirs(f'{OUT}/{d}',exist_ok=True)
def outline(m):
    # 3 decimals: at 2 the ends of a short line and its neighbouring arc can round apart, the outline does not close and the largest inner loop is taken for it
    segs=[]
    for e in m:
        k=e.dxftype()
        if k=='LINE': segs.append(LineString([(round(e.dxf.start.x,3),round(e.dxf.start.y,3)),(round(e.dxf.end.x,3),round(e.dxf.end.y,3))]))
        elif k=='ARC':
            c=e.dxf.center;r=e.dxf.radius;a0=math.radians(e.dxf.start_angle);a1=math.radians(e.dxf.end_angle)
            if a1<a0:a1+=2*math.pi
            n=max(8,int((a1-a0)*r/0.4));pts=[(round(c.x+r*math.cos(a0+(a1-a0)*i/n),3),round(c.y+r*math.sin(a0+(a1-a0)*i/n),3)) for i in range(n+1)]
            segs.append(LineString(pts))
    ps=list(polygonize(unary_union(segs)))
    return max(ps,key=lambda p:p.area) if ps else None
# (sheet in): (smallest hole, hole to edge), inches; laser cutting specs per sku from https://app.sendcutsend.com/materials?sku=<sku>&include_datasheet=true
# (the data behind their material pages), read 2026-12-27
AL={.080:(.032,.024),.250:(.088,.075),.313:(.090,.094),.500:(.170,.150)}          # 6061 and 5052, the larger of the two
STEEL={.250:(.100,.075)}                                                        # CRO4130-250: no recommended hole listed, plain minimum
SST={.060:(.024,.020)}                                                          # SST-060
def limits(name,inch):
    return (STEEL if name.startswith(('geneva','back_tongue')) else SST if name.startswith('guide_face') else AL)[inch]
def cuts(m):
    """every cut edge as a line, circles included"""
    out=[]
    for e in m:
        k=e.dxftype()
        if k=='LINE': out.append((e,LineString([(e.dxf.start.x,e.dxf.start.y),(e.dxf.end.x,e.dxf.end.y)])))
        elif k in('ARC','CIRCLE'):
            c,r=e.dxf.center,e.dxf.radius;a0,a1=(0,2*math.pi) if k=='CIRCLE' else (math.radians(e.dxf.start_angle),math.radians(e.dxf.end_angle))
            if a1<=a0:a1+=2*math.pi
            out.append((e,LineString([(c.x+r*math.cos(a0+(a1-a0)*i/96),c.y+r*math.sin(a0+(a1-a0)*i/96)) for i in range(97)])))
        else: raise SystemExit(f'unhandled {k}')
    return out
rows=[];summary=[]
for f in sorted(glob.glob(f'{SRC}/*.dxf')):
    name=os.path.basename(f);inch=float(re.search(r'_(\d\.\d+)in',name).group(1));t=inch*IN;dmin,emin=(v*IN for v in limits(name,inch))
    doc=ezdxf.readfile(f);m=doc.modelspace()
    small=[]
    if any(e.dxftype()=='LINE' for e in m):          # a circle-only part has no small holes
        lines=cuts(m)
        for e in m:
            if e.dxftype()!='CIRCLE': continue
            p=Point(e.dxf.center.x,e.dxf.center.y);d=min(l.distance(p) for q,l in lines if q is not e)-e.dxf.radius
            if 2*e.dxf.radius<dmin-0.01 or d<emin: small.append((p.x,p.y,e.dxf.radius,e))
    ol=outline(m)
    minx,miny=(ol.bounds[0],ol.bounds[1]) if ol else (0,0)
    keep_holes=sum(1 for e in m if e.dxftype()=='CIRCLE')-len(small)
    for cx,cy,r,e in small:
        rows.append([name[:-4],round(cx-minx,2),round(cy-miny,2),round(2*r,2),round(t,2)])
    for *_,e in small: m.delete_entity(e)
    doc.header['$INSUNITS']=4
    doc.saveas(f'{OUT}/scs/{name}')
    summary.append((name,round(t,2),len(small),keep_holes))
    if small and ol is not None:
        W,H=ol.bounds[2]-ol.bounds[0],ol.bounds[3]-ol.bounds[1]
        pieces=[ol]
        if not (min(W,H)<=440 and max(W,H)<=895):   # split across the short side so each half fits 915 x 458
            mid=(ol.bounds[1]+ol.bounds[3])/2 if W<H else None
            if W<H: pieces=[ol.intersection(box(-1e4,-1e4,1e4,mid)),ol.intersection(box(-1e4,mid,1e4,1e4))]
        for pi,pc in enumerate(pieces):
            if pc.is_empty:continue
            x0,y0,x1,y1=pc.bounds;w,h=x1-x0,y1-y0
            def pt(x,y):return f'{x-x0:.2f},{y1-y:.2f}'
            path=''.join(('M' if i==0 else 'L')+pt(*c)+' ' for i,c in enumerate(pc.exterior.coords))+'Z'
            circles=''.join(f'<circle cx="{cx-x0:.2f}" cy="{y1-cy:.2f}" r="{max(r,0.75):.2f}" fill="none" stroke="#f00" stroke-width="0.1"/>' for cx,cy,r,_ in small if pc.contains(Point(cx,cy)))
            sfx=f'_half{pi+1}' if len(pieces)>1 else ''
            svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.2f}mm" height="{h:.2f}mm" viewBox="0 0 {w:.2f} {h:.2f}"><path d="{path}" fill="none" stroke="#f00" stroke-width="0.1"/>{circles}</svg>'
            open(f'{OUT}/jigs/{name[:-4]}{sfx}_jig.svg','w').write(svg)
csv.writer(open(f'{OUT}/drill_table.csv','w')).writerows([['part','x_mm_from_plate_lower_left','y_mm_from_plate_lower_left','drill_dia_mm','plate_t_mm']]+rows)
for s in summary: print(*s)
print(len(rows),'holes moved to drilling')
