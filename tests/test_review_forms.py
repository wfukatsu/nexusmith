"""Exercise the generated offline score page under Node with a minimal DOM."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from nexusmith.evaluation import RUBRIC
from nexusmith.review_forms import score_page

RUNNER = r"""
const assert = require("node:assert/strict");
const html = require("node:fs").readFileSync(process.argv[1], "utf8");
const content = html.match(/id="payload">([\s\S]+?)<\/script><script>([\s\S]+?)<\/script>/);
class Element {
  constructor() { this.value = ""; this.children = []; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren() { this.children = []; }
  reset() {}
  click() { this.onclick(); }
}
const elements = {};
const document = {
  createElement: () => new Element(),
  getElementById: key => elements[key] ??= new Element()
};
document.getElementById("payload").textContent = content[1];
document.getElementById("score").elements = {reviewer: new Element()};
const source = new Function("document","Option",content[2] + "\nreturn {scores, displayValue};");
const {scores, displayValue} = source(document,Element);
assert.match(displayValue({edition: {version:"3.20"}}), /3\.20/);
assert.equal(displayValue(["M1","M2"]), "M1, M2");
const grade = {reviewer:"reviewer",review_method:"individual",critical:false,
               accuracy:2,evidence:1,challenge:2,scope:2,answer_digest:"first"};
async function load(data) {
  const target = {files:[{text:async () => JSON.stringify(data)}]};
  await elements.resume.onchange({target});
  assert.equal(target.value, "");
  return elements.message.textContent;
}
(async () => {
  for (const change of [{critical:0},{extra:"x"},{evidence:true},{review_method:"batch"},
                        {review_method:"ai"}, {reviewer:" "},{answer_digest:"old"}]) {
    assert.match(await load({a:grade,b:{...grade,answer_digest:"second",...change}}),/Invalid/);
    assert.equal(Object.keys(scores).length,0);
  }
  await load({a:grade});
  assert.deepEqual(scores.a,grade);
  const reordered = Object.fromEntries(Object.entries(grade).reverse());
  assert.doesNotMatch(await load({a:reordered}),/Invalid/);
  assert.match(await load({a:{...grade,evidence:2}}),/Invalid/);
  assert.deepEqual(scores.a,grade);
})().catch(err => {console.error(err); process.exitCode=1;});
"""


class ReviewPage(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required for browser logic")
    def test_resume_validates_the_whole_file_before_importing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.html"
            score_page(
                path,
                {"M1": "A fictional observation."},
                RUBRIC,
                {k: {"role": "D09", "answer": {"refs": ["M1"]}} for k in ("a", "b")},
                {
                    "D09": {
                        "question": "Fit?",
                        "product_index": {"example": {"version": "3.20"}},
                    }
                },
                {"a": "first", "b": "second"},
            )
            subprocess.run(["node", "-e", RUNNER, str(path)], check=True, timeout=15)
