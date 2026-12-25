# barme 1.2.0

This release strengthens single-node storage ownership, scoped version restore,
and S3 multipart correctness. It remains compatible with the v1 on-disk format
and stable API.

## In this release

- **Exclusive data-directory ownership (#17).** `barmed` acquires the data
  directory lock before initializing or writing the master key and holds that
  ownership for the engine lifetime. A second normal writer refuses the same
  directory while the first owns it; clean close and reopen remain supported.
- **Scoped version restore (#15).** A restore now accepts only an object ID from
  the requested pot/key's own history. Legitimate same-key rollback remains
  supported.
- **Bounded multipart objects (#14).** `max_upload_bytes` now applies to the
  aggregate original-byte size of a completed multipart object, not only to
  each individual part. An over-limit completion is rejected without creating
  a current pointer or history entry.
- **Strict, standard multipart completion (#16).** Completion validates the XML
  root and part list, requires increasing known part numbers and matching ETags,
  preserves staged parts on rejection, and accepts the quoted ETags emitted by
  standard AWS SDK clients.
- **Backup history regression coverage.** Copy/reopen coverage retains both
  pre-backup version IDs, verifies oldest-first history, and reads and compares
  both historical payloads as well as the current key and bytes.

## Compatibility and scope

- No on-disk format bump and no intentional breaking change to the stable v1
  API.
- Existing 1.x data remains the compatibility baseline; take and verify a
  backup before upgrading.
- Barme remains a single-node store. This release does not add HA, replication,
  object-content encryption, or a separate-volume recovery claim.
- S3 validation used `@aws-sdk/client-s3@3.1090.0` against isolated loopback
  storage. Standard-client coverage is bounded to the operations recorded in
  the release evidence.

## Docker

After the final release gate approves promotion:

```sh
docker run -p 7373:7373 -p 7374:7374 -p 7375:7375 -p 9000:9000 \
  -e BARME_MASTER_KEY=$(openssl rand -hex 32) \
  -v barme:/data elroykanye/barme:1.2.0
```

Do not run two `barmed` processes against the same data directory. The second
process will refuse startup while the first holds the directory lock.

## The road here

- 1.0.0 — frozen format and API, trustworthy with data, operable
- 1.1.0 — console URLs configurable behind a reverse proxy
- 1.2.0 — stronger single-node ownership, scoped restore, and multipart safety
