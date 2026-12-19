// k6 load generator for the perfcheck catalog-search demo.
//
// The runner launches this against the catalog service at a scenario-specific
// offered request rate. The catalog's bounded worker pool is the bottleneck, so
// a substantial rate fills the pool, queues requests, and raises observed
// latency -- while an identical build still clears the same load.
//
// All knobs are environment variables so a single script serves every scenario:
//   VUS        preallocated virtual users          (default 5)
//   MAX_VUS    upper bound on virtual users        (default 10)
//   RATE       offered requests per second         (default 10)
//   DURATION   steady load length, e.g. "330s"     (default 330s)
//   BASE_URL   target base URL                     (default http://catalog:8000)
//   SEARCH_QUERY / CATEGORY / LIMIT request shape (defaults below)

import http from 'k6/http';

const baseUrl = __ENV.BASE_URL || 'http://catalog:8000';
const searchQuery = __ENV.SEARCH_QUERY || 'cotton summer';
const category = __ENV.CATEGORY || 'summer';
const limit = __ENV.LIMIT || '10';
const target = `${baseUrl}/api/search`
  + `?q=${encodeURIComponent(searchQuery)}`
  + `&category=${encodeURIComponent(category)}`
  + `&limit=${encodeURIComponent(limit)}`;

export const options = {
  discardResponseBodies: true,
  thresholds: { http_req_failed: ['rate<0.01'] },
  scenarios: {
    search: {
      executor: 'constant-arrival-rate',
      rate: Number(__ENV.RATE || '10'),
      timeUnit: '1s',
      duration: __ENV.DURATION || '330s',
      preAllocatedVUs: Number(__ENV.VUS || '5'),
      maxVUs: Number(__ENV.MAX_VUS || '10'),
    },
  },
};

export default function () {
  http.get(target);
}
