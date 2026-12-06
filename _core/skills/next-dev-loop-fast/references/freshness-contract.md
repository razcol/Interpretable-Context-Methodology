# Freshness contract

What `scripts/gql-prefetch.cjs` guarantees. The code is the source of truth; `scripts/gql-prefetch.test.cjs` proves each rule against a local fixture CMS. The audit behind it is `<data-root>/archive/dev-loop-speed/REPORT.md` section A.

## Guarantees

1. **No reuse across page requests.** A prefetched response lives only in the map of the page request that started it. It is dropped when that page's response closes. Nothing is written to disk, to a shared cache or to the plan.
2. **Single use.** The map entry is removed when an app call claims it. A second identical call in the same page goes to the network.
3. **Exact match.** An app call takes a prefetch only when the full URL, the full request body (query text and variables) and the request-header hash all equal the prefetch's. A different variable never takes a neighbour's response.
4. **Valid answers only.** A prefetch is used only when its status is 200, its body is JSON, it has no GraphQL `errors` key and `data` is not null. Anything else is discarded and the app's call is fetched normally.
5. **Plans hold no responses and no headers.** A plan is the list of URL and body texts a path called on its last render, each with its origin and header hash (a hash, never the header values). It stays in memory, so it is lost when the server restarts. The first load of a path after a start learns the plan and is not faster.
6. **Trigger headers stay with matching calls.** The trigger's headers are sent only for plan entries recorded with the trigger's origin (scheme, host and port) and the trigger's header hash. Other entries are not prefetched, so their app calls go to the network as usual. Rule: `fire()` in `scripts/gql-prefetch.cjs`.
7. **Fails open.** When the page context is missing, `AsyncLocalStorage`, `fetch` or `Response` is absent, or any internal step throws, the call goes to the original `fetch` with the original arguments.

## What changes about timing

Prefetches start during the same page request, when the app makes its first GraphQL call (that call carries the fresh auth headers the prefetches reuse). A prefetched query reads the CMS earlier within that request than it would have, by up to the render time (seconds). It is never older than the page request.

## Match key

| Part | Value |
|------|-------|
| URL | The string the app passed to `fetch` (a `URL` object counts as its `href`) |
| Body | The request body text, byte for byte |
| Header hash | SHA-256 of the sorted, lower-cased header name and value pairs of the call. The prefetch uses the pairs of the first call of the page (the trigger), and only for entries whose recorded hash equals the trigger's (guarantee 6). An app call whose hash differs from its prefetch's is still rejected with reason `header` |
| Log key `qk` | First 16 hex characters of SHA-256 of `URL + "\n" + body`. Header values and the header hash are never logged |

## Page requests

A page request is a GET or HEAD whose path is not under `/_next/`, `/__nextjs`, `/api/`, and does not end in a file name with an extension. Every other request runs without a context, so its calls pass through.

| Mode | When | Behaviour |
|------|------|-----------|
| `on` | Default | Records calls, fires and serves prefetches, replaces the plan when the page ends below status 400 with at least one recorded call |
| `off` | Request header `x-devloop-mode: off` | Observe only: no prefetch, no serving, plan unchanged. Responses are still hashed for the log |
| `preview` | Cookie `__prerender_bypass` or `__next_preview_data`, or a query parameter name containing `preview` or `draft` | Every call passes through. Calls are not added to the plan |
| `rsc` | Header `rsc` or `next-router-prefetch`, or a `_rsc` query parameter | Same as `preview` |

The plan key is the path plus the query string without `_rsc`.

## Calls that always pass through

- No page context (a timer, a background job, a request outside a page).
- Not a POST, or the body is not a string (so a `Request` object passes through), or the URL path does not end in `/graphql`.
- A body that is not a JSON object with a string `query` (a batch array passes through).
- A query text containing `mutation` or `subscription` anywhere, or `asPreview`.
- A `variables` key (nested up to 5 levels) whose name contains `preview` or `draft` with a truthy value.

## Concurrency guard

One prefetch set per plan key at a time. A second page request for the same key that finds the guard held fires nothing and serves nothing, logs `guarded: true`, and still records its calls. The guard is released when the holding page's response closes. This stops Next's coalesced duplicate requests from firing the set again.

## Kill switches

| Switch | Effect |
|--------|--------|
| `NDLF_PREFETCH=off` (also `0`, `false`) | The preload installs nothing. `fetch` and `http.Server.prototype.emit` stay untouched, no log |
| Header `x-devloop-mode: off` | One page request runs in `off` mode |
| Unset `NODE_OPTIONS` (restart) | The preload is not loaded |

## Log

JSON Lines at `NDLF_PREFETCH_LOG` (absolute path, created with mode 0600, written only after the process's first page request). Every line has `v` (1), `ev`, `ts`, `pid`.

| `ev` | Fields |
|------|--------|
| `start` | `node`, `als` |
| `gql` | `rid`, `path`, `mode`, `op`, `qk`, `src` (`prefetch` or `network`), `trigger`, `rej` (`null`, `status`, `errors`, `header` or `fetch`), `status`, `bytes`, `sha` (SHA-256 of the response body, or `null`), `ms` |
| `page` | `rid`, `path`, `mode`, `q` (had a query string), `status`, `ms`, `calls`, `planned`, `fired`, `guarded`, `hits`, `misses`, `rejected`, `rejBy`, `unused`, `firstPrefetchMs` |

`path` is the pathname only. A run of 32 or more token-like characters in it is written as `<redacted>`, so a `--path` filter in `prefetch_report.py` is redacted the same way.

Never in the log: header names, header values or their hashes, cookies, tokens, query strings, request bodies or variables, response bodies, CMS URLs or hosts.

## Reading the numbers

- `hits`: app calls served by a prefetch. `misses`: app calls that went to the network (the trigger is always one).
- `rejected` and `rejBy`: prefetches that were discarded, by reason. A non-zero count is reported as found.
- `unused`: prefetches the app never asked for (plan drift, or a coalesced request). They cost extra CMS calls, nothing else.
- `scripts/prefetch_report.py --compare` shows that prefetched digests equal the digests of off-mode loads of the same query. A CMS change between the loads shows as a mismatch, not as a bug in the contract.

## Not covered

- Next 14 (jaecoo, omoda): the page context may not reach `fetch` there. The preload then passes everything through and the log shows `calls: 0` on page lines.
- `next dev --experimental-https` (an `https.Server`) is not wrapped.
- The production build is unaffected and stays the final gate.
