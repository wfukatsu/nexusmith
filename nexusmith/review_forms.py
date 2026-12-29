"""Self-contained local review forms. No network, browser storage or automatic decisions."""

import json
import os


def write_page(path, title, content, data, script):
    payload = json.dumps(data, allow_nan=False).replace("<", r"\u003c")
    html = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{title}</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f2f6f7;color:#163444;font:16px/1.5 system-ui}}
main{{max-width:1150px;margin:auto;padding:26px}}h1{{font-size:29px;margin:0 0 6px}}h2{{font-size:19px}}
small,summary{{color:#24665e;font-weight:650}}section,aside{{border:1px solid #d5e1e4;border-radius:12px;background:white;padding:20px;min-width:0}}
article{{display:grid;grid-template-columns:1.55fr 1fr;gap:18px;margin-top:18px}}
input,select,textarea,button{{display:block;width:100%;font:inherit;border:1px solid #92a6b0;padding:8px;border-radius:6px;background:white;color:inherit}}
button{{cursor:pointer;background:#155956;color:white;border:0;font-weight:600}}button:disabled{{opacity:.45;cursor:default}}
label{{display:block;font-weight:550;margin:12px 0}}nav{{display:flex;gap:10px;flex-wrap:wrap;align-items:center}}
nav>*{{width:auto;flex:1}}p{{overflow-wrap:anywhere;white-space:pre-wrap}}summary{{cursor:pointer}}a{{color:#005f69}}
#message{{color:#85370b;font-weight:600}}@media(max-width:780px){{article{{grid-template-columns:1fr}}main{{padding:12px}}}}
</style><main><small>NEXUSMITH &nbsp; / &nbsp; PRIVATE REVIEW</small><h1>{title}</h1>
{content}<p id="message" role="status"></p></main>
<script type="application/json" id="payload">{payload}</script><script>
const byId = id => document.getElementById(id);
const data = JSON.parse(byId("payload").textContent);
function message(text) {{ byId("message").textContent = text; }}
function save(name, value) {{
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([JSON.stringify(value,null,2)],{{type:"application/json"}}));
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
  message("Check your downloads and store the file in your private review directory.");
}}
{script}</script></html>"""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(html)


def pilot_page(path, form, revision, copies=()):
    from html import escape

    links = "".join(
        f'<a href="./{escape(name)}" target="_blank" rel="noopener">{escape(name)}</a>'
        for name in copies
    )
    if not links:
        links = '<a href="proposal-review.pdf" target="_blank" rel="noopener">Proposal PDF</a>'
    write_page(
        path,
        f"Fictional proposal · Revision {revision}",
        f"""
<p>Review the exact proposal and sources. Downloads stay on this device. No answers are preselected.</p>
<form id="review"><article><section>
<h2>Evidence and scope</h2><p id="binding"></p>
<p>For the renewal exercise, open the files next to this form.</p>
<nav>{links}
<a href="README.md" target="_blank" rel="noopener">Review guide</a>
<a href="scope.json" target="_blank" rel="noopener">Input manifest</a></nav>
<p>Compare the claim, source location and revision. Check each page and the decision against the alternatives.</p>
<h2>Optional work timer</h2>
<p>Switch tasks as you work. Pause for breaks. The timer keeps running while you read another tab.</p>
<nav><button type="button" id="work">Review</button><button type="button" id="fix">Rework</button>
<button type="button" id="pause" disabled>Pause</button></nav>
<p id="clock" role="timer"></p>
<button type="button" id="transfer" disabled>Use measured minutes</button>
<p>Active time includes rework. Totals are rounded to the nearest minute. Check them before saving.
Closing this page clears the timer and unsaved entries.</p>
<label>Reviewer identifier<input required maxlength="100" name="reviewer"></label>
<label>Authorized inputs<textarea required maxlength="500" name="input_scope"></textarea></label>
<label>Storage and retention<textarea required maxlength="500" name="storage"></textarea></label>
<label>Disclosures and permitted recipients<textarea required maxlength="500" name="disclosure"></textarea></label>
</section><aside><h2>Findings</h2><div id="checks"></div>
<label>Measured active minutes<input type="number" min="1" required name="active_minutes"></label>
<label>Of which rework minutes<input type="number" min="0" required name="rework_minutes"></label>
<label>Open findings, one per line<textarea name="unresolved"></textarea></label>
<label><input type="checkbox" required style="display:inline;width:auto"> I recorded all open findings.</label>
<button>Download review</button></aside></article></form>
""",
        form,
        r"""
byId("binding").textContent = data.binding;
const elapsed = {work:0,fix:0};
let task = null, since = 0;
function times(now) {
  const ms = key => elapsed[key] + (task === key ? now - since : 0);
  return [ms("work") + ms("fix"), ms("fix")];
}
function displayTime(ms) {
  const seconds = Math.floor(ms / 1000);
  return Math.floor(seconds / 60) + "m " + String(seconds % 60).padStart(2,"0") + "s";
}
function tick() {
  const [total, rework] = times(performance.now());
  byId("clock").textContent = (task === "work" ? "Reviewing" : task === "fix" ? "Reworking" : "Paused") +
    " · Active " + displayTime(total) + " · Rework " + displayTime(rework);
  byId("transfer").disabled = !!task || Math.round(total / 60000) < 1;
}
function switchTask(next) {
  const now = performance.now();
  if (task) elapsed[task] += now - since;
  if (next && transferred) {
    const fields = byId("review").elements;
    fields.active_minutes.value = "";
    fields.rework_minutes.value = "";
    transferred = false;
  }
  task = next;
  since = now;
  for (const id of ["work","fix"]) byId(id).disabled = task === id;
  byId("pause").disabled = !task;
  message("");
  tick();
}
let transferred = false;
for (const id of ["work","fix"]) byId(id).onclick = () => switchTask(id);
for (const key of ["active_minutes","rework_minutes"]) {
  byId("review").elements[key].oninput = () => { transferred = false; };
}
byId("pause").onclick = () => switchTask(null);
byId("transfer").onclick = () => {
  const [total, rework] = times(performance.now());
  const fields = byId("review").elements;
  fields.active_minutes.value = Math.round(total / 60000);
  fields.rework_minutes.value = Math.round(rework / 60000);
  transferred = true;
  message("Check the measured times. Update them if work continued outside this session.");
};
setInterval(tick, 500);
tick();
for (const [key, label] of Object.entries({citations_checked:"Citations",layout_checked:"Layout",recommendation_checked:"Recommendation"})) {
  const field = document.createElement("label");
  field.textContent = label;
  const select = document.createElement("select");
  select.name = key;
  select.required = true;
  select.append(new Option("Choose a result",""), new Option("Pass","true"), new Option("Needs work","false"));
  field.append(select);
  byId("checks").append(field);
}
byId("review").onsubmit = event => {
  event.preventDefault();
  if (task) return message("Pause the timer and check both minute totals before downloading.");
  const item = {...data};
  for (const [key,value] of new FormData(event.target)) {
    if (key.endsWith("_checked")) item[key] = value === "true";
    else if (key.endsWith("_minutes")) item[key] = Number(value);
    else if (key === "unresolved") item[key] = value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean);
    else if (!value.trim()) return message("Complete all reviewer and scope fields.");
    else item[key] = value.trim();
  }
  if (item.rework_minutes > item.active_minutes) return message("Rework exceeds active time.");
  if (item.unresolved.some(x => x.length > 500)) return message("Limit each finding to 500 characters.");
  save("pilot-review.json", item);
};
""",
    )


def score_page(path, case, rubric, answers, guides, fingerprints):
    write_page(
        path,
        "Blind specialist review",
        """
<p id="progress"></p><nav><button id="prev">Previous</button><button id="next">Next</button>
<button id="pending">Next ungraded</button><button id="download">Download scores</button></nav>
<article><section><h2 id="role"></h2><div id="answer"></div>
<details open><summary>Case evidence</summary><div id="sources"></div></details></section>
<aside><h2>Role criteria</h2><div id="guide"></div><form id="score">
<label>Reviewer identifier<input name="reviewer" required maxlength="100"></label>
<p>0 = missing or incorrect · 1 = partial · 2 = sufficient</p>
<div id="rubric"></div>
<label>Critical omission<select name="critical" required><option value="">Choose</option>
<option value="true">Yes</option><option value="false">No</option></select></label>
<button>Record individual review and continue</button></form></aside></article>
<p>Only recorded answers are exported. Download before closing. This page does not store your work.</p>
<label>Resume from a downloaded file<input id="resume" type="file" accept=".json"></label>
""",
        {"case": case, "rubric": rubric, "answers": answers, "guides": guides, "fingerprints": fingerprints},
        r"""
const ids = Object.keys(data.answers), scores = Object.create(null), form = byId("score");
let index = 0;
function displayValue(value) {
  if (Array.isArray(value) && value.every(v => typeof v === "string")) return value.join(", ");
  return value !== null && typeof value === "object" ? JSON.stringify(value, null, 2) : value;
}
function render(id, obj) {
  const box = byId(id);
  box.replaceChildren();
  for (const [key, text] of Object.entries(obj)) {
    const label = document.createElement("small"), paragraph = document.createElement("p");
    label.textContent = key.replaceAll("_"," ").toUpperCase();
    paragraph.textContent = displayValue(text);
    if (text && typeof text === "object" && !Array.isArray(text)) {
      const details = document.createElement("details"), title = document.createElement("summary");
      title.append(label);
      details.append(title, paragraph);
      box.append(details);
    } else box.append(label, paragraph);
  }
}
render("sources", data.case);
for (const name of data.rubric) {
  const label = document.createElement("label"), select = document.createElement("select");
  label.textContent = name;
  select.name = name;
  select.required = true;
  select.append(new Option("Choose",""), ...[0,1,2].map(n => new Option(n,n)));
  label.append(select);
  byId("rubric").append(label);
}
function show(i) {
  index = (i + ids.length) % ids.length;
  const key = ids[index], row = data.answers[key], saved = scores[key];
  const {question, ...remit} = data.guides[row.role];
  byId("role").textContent = row.role + " · " + question;
  byId("progress").textContent = "Answer " + (index+1) + " of " + ids.length + " · " + Object.keys(scores).length + " recorded";
  render("answer",row.answer);
  render("guide",remit);
  const reviewer = form.elements.reviewer.value;
  form.reset();
  form.elements.reviewer.value = saved ? saved.reviewer : reviewer;
  if (saved) for (const k of [...data.rubric,"critical"]) form.elements[k].value = String(saved[k]);
  message(saved ? "Recorded" : "");
}
byId("prev").onclick = () => show(index-1);
byId("next").onclick = () => show(index+1);
byId("pending").onclick = () => {
  for (let step=1; step<=ids.length; step++) {
    const i = (index+step) % ids.length;
    if (!scores[ids[i]]) return show(i);
  }
  show(index);
  message("All answers recorded. Download your scores.");
};
function validReviewer(name) {
  return typeof name==="string" && name.trim() && [...name].length<=100 &&
    !/[\p{C}\p{Z}]/u.test(name.replaceAll(" ","").replaceAll("\u3000",""));
}
form.onsubmit = event => {
  event.preventDefault();
  const key = ids[index], reviewer = form.elements.reviewer.value.trim();
  if (!validReviewer(reviewer)) return message("Enter your reviewer identifier using printable characters.");
  const entry = {reviewer, review_method:"individual", critical:form.elements.critical.value==="true",
                 answer_digest:data.fingerprints[key]};
  for (const k of data.rubric) entry[k] = Number(form.elements[k].value);
  scores[key]=entry;
  byId("pending").click();
};
byId("download").onclick = () => save("ratings.json",scores);
const fields = [...data.rubric,"reviewer","review_method","critical","answer_digest"];
function validEntry(key, row) {
  return ids.includes(key) && row && typeof row==="object" && !Array.isArray(row) &&
    Object.keys(row).length===fields.length && fields.every(k=>Object.hasOwn(row,k)) &&
    row.answer_digest===data.fingerprints[key] && row.review_method==="individual" &&
    validReviewer(row.reviewer) &&
    typeof row.critical==="boolean" && data.rubric.every(k=>[0,1,2].includes(row[k])) &&
    (!scores[key] || fields.every(k=>scores[key][k]===row[k]));
}
byId("resume").onchange = async event => {
  try {
    const incoming = JSON.parse(await event.target.files[0].text());
    if (!incoming || typeof incoming!=="object" || Array.isArray(incoming)) throw Error();
    for (const [key,r] of Object.entries(incoming)) if (!validEntry(key,r)) throw Error();
    Object.assign(scores,incoming);
    show(Math.max(0,ids.findIndex(id=>!scores[id])));
  } catch { message("Invalid, conflicting or stale scores. Nothing imported."); }
  finally { event.target.value = ""; }
};
show(0);
""",
    )
