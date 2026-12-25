// Load test for POST /api/review-search with k6: requests start at a fixed rate, whether or not
// earlier ones have been answered, as they would with real visitors.
//
//   k6 run -e RATE=50 tools/review-search/load.js
//
// sentences.json comes from make_sentences.py. Each request takes the next one, so none repeats
// before all have been used. REPEAT=0.5 asks one of 20 popular sentences half of the time.
import http from "k6/http";
import { check } from "k6";
import { SharedArray } from "k6/data";
import exec from "k6/execution";

const sentences = new SharedArray("sentences", () => JSON.parse(open("./data/sentences.json")));
const url = `${__ENV.API || "http://127.0.0.1:8000/api"}/review-search`;
const rate = Number(__ENV.RATE || 10);
const repeat = Number(__ENV.REPEAT || 0);
const duration = __ENV.DURATION || "20s";
const offset = Number(__ENV.OFFSET || 0);

export const options = {
  scenarios: {
    search: { executor: "constant-arrival-rate", rate, timeUnit: "1s", duration, preAllocatedVUs: Math.min(400, rate * 2 + 20), maxVUs: 400 },
  },
  summaryTrendStats: ["med", "p(95)", "p(99)", "max"],
};

export default function () {
  const popular = Math.random() < repeat;
  const at = popular ? Math.floor(Math.random() * 20) : 20 + (offset + exec.scenario.iterationInTest) % (sentences.length - 20);
  const response = http.post(url, JSON.stringify({ query: sentences[at] }), { headers: { "Content-Type": "application/json" }, timeout: "30s" });
  check(response, { answered: (r) => r.status === 200 && r.json("ready") === true && r.json("results").length > 0 });
}

export function handleSummary({ metrics }) {
  const time = metrics.http_req_duration.values;
  const seconds = metrics.iteration_duration && metrics.http_reqs.values.count / metrics.http_reqs.values.rate;
  const line = {
    asked: rate, answered: Number((metrics.checks.values.passes / seconds).toFixed(1)),
    failed: metrics.checks.values.fails, dropped: metrics.dropped_iterations ? metrics.dropped_iterations.values.count : 0,
    median: Math.round(time.med), p95: Math.round(time["p(95)"]), p99: Math.round(time["p(99)"]), max: Math.round(time.max),
  };
  return { stdout: `${JSON.stringify(line)}\n` };
}
