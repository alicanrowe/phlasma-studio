# own 2D plane-stress check of the lug (not PHLASMA): uniform x pull on half bore v. cosine pin pressure
import numpy as np, trimesh, sys
from skfem import *
from skfem.models.elasticity import linear_elasticity
from skfem.helpers import *
def mesh(n):
    # mapped O-grid around the hole, square 40x40, plus strip to x=-120
    th=np.linspace(0,2*np.pi,8*n+1); g=(np.linspace(0,1,3*n+1))**1.8
    P=np.zeros((2,len(th),len(g)))
    for i,t in enumerate(th):
        c,s=np.cos(t),np.sin(t); R=20/max(abs(c),abs(s)); q=(R*c*(1 if c<0 or abs(c)<abs(s) else 1),R*s)
        r=8+(R-8)*g; P[0,i]=r*c; P[1,i]=r*s
    idx=lambda i,j:(i%(8*n))*len(g)+j
    p=P[:,:-1].reshape(2,-1); t=[[idx(i,j),idx(i,j+1),idx(i+1,j+1),idx(i+1,j)] for i in range(8*n) for j in range(len(g)-1)]
    m=MeshQuad(p,np.array(t).T)
    ys=np.unique(np.round(p[1,np.abs(p[0]+20)<1e-9],9)); l=MeshQuad.init_tensor(np.linspace(-120,-20,10*n+1),ys)
    ys2=np.unique(np.round(p[1,np.abs(p[0]-20)<1e-9],9)); r=MeshQuad.init_tensor(np.linspace(20,45,3*n+1),ys2)
    return (m.to_meshtri()+l.to_meshtri()+r.to_meshtri()).remove_duplicate_nodes()
E,nu,t,F=210000,.3,10,11951.
lam=E*nu/(1-nu**2); mu=E/2/(1+nu)
for n in (4,8,16):
    m=mesh(n); e=ElementVector(ElementTriP2()); mp=None; b=Basis(m,e,mp,intorder=5)
    K=linear_elasticity(lam,mu).assemble(b)*t
    bore=m.facets_satisfying(lambda x:(x[0]**2+x[1]**2<8.001**2)&(x[0]>0),boundaries_only=True); fb=FacetBasis(m,e,mp,facets=bore,intorder=6)
    for name in('uniform','cosine'):
        @LinearForm
        def L(v,w):
            X,Y=w.x; r=np.hypot(X,Y)
            if name=='uniform': return F/(np.pi*8)*v[0]
            p=2*F/(np.pi*8)*X/r; return p*(X*v[0]+Y*v[1])/r
        f=L.assemble(fb); D=b.get_dofs(lambda x:np.abs(x[0]+120)<1e-6); u=solve(*condense(K,f,D=D))
        q=b.interpolate(u); G=q.grad; ex,ey,gx=G[0,0],G[1,1],G[0,1]+G[1,0]; c=E/(1-nu**2); sx=c*(ex+nu*ey); sy=c*(ey+nu*ex); s=mu*gx
        v=np.sqrt(sx**2-sx*sy+sy**2+3*s**2); i=np.unravel_index(v.argmax(),v.shape); X=b.global_coordinates().value
        print(n,name,'F=%.0f'%f.sum().real,'peak vM %.1f'%v.max(),'at',X[0][i].round(2),X[1][i].round(2),'factor %.2f'%(355/v.max()))
