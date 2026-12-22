"""Measure a generated timetable against the office's rules. usage: metrics.py db_path version_id"""
import json,sqlite3,sys,collections
db,vid=sys.argv[1],int(sys.argv[2])
c=sqlite3.connect(f"file:{db}?mode=ro",uri=True)
q=lambda s,*a:c.execute(s,a).fetchall()
term=q("select term_id from versions where id=?",vid)[0][0]
coh={r[0]:r[1] for r in q("select id,display_name from cohorts where term_id=?",term)}
halls={r[0]:r[1] for r in q("select id,name from halls")}
tch={r[0]:r[1] for r in q("select id,full_name from teachers")}
rows=q("""select s.id,s.duration_periods,s.teacher_ids,b.id,b.audience,o.audience,comp.id,comp.kind,s."index",p.day,p.start_period,p.hall_id,b.name,co.code
 from sessions s join batches b on b.id=s.batch_id join components comp on comp.id=b.component_id join offerings o on o.id=comp.offering_id join courses co on co.id=o.course_id
 left join placements p on p.session_id=s.id and p.version_id=? where s.term_id=?""",vid,term)
def cohorts_of(a1,a2):
    a=json.loads(a1) if a1 else None
    if not a or not a.get("any"): a=json.loads(a2) if a2 else {"any":[]}
    return tuple(sorted({t["cohort"] for t in a.get("any",[]) if t.get("cohort") is not None}))
S=[]
for r in rows:
    S.append(dict(id=r[0],dur=r[1],teachers=json.loads(r[2]),batch=r[3],cohorts=cohorts_of(r[4],r[5]),comp=r[6],kind=r[7],idx=r[8],day=r[9],start=r[10],hall=r[11],bname=r[12],code=r[13]))
placed=[s for s in S if s["day"] is not None]
out={"term":term,"version":vid,"sessions":len(S),"placed":len(placed)}
# MBA classes
mba={}
for cid,name in coh.items():
    if not name.startswith("MBA"): continue
    mine=[s for s in placed if s["cohorts"]==(cid,)]
    hs={s["hall"] for s in mine if s["hall"]}
    load=[0]*5; late=0
    for s in mine:
        for k in range(s["dur"]):
            load[s["day"]]+=1
            if s["start"]+k>8: late+=1
    mba[name]={"halls":len(hs),"late_periods":late,"day_loads":load,"lonely_days(1-2)":sum(1 for x in load if 0<x<3),"empty_days":sum(1 for x in load if x==0),"max_day":max(load)}
out["mba"]=mba
# teachers
occ=collections.defaultdict(set)
for s in placed:
    for t in s["teachers"]:
        for k in range(s["dur"]): occ[(t,s["day"])].add(s["start"]+k)
runs=collections.Counter(); over2=over4=0; heavy5=0; maxday=0; tdays=0
for (t,d),ps in occ.items():
    ps=sorted(ps); cur=[ps[0]]; blocks=[]
    for p in ps[1:]:
        if p==cur[-1]+1 and cur[-1]!=4: cur.append(p)
        else: blocks.append(cur); cur=[p]
    blocks.append(cur)
    for b in blocks:
        runs[len(b)]+=1; over2+=len(b)>2; over4+=len(b)>4
    tdays+=1; heavy5+=len(ps)>5; maxday=max(maxday,len(ps))
out["teachers"]={"run_lengths":dict(sorted(runs.items())),"runs_over_2":over2,"runs_over_4":over4,"teacher_days":tdays,"teacher_days_over_5":heavy5,"max_day_load":maxday}
# practical chains
grp=collections.defaultdict(list)
for s in placed:
    if s["kind"]=="practical": grp[(s["comp"],s["idx"])].append(s)
pairs=adj=same=0
for ss in grp.values():
    ss.sort(key=lambda s:s["batch"])
    for a,b in zip(ss,ss[1:]):
        pairs+=1; same+= a["day"]==b["day"]; adj+= a["day"]==b["day"] and abs(a["start"]-b["start"])==a["dur"]
out["practical_pairs"]={"pairs":pairs,"same_day":same,"back_to_back":adj}
# halls: total sessions in a hall vs capacity not computed here
# wishes
av={r[0]:json.loads(r[1]) for r in q("select owner_id,grid from availability where owner_type='teacher'")}
tot=ok=0
for (t,d),ps in occ.items():
    g=av.get(t)
    if not g: continue
    cells=g if isinstance(g,dict) else {}
    for p in ps:
        tot+=1
        row=(g.get(str(d)) if isinstance(g,dict) else None)
        st=row.get(str(p)) if isinstance(row,dict) else (row[p-1] if isinstance(row,list) and len(row)>=p else None)
        ok+= st=="preferred"
out["wishes"]={"teacher_periods_with_wishes":tot,"in_preferred_cells":ok}
print(json.dumps(out))
