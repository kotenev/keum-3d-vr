# Independent DNS authority observations — 2026-12-11

Three read-only HTTPS requests were started at **20:12:58 UTC (23:12:58 Europe/Moscow)** from the analysis workspace, independently of the GitHub runner. Google Public DNS was queried for A and NS records, and Cloudflare's public resolver for A records. Each endpoint returned HTTP 200 with DNS `Status: 2` (SERVFAIL). Google reported that the name servers did not respond; Cloudflare reported `EDE(22): No Reachable Authority` at the `algorithmicbotany.org` delegation. All three responses have `CD: false`.

These observations support an external DNS authority reachability problem at that time, in addition to the GitHub runner's independently observed `socket.gaierror(-3, 'Temporary failure in name resolution')`. They do not establish the underlying operational cause, universal failure from every resolver, or the duration of the condition.

## Representation and provenance

The saved `*.decoded-response.json` files preserve the fields actually observed in the command output: the requested URL, query-start timestamp, HTTP status, and complete decoded JSON response. The initial command used `json.loads` on the response and serialized its result to stdout. **Original HTTP body bytes and response headers were not separately retained.** File SHA-256 values bind these saved JSON documents, not an unretained HTTP wire representation. No requests were repeated to manufacture a raw capture.

The requests used Python `urllib.request.urlopen`, the default verified HTTPS/TLS configuration, `timeout=10`, and a 32768-byte read bound. No DNS or routing configuration was changed, no direct connection to an IP address was attempted, and TLS verification was not disabled. IP addresses in Google's response are diagnostic data returned by Google, not endpoints contacted by this task.

The APIs and interpretation of Google's JSON response format are documented at:

- https://developers.google.com/speed/public-dns/docs/doh/json
- Google A query: https://dns.google/resolve?name=algorithmicbotany.org&type=A
- Google NS query: https://dns.google/resolve?name=algorithmicbotany.org&type=NS
- Cloudflare A query: https://cloudflare-dns.com/dns-query?name=algorithmicbotany.org&type=A

## Official publication alternatives considered

Official author and publisher pages establish the identities of the publications:

| Source | Official pages outside the affected domain | Limitation |
| --- | --- | --- |
| A plausible model of phyllotaxis | https://www.pnas.org/doi/full/10.1073/pnas.0510457103 | Publisher article page has a PDF link; no fresh publisher PDF acquisition or byte comparison was performed in this research. |
| Emergence of the Golden Angle in Flower Heads | https://www.tandfonline.com/doi/full/10.1080/00029890.2025.2600904 ; https://www.tandfonline.com/doi/pdf/10.1080/00029890.2025.2600904 | Official publisher representation found; byte identity with the pinned author PDF is unproven. |
| The Algorithmic Beauty of Plants | https://link.springer.com/book/10.1007/978-1-4613-8476-2 | Official publisher edition is offered through subscription/purchase access. An independently hosted, freely accessible, author-published mirror of the pinned complete PDF was not confirmed. |

Author provenance pages remain https://algorithmicbotany.org/papers/phyllo.pnas2006.html , https://algorithmicbotany.org/papers/GoldenAngle2026.html , and https://algorithmicbotany.org/papers/ . Search/open results for these and publisher pages were cached/indexed content; they are not claimed as fresh HTTPS availability tests. A `www.algorithmicbotany.org` spelling is not an independent hosting alternative.

**No alternative was shown to be byte-for-byte identical to the frozen source. No source URL, hash, locator, acceptance threshold, or final-branch file was changed.** These publication links are candidates for a separately reviewed future source migration, not substitutes for the current strict source check.
