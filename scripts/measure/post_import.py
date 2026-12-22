"""Preview or commit a CSV import through the HTTP API: post_import.py BASE_URL ENTITY FILE.csv MODE TERM_ID|- preview|commit."""
import csv,json,sys,urllib.request
base,entity,path,mode,term,action=sys.argv[1:7]
rows=list(csv.reader(open(path)))
body=dict(headers=rows[0],rows=rows[1:],mode=mode,filename=path.split("/")[-1],skip_errors=(action=="commit"))
if term!="-": body["term_id"]=int(term)
req=urllib.request.Request(f"{base}/api/imports/{entity}/{action}",data=json.dumps(body).encode(),headers={"Content-Type":"application/json"})
try:
    r=json.load(urllib.request.urlopen(req,timeout=120))
except urllib.error.HTTPError as e:
    print("HTTP",e.code,e.read().decode()[:600]); sys.exit(1)
if action=="preview":
    print("summary",r["summary"],"missing",r["missing_columns"],"unknown",[(u["column"],u["value"]) for u in r["unknown"]][:10])
    for x in r["rows"]:
        if x["errors"] or x["warnings"]: print(" row",x["index"],rows[1+x["index"]-1][:1] if False else "",x["status"],x["errors"],x["warnings"][:2])
else: print(r)
