# CTS-G project instructions

The latest priority is post-Base PF through execution and correct Block behavior.
Keep selected-window qualification separate from later settled results, including
all losses. See `docs/verification/block-postbase-20261109.md` for the Block
floor, partial-fill, fees, notional weighting, lane and fixed-target repairs.
The 52-case offline sensitivity did not establish a profitable Block preset.

The owner's latest requested x01 settings (2026-12-27) are **100 symbols**
(`symbolCap: 100`) and the **lowest volume factor** (`volumeFactor: 0.05`).
They supersede the earlier 80-symbol and 120-symbol requests. They record the
owner's preference, not an active account balance or a verified running
instance.
The requested x01 TP grid starts at step 1 (`setMinStep` and `tpStepMin`) and includes thin Set SL ratios 0.10,
0.15 and 0.20. Base-stage PF caps for TP steps 1–4 are 0.90, 0.90, 0.86 and
0.90; those caps do not carry into Main, Real or Exec. They are configuration
choices, not evidence that these steps are profitable.
The systemwide per-TP minimum-PF factor defaults to 3.0 and accepts 1.0–10.0
in 0.2 increments. Each floor scales with the TP distance; the same factor
steers Auto toward a stated balance between PF and admitted-order coverage.
x01 defines all 150 End / Pause / Next combinations (six End windows × five
Pause values × five Next values) for each Exec Set, but ships them disabled.
The 10-day-selection / 20-day-holdout paper runs did not select a lane that
passed its holdout gate in both the 15-symbol October and 30-symbol November
samples. Enable only after independent evidence supports it. When enabled,
each open lane counts as an independent order and contributes volume, so
aggregate exposure must be checked separately from unique signal count.
Research tests must distinguish nominal sizing from exchange minimum lots;
minimum-volume settings alone do not cap notional after venue rounding.

The explicit Micro TP-range default remains `minPfByRange.micro: 1.01` for
later-stage and execution evaluation when per-step qualification is enabled.
The TP 1–4 Base caps above are separate and may admit Base Sets with PF below
1.0; post-Base validations and executed results must be reported independently.

Read `CLAUDE.md` for the project's execution, stage, accounting and history
contracts. Distinguish simulations and paper-stage figures from confirmed
exchange fills and actual executed profit factor.

2026-11-10 / 11: relation lanes (`relationLanes`: overall / indication / type / range / step lanes of the
post-Base orders, volume ratios for passing lanes) exist and ship **off**; the raise did not help on the two
development windows. Axis has no stable sign across four windows and is unchanged. The shipped Block lowered
the replay on four of four windows and is left on by the owner's choice. The statistics now show executed
parents with against without Block adds and relation raises. See
`docs/verification/relation-lanes-axis-block-20261110.md`. None of this is evidence from an account.
