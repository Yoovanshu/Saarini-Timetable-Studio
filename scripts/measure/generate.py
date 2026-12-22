"""Generate a timetable through the HTTP API of a running server: generate.py BASE_URL TERM_ID quick|standard|thorough NAME.
Prints one JSON line with the job result and the new version id. Use a COPY of the data, never the office's real folder in a test."""
import json,sys,time,urllib.request
base,term,budget,name=sys.argv[1],int(sys.argv[2]),sys.argv[3],sys.argv[4]
def call(path,body=None,method=None):
    req=urllib.request.Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={"Content-Type":"application/json"},method=method or ("POST" if body is not None else "GET"))
    return json.load(urllib.request.urlopen(req,timeout=300))
v=call(f"/api/terms/{term}/versions",{"name":name})
job=call("/api/solver/jobs",{"version_id":v["id"],"mode":"fresh","budget":budget,"target":"new"})
jid=job["id"];t0=time.time()
while True:
    j=call(f"/api/solver/jobs/{jid}")
    if j["status"] not in("queued","running","pending"): break
    time.sleep(5)
print(json.dumps({"term":term,"job":jid,"status":j["status"],"version_id":j["version_id"],"secs":round(time.time()-t0),"summary":j["summary"],"error":j["error"]}))
