import sys
OUT=sys.argv[1];T=3.175;W,L,Hh=180.0,300.0,46.0;side_h=Hh-T;g=3.0
def rect(x,y,w,h,col='#f00'):return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="none" stroke="{col}" stroke-width="0.1"/>'
def svg(items,w=305,h=610):return f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}mm" height="{h}mm" viewBox="0 0 {w} {h}">'+''.join(items)+'</svg>'
s1=[rect(g,g,W,L),rect(g,2*g+L,W,L)]
x=2*g+W
for c in range(2):
    for r in range(2): s1.append(rect(x+c*(side_h+g),g+r*(L+g),side_h,L))
open(f'{OUT}/drawers_sheet1_305x610.svg','w').write(svg(s1))
ew=W-2*T
s2=[rect(g,g+r*(side_h+g),ew,side_h) for r in range(4)]
open(f'{OUT}/drawers_sheet2_305x610.svg','w').write(svg(s2,305,200))
print(x+2*(side_h+g))
