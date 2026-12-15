# beli-cadence backlog

## Next: agent integration

- [ ] **Agent skill.** Add `make install-skill` following the
  [Swarm checklist](docs/swarm-cadence-consistency.md). Teach local-first
  queries, explicit live lookups and how to compare evidence with Swarm.

## Reliability and rollout

- [ ] **Live radius check.** With authorization, confirm a bounded search
  returns usable coordinates and verify the local distance cut against the box.
- [ ] **Snapshot comparison.** Report additions, removals, rank and score
  changes, and bookmark changes only across comparable category snapshots.
- [ ] **Session longevity.** Verify refresh after access-token expiry and
  clear guidance when reauthentication is required, without repeated attempts.
- [ ] **Second account.** With the owner's consent, verify isolation, category
  coverage and query performance on a larger history. With both owners' consent,
  verify a bounded joint preview and live result against its offline replay.
- [ ] **Weekly ingestion.** After refresh is proven and scheduling approved,
  verify bounded per-account pulls, silent success and actionable failure alerts.

## Housekeeping

- [ ] Install the recommendation-enabled build and verify offline lookup
  through the installed command.
- [ ] Review the [Swarm consistency checklist](docs/swarm-cadence-consistency.md)
  against shipped behavior and tests. Mark verified items and note intentional
  differences.
