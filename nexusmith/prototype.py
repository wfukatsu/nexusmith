"""Export a private, editable scenario explorer and version-bound caption track."""

from html import escape
from pathlib import Path

from .brief import RATIO_UNITS, digest, encoded, require
from .changes import result
from .organization import access
from .protection import check_output, write_output
from .scene import scene
from .service import verify
from .workspace import Workspace, read_local


def configure(commands):
    p = commands.add_parser(
        "prototype", help="Export or check the local scenario explorer for a media draft"
    )
    p.add_argument("workspace", type=Path)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--out", type=Path)
    group.add_argument("--check", type=Path)
    p.set_defaults(handler=prototype)


def timestamp(frame, fps):
    seconds, millis = divmod(round(1000 * frame / fps), 1000)
    mins, seconds = divmod(seconds, 60)
    return f"{mins // 60:02d}:{mins % 60:02d}:{seconds:02d}.{millis:03d}"


def explorer(state):
    spec = state["brief"]
    report = result(state)
    rows = report["rows"]
    view = scene(spec, report)
    refs = [rows[key]["ref"] for key in spec["metrics"]]
    caption = " · ".join(escape(m["label"] + " " + m["text"]) for m in view["metrics"])
    cues = ["WEBVTT", ""]
    pos = 0
    shots = []
    for i, shot in enumerate(view["shots"], 1):
        start = timestamp(pos, view["fps"])
        pos += shot["frames"]
        end = timestamp(pos, view["fps"])
        cues.extend([str(i), start + " --> " + end, caption, ""])
        shots.append({"cue": i, "start": start, "end": end, "refs": refs})
    track = "\n".join(cues) + "\n"
    data = {
        "title": spec["title"],
        "flow": spec["flow"],
        "metrics": spec["metrics"],
        "rows": rows,
        "order": list(rows),
        "ratios": sorted(RATIO_UNITS),
        "captions": track,
        "revision": state["content_rev"],
    }
    links = {
        "revision": data["revision"],
        "components": dict(zip(spec["metrics"], refs, strict=True)),
        "shots": shots,
        "controls": {k: v["ref"] for k, v in rows.items() if "op" not in v},
        "outputs": {k: {"ref": v["ref"], "inputs": v["basis_refs"]} for k, v in rows.items() if "op" in v},
    }
    page = PAGE.replace("__PAYLOAD__", encoded(data).decode().replace("<", r"\u003c"))
    return {"index.html": page.encode(), "comparison.vtt": track.encode(), "links.json": encoded(links)}


def prototype(args):
    w = Workspace(args.workspace)
    s = w.read()
    grant = access(s, "read" if args.check else "export")
    require(s.get("bundle", {}).get("media") and not verify(w, s), "VERIFIED_MEDIA_REQUIRED")
    files = {
        k: v for k, v in w.files(s["bundle"]).items() if k in ("scene.json", "model.obj", "comparison.mp4")
    }
    files.update(explorer(s))
    files["manifest.json"] = encoded({k: digest(v) for k, v in files.items()})
    if args.check:
        for name, data in files.items():
            require(read_local(args.check, name) == data, "STALE_PROTOTYPE", name)
        require(check_output(w, s, "read") == grant, "GRANT_CHANGED", status="denied")
    else:
        write_output(w, s, args.out, files, grant)
    return {"revision": s["content_rev"], "files": list(files), "plaintext": True, "checked": bool(args.check)}


PAGE = r"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; media-src 'self' file: blob:">
<title>Scenario explorer</title>
<style>
*{box-sizing:border-box}body{margin:auto;background:#f3f5f0;color:#132f39;font:16px/1.45 system-ui;max-width:1160px;padding:4vw}
header{border-top:5px solid #087269;padding-top:16px}small{letter-spacing:.08em;color:#3a625d}
h1{font-size:clamp(28px,4vw,52px);margin:14px 0;line-height:1.1}h2{font-size:22px;margin:0 0 24px}
main{display:grid;grid-template-columns:minmax(255px,2fr) 3fr;gap:20px;margin-top:28px}
section{background:white;padding:24px;border-radius:10px}label{display:block;margin-bottom:16px}
input,button{font:inherit;color:inherit;padding:8px;border:1px solid #8ca6a2;border-radius:4px}
input{display:block;width:100%;margin-top:4px}button{background:#08675f;color:white;cursor:pointer}
article{border-left:4px solid #45978c;padding-left:16px;margin-bottom:22px}
strong{font-size:25px;display:block;font-variant-numeric:tabular-nums}video{width:100%;border-radius:6px}
#notice{color:#824719;font-weight:600}#flow{font-weight:500}a{color:#086159}
@media(max-width:720px){main{grid-template-columns:1fr}section{padding:16px}}
</style>
<header><small id="edition"></small><h1 id="title"></h1><p id="flow"></p></header>
<main><section><h2>Scenario inputs</h2><div id="inputs"></div><button id="reset">Restore original values</button></section>
<section><h2>Calculated results</h2><div id="metrics" aria-live="polite"></div>
<p id="notice" role="status"></p><video src="comparison.mp4" controls muted playsinline>
<track id="captions" kind="captions" label="English" srclang="en" default></video>
<p><a href="model.obj">3D model</a> · <a href="scene.json">Scene</a> · <a href="links.json">Evidence links</a></p>
<small>Local simulation only. Confirm changes in the evidence ledger before reuse.</small></section></main>
<script>
"use strict";
const data=__PAYLOAD__;
const el=id=>document.getElementById(id), fields=new Map();
function add(parent,tag,text){const node=document.createElement(tag);node.textContent=text;parent.append(node);return node}
el("title").textContent=data.title;
el("edition").textContent="NEXUSMITH   /   SCENARIO LAB   /   REVISION "+data.revision;
el("flow").textContent=data.flow.join("   →   ");
el("captions").src=URL.createObjectURL(new Blob([data.captions],{type:"text/vtt"}));
for(const key of data.order){
 const r=data.rows[key];if(r.op)continue;
 const label=add(el("inputs"),"label",r.label+" · "+r.unit);
 const field=add(label,"input","");field.type="number";field.step="any";field.value=r.value;field.id=key;
 add(label,"small",r.ref);fields.set(key,field);field.oninput=update;
}
function calculate(op,a,b){
 if(a===null||b===null)return null;
 switch(op){
 case "copy":return a;case "ceil":return Math.ceil(a);
 case "add":return a+b;case "subtract":return a-b;case "multiply":return a*b;
 case "divide":return b===0?null:a/b;
 case "le":return a<=b;case "lt":return a<b;case "ge":return a>=b;case "gt":return a>b;case "eq":return a===b;
 default:return null;
 }}
function update(){
 const values={},dirty=[...fields].some(([k,v])=>v.value!==data.rows[k].value);
 el("metrics").replaceChildren();
 for(const k of data.order){
  const r=data.rows[k], v=r.op?calculate(r.op,...r.inputs.map(id=>values[id])):fields.get(k).valueAsNumber;
  values[k]=typeof v==="boolean"||Number.isFinite(v)&&Math.abs(v)<1e15?v:null;
  if(!data.metrics.includes(k)&&r.type!=="criterion")continue;
  const panel=add(el("metrics"),"article",r.label);
  const text=values[k]===null?"Unverified":typeof v==="boolean"?(v?"Pass":"Fail"):
   data.ratios.includes(r.unit)?(v*100).toFixed(2)+"%":v.toLocaleString("en-US",{maximumFractionDigits:2})+" "+r.unit;
  add(panel,"strong",dirty?text:r.display);add(panel,"small",r.ref+"  /  Original "+r.display);
 }
 el("notice").textContent=dirty?"Approximate preview. The video, captions and 3D model still show the original values. Regenerate them after approval.":"The video and model show the original values.";
}
el("reset").onclick=()=>{for(const [k,field] of fields)field.value=data.rows[k].value;update()};
update();
</script></html>"""
