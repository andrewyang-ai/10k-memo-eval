# Run logs

The current publication uses the original A episodes and the December 2 B rerun. Earlier B rows are archived under `results/archive/b_20call/`. The harness finds them by these exact names, so don't rename them.

| Folder | What it is | Used for |
|---|---|---|
| `b-rerun-20261202T200528Z-30ed752d` | 85 replacement B episodes, including both Box pilots | All primary B generations |
| `judge-b-rerun-20261202T200528Z-30ed752d` | Frozen and historical batch checks | B note outcomes and rubric history |
| `pilot-20261130T194249Z-203c9b73` | Pilot: 40 episodes, Nov 30 | Reused as part of the full run |
| `pilot-repair-20261130T…` (5) | Re-runs of pilot episodes whose output failed to parse | Replace the broken pilot episodes |
| `full-20261201T002519Z-3d45e1ec` | **Full run**: 140 new episodes, Dec 1 | Fields, peers and notes for Fable, Neon, Sonnet, DeepSeek |
| `full-repair-20261201T004558Z-b96fe4be` | Re-run of a broken full-run episode | Replaces that episode |
| `ergo-20261202T173749Z-a4854b10` | **Ergo run**: 36 episodes, Dec 2 | Fields, peers and notes for Ergo |
| `judge-full-…` | Judge, original rubric (J1–J4 v1) | Rubric history: first stage |
| `judge-j3-v2-full-…`, `judge-j1-v2-full-…` | Judge revisions | Rubric history: middle stages |
| `judge-final-full-…` | **Judge, frozen rubric** (J1 v3, J2, J4 v2, J5) | Published note grades |
| `judge-ergo-…` | Frozen-rubric judge on Ergo's notes | Published note grades for Ergo |
| `judge-history-ergo-…` | Earlier rubric versions on Ergo's notes | Rubric history for Ergo |

`_archive/` holds runs that feed nothing published but still count toward the budget, which the budget guard in `src/evalh/cost.py` includes:
- the smoke tests
- the superseded max-effort Ergo pilots
- the rebuild-verification copies
