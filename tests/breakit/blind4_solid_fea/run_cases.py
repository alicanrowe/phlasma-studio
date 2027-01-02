import json,os,subprocess,sys,time,glob
H=os.path.dirname(os.path.abspath(__file__))
def deep(o,k,acc):
    if isinstance(o,dict):
        for a,b in o.items():
            if a==k and b: acc.append(b)
            deep(b,k,acc)
    elif isinstance(o,list):
        for b in o: deep(b,k,acc)
    return acc
def run(id,job):
    out=f'{H}/out/{id}'; os.makedirs(out,exist_ok=True); jp=f'{H}/jobs/{id}.json'; os.makedirs(f'{H}/jobs',exist_ok=True); json.dump(job,open(jp,'w'),indent=1)
    env=dict(os.environ,PYTHONPATH=H,OMP_NUM_THREADS='1',NUMBA_NUM_THREADS='1'); t=time.time()
    try: p=subprocess.run([sys.executable,'-m','phlasma','--out',out,'cad','solid_fea',jp],cwd=H,env=env,capture_output=True,text=True,timeout=1800); rc,txt=p.returncode,p.stdout+p.stderr
    except subprocess.TimeoutExpired as e: rc,txt='timeout',str(e.stdout)[-3000:]
    r=dict(id=id,rc=rc,seconds=round(time.time()-t,1)); R=json.load(open(out+'/run.json')) if os.path.exists(out+'/run.json') else {}
    S=json.load(open(out+'/solid_fea.json')) if os.path.exists(out+'/solid_fea.json') else {}
    r['status']=R.get('status'); r['not_checked']=deep(R,'not_checked',[])+[x for x in deep(S,'not_checked',[])]
    ch=R.get('checks') or {}; r['reported']=(ch.get('factor_of_safety') or {}).get('value',(R.get('metrics') or {}).get('factor_of_safety_yield')); r['buckling']=(ch.get('buckling') or {}).get('value')
    r['failed']={k:v.get('text') for k,v in ch.items() if isinstance(v,dict) and not v.get('pass')}; r['fos_text']=(ch.get('factor_of_safety') or {}).get('text')
    r['max_vm']=S.get('max_von_mises_mpa'); r['crash']=('Traceback' in txt) or r['status'] is None or rc=='timeout'
    r['log']=txt[-1500:]; r['error']=R.get('error') or R.get('msg'); r['pass']=r['status']=='ok' and not r['not_checked']; r['ok_with_not_checked']=r['status']=='ok' and bool(r['not_checked'])
    return r
if __name__=='__main__':
    if sys.argv[1:]==['smoke']:
        for j in('ok','bad'): print(json.dumps(run('smoke_'+j,json.load(open(f'{H}/smoke/{j}.json'))),indent=1))
        sys.exit()
    import cases
    P=H+'/results.json'; res=json.load(open(P)) if os.path.exists(P) else []; done={r['id'] for r in res}
    for c in cases.CASES:
        if c['id'] in done: continue
        cases.write_geometry(c); r=run(c['id'],c['job']); r={**{k:c[k] for k in('id','family','kind','truth','factor','source','fmt')},**r}; res.append(r); json.dump(res,open(P,'w'),indent=1)
        print(r['id'],r['factor'],r['reported'] and round(r['reported'],2),r['buckling'] and round(r['buckling'],2),r['status'],'NC' if r['not_checked'] else '',r['seconds'],'CRASH' if r['crash'] else '',list(r['failed']),flush=True)
    print('ALLDONE')
