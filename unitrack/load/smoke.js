// =============================================================================
//  k6 fustteszt - gyors ellenorzes telepites utan
//
//  Nem terhelesvizsgalat: egyetlen virtualis felhasznalo vegigjarja a fo
//  utvonalakat, es a kuszobok az SLO-kbol jonnek. Ha ez elbukik, nincs ertelme
//  a nagyobb teszteket elinditani.
//
//  Futtatas:  k6 run load/smoke.js -e BASE_URL=http://localhost:8000
// =============================================================================
import http from "k6/http";
import { check, group } from "k6";

const BASE = __ENV.BASE_URL || "http://localhost:8000";

export const options = {
  vus: 1,
  iterations: 5,
  thresholds: {
    // Ugyanazok a kuszobok, mint az SLO-kban (docs/slo.md).
    http_req_failed: ["rate<0.01"],
    "http_req_duration{expected_response:true}": ["p(95)<200"],
    checks: ["rate==1.0"],
  },
};

export default function () {
  group("rendszervegpontok", () => {
    const health = http.get(`${BASE}/healthz`);
    check(health, {
      "healthz 200": (r) => r.status === 200,
      "healthz status ok": (r) => r.json("status") === "ok",
    });

    const ready = http.get(`${BASE}/readyz`);
    check(ready, {
      "readyz 200": (r) => r.status === 200,
      "az adatbazis kesz": (r) => r.json("checks.database") === true,
      "az objektumtar kesz": (r) => r.json("checks.object_storage") === true,
    });

    const metrics = http.get(`${BASE}/metrics`);
    check(metrics, {
      "metrics 200": (r) => r.status === 200,
      "van build info": (r) => r.body.includes("unitrack_build_info"),
      "van keresszamlalo": (r) => r.body.includes("unitrack_http_requests_total"),
    });

    const slo = http.get(`${BASE}/slo`);
    check(slo, {
      "slo 200": (r) => r.status === 200,
      "harom SLO": (r) => r.json("slos").length === 3,
    });
  });

  group("hitelesites", () => {
    const login = http.get(`${BASE}/login`);
    check(login, {
      "login oldal 200": (r) => r.status === 200,
      "van CSRF cookie": (r) => r.cookies.unitrack_csrf !== undefined,
    });

    // Bejelentkezes nelkul az API 401-et ad, problem+json formaban.
    const api = http.get(`${BASE}/api/v1/semesters`);
    check(api, {
      "API 401 belepes nelkul": (r) => r.status === 401,
      "RFC 9457 formatum": (r) =>
        (r.headers["Content-Type"] || "").includes("application/problem+json"),
    });
  });
}
