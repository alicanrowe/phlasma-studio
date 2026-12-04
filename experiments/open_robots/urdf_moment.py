"""Worst-posture static torque of a serial arm from its published URDF (masses + joint origins), read as DATA.
usage: python -I urdf_moment.py file.urdf JOINT_NAME [tcp_link]  ->  max over the joint grid of
  self_nm  : gravity torque about JOINT from every link beyond it (no payload)
  d_pay    : horizontal distance from the joint axis to the tcp in that posture (payload torque = payload*g*d_pay)
Scans the joints at/after the judged joint over their limits and keeps the posture where self + 1 kg at the tcp is largest
(= the arm stretched out). Nothing is copied from the URDF into this repo, only the two numbers."""
import sys, itertools, numpy as np, xml.etree.ElementTree as ET
G = 9.81

def rot(rpy):
    r, p, y = rpy
    Rx = np.array([[1,0,0],[0,np.cos(r),-np.sin(r)],[0,np.sin(r),np.cos(r)]]); Ry = np.array([[np.cos(p),0,np.sin(p)],[0,1,0],[-np.sin(p),0,np.cos(p)]])
    Rz = np.array([[np.cos(y),-np.sin(y),0],[np.sin(y),np.cos(y),0],[0,0,1]]); return Rz @ Ry @ Rx

def axis_rot(a, q):
    a = np.array(a, float); a /= np.linalg.norm(a); K = np.array([[0,-a[2],a[1]],[a[2],0,-a[0]],[-a[1],a[0],0]])
    return np.eye(3) + np.sin(q) * K + (1 - np.cos(q)) * K @ K

def load(path):
    t = ET.parse(path).getroot(); links = {}
    for l in t.findall("link"):
        i = l.find("inertial")
        if i is not None:
            o = i.find("origin"); links[l.get("name")] = (float(i.find("mass").get("value")), np.array([float(v) for v in o.get("xyz").split()]) if o is not None else np.zeros(3))
    J = {}
    for j in t.findall("joint"):
        o = j.find("origin"); ax = j.find("axis"); lim = j.find("limit")
        J[j.get("name")] = dict(parent=j.find("parent").get("link"), child=j.find("child").get("link"), xyz=np.array([float(v) for v in o.get("xyz").split()]) if o is not None else np.zeros(3),
            rpy=np.array([float(v) for v in o.get("rpy").split()]) if (o is not None and o.get("rpy")) else np.zeros(3), axis=[float(v) for v in ax.get("xyz").split()] if ax is not None else [0,0,1],
            type=j.get("type"), lo=float(lim.get("lower")) if lim is not None and lim.get("lower") else -np.pi, hi=float(lim.get("upper")) if lim is not None and lim.get("upper") else np.pi)
    return links, J

def fk(links, J, q):
    T = {}; root = [l for l in {j["parent"] for j in J.values()} if l not in {j["child"] for j in J.values()}][0]; T[root] = (np.eye(3), np.zeros(3)); jaxes = {}
    todo = list(J.items())
    while todo:
        rest = []
        for n, j in todo:
            if j["parent"] not in T: rest.append((n, j)); continue
            R, p = T[j["parent"]]; R0 = R @ rot(j["rpy"]); pj = p + R @ j["xyz"]
            Rq = R0 @ axis_rot(j["axis"], q.get(n, 0.0)) if j["type"] in ("revolute", "continuous") else R0
            T[j["child"]] = (Rq, pj); jaxes[n] = (pj, R0 @ np.array(j["axis"]) / (np.linalg.norm(j["axis"]) or 1.0))
        todo = rest
    return T, jaxes

def worst(path, joint, tcp):
    links, J = load(path)
    order, front = [joint], [J[joint]["child"]]                      # the joint, then every joint further out (breadth first)
    while front:
        nxt = []
        for n, j in J.items():
            if j["parent"] in front: order.append(n); nxt.append(j["child"])
        front = nxt
    names = order
    free = [n for n in names if J[n]["type"] == "revolute" and "gripper" not in n][:3]
    best = None
    for qs in itertools.product(*[np.linspace(J[n]["lo"], J[n]["hi"], 13) for n in free]):
        q = dict(zip(free, qs)); T, ax = fk(links, J, q); p0, a0 = ax[joint]
        sub = {J[n]["child"] for n in names}; mom = 0.0
        for l, (m, c) in links.items():
            if l in sub:
                R, p = T[l]; r = p + R @ c - p0; mom += np.dot(a0, np.cross(r, [0, 0, -G * m]))
        rt = T[tcp][1] - p0; pay = np.dot(a0, np.cross(rt, [0, 0, -G]))      # per kg
        score = abs(mom + pay)
        if best is None or score > best[0]: best = (score, abs(mom), abs(pay), q)
    return best

if __name__ == "__main__":
    s, self_nm, d, q = worst(sys.argv[1], sys.argv[2], sys.argv[3])
    print(f"self_nm={self_nm:.3f}  payload_nm_per_kg={d:.3f} (d_pay={d/G:.3f} m)  q={ {k: round(float(v),2) for k,v in q.items()} }")
