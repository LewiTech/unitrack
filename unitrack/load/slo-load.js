// =============================================================================
//  k6 terhelesvizsgalat - az SLO-k ellenorzese terheles alatt
//
//  A kuszobok NEM onkenyesek: szo szerint az SLO-kbol jonnek (docs/slo.md).
//  Ha ez a teszt elbukik, az azt jelenti, hogy a rendszer a megadott
//  terhelesnel nem tartana be a vallalt szolgaltatasi szintet.
//
//  A terhelesi profil szandekosan lepcsos: igy latszik, hol kezd romlani a
//  valaszido, es a replikaszam skalazasa is megfigyelheto.
//
//  Futtatas:
//    k6 run load/slo-load.js -e BASE_URL=http://unitrack.dev.localhost:8080 \
//                            -e API_TOKEN=ut_...
//    make load-test
// =============================================================================
import http from "k6/http";
import { check, group, sleep } from "k6";
import { Trend, Rate, Counter } from "k6/metrics";

const BASE = __ENV.BASE_URL || "http://localhost:8000";
const TOKEN = __ENV.API_TOKEN || "";
const STAGE = __ENV.STAGE || "normal";

// Sajat metrikak: az osszesitett http_req_duration elrejtene, hogy melyik
// utvonal lassul be.
const readLatency = new Trend("unitrack_read_latency", true);
const writeLatency = new Trend("unitrack_write_latency", true);
const sloViolations = new Counter("unitrack_slo_violations");
const availability = new Rate("unitrack_availability");

const PROFILES = {
  // Normal: a vallalt szolgaltatasi szintet ennel kell tartani.
  normal: [
    { duration: "30s", target: 5 },
    { duration: "1m", target: 10 },
    { duration: "2m", target: 10 },
    { duration: "30s", target: 0 },
  ],
  // Terhelesi hatar keresese: itt mar ELVARJUK a romlast, a cel a torespont.
  stress: [
    { duration: "30s", target: 10 },
    { duration: "1m", target: 30 },
    { duration: "1m", target: 60 },
    { duration: "1m", target: 100 },
    { duration: "30s", target: 0 },
  ],
  // Hirtelen csucs: a replikaszam reakcioja es a felepules ideje.
  spike: [
    { duration: "20s", target: 5 },
    { duration: "10s", target: 80 },
    { duration: "40s", target: 80 },
    { duration: "20s", target: 5 },
    { duration: "30s", target: 5 },
  ],
};

export const options = {
  stages: PROFILES[STAGE] || PROFILES.normal,
  thresholds:
    STAGE === "stress"
      ? {
          // Stressz alatt csak annyit kerunk, hogy ne omoljon ossze.
          http_req_failed: ["rate<0.10"],
        }
      : {
          // ---- Ezek az SLO-k, szo szerint (docs/slo.md) ----
          // 1. Elerhetoseg: 99,0%
          unitrack_availability: ["rate>0.99"],
          // 2. Kesleltetes: a keresek 95%-a 200 ms alatt
          "http_req_duration{expected_response:true}": ["p(95)<200"],
          // Az irasi muveletek lassabbak lehetnek (fajlfeltoltes),
          // de a szandek rogzitese nem tarthat sokaig.
          unitrack_write_latency: ["p(95)<500"],
          unitrack_read_latency: ["p(95)<200"],
          unitrack_slo_violations: ["count<10"],
          http_req_failed: ["rate<0.01"],
        },
  summaryTrendStats: ["avg", "min", "med", "p(90)", "p(95)", "p(99)", "max"],
};

function authHeaders() {
  return TOKEN ? { Authorization: `Bearer ${TOKEN}` } : {};
}

function record(response, trend) {
  trend.add(response.timings.duration);
  availability.add(response.status < 500);
  if (response.timings.duration > 200) {
    sloViolations.add(1);
  }
}

export default function () {
  group("olvasasi utvonalak", () => {
    const responses = http.batch([
      ["GET", `${BASE}/healthz`, null, { tags: { route: "healthz" } }],
      ["GET", `${BASE}/login`, null, { tags: { route: "login" } }],
      ["GET", `${BASE}/api/v1/semesters`, null, { headers: authHeaders(), tags: { route: "semesters" } }],
      ["GET", `${BASE}/api/v1/events/upcoming`, null, { headers: authHeaders(), tags: { route: "upcoming" } }],
    ]);
    responses.forEach((response) => {
      record(response, readLatency);
      check(response, { "nem 5xx": (r) => r.status < 500 });
    });
  });

  if (TOKEN) {
    group("kereses", () => {
      const response = http.get(`${BASE}/api/v1/search?q=halozat`, {
        headers: authHeaders(),
        tags: { route: "search" },
      });
      record(response, readLatency);
      check(response, { "a kereses valaszol": (r) => r.status === 200 });
    });

    group("allapot", () => {
      const response = http.get(`${BASE}/api/v1/status`, {
        headers: authHeaders(),
        tags: { route: "status" },
      });
      record(response, writeLatency);
      check(response, { "az allapot elerheto": (r) => r.status === 200 });
    });
  }

  sleep(Math.random() * 0.5 + 0.2);
}

export function handleSummary(data) {
  // A bizonyitek gepileg feldolgozhato formaban is kell: a
  // scripts/load-test.sh ebbol generalja a docs/evidence/load-test.md-t.
  return {
    "load/results/summary.json": JSON.stringify(data, null, 2),
    stdout: textSummary(data),
  };
}

function textSummary(data) {
  const metrics = data.metrics;
  const get = (name, stat) => {
    const metric = metrics[name];
    if (!metric) return "n/a";
    const value = metric.values[stat];
    return value === undefined ? "n/a" : value.toFixed(2);
  };
  const lines = [
    "",
    "=== UniTrack terhelesvizsgalat ===",
    `  profil:                 ${STAGE}`,
    `  keresek szama:          ${get("http_reqs", "count")}`,
    `  elerhetoseg:            ${(Number(get("unitrack_availability", "rate")) * 100).toFixed(2)}%  (SLO: 99.00%)`,
    `  olvasas p95:            ${get("unitrack_read_latency", "p(95)")} ms  (SLO: 200 ms)`,
    `  iras p95:               ${get("unitrack_write_latency", "p(95)")} ms  (SLO: 500 ms)`,
    `  hibaarany:              ${(Number(get("http_req_failed", "rate")) * 100).toFixed(2)}%`,
    `  SLO-sertesek:           ${get("unitrack_slo_violations", "count")}`,
    "",
  ];
  return lines.join("\n");
}
