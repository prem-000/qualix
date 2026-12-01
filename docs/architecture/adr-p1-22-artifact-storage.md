# ADR P1-22: Artifact Storage, Checksums, and Retention Policy

- **Status:** Accepted
- **Date:** 2026-11-29
- **Context:** Verification evidence (test logs, Playwright screenshots, SARIF/JSON tool outputs) must be tamper-evident and immutable.
- **Decision:**
  1. **MVP storage:** Use a **protected, write-once local/volume content-addressed store** (`ProtectedArtifactStore` in `core/artifact_store/store.py`) keyed by `project_id` and `artifact_id`, returning `artifact_ref` (`artifact:<id>`).
  2. **Integrity:** Every artifact is hashed with **SHA-256** on write (`checksum_sha256` in `Evidence` and `ArtifactDetailResponse`); reads verify the digest and raise `ArtifactTamperedError` on mismatch. Overwrites raise `ArtifactImmutableError`.
  3. **Scale-out seam:** Abstract behind the `ArtifactStore` interface so S3-compatible object storage with Object Lock / SSE-KMS can be swapped in post-MVP without changing `Evidence` schemas.
  4. **Retention:** Retain verification artifacts for active projects and at least 90 days after project archival (configurable per deployment).
- **Consequences:** Zero external object-store dependency in MVP while guaranteeing immutability and cryptographic integrity for every `Verified` task claim.
