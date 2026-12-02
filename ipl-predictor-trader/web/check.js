// node web/check.js : the page's arithmetic must match the Python model on every test row.
const assert = require("assert");
const model = require("./model.json");
const {winProb, oversToBalls} = require("./predict.js");

let worst = 0;
for (const t of model.tests) worst = Math.max(worst, Math.abs(winProb(model, t) - t.p));
assert(model.tests.length > 50 && worst < 1e-9, `largest difference from the Python model: ${worst}`);
assert.strictEqual(oversToBalls("12.3"), 75);
assert.strictEqual(oversToBalls("20"), 120);
assert.strictEqual(oversToBalls("12.6"), null);
assert.strictEqual(oversToBalls("20.1"), null);
console.log(`ok: ${model.tests.length} rows, largest difference ${worst.toExponential(1)}`);
