# Architecture Destruction Review: Medical RAG Platform

I'll work through this as someone who has watched systems like this fail in production. The short version: this document reads like a **feature checklist that was reverse-engineered into an architecture**, not an architecture that was stress-tested against failure modes. Several of the "safety" features are theater — they exist as named components in a diagram but have no teeth when you trace the actual data flow. I'll go issue by issue.

---

## CRITICAL ISSUE 1: The entire agentic pipeline runs synchronously inside one HTTP request

**Problem:** `POST /chat/{doctor_id}` executes the full LangGraph — emergency check, PII masking, cache check, hybrid retrieval, LLM grading (per chunk), up to 3 rewrite-and-retry loops, generation, disclaimer, validation — all inside a single request/response cycle.

**Why this is dangerous:** Worst case, a single chat message triggers: 1 grading LLM call per retrieved chunk (up to 5) × up to 3 retry cycles = 15 grading calls, + up to 3 query-rewrite calls, + 1 final generation call = **~19 sequential/parallel LLM round trips for one user message**. Each round trip is 1-5 seconds. Worst case latency is 30-90 seconds for a single HTTP request.

**What breaks in production:** FastAPI/Uvicorn worker threads (or async event loop if using sync DB drivers anywhere — and SQLAlchemy + Celery often leak sync calls into async paths) get held for the entire duration. Nginx `proxy_read_timeout` (default 60s) will kill the connection mid-agent-execution. The browser fetch will time out. The user sees a spinner, then an error, while the backend keeps running the graph to completion anyway — burning the LLM cost for an answer nobody will see.

**Example failure scenario:** A doctor uploads a new specialty textbook. A patient asks a borderline question. The grader finds low relevance on the first pass, triggers rewrite #1, retrieval again, grader again — now you're at ~12 seconds. Nginx times out at 60s is fine for one user, but now 40 concurrent patients are all doing this. Each holds a Postgres connection, a Redis connection, and an outbound OpenAI connection for 10-30s. Connection pools (default ~20 for asyncpg/SQLAlchemy) exhaust. New requests queue. Queue depth grows faster than it drains. Cascading timeout failure across the whole API service — which is the SAME service serving the doctor admin portal, so doctors lose access to their dashboard too.

**Severity:** Critical

**Root cause:** Agentic workflows with unbounded retry loops were designed as if they were a single function call, not a distributed workflow with durability/timeout requirements.

**Better alternative:** Make `/chat/{doctor_id}` return immediately with a job ID (202 Accepted), execute the LangGraph as a Celery task (or a durable workflow engine — Temporal/Restate — which actually checkpoints agent state between LLM calls), and have the frontend poll or use SSE/WebSocket for streaming partial results. Stream the final answer token-by-token once generation starts, regardless of how long retrieval took.

**Tradeoffs of the alternative:** More infrastructure (WebSocket/SSE gateway, job status table), more complexity in the frontend (loading states, reconnection logic), and you now need to handle "user closed the tab mid-generation" cleanup.

**Prototype-safe / production-safe:** Prototype-safe only. At 10 concurrent users it'll feel slow but "work." At 100, you get sporadic timeouts. At 1000, total outage — and because the API is monolithic, the outage takes the doctor portals down with it.

**Load behavior:**
- 10 users: Slow (10-30s responses), tolerable, occasional timeout.
- 100 users: Connection pool exhaustion, OpenAI rate-limit 429s start cascading, p95 latency spikes past Nginx timeout — visible failures.
- 1000 users: Full outage. Every shared resource (DB pool, Redis pool, OpenAI rate limit, Uvicorn workers) saturates simultaneously.
- 100x dataset: Doesn't directly affect this issue's latency much (retrieval is still top-k), but more chunks per doctor → BM25 issue (next item) compounds it severely.

---

## CRITICAL ISSUE 2: BM25 index "built per doctor on-demand" at query time

**Problem:** The Phase 2 task list says to "build BM25 index per doctor on-demand." Read literally, this means on every chat message, the system pulls the doctor's full chunk corpus and constructs an in-memory `rank_bm25` index before scoring.

**Why this is dangerous:** BM25 index construction is O(corpus size). A doctor with 20 medical textbooks might have 30,000-100,000 chunks. Rebuilding a BM25 index over 100k text chunks on every single patient message is computationally absurd — and it's happening on the same process/host that's also doing vector search and LLM orchestration.

**What breaks in production:** CPU saturation on the API/worker nodes from BM25 construction alone, independent of LLM latency. This stacks directly with Issue 1's latency budget.

**Example failure scenario:** Doctor A has a modest 5,000-chunk KB (BM25 build ~100ms, tolerable). Doctor B is a research-heavy specialist with 80,000 chunks (BM25 build several seconds). Doctor B's patients experience multi-second delays on EVERY message before retrieval even starts, and Doctor B's traffic degrades the shared API workers for Doctor A's patients too (noisy neighbor — see Issue 6).

**Severity:** Critical

**Root cause:** BM25 was treated as a "drop-in" alongside vector search without considering that vector search is index-backed (HNSW persists) while `rank_bm25` is a pure in-memory Python structure with no persistence story.

**Better alternative:** Use Postgres native full-text search (`tsvector` + GIN index, persisted, incrementally updated on ingestion) for the keyword leg of hybrid search, or stand up OpenSearch/Elasticsearch/Typesense with a persistent BM25-equivalent index per tenant (filtered by `doctor_id`). Both are index-backed and updated incrementally at ingestion time, not query time.

**Tradeoffs:** Postgres `tsvector` is simpler (no new infra) but has weaker relevance tuning than true BM25/Elasticsearch. A dedicated search engine adds an operational component (more moving parts, another thing to back up/monitor) but is the only approach that scales with corpus size.

**Prototype-safe / production-safe:** Prototype-safe with tiny corpora (a few hundred chunks) only. Not production-safe at any meaningful document volume.

**Load behavior:**
- 10 users / small KB: Works, adds ~50-200ms.
- 100 users: CPU contention across doctors with larger KBs causes visible degradation for everyone sharing compute.
- 1000 users: Compute saturation from BM25 construction alone could exceed total available CPU.
- 100x dataset: This is the dimension that kills it outright — BM25 build time scales linearly with corpus size, so a 100x larger KB means a 100x slower per-message keyword search, on every message, forever.

---

## CRITICAL ISSUE 3: Tenant isolation relies entirely on application code remembering `WHERE doctor_id = :doctor_id`

**Problem:** Section 13 explicitly states the isolation model is: (1) every query manually filters by `doctor_id`, (2) middleware checks JWT claims match resource ownership, (3) Redis key naming conventions. There is **no database-enforced isolation** — no Postgres Row-Level Security (RLS), no schema-per-tenant, no separate vector namespaces at the DB engine level.

**Why this is dangerous:** This is the single most consequential design choice in the whole document for a HIPAA-adjacent multi-tenant medical system, and it's the weakest one. The Phase 6 task list literally says "audit every DB query in the codebase — add `doctor_id` filter wherever missing" as a TASK, which means the authors already anticipate that filters will be missing by week 13. That's not a hardening phase, that's an admission that the foundational invariant ("Patient query for doctor X must never retrieve doctor Y's chunks") was never structurally guaranteed.

**What breaks in production:** Any new developer, any future refactor, any "quick fix" under deadline pressure that writes `select(Chunk).where(Chunk.id == chunk_id)` without the doctor_id clause (perfectly natural-looking code, compiles fine, tests might even pass if test data doesn't have cross-tenant collisions) creates a **silent cross-tenant PHI leak** — Doctor A's patient gets an answer sourced from Doctor B's private research notes. No error, no crash, just wrong data served confidently with a citation.

**Example failure scenario:** Six months post-launch, a developer adds a "related documents" feature for the review queue UI: `select(Chunk).where(Chunk.document_id.in_(related_doc_ids))`. `related_doc_ids` came from a join that didn't carry the doctor_id filter through correctly. Doctor B's private patient-case notes (doc_type = "notes") get surfaced as a "source citation" to Doctor A's patient. This is now a reportable breach under HIPAA (PHI disclosure to unauthorized parties), discovered only via a patient complaint or an audit log review weeks later.

**Severity:** Critical

**Root cause:** Treating tenant isolation as an application-layer convention rather than a database-layer invariant.

**Better alternative:** Enable Postgres Row-Level Security on `chunks`, `documents`, `audit_logs`, `review_queue` keyed on `doctor_id`, set via `SET app.current_doctor_id = '<uuid>'` per connection/session (using `current_setting()` in the RLS policy). Even if application code forgets the filter, the database refuses to return rows outside the session's tenant. This is defense-in-depth: app-layer filtering AND RLS, not either/or.

**Tradeoffs:** RLS adds a small per-query overhead, complicates connection pooling (you need to set the session variable per request, which interacts awkwardly with connection poolers like PgBouncer in transaction-pooling mode), and makes ad-hoc admin/debugging queries from a DBA require explicit superuser bypass. It's worth all of that for PHI.

**Prototype-safe / production-safe:** App-layer-only filtering is fine for a single-tenant prototype. It is **not acceptable** for a multi-tenant medical product, full stop, regardless of scale — this is a correctness/compliance issue, not a performance one. It will fail at 10 users just as surely as 1000, the only question is when someone writes the unfiltered query.

**Load behavior:** Not a load-scaling issue — it's a time-bomb that detonates on the first missed filter, which is a near-certainty as the codebase grows (more endpoints, more developers, more refactors = more opportunities to miss it).

---

## CRITICAL ISSUE 4: `embedding_model` is configurable per-doctor, but `chunks.embedding` is a hardcoded `VECTOR(1536)`

**Problem:** The `doctors` table lets each doctor configure their `embedding_model`. The `chunks` table hardcodes `VECTOR(1536)` (the dimension for `text-embedding-3-small`).

**Why this is dangerous:** Embedding dimension is fixed at the column/index level in pgvector. If a doctor (or the platform, in a future model upgrade) switches to a model with a different output dimension — `text-embedding-3-large` (3072), any open-source model, any future model — every new chunk embedding either fails to insert (dimension mismatch error) or, if you change the column type, **every previously-embedded chunk for every doctor sharing that table becomes incompatible** with the new dimension and must be re-embedded.

**What breaks in production:** The "configurable per doctor" promise is fictional in its current form. The moment one doctor changes their embedding model, you either (a) silently break their ingestion pipeline with insert errors, or (b) need a full re-embedding pass over their entire KB — which for a doctor with dozens of textbooks means re-running the entire ingestion pipeline (including the context-tagger LLM call per chunk, see Issue 5) at full cost, with the doctor's chat functionality either down or serving stale/mixed-dimension results during the migration.

**Example failure scenario:** OpenAI deprecates `text-embedding-3-small` (as they have done with prior embedding models on a multi-year cycle). Every doctor on the platform must be migrated. There's no migration tooling specified anywhere in the plan — Phase 9's "migration" scripts are about on-prem→cloud infra, not embedding model versioning. This becomes an emergency, unplanned, manual, per-tenant data migration across the entire customer base.

**Severity:** High

**Root cause:** A per-tenant configuration knob was exposed without considering that the underlying storage schema can't actually support per-tenant variation in that dimension.

**Better alternative:** Either (a) fix the embedding model platform-wide (don't expose it as a per-doctor setting at all — simplify the product), or (b) if per-doctor model choice is a real requirement, store `embedding_dim` per doctor and either use separate `chunks` tables/partitions per dimension class, or pad/store embeddings in a JSONB/bytea with dimension metadata and handle similarity search outside pgvector's fixed-width column (at a performance cost). Also: build a re-embedding pipeline as a first-class, idempotent, resumable Celery workflow from day one, because model deprecations are a "when" not "if."

**Tradeoffs:** Removing per-doctor model choice reduces flexibility but massively simplifies the schema and avoids a re-embedding migration disaster. Supporting it properly requires either schema partitioning by dimension (operational complexity) or moving off pgvector's native column type (losing HNSW performance benefits).

**Prototype-safe / production-safe:** Prototype-safe (nobody will change the model in a demo). Production-unsafe the moment you onboard a second doctor who wants a different model, or the moment OpenAI deprecates the default model.

**Load behavior:** Not load-dependent — it's a correctness/operational landmine triggered by configuration change or vendor deprecation, independent of concurrency. At 100x dataset, the re-embedding cost (when it inevitably happens) becomes 100x more expensive and 100x slower, potentially taking the affected doctor's KB offline for hours or days.

---

## CRITICAL ISSUE 5: Context Tagger makes one LLM call per chunk during ingestion

**Problem:** Phase 1/Section 9.1, step 4: every single chunk gets an individual LLM call to prepend contextual summary text before embedding.

**Why this is dangerous:** A 400-page medical textbook at ~500-token chunks is roughly 800-1500 chunks. That's 800-1500 sequential or batched LLM calls **per document**, before it's even searchable. Across a platform with dozens of doctors each uploading dozens of large reference texts, ingestion becomes the dominant cost and load driver — and it's framed in the plan as a background Celery task, so it's easy to underestimate because it's "async" and "doesn't block the user," but the cost and rate-limit pressure are very real.

**What breaks in production:** OpenAI rate limits (RPM/TPM) are shared across the entire platform's API key (unless each doctor brings their own key, which isn't specified). If three doctors simultaneously upload large textbooks, the Celery workers fire thousands of context-tagging calls into the same rate-limited account, causing 429s. Without backoff/retry/rate-limiting logic in `context_tagger.py` (not specified), tasks fail, retry storms happen, and ingestion either stalls indefinitely or — worse — partially completes leaving documents stuck in `processing` with no clear remediation.

**Example failure scenario:** A doctor uploads "Harrison's Principles of Internal Medicine" (~4000 pages). Chunked at 500 tokens, that's 5000-8000 chunks → 5000-8000 LLM calls just for context tagging, plus 5000-8000 embedding calls. At even $0.0001-0.0005 per context-tagging call (using a "cheap" model), that's $0.50-$4 for ONE document — multiplied by every textbook every doctor uploads. The "30-60% cost savings" touted for the response cache (Phase 7) is dwarfed by uncontrolled ingestion costs that have no budget, no estimate, and no doctor-facing cost visibility before they hit "upload."

**Severity:** High

**Root cause:** A technique (contextual retrieval) that's genuinely valuable for retrieval quality was adopted at full per-chunk granularity without a cost model or batching strategy.

**Better alternative:** Batch context-tagging — send multiple chunks (or the whole document's chunk list with positions) in fewer, larger LLM calls with structured output (one call returns context for N chunks). Alternatively, generate ONE document-level + section-level summary (a handful of LLM calls per document, not per chunk) and prepend that shared context to all chunks within a section programmatically (no LLM call per chunk at all). Add per-doctor ingestion cost estimation shown before upload confirmation, and a hard per-doctor monthly ingestion budget with alerting.

**Tradeoffs:** Batching reduces cost dramatically but slightly reduces per-chunk context specificity. Document/section-level summaries (no per-chunk LLM call) are far cheaper and still capture most of the "67% retrieval failure reduction" benefit, at the cost of losing hyper-local context nuance for individual chunks.

**Prototype-safe / production-safe:** Prototype-safe for one small test document. Production-unsafe at any realistic medical textbook scale — costs and rate-limit risk scale linearly with corpus size with no ceiling.

**Load behavior:**
- 10 users: Doesn't directly affect chat latency (it's ingestion-side), but ingestion queue backs up if multiple doctors onboard simultaneously.
- 100 users uploading concurrently: Rate-limit 429 storms on the shared OpenAI key.
- 1000 users: N/A directly (ingestion isn't user-driven at that scale), but...
- 100x dataset: Ingestion cost and time scale linearly — a platform-wide re-embedding event (Issue 4) or a wave of new doctor onboardings becomes a multi-day, multi-thousand-dollar background job with no visibility.

---

## CRITICAL ISSUE 6: Single shared Postgres instance for OLTP + HNSW vector search + audit logging, single-host docker-compose

**Problem:** One Postgres container handles: transactional auth/session data, the `chunks` table with HNSW vector index (CPU/memory-intensive similarity search), `audit_logs` (write-heavy from every chat message), and `review_queue`/`documents` admin reads — all on one host, in "production" docker-compose with no read replicas, no PgBouncer, no separation of OLTP vs vector workloads.

**Why this is dangerous:** HNSW similarity search is CPU and memory intensive and benefits from the index being fully resident in shared_buffers. Audit log writes are high-frequency OLTP inserts. Admin dashboard queries (audit log pagination, review queue listings) are read-heavy and can involve large scans/sorts. These three workload types have fundamentally different resource profiles and contend for the same `shared_buffers`, the same connection pool, and the same disk I/O — on the same host as the API and Celery workers (implied by docker-compose co-location).

**What breaks in production:** A doctor uploading a large document (Issue 5's ingestion load) saturates Postgres write I/O and CPU with chunk inserts + HNSW index updates. Simultaneously, another doctor's patients are doing chat queries that hit the same HNSW index for vector search — their query latency spikes because the index pages they need are being evicted from cache by the ingestion writes, or because Postgres is CPU-bound updating the HNSW graph for new inserts. There is **zero infrastructure-level tenant isolation** despite the document repeatedly claiming "tenant isolation built into every layer" — that claim only covers the logical/query layer, not compute/IO.

**Example failure scenario:** Platform has 5 doctors. Doctor C, a researcher, bulk-uploads 30 papers in one session (30 × ~50-200 chunks each = 1500-6000 chunk inserts + HNSW index updates happening continuously over 20-30 minutes). During this window, Doctors A, B, D, E's patients experience 3-5x normal chat latency because their vector searches are contending with Doctor C's ingestion writes on the same Postgres instance, the same disk, the same buffer cache. Nobody on the platform sees an "error" — everything just gets slow, with no per-tenant attribution in any dashboard (Issue: observability gap).

**Severity:** High

**Root cause:** "Multi-tenant" was designed at the logical/schema layer only; the physical deployment topology is single-tenant-shaped (one box, one DB, one cache) wearing multi-tenant clothing.

**Better alternative:** At minimum: separate read replica(s) for admin dashboard/audit-log reads, PgBouncer for connection pooling, and resource governors (cgroups/Docker resource limits, or `pg_cron`-scheduled ingestion windows / rate-limited Celery concurrency) to cap how much ingestion work can run concurrently with chat traffic. For real isolation at scale, separate Postgres instances (or at least separate read replicas) per tenant tier, or move `chunks`/vector search to a dedicated vector database cluster separate from the OLTP audit/auth database.

**Tradeoffs:** Read replicas and connection pooling add operational components (replication lag to manage, PgBouncer config/pooling-mode tradeoffs with RLS as noted in Issue 3). Per-tenant DB instances dramatically increase infra cost and operational overhead (N databases to back up, patch, monitor) but give the strongest isolation — the right tradeoff depends on how "enterprise" the largest customers are.

**Prototype-safe / production-safe:** Prototype-safe (single doctor, light load). Production-unsafe the moment you have >2-3 doctors with meaningfully different usage patterns (one heavy-ingestion researcher + several light-chat GPs is the realistic mix this product will attract).

**Load behavior:**
- 10 users / 1 active doctor: fine.
- 100 users across several doctors: noisy-neighbor effects become visible, intermittent latency spikes correlated with any doctor's document uploads.
- 1000 users: Postgres becomes the global bottleneck — HNSW search CPU, audit log write throughput, and connection count all saturate together; one doctor's ingestion can degrade the entire platform.
- 100x dataset: HNSW graph likely exceeds available shared_buffers/RAM, query latency degrades from "fast in-memory graph traversal" to "disk-bound graph traversal" — order-of-magnitude latency increase for ALL doctors simultaneously, platform-wide.

---

## CRITICAL ISSUE 7: Emergency classifier is regex-only — a patient-safety control with no real teeth

**Problem:** Section 9.2, Node 1, the load-bearing patient-safety component, is specified as "Regex patterns: cardiac, suicide, overdose, emergency keywords."

**Why this is dangerous:** This is the single component the entire document treats as the platform's medical safety guarantee ("This node CANNOT be skipped, disabled, or short-circuited" — strong language for a keyword regex). Regex keyword matching has a near-100% false-negative rate against real-world phrasing variation: typos ("chest pian"), indirect description ("my left arm feels numb and heavy and I'm sweating a lot, is this normal"), non-English phrasing, euphemisms, or a patient describing a friend/family member's symptoms in third person. None of these trip a keyword regex for "cardiac," "overdose," or "suicide," yet all describe potential emergencies.

**What breaks in production:** A patient in genuine crisis describes symptoms indirectly. The regex doesn't fire. The query proceeds through the full RAG pipeline, retrieves some generic chunk from the doctor's textbook about "possible causes of chest discomfort," generates a calm informational answer with a disclaimer, and the patient — who may already be inclined to avoid calling emergency services — now has an AI-generated response that reads as "here's some information," reinforcing inaction during a medical emergency.

**Example failure scenario:** Patient types: "ive had this crushing pressure in my chest for like an hour now and my jaw hurts too, what could cause that." No "cardiac," "heart attack," "emergency," or similar keyword present. Classifier doesn't fire. The agent retrieves a chunk about "differential diagnosis of chest pain" from a cardiology textbook, generates a measured, textbook-tone response listing possible causes (musculoskeletal, GERD, cardiac) with the disclaimer appended. This is the worst possible outcome the entire safety layer was designed to prevent, and it happens via the documented happy path.

**Severity:** Critical

**Root cause:** A genuinely hard NLU problem (recognizing medical emergencies from natural, often distressed, often indirect language) was reduced to a string-matching problem because it was the cheapest implementation, then given confident language ("cannot be bypassed") that implies a reliability it doesn't have.

**Better alternative:** Use an LLM-based classifier (a fast, cheap model, run BEFORE any other processing, with a carefully constructed and continuously-evaluated prompt + few-shot examples covering indirect phrasing) as the PRIMARY mechanism, with regex as a fast-path supplement for unambiguous cases (explicit "suicide," "911," etc.) — not the reverse. Critically: build an evaluation set of real (anonymized/synthetic) emergency-adjacent phrasings and continuously measure false-negative rate. Also: make the disclaimer/emergency banner ALWAYS visible (not conditional), so even non-triggered responses carry persistent "if this is an emergency, call X" framing.

**Tradeoffs:** LLM-based classification adds latency (one more LLM call before anything else) and cost, and is itself imperfect — but a probabilistic classifier tuned and evaluated against real phrasing variation will catch dramatically more true emergencies than string matching, which is the entire point of the safety layer.

**Prototype-safe / production-safe:** Regex-only is not production-safe for ANY scale in a medical context — this is a correctness/safety issue independent of load. It's the kind of gap that doesn't show up in testing (testers type "I'm having a heart attack" to verify the feature works) and only manifests with real, distressed, indirectly-phrased user input.

**Load behavior:** Not load-dependent — but at 1000 concurrent users, the absolute number of real emergencies passing through undetected scales with user volume, turning a latent design flaw into a statistically near-certain real-world incident.

---

## CRITICAL ISSUE 8: No BAA / data processing agreement for sending patient queries to OpenAI

**Problem:** The entire RAG pipeline — embeddings, grading, query rewriting, generation — calls OpenAI's hosted API (`OPENAI_API_KEY`, `gpt-4o`, `text-embedding-3-small`). The plan's HIPAA posture (Phase 9) covers encryption-at-rest/in-transit, audit retention, and AWS-specific controls, but says nothing about the legal/contractual requirement for a Business Associate Agreement (or equivalent data processing agreement) with the LLM/embedding provider.

**Why this is dangerous:** "On-premise first" creates a false sense of compliance — the application infrastructure being on-prem doesn't matter if every patient query (even PII-masked) is sent to a third-party cloud API as part of normal operation. If PHI (or PHI-adjacent data — and "masked" PII via presidio is not a guarantee of zero PHI, see Issue 8b below) leaves the doctor's infrastructure to OpenAI without a BAA in place, this is a compliance violation regardless of how good the on-prem Docker setup is.

**What breaks in production:** This isn't a "breaks at scale" issue — it's a "fails a compliance audit on day one" issue. A doctor evaluating this platform for HIPAA compliance (which the document explicitly targets — "medical/legal scrutiny" is named in the prompt) will ask "where does patient data go, and is there a BAA with every third party that touches it?" The honest answer with the current design is "to OpenAI, with no BAA," which is disqualifying for many medical practices and a serious liability for the doctor if discovered after deployment.

**Example failure scenario:** A patient describes a rare condition with enough specific detail (age, location context implied by the doctor's specialty/location, symptom combination) that even after presidio masks the explicit name/email/SSN, the remaining text is still potentially re-identifiable (a known limitation of de-identification — rare disease + small practice + specific symptom timeline can be re-identifying even with names removed). This text is sent to OpenAI's API. A breach investigation later asks "what data processing agreements govern this data flow" — there isn't one.

**Severity:** Critical (compliance), not necessarily a "production failure" in the technical sense, but the most consequential issue in the document for the stated target market.

**Root cause:** The plan treats "HIPAA-compliant cloud" (Phase 9) as purely an AWS infrastructure question (RDS encryption, VPCs, CloudTrail) and never addresses the third-party AI vendor data-handling question, which is arguably the bigger compliance surface for an LLM-based medical product.

**Better alternative:** Either (a) use OpenAI's enterprise tier with a signed BAA (OpenAI does offer this for healthcare customers under specific agreements — verify current terms), (b) self-host open-source LLMs/embedding models (e.g., via vLLM/Ollama, consistent with the on-prem-first philosophy) so no patient data leaves the doctor's infrastructure at all, or (c) use a HIPAA-eligible managed AI service (e.g., Azure OpenAI Service under a BAA, AWS Bedrock with a BAA). Self-hosting (option b) aligns best with the "doctor controls their own infra" philosophy already present in the on-prem-first decision.

**Tradeoffs:** Self-hosted open models (Llama, Mistral, etc.) are cheaper and keep data fully on-prem but require GPU infrastructure and generally produce lower-quality grading/generation than GPT-4o — directly affecting the confidence-scoring and retrieval-quality claims throughout the document. Azure OpenAI/Bedrock with BAA gets you GPT-4-class quality with compliance coverage but reintroduces a cloud dependency that conflicts with "on-premise first."

**Prototype-safe / production-safe:** Prototype-safe (no real patient data, no audit). Not production-safe for any doctor who takes HIPAA seriously — and the ones who don't take it seriously are a liability to the platform operator too.

**Load behavior:** N/A — this is a legal/compliance gate, not a scaling issue. It doesn't get worse with load; it's binary (either covered or not) and is a launch blocker for the stated audience, not a Phase 9 afterthought.

---

## CRITICAL ISSUE 9: Semantic cache is neither semantic nor safely invalidated

**Problem:** Section 9.4's "semantic" cache is an exact SHA-256 hash of the normalized query string, scoped per doctor, with a flat 1-hour TTL. There is no cache invalidation on document upload/delete/reprocess, and no embedding-similarity-based matching (which is what "semantic cache" normally implies).

**Why this is dangerous, two separate problems:**

*(a) Not actually semantic:* "What causes type 2 diabetes" and "what are the causes of type 2 diabetes" hash to different keys and never share a cache entry. The claimed 30-60% cost savings (a figure lifted from the source material's general RAG best-practices, not derived for this exact-match implementation) is almost certainly overstated for real patient query distributions, which have huge lexical variance for semantically identical questions.

*(b) Stale-after-correction:* If a doctor uploads a corrected/updated document, deletes an outdated one, or — critically — writes a curated answer in the review queue for a previously low-confidence query, the OLD cached answer (potentially the WRONG one that triggered the review in the first place) continues to be served verbatim to other patients asking the same question, for up to an hour, with NO connection between the review-queue resolution and the cache.

**What breaks in production — example failure scenario:** A patient asks a question; the agent answers with confidence 0.60 (below threshold), the answer is flagged to the review queue AND — depending on implementation — potentially still cached if the "cache write if confidence >= threshold" check has any off-by-one or race issue, or simply because a SECOND patient asks the exact same question 2 minutes later (cache_hit = true if the first response WAS cached despite low confidence due to a bug, or simply because the second patient gets a fresh independent low-confidence answer too). The doctor reviews the flagged item, writes a correct curated answer. Meanwhile, for the next 58 minutes, any patient asking that same exact-hash query gets the original (now-known-wrong) cached answer, completely disconnected from the doctor's correction. The doctor believes they "fixed" the answer; patients keep receiving the old one.

**Severity:** High

**Root cause:** Caching was bolted on as a cost-optimization without considering its interaction with the review/correction workflow — two features designed independently that actively undermine each other.

**Better alternative:** (1) For the lexical-variance problem: either accept exact-match caching as a minor optimization with modest expectations (don't market it as 30-60% savings), or implement true semantic caching via embedding similarity search against a small cache-embedding index with a high similarity threshold (>0.95) — adds complexity and a false-positive risk (returning a cached answer for a subtly different question). (2) For invalidation: any write to `review_queue.curated_answer`, any document upload/delete/reprocess for that doctor, must invalidate (or at minimum tag-version) that doctor's entire cache namespace (`DEL` by pattern, or an incrementing `cache_version` per doctor included in the cache key).

**Tradeoffs:** Versioned cache keys (include `doctors.updated_at` or a `cache_version` counter in the key) are cheap to implement and solve invalidation correctly, at the cost of a cache-wide miss every time a doctor touches their KB or settings — which for an active doctor curating their KB regularly could mean the cache rarely has time to "warm" before being invalidated again.

**Prototype-safe / production-safe:** Prototype-safe (demo with one doctor, no review-queue corrections happening live). Production-unsafe once the review queue is an active part of the doctor's workflow — which is supposed to be a core feature, per Phase 4.

**Load behavior:**
- 10 users: Rarely surfaces — low chance of two patients hitting the exact same cached stale answer within the TTL window.
- 100-1000 users: Much higher chance of cache collisions on common questions ("what are symptoms of X") — stale/incorrect cached medical information served at scale, exactly when the platform has the most patients who could be affected by it.
- 100x dataset: Doesn't directly change this, but a larger KB means MORE documents being updated/corrected over time, increasing the frequency of stale-cache-vs-correction conflicts.

---

## CRITICAL ISSUE 10: Document delete/reprocess races against in-flight Celery ingestion

**Problem:** `DELETE /documents/{doc_id}` cascades to delete all `chunks` rows for that document. Meanwhile, ingestion is an async multi-step Celery pipeline (load → chunk → context-tag → embed → write) that can take minutes for large documents. Reprocessing ("Reprocess" button in Doc Detail) isn't specified as transactional.

**Why this is dangerous:** Two concrete race conditions: (1) Doctor uploads a large document, then — before processing completes — decides to delete it (maybe they realize they uploaded the wrong file). `DELETE` cascades and removes the `documents` row while the Celery task is still mid-pipeline, holding a `document_id` that no longer exists. The task's chunk inserts now violate the FK constraint on `chunks.document_id`. (2) Doctor clicks "Reprocess" on a document whose content has changed (corrected edition). If reprocessing doesn't atomically delete-old-then-insert-new within a transaction, a crash mid-reprocess leaves the doctor's KB with a mix of old and new chunks for that document — or zero chunks, silently — for an indeterminate period.

**What breaks in production — example failure scenario:** A doctor uploads an outdated/retracted clinical guideline by mistake, realizes it within 30 seconds (while it's still processing), and deletes it. The `documents` row is gone. The Celery task — already past the (expensive) context-tagging step — attempts to insert chunks referencing the now-deleted `document_id`, fails on FK violation, and either (a) the task errors out (the chunks for the retracted guideline never get written — fine, by accident), or (b) if any error-handling "just retries" without checking whether the parent document still exists, you get an infinite retry loop burning LLM cost on a document the doctor explicitly tried to remove. Worse scenario: the FK constraint ISN'T violated because of how the cascade timing lines up, and chunks from the document the doctor explicitly deleted (for patient-safety reasons — it was retracted!) get written and indexed anyway, becoming a "ghost" source that's still cited to patients despite the doctor believing they removed it.

**Severity:** High

**Root cause:** Ingestion is async and long-running, but document lifecycle operations (delete, reprocess) are designed as if they're instantaneous, synchronous, all-or-nothing operations with no consideration of in-flight async work referencing the same entity.

**Better alternative:** Add a `documents.processing_lock` or status-based guard: `DELETE` on a document in `status='processing'` should first signal the Celery task to abort (via a cancellation flag checked between pipeline steps, or Celery task revocation) and mark the document `status='deleting'`, only cascading the actual row delete once the task acknowledges termination. Reprocessing should write new chunks to a staging area / with a new `version` tag, and atomically swap (delete old version + activate new version) in a single transaction only after the new chunks are fully written and verified — never delete-then-rebuild in place.

**Tradeoffs:** Adds state machine complexity to document lifecycle (more statuses: `processing`, `deleting`, `reprocessing`, version tagging) and requires Celery tasks to be cancellation-aware (checking a flag between steps), which `pdfplumber`/embedding-loop code doesn't do by default — requires deliberate engineering.

**Prototype-safe / production-safe:** Prototype-safe (nobody deletes mid-processing in a demo). Production-unsafe — doctors WILL upload the wrong file and immediately try to fix it; this is one of the most common real user behaviors with any upload feature.

**Load behavior:** Not concurrency-scaling in the traditional sense, but probability-scaling: more documents uploaded across more doctors = more opportunities for this race to trigger. At 100x document volume, this becomes a regular occurrence rather than an edge case, and "ghost chunks from deleted documents still being cited to patients" becomes a recurring data-integrity/trust issue that's hard to detect (nothing crashes — it just silently serves wrong sources).

---

## CRITICAL ISSUE 11: Celery + Redis broker with no idempotency for ingestion tasks

**Problem:** Document ingestion is a Celery task using Redis as broker. No idempotency key, no chunk-level dedup check, no resumability is specified for the multi-step pipeline (load → chunk → context-tag-per-chunk → embed-per-chunk → write).

**Why this is dangerous:** Redis-as-broker is less durable than alternatives (RabbitMQ/SQS) unless carefully configured with AOF persistence, and even then, Celery's at-least-once delivery semantics mean a worker crash (OOM from processing a huge PDF, deploy restart, network blip to OpenAI causing an unhandled exception) can cause task retry. Without idempotency, a retried ingestion task for a document that's 80% through (500 of 800 chunks already written, embedded, and indexed) will RE-RUN FROM THE START — re-chunking, re-tagging, re-embedding, and re-inserting, producing **duplicate chunks** for the same document (different `chunk_index` collisions or duplicate rows if `chunk_index` isn't unique-constrained, which it isn't in the schema).

**What breaks in production — example failure scenario:** Celery worker processing a 1000-chunk textbook OOMs at chunk 600 (large PDFs + LLM client libraries + embedding batches can be memory-hungry). Celery retries the task. The task re-runs the full pipeline from chunk 1. Now the `chunks` table has chunks 1-600 TWICE (no unique constraint on `(document_id, chunk_index)`, and even if there were, the retry doesn't know to skip — it's not designed to resume). Retrieval now returns duplicate/near-duplicate chunks for the same content, skewing RRF rankings (the same passage appears twice in top-k, crowding out genuinely different relevant passages), degrading answer quality in a way that's hard to diagnose because nothing "errored" — `documents.chunk_count` is just wrong (counts both copies) and retrieval is just... worse, for that document, forever, until someone notices and manually cleans up duplicates.

**Severity:** High

**Root cause:** Async task design assumed happy-path execution; "async = resilient" is a common false assumption — async just means failures happen later and more silently.

**Better alternative:** Make each pipeline step idempotent and resumable: (1) chunk + context-tag + embed should write chunks with `(document_id, chunk_index)` as a unique constraint with `ON CONFLICT DO UPDATE` (upsert), so re-running is safe. (2) Track progress in `documents` (e.g., `last_completed_chunk_index`) so a retried task can skip already-completed work. (3) Use Celery's `acks_late` + idempotent task design, or move to a workflow engine with built-in step-level checkpointing (Temporal, Prefect) for genuinely long-running multi-step pipelines.

**Tradeoffs:** Upsert-based idempotency adds a small write overhead and requires careful constraint design; progress-tracking adds a column and update-per-chunk overhead (though this can be batched). Workflow engines (Temporal etc.) are the "correct" tool for this but are a significant infra addition beyond what's currently planned.

**Prototype-safe / production-safe:** Prototype-safe (small documents rarely OOM, retries rarely happen in a demo). Production-unsafe at scale — large medical reference texts (hundreds of pages) are exactly the documents most likely to stress memory/time limits and trigger retries, and they're also the documents doctors care most about having indexed correctly.

**Load behavior:**
- 10 users: Ingestion failures/retries are rare, low blast radius.
- 100 users: More doctors uploading more (and larger) documents concurrently → more memory pressure on Celery workers → more retries → more duplicate-chunk pollution accumulating silently across many doctors' KBs.
- 1000 users: N/A directly for ingestion, but the accumulated retrieval-quality degradation from duplicated chunks (from issue at 100-user scale) is now affecting 1000 users' chat quality.
- 100x dataset: Far more documents = far more opportunities for partial-failure-and-retry, and the duplicate-chunk pollution becomes a pervasive, KB-wide data quality problem that's expensive to detect and clean up retroactively (requires a dedup pass across the entire vector store).

---

## CRITICAL ISSUE 12: The 3-free-message anonymous limit is trivially bypassable and creates a cost-amplification abuse vector

**Problem:** Anonymous identity is a client-generated `session_id` stored in `sessionStorage`, with a Redis counter `anon:session:{session_id}:doctor:{doctor_id}:count`. The only other gate is IP-based rate limiting (20 req/min/IP).

**Why this is dangerous:** `sessionStorage` is cleared by closing the tab, opening incognito, or simply calling `sessionStorage.clear()` from devtools. Generating a new `session_id` is one line of client-side JS. The "3 free messages" limit, intended to "reduce friction while capturing users before a hard wall," provides **zero actual limiting** against anyone who wants more than 3 messages — while each of those "free" messages triggers the FULL ~19-LLM-call agentic pipeline (Issue 1) for the platform operator's cost.

**What breaks in production — example failure scenario:** A competitor, a researcher, or just an aggressive script kiddie writes a 10-line script that POSTs to `/chat/{doctor_id}` with a freshly-generated `session_id` on every request, rotating through a small pool of IPs (or just staying under 20 req/min on one IP — which is 28,800 requests/day, each triggering up to 19 LLM calls). This is a **cost-amplification DoS**: minimal attacker effort, maximal platform LLM spend, attributed to "anonymous free tier" with no doctor-facing alert until the OpenAI bill arrives. There's no CAPTCHA, no device fingerprinting, no IP+session combined tracking, no anomaly detection on anonymous traffic patterns.

**Severity:** Medium-High (cost/abuse, not a correctness/safety issue, but directly threatens the unit economics of the "free tier")

**Root cause:** A product growth mechanism (free trial messages) was designed around client-trusted identity with no server-side abuse-resistance, treating "reduce friction" and "prevent abuse" as non-conflicting when they're in direct tension.

**Better alternative:** Combine session_id with IP-based AND fingerprint-based (e.g., a lightweight browser fingerprint, or at minimum a signed, server-issued cookie that survives sessionStorage clears but not full browser data clears) tracking — accept that determined abuse is never fully preventable, but raise the cost of bypass above "clear sessionStorage." More importantly: for anonymous traffic, consider routing to a cheaper, faster path — e.g., skip the full agentic loop (no query rewriting, single retrieval pass, smaller/cheaper generation model) for the first N anonymous messages, reserving the full expensive pipeline for authenticated patients. This caps the cost-per-abuse-request regardless of how many "free" sessions an attacker generates.

**Tradeoffs:** Fingerprinting raises privacy considerations (and some ad-blockers/privacy browsers actively defeat fingerprinting, so it's imperfect too). A cheaper anonymous-tier pipeline means anonymous users get a lower-quality experience than the "real" product, which may undercut the conversion goal of the free tier (showing them the best version to convert them) — there's a genuine product tradeoff here, not just an engineering one.

**Prototype-safe / production-safe:** Prototype-safe (no real abuse incentive in a demo). Production-unsafe once the platform has real OpenAI spend tied to anonymous traffic with no floor — this is the kind of issue that turns into a surprise five- or six-figure bill before anyone notices.

**Load behavior:**
- 10 users: Negligible.
- 100 users: A single motivated abuser can already generate meaningful spend.
- 1000 users: If even 1% of "anonymous" traffic is abuse-driven, that's potentially hundreds of full-pipeline executions per minute from a single source, with no circuit breaker.
- 100x dataset: Doesn't directly affect this, but a larger KB makes each abusive query marginally more expensive (more chunks to grade), compounding the cost amplification.

---

## ADDITIONAL ISSUES (condensed)

**13. `trust_level` and `specialty`/`publication_year` metadata are captured but never used in retrieval/ranking.** The schema and admin UI promise that marking a document "primary source" affects answer quality, but Section 9.2's RRF/grading logic makes no reference to `trust_level`, `specialty`, or `publication_year` as ranking inputs. This is a feature that exists in the database and UI but is a no-op in the pipeline — doctors will configure something that does nothing, and won't know it. **Severity: Medium.** Fix: incorporate trust_level as a re-ranking boost/multiplier on RRF scores, and use specialty/year as retrieval filters or grader-prompt context.

**14. `confidence_score` is a single opaque number, exposed directly to patients, with an undefined aggregation formula and no calibration.** It's described only as "based on chunk relevance scores" from an LLM grader. This number gates caching, review-queue flagging, AND is shown to patients verbatim (`"confidence_score": 0.88"` in the API response). LLM-generated confidence scores are known to be poorly calibrated to actual correctness. A patient seeing "0.88 confidence" on a medical answer may over-trust it; the doctor configuring a "0.65 threshold" has no idea what that number actually represents statistically. **Severity: Medium-High.** Fix: don't expose raw confidence to patients (use a qualitative banner: "high/medium/low confidence in this answer based on source match"); build an evaluation/calibration set to validate that the score correlates with actual answer correctness before using it for routing decisions.

**15. `audit_logs.retrieved_chunk_ids UUID[]` is an array column with no FK integrity** — when chunks are deleted (document reprocess/delete), these become dangling references. Reconstructing "what sources informed this historical answer" for compliance review becomes impossible over time, undermining the explainability the design claims. **Severity: Medium.** Fix: either soft-delete chunks (never hard-delete, just mark inactive) so historical audit references remain resolvable, or use a proper join table with FK constraints and `ON DELETE SET NULL` semantics that are explicit about what happens.

**16. Widget mode's "serve CORS headers for all origins" for an API that also handles authenticated chat is a security anti-pattern.** Wildcard/reflected-origin CORS combined with credentialed requests (JWT/cookies for logged-in patients) widens the attack surface to any site that embeds the widget — including a doctor's website if it's later compromised via XSS, which could then make authenticated requests to the chat API on behalf of logged-in patients. **Severity: Medium-High.** Fix: maintain an explicit per-doctor allowlist of embed domains (doctor registers their domain(s) in settings); never use wildcard CORS for any endpoint that accepts credentials.

**17. Single Redis instance serves four distinct workloads** (Celery broker/result backend on db 1/2, semantic cache, anonymous session counters, auth refresh-token store) on db 0 — different eviction-policy needs (refresh tokens and Celery broker data must never be evicted; cache data is fine to evict) sharing one instance's `maxmemory-policy`. **Severity: Medium.** Fix: separate Redis instances (or at least carefully scoped `maxmemory-policy` per logical use with separate instances for "must not evict" data like auth tokens/broker vs "fine to evict" cache data).

**18. No malware/virus scanning on uploaded PDFs/DOCX before they're processed by `pdfplumber`/`python-docx`** in a worker process that holds DB credentials and the OpenAI API key in its environment. A maliciously crafted document (parser-exploit PDF, decompression-bomb DOCX) processed directly is a real attack surface. **Severity: Medium.** Fix: run uploads through ClamAV (or similar) before they reach the ingestion pipeline; run document parsing in a sandboxed/resource-limited subprocess.

**19. No defined "fallback answer" node when `retry_count >= max_retries`.** The graph routes to `ReviewRouter`, which writes to `review_queue` — but the patient is still waiting for a response in that same request. What text does the patient actually see? This is undefined, meaning whoever implements it will improvise, likely inconsistently across iterations of the codebase. **Severity: Medium.** Fix: explicitly define a `FallbackResponder` node with a templated "I don't have enough information from Dr. X's materials to answer this confidently — I've forwarded your question for review" response, distinct from the emergency response template.

**20. Anonymous→patient history "migration" on login is described as "optional" and would mutate `audit_logs.patient_id` on existing rows** — violating audit-log immutability, a HIPAA/compliance best practice (audit trails should be append-only). **Severity: Medium.** Fix: never mutate existing audit_log rows; if linking anonymous history to an account is required, create a separate linking table (`session_patient_links`) that maps `session_id → patient_id`, leaving original audit rows untouched.

**21. No correlation ID propagated across LangSmith traces, structlog JSON logs, Celery task IDs, and `audit_logs` rows.** The logging format mentions a generic `trace_id` field, but there's no specification that this ID is the SAME value across (a) the LangGraph execution trace in LangSmith, (b) every structlog line for that request, (c) the Celery task ID for any async work it triggers, and (d) the `audit_logs.id`. Without one shared ID across all four systems, debugging "why did patient X get answer Y" requires manual timestamp-correlation across systems — painful even at low volume, impossible at scale. **Severity: Medium-High for operability.** Fix: generate one `trace_id` (e.g., a UUID) at the start of `/chat/{doctor_id}`, pass it through LangGraph state, set it as the LangSmith trace metadata, include it in every log line, and store it as `audit_logs.trace_id`.

**22. PgBouncer / connection pooling absent entirely** — with FastAPI (async, potentially many workers), Celery workers, and Next.js apps all connecting to Postgres directly, connection counts can exceed Postgres's default `max_connections` (100) quickly, especially combined with RLS's session-variable requirements (Issue 3) which complicate pooling further. **Severity: Medium-High at scale.** Fix: PgBouncer in session-pooling mode (required if using RLS session variables) sized appropriately for worker counts.

---

# Final Sections

## Top 10 Architectural Risks

1. Tenant isolation enforced only at the application layer, with no database-level RLS — a single missed filter is a HIPAA breach (Issue 3).
2. Synchronous, unbounded-latency agentic pipeline inside a single HTTP request, with no durability/checkpointing (Issue 1).
3. BM25 index rebuilt from scratch per query, scaling linearly with corpus size on the hot path (Issue 2).
4. No BAA/data-processing agreement for the third-party LLM provider handling patient data (Issue 8).
5. Embedding dimension hardcoded against a "configurable per doctor" embedding model — a migration time bomb (Issue 4).
6. Single shared Postgres instance for OLTP, vector search, and audit logging with zero infrastructure-level tenant isolation, despite repeated "isolation" claims (Issue 6).
7. The platform's core patient-safety control (emergency detection) is implemented as keyword regex (Issue 7).
8. Ingestion pipeline (context-tagger LLM call per chunk) has no cost ceiling, batching, or rate-limit handling (Issue 5).
9. Semantic cache invalidation is entirely disconnected from the doctor's correction workflow (review queue) (Issue 9).
10. No idempotency/resumability anywhere in the async ingestion pipeline, guaranteeing silent data duplication on any worker crash (Issue 11).

## Top 10 Production Failure Modes

1. A doctor's large document upload degrades chat latency platform-wide (Postgres I/O/CPU contention).
2. A vague patient query triggers 3 full rewrite-retry cycles (~19 LLM calls), exceeds Nginx timeout, patient sees an error while the backend keeps burning cost to completion.
3. OpenAI rate limits hit during concurrent ingestion + chat traffic, causing 429 cascades with no circuit breaker.
4. A developer's new query/endpoint omits the `doctor_id` filter — cross-tenant PHI leak, silent until a patient/doctor notices a wrong citation.
5. A worker OOMs mid-ingestion on a large textbook, Celery retries, duplicate chunks pollute that doctor's KB, retrieval quality silently degrades.
6. A doctor deletes a just-uploaded document while it's still processing — FK violations, possible "ghost chunks" from a document the doctor explicitly removed for safety reasons.
7. An anonymous-abuse script generates unbounded full-pipeline LLM calls under the "3 free messages" guise — unexpected cost spike.
8. A doctor corrects a wrong answer via the review queue; patients keep receiving the cached wrong answer for up to an hour with no link between the two systems.
9. An indirectly-phrased emergency message bypasses the regex emergency classifier and receives a calm, textbook-style informational response.
10. Redis under memory pressure evicts auth refresh tokens (shared instance, mixed eviction needs) — mass unexpected logouts across the platform.

## What Breaks First Under Scale

**BM25 on-demand index construction (Issue 2)** and the **synchronous agentic pipeline (Issue 1)** break first and together — they compound. The first doctor with a meaningfully large KB (tens of thousands of chunks) makes every chat message for THAT doctor's patients slow (seconds of BM25 build time alone), and because compute is shared (Issue 6), it degrades latency for every other doctor too. This happens well before 100 concurrent users — it's triggered by corpus SIZE for even one doctor, independent of concurrency.

## What Causes the Worst Incident

**Issue 7 (regex-only emergency classifier) combined with Issue 8 (no BAA / patient data sent to OpenAI).** The worst single incident isn't a crash or an outage — it's a real patient describing a real emergency in natural, indirect language, the classifier not firing, the system generating a calm AI response, AND that same exchange (containing whatever health details the patient shared) having been transmitted to a third-party API with no compliance coverage. This is simultaneously a patient-safety incident and a regulatory incident from a single conversation.

## What Is Hardest To Maintain

The **Celery ingestion pipeline with no idempotency and the LangGraph agent with no checkpointing** (Issues 11 and 1). Both are "it works until a worker crashes or a request takes too long," and both fail in ways that don't produce clean errors — they produce subtly wrong state (duplicate chunks, abandoned-but-billed LLM calls, inconsistent document statuses) that accumulates silently and requires manual forensic cleanup. Every new engineer who touches these will need to relearn the failure modes from scratch because they're not encoded anywhere — no runbooks, no automated detection of duplicate chunks or stuck documents.

## Most Dangerous Hidden Assumption

That **"PII masked" (presidio) on the input side equals "safe to send to a third-party LLM and safe to retain in audit logs long-term."** De-identification has known re-identification risks (rare conditions + small practices + specific symptom combinations), presidio has measurable false-negative rates, and the document treats this single masking step as sufficient for both compliance (Issue 8) and audit log content (Issue 8b territory). This single assumption underpins the entire compliance posture and is never validated or tested against adversarial/edge-case inputs.

## Most Expensive Design Decision

**Per-chunk LLM calls for context tagging during ingestion (Issue 5), compounded by the unbounded per-message agentic loop (Issue 1).** Ingestion cost scales linearly with every page of every document every doctor uploads — for a platform whose entire value proposition is "upload your textbooks and research," this is the dominant, unbounded cost driver, with no per-doctor budget, no cost preview, and no batching to reduce it.

## Most Likely Source of Data Corruption

**Duplicate chunks from non-idempotent Celery retries (Issue 11)**, closely followed by **orphaned/ghost chunks from document delete races (Issue 10)**. Both produce a KB that's neither cleanly "correct" nor "erroring" — just gradually polluted with duplicates and stale entries that degrade retrieval quality in ways that look like "the AI is getting worse" rather than "there's a data integrity bug," making them especially hard to diagnose.

## Biggest Compliance Risk

**No BAA/data processing agreement for the LLM provider (Issue 8)**, full stop. Everything else in the HIPAA posture (encryption, audit retention, AWS controls) is solvable infrastructure work. This one is a legal/contractual gap that determines whether the product is even usable by its target customers, and it's currently invisible in the plan — addressed nowhere except implicitly assumed away by "on-premise first."

## Biggest Scalability Bottleneck

**Single Postgres instance serving OLTP + HNSW vector search + audit writes with no read replicas, no PgBouncer, and BM25 rebuilt on every query on top of it (Issues 2 and 6 combined).** This is the resource that every chat message, every ingestion task, and every admin dashboard load all compete for, with zero isolation between tenants or workload types.

## Components That Should Be Replaced

- **`rank_bm25` in-memory, on-demand BM25** → Postgres `tsvector`/GIN (minimum) or a dedicated search engine (OpenSearch/Typesense) with persistent, incrementally-updated indexes.
- **Regex-based emergency classifier** → LLM-based classifier with an evaluated test set, regex as supplement only.
- **Exact-hash "semantic" cache** → either honestly-scoped exact-match cache with versioned invalidation, or true embedding-similarity cache.
- **App-layer-only tenant filtering** → Postgres RLS as a mandatory second layer.

## Components That Are Prematurely Complex

- **Per-doctor configurable `embedding_model` and `llm_model`** — given the schema can't actually support varying embedding dimensions without a major migration story, this configurability is complexity without corresponding capability. Either commit to supporting it properly (re-embedding pipelines, dimension-aware schema) or remove the knob entirely for v1.
- **The 9-node LangGraph with up to 3 full retry cycles** — for a v1, a simpler graph (retrieve → grade once → generate-with-caveat-if-low-confidence, no rewrite loop) would have dramatically better latency/cost characteristics and could be evaluated against the full agentic version later with real usage data to justify the added complexity.

## Components Missing Entirely

- Postgres Row-Level Security policies.
- A shared `trace_id` correlating LangSmith, logs, Celery, and audit_logs.
- Cost/budget metering and alerting per doctor (ingestion AND chat).
- An evaluation/test set for the emergency classifier and confidence scoring (no ground truth, no false-negative/positive measurement anywhere).
- Idempotency/resumability in the ingestion pipeline.
- Cache invalidation tied to document changes and review-queue resolutions.
- A defined fallback-response node for exhausted retries.
- Virus/malware scanning on uploads.
- PgBouncer / connection pooling.
- A documented BAA/data-processing posture for the LLM provider.

## Metrics That Must Exist Before Production

- p50/p95/p99 latency for `/chat/{doctor_id}`, broken down by node (retrieval, grading, generation) and by retry count.
- LLM calls per chat message (distribution) and cost per chat message, per doctor.
- Cache hit rate AND cache staleness (time since last KB/settings change vs. cache entry age).
- Postgres connection pool utilization, HNSW query latency percentiles, ingestion-vs-chat resource contention.
- Emergency classifier trigger rate, and (via periodic adversarial testing) false-negative rate against a labeled phrasing set.
- Confidence score distribution vs. doctor-reviewed correctness (calibration tracking).
- Duplicate-chunk count per document (data integrity canary).
- Anonymous session abuse signals: requests per session_id, sessions per IP, full-pipeline-trigger rate from anonymous traffic.
- Celery queue depth and task failure/retry rates, per task type.
- Per-doctor monthly ingestion and chat spend, with alerting thresholds.

## Recommended Simplified Architecture (v1, ship faster, fewer landmines)

Drop the rewrite-retry loop to a single retrieve→grade→generate pass with a clear "low confidence, here's what I found, flagged for doctor review" fallback (no loops). Replace on-demand BM25 with Postgres `tsvector`. Make `/chat` async (job + poll/SSE) from day one rather than retrofitting. Fix the embedding model platform-wide (remove per-doctor configurability) until a real migration story exists. Add RLS alongside app-layer filters immediately, not in a later "hardening phase." Replace per-chunk context-tagging with per-section/document-level context generation (handful of LLM calls per document, not thousands). Resolve the BAA question (self-hosted models or a BAA-covered provider) before any real patient data flows through the system.

## Recommended Production-Grade Architecture (target state)

Async, durable agent execution via a workflow engine with step-level checkpointing (so a crash mid-pipeline resumes rather than restarts). Postgres with RLS for OLTP/audit, with vector search either on a read-optimized replica or a dedicated vector store, separated from the audit-write path. Persistent, incrementally-updated hybrid search index (Postgres FTS or dedicated search engine) per tenant. Self-hosted or BAA-covered LLM/embedding endpoints with per-doctor cost metering and budgets. LLM-based (evaluated) emergency classification as the primary safety gate, with regex as a fast-path supplement, and a continuously-measured false-negative rate against a labeled test set. Cache keyed with a doctor-scoped version counter that's bumped on any KB or settings change, plus embedding-similarity matching for true semantic hits. One shared `trace_id` end-to-end across logs, traces, tasks, and audit rows. PgBouncer + read replicas, with per-tenant resource governance to prevent noisy-neighbor effects as the doctor base grows.

## Prototype-Safe vs Production-Safe Comparison Table

| Component | Prototype-Safe | Production-Safe As-Designed |
|---|---|---|
| Tenant isolation (app-layer only) | Yes | No — needs RLS |
| Synchronous agentic `/chat` | Yes | No — needs async/durable execution |
| On-demand BM25 | Yes (tiny corpus) | No — scales linearly with corpus on hot path |
| Per-chunk context tagging | Yes (small docs) | No — cost/rate-limit explosion at real document scale |
| Hardcoded embedding dimension w/ configurable model | Yes | No — migration time bomb |
| Single Postgres for OLTP+vector+audit | Yes | No — noisy neighbor at >1-2 active doctors |
| Regex emergency classifier | No (never, even prototype, given the domain) | No |
| OpenAI without BAA | Yes (no real data) | No — compliance blocker |
| Exact-hash cache, no invalidation | Yes | No — serves stale/incorrect medical answers post-correction |
| Non-idempotent Celery ingestion | Yes | No — silent data corruption on any retry |
| Anonymous 3-message limit (client-trusted) | Yes | No — zero real limiting, cost-abuse vector |
| Audit logging to `audit_logs` | Mostly | Mostly, but needs immutability guarantees + trace_id correlation |

## Immediate Redesign Priorities (do these before anything else)

1. Add Postgres RLS on all tenant-scoped tables (Issue 3) — this is the one that turns a bug into a breach.
2. Resolve the LLM provider compliance question — BAA or self-hosted (Issue 8) — before any real patient data is processed.
3. Replace the emergency classifier with an evaluated LLM-based approach (Issue 7) — patient safety.
4. Make `/chat` asynchronous with durable/checkpointed execution (Issue 1) — fixes the timeout/cascading-failure mode that will otherwise dominate every load test.
5. Replace on-demand BM25 with a persistent index (Issue 2) — fixes the per-message latency floor that scales with KB size.

## Technical Debt Already Introduced

Even before a line of application code beyond scaffolding exists, this plan already encodes: a tenant-isolation model that requires perpetual vigilance rather than structural guarantees; a cost model for ingestion with no ceiling; a caching layer that will need to be reworked once the review-queue workflow is actually used; a schema (`chunks.embedding VECTOR(1536)`, `audit_logs.retrieved_chunk_ids UUID[]`) that will require migrations the moment embedding models change or compliance audits demand resolvable source references; and a "trust_level"/metadata feature surface in the UI/DB that does nothing in the pipeline, setting up a doctor-facing feature that will need to be either implemented retroactively or quietly removed.

## Brutally Honest Final Verdict

This document is well-organized and internally consistent — it reads like a competent first pass at "what components does a medical RAG platform need." But it's an inventory of components, not an architecture that's been tested against failure. Almost every "safety" or "isolation" feature named in the document (emergency classifier, tenant isolation, confidence-based review routing, semantic caching) is real as a named concept but either has no teeth (regex emergency detection, app-only tenant filtering) or actively undermines itself (cache vs. review-queue corrections). The single biggest gap isn't a technology choice — it's that the plan optimizes for "what features exist" over "what happens when any single assumption is violated" (a worker crashes, a doctor deletes mid-upload, a query is vague, a patient is in crisis but doesn't say the magic word). For a system whose stated audience includes regulated medical deployment and "millions of users," the honest assessment is: this is a solid v0.1 feature list that needs a genuine architecture pass — focused on durability, isolation guarantees, and patient-safety reliability — before it should touch real patient data. None of the issues here are unfixable, and several (RLS, async chat, persistent search index, evaluated emergency classification) are well-understood, bounded engineering efforts. But they need to happen BEFORE Phase 4-5 feature work, not as Phase 6 "hardening," because by Phase 6 the codebase will already be full of the unfiltered queries and synchronous assumptions this review flags.