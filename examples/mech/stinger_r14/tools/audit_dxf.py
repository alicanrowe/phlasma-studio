"""Audit cut DXFs for outsourced laser/waterjet: closed profile, holes vs thickness, edge distance, bbox."""
import ezdxf, glob, math, re, sys, json
from shapely.geometry import LineString, Polygon, Point
from shapely.ops import polygonize, unary_union
IN=25.4
def audit(f):
    t=float(re.search(r'_(\d\.\d+)in',f).group(1))*IN
    m=ezdxf.readfile(f).modelspace()
    segs=[];holes=[]
    for e in m:
        k=e.dxftype()
        if k=='LINE': segs.append(LineString([(e.dxf.start.x,e.dxf.start.y),(e.dxf.end.x,e.dxf.end.y)]))
        elif k=='ARC':
            c=e.dxf.center;r=e.dxf.radius;a0=math.radians(e.dxf.start_angle);a1=math.radians(e.dxf.end_angle)
            if a1<a0:a1+=2*math.pi
            n=max(8,int((a1-a0)*r/0.5));segs.append(LineString([(c.x+r*math.cos(a0+(a1-a0)*i/n),c.y+r*math.sin(a0+(a1-a0)*i/n)) for i in range(n+1)]))
        elif k=='CIRCLE': holes.append((e.dxf.center.x,e.dxf.center.y,e.dxf.radius))
    snap=lambda p:(round(p[0],2),round(p[1],2))
    segs=[LineString([snap(c) for c in s.coords]) for s in segs]
    polys=list(polygonize(unary_union(segs))) if segs else []
    out={'file':f,'t_mm':round(t,2),'issues':[]}
    if segs:
        outer=max(polys,key=lambda p:p.area) if polys else None
        if not outer: out['issues'].append('outline not closed'); return out
        # inner polygons from lines (slots/notches inside outer)
        inner=[p for p in polys if p is not outer]
        out['outline']=[round(outer.bounds[2]-outer.bounds[0],1),round(outer.bounds[3]-outer.bounds[1],1)]
        out['line_cutouts']=len(inner)
        # dangling ends
        pts={}
        for s in segs:
            for p in (s.coords[0],s.coords[-1]):
                k=(round(p[0],2),round(p[1],2));pts[k]=pts.get(k,0)+1
        dang=[k for k,v in pts.items() if v%2]
        if dang: out['issues'].append(f'{len(dang)} open ends')
        env=outer
    else:
        xs=[h[0]-h[2] for h in holes]+[h[0]+h[2] for h in holes]
        # circle-only part: biggest circle is outline
        big=max(holes,key=lambda h:h[2]); holes.remove(big)
        env=Point(big[0],big[1]).buffer(big[2],64); out['outline']=[round(2*big[2],1)]*2
    bound=env.exterior
    for (x,y,r) in holes:
        d=2*r
        edge=bound.distance(Point(x,y))-r
        if d<t-1e-6: out['issues'].append(f'hole {d:.2f} < thickness {t:.2f} at ({x:.0f},{y:.0f})')
        if edge<t*0.8 and edge<t-1e-6: out['issues'].append(f'hole {d:.1f} edge web {edge:.2f} < t at ({x:.0f},{y:.0f})')
        if not env.contains(Point(x,y)): out['issues'].append(f'hole outside outline ({x:.0f},{y:.0f})')
    out['holes']=len(holes)
    return out
if __name__=='__main__':
    res=[audit(f) for f in sorted(glob.glob(sys.argv[1]+'/*.dxf'))]
    for r in res: print(r['file'].split('/')[-1],r.get('outline'),'holes',r.get('holes'),r['issues'] or 'OK')
    json.dump(res,open(sys.argv[2],'w'),indent=1)
