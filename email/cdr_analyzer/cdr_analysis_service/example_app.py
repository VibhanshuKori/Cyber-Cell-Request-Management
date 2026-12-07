"""
Example / test app for cdr_analysis_service  (Flask + Waitress)
Developed by : Vibhanshu Kori, Mobile : +919407146888

    python example_app.py            -> open http://127.0.0.1:8085/
In your own Police CDR Request Management App copy only the init_analysis(...) part
and put your own login / Division / Police Station checks in can_access / can_submit.
"""
import os
import sys

from flask import Flask, render_template_string

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cdr_analysis_service import init_analysis          # noqa: E402

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 ** 3         # 2 GB upload limit

init_analysis(app,
              base_dir=os.environ.get("CDR_ANALYSIS_DATA", r"D:\CDR_Analysis_Data"),
              celldb=r"D:\CDR Pro - December 2026\CDR Pro - December 2026\Cell ID Database",
              max_workers=1,
              get_user=lambda: "test-user",
              can_access=lambda job: True,               # <-- replace with your Division / PS rule
              can_submit=lambda request_id: True)        # <-- replace with your permission rule

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>CDR Analysis</title>
<style>body{font-family:Arial;margin:24px;max-width:900px}label{display:block;margin-top:8px}
input[type=text]{width:320px}#st{margin-top:14px;padding:10px;background:#f2f2f2}
progress{width:100%;height:18px}a{margin-right:12px}footer{margin-top:30px;color:#555;font-size:12px}</style></head>
<body><h2>CDR / IPDR Analysis</h2>
<form id="f"><label>Request ID <input type="text" name="request_id" value="REQ-1"></label>
<label>Case Number <input type="text" name="case"></label><label>Police Station <input type="text" name="ps"></label>
<label>District <input type="text" name="district"></label><label>Suspect / Mobile <input type="text" name="suspect"></label>
<label>Files (CSV / Excel / ZIP) <input type="file" name="files" multiple></label>
<label>ZIP password(s), one per line<br><textarea name="zip_password" rows="2" cols="40"></textarea></label>
<label><input type="checkbox" name="individual" value="1" checked> Individual workbooks too</label>
<button>Start analysis</button></form>
<div id="st"></div>
<script>
const st=document.getElementById('st');
document.getElementById('f').onsubmit=async e=>{e.preventDefault();
 const fd=new FormData(e.target); if(!fd.get('individual')) fd.set('individual','0');
 const r=await fetch('analysis/jobs',{method:'POST',body:fd}); const j=await r.json();
 if(!r.ok){st.textContent=j.error||'Error';return;} poll(j.job_id);};
async function poll(id){const j=await (await fetch('analysis/jobs/'+id)).json();
 st.innerHTML='<b>'+j.status+'</b> - '+(j.stage||'')+'<br><progress max=100 value='+j.progress+'></progress>';
 if(j.status=='queued'||j.status=='running'){setTimeout(()=>poll(id),2000);return;}
 if(j.status=='completed'){const s=await (await fetch('analysis/jobs/'+id+'/summary')).json();
  let h='<p>Targets: '+s.targets.join(', ')+'<br>Period: '+s.period+'<br>VoIP candidates: '+JSON.stringify(s.voip_candidates)+
   '<br>Inter-calling pairs: '+s.inter_calling_pairs+' | Conference calls: '+s.conference_calls+
   '<br>IP allotments: '+s.ip_allotments+' | A-B relations (via destination IP): '+JSON.stringify(s.a_b_relations)+'</p>';
  if(s.top.ip_allotment.length){h+='<b>IP allotted to</b><br>';for(const r of s.top.ip_allotment) h+=r['Queried IP']+' &rarr; '+r['Allotted To']+' ('+r['Connection Type']+')<br>';}
  if(s.top.a_b_relationships.length){h+='<b>A &harr; B</b><br>';for(const r of s.top.a_b_relationships) h+=r['A Number']+' &harr; '+r['B Number (IP allotted to)']+' : '+r['Best Classification']+' '+r['Max Confidence %']+'%<br>';}
  for(const w of [j.workbook].concat(j.individual_workbooks)) h+='<a href="analysis/jobs/'+id+'/download/'+encodeURIComponent(w)+'">'+w+'</a><br>';
  st.innerHTML+=h;} else st.innerHTML+='<p>'+(j.error||'')+'</p>';}
</script>
<footer>Developed by : Vibhanshu Kori, Mobile : +919407146888</footer></body></html>"""


@app.route("/")
def home():
    return render_template_string(PAGE)


if __name__ == "__main__":
    from waitress import serve
    print("CDR Analysis service on http://127.0.0.1:8085/")
    serve(app, host="127.0.0.1", port=8085, threads=8)
