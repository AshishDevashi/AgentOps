# Portal specification
React/TypeScript/Vite/Tailwind/shadcn-ui; generated OpenAPI client, TanStack Query proposed. Same-origin BFF session; no access tokens localStorage. Route guards convenience only; backend authoritative. Responsive accessible UI, keyboard focus, semantic tables, readable status text not color-only, no unsafe HTML rendering from model output. Pages: overview (counts, trends, failures, pending approvals); agents list/detail/version YAML import + validation preview; executions list/detail timeline/SSE/cancel; tools read-only schemas/risk; policies admin constrained editor and dry-run; approvals queue/detail with digest/revision confirmation; audit filters/export redacted; settings team memberships/profile/environment read or admin-managed config. Every page handles loading, empty, error, unauthorized, stale and reconnect states. No optimistic approval success; display committed state. Raw YAML render escaped. No arbitrary URL/link from model without validation. Grafana deep links configured allowlisted base, trace ID only. Playwright journeys: login, publish, run read-only, forbidden tool, independent approval, reject, expire, cancel, cross-team denied, reconnect. Demo seed distinct operator and approver.

AO-018 serves the Vite build on the HTTPS Control API origin. Sign-in
uses the existing Keycloak BFF flow. The portal reads the selected team's
overview, agent versions, and approved tool schemas. The manifest preview
uses the same backend checks as publication and shows the canonical
digest. Agent data is refreshed after publication. Session and CSRF
data remain in memory.

`make portal-contract` exports OpenAPI 3.1 and generates the
TypeScript client types. `make portal-contract-check` verifies both
outputs. Playwright runs against a disposable, loopback-only HTTPS API,
Keycloak realm, and PostgreSQL database. The certificate exception
applies to the test browser only.
