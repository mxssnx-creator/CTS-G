# Independent signed Pause and Next lanes

The default grid has 3,990 Base configurations and 2,394 per admitted parent at Main and Real. Each Long/Short pair has 13 Last choices and 60 Pause and 60 Next choices. Final remains Long 12 and 24. A source order counts once even if multiple paths pass.

The trigger is the newest 1 through 6 consecutive positive or negative closed parent results. A flat breaks the streak. Reserve these observations for the trigger, then test Short and Long on disjoint older closes. Require complete windows. The trigger contributes no gain or loss to validation PF. A 0/0 Pause path only tests the trigger and parent eligibility. All settlements use actual signed net returns.

Each trigger has five independent durations. For example, Pause/10/-4/-2 skips one eligible open after two losses and Pause/10/-4/-2/5 skips five. Duration one retains the old ID. The first qualifying open in the run consumes the first slot. Subsequent qualifying opens count even if no close intervenes. Duplicate events, missing windows, idle cycles and failed gates consume nothing. A continuing streak cannot repeatedly restart a timer. A different qualifying streak encountered during a pause does not extend it. An already open position stays attached to its original path until it closes.

Supply a distinct set ID per strategy configuration and lane ID per source lane within each symbol, side, family, range and mode. ExecutionPipeline maintains a separate book for each identity. In a book, each full ancestor path has its own admissions, pending orders, closed history and pause state. Equivalent paths share immutable snapshots. Batch groups identical ordered admissions only within the same input set. Both use the same trigger and duration rules. Use pause: false in the pipeline policy, batch policy or StageBook options to compare Last alone. Regenerate cached admissions after updating. Shared modules do not submit exchange orders.

Next uses the same trigger as Pause and admits only the corresponding one to five eligible opens. A disabled pause policy selects Last alone. Final retains its two validation windows.

ExecutionMirror sizing alternatives include axisNet, blockNet1 through blockNet5 (block widths), axisBlockNet1 through axisBlockNet5 and relateActive0 through relateActive5. Each relation retains its own simulated factor until its weighted deficit is exceeded. These alternatives are opt-in. The existing terminal Relate plan now retains loss steps through partial recoveries and exact break-even. Its skipped shadow results cannot repay funded deficits. These are model balances, not venue balances.

Use auditStages on a single set with cost-inclusive net returns to compare realized performance without multiplying trades by path counts. Missing PF comparisons are inconclusive. No forward profit guarantee.
