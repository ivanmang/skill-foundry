# Recent — pending learnings


## LRN-20261127-100531-16ba9c88
- id: LRN-20261127-100531-16ba9c88
- category: feature
- context: hideThinkingBlock in ~/.pi/agent/settings.json hides reasoning
- skill: pto-isa
- wrong: thinking text was generated but not shown in transcript
- correct: set hideThinkingBlock false then run /reload or /new to apply
- action: update pto-isa known-failures with settings apply step
- status: pending


## LRN-20261127-100531-0e280d9a
- id: LRN-20261127-100531-0e280d9a
- category: knowledge_gap
- context: agent reasoning visibility and reports
- skill: pto-isa
- wrong: user expected a standalone report of the thinking
- correct: thinking is stored inline in session jsonl/HTML export as thinking blocks, not a separate report
- action: update pto-isa known-failures
- status: pending


## LRN-20261127-100531-c6a1426f
- id: LRN-20261127-100531-c6a1426f
- category: feature
- context: skill-foundry telemetry paths
- skill: tilelanggym-st-explore
- wrong: log locations unknown
- correct: metrics are at .cache/metrics.jsonl and human rollup docs/SKILL_HEALTH.md regenerated via python3 -m skill_foundry.workflow.coverage --write
- action: update tilelanggym-st-explore notes
- status: pending


## LRN-20261127-140907-bc1c321b
- id: LRN-20261127-140907-bc1c321b
- category: feature
- context: skill-foundry CLI after trigger enum patch
- skill: task-observe
- wrong: skills load and skills --search accepted no --why so routing reason was absent from metrics
- correct: both now require --why; skills load accepts --trigger from user-typed agent-proactive searched-then-loaded composed-by-skill
- action: update task-observe SKILL.md and docs/CLI.md
- status: pending


## LRN-20261127-140907-5468730d
- id: LRN-20261127-140907-5468730d
- category: knowledge_gap
- context: locating skill telemetry
- skill: task-observe
- wrong: could not find raw skill use/miss logs
- correct: raw event log is skill-foundry/.cache/metrics.jsonl; human-readable rollup is docs/SKILL_HEALTH.md; regenerate with python3 -m skill_foundry.workflow.coverage --write
- action: add log paths and regenerate command to task-observe SKILL.md
- status: pending


## LRN-20261127-140907-10aec429
- id: LRN-20261127-140907-10aec429
- category: feature
- context: pi TUI hidden reasoning
- skill: pi-agent
- wrong: thinking blocks hidden although model has reasoning true
- correct: set hideThinkingBlock false in ~/.pi/agent/settings.json and run /reload or /new for settings to take effect
- action: document in pi-agent settings notes
- status: pending


## LRN-20261127-140907-5150ead2
- id: LRN-20261127-140907-5150ead2
- category: knowledge_gap
- context: pi reasoning report location
- skill: pi-agent
- wrong: expected a separate generated thinking report file
- correct: thinking is embedded as type thinking blocks in ~/.pi/agent/sessions/<workspace>/<session-id>.jsonl; use /export HTML or pi --export to inspect
- action: document in pi-agent notes
- status: pending


## LRN-20261127-140907-a71012f2
- id: LRN-20261127-140907-a71012f2
- category: feature
- context: st_report plot on sv8
- skill: tilelanggym-st-explore
- wrong: when /workspace popped_dump artifacts missing, st_report said logs missing and did not generate PNGs
- correct: it falls back to symlinking committed PR9 PNGs rather than inventing missing dumps
- action: record st_report fallback behavior in tilelanggym-st-explore SKILL.md
- status: pending


## LRN-20261127-140907-9ffa0e9b
- id: LRN-20261127-140907-9ffa0e9b
- category: knowledge_gap
- context: st_report gaps on sv8
- skill: tilelanggym-st-explore
- wrong: gaps report showed simd_vlres_g32 mid_in_el_cyc empty as open gap
- correct: harness policy forbids inventing missing mid-segment data so that gap must stay open
- action: document gap policy in tilelanggym-st-explore SKILL.md
- status: pending


## LRN-20261127-140907-f25b56e2
- id: LRN-20261127-140907-f25b56e2
- category: correction
- context: skill routing reconstruction for sv8
- skill: task-observe
- wrong: earlier skill loads in metrics.jsonl lacked reason so why-chosen had to be reconstructed manually
- correct: always pass --why on skills load and skills --search so reason is persisted and route is auto-generatable
- action: update task-observe SKILL.md and docs/skill-routing-sv8.md caveat
- status: pending


## LRN-20261127-140907-dc0afbee
- id: LRN-20261127-140907-dc0afbee
- category: knowledge_gap
- context: industry skill telemetry survey
- skill: task-observe
- wrong: assumed pi has native skill telemetry to backtrace skills
- correct: pi and OpenCode have no native skill event; instrument via local hooks and join skill load to task PASS/FAIL for missing or wrong skill signals
- action: update docs/skill-outcome-join.md and task-observe SKILL.md
- status: pending

