import json,sys
"""Compare two sets of metrics files: compare.py FOLDER LABEL_A LABEL_B (files FOLDER/metrics_<label>_odd.json and _even.json)."""
S=sys.argv[1]
a,b=sys.argv[2],sys.argv[3]
for t in ("odd","even"):
    A=json.load(open(f"{S}/metrics_{a}_{t}.json")); B=json.load(open(f"{S}/metrics_{b}_{t}.json"))
    print(f"== {t} term   placed {A['placed']}/{A['sessions']} -> {B['placed']}/{B['sessions']}")
    for n in A["mba"]:
        x,y=A["mba"][n],B["mba"][n]
        print(f"  {n[-33:]:33} halls {x['halls']:2}->{y['halls']:2}  late {x['late_periods']:2}->{y['late_periods']:2}  loads {y['day_loads']}  lonely {x['lonely_days(1-2)']}->{y['lonely_days(1-2)']} empty {x['empty_days']}->{y['empty_days']}")
    for k in ("runs_over_2","runs_over_4","teacher_days_over_5","max_day_load"):
        print(f"  teachers {k}: {A['teachers'][k]} -> {B['teachers'][k]}")
    print("  run lengths",A["teachers"]["run_lengths"],"->",B["teachers"]["run_lengths"])
    print("  practical pairs same day / back-to-back:",A["practical_pairs"],"->",B["practical_pairs"])
    print("  wishes:",B["wishes"])
