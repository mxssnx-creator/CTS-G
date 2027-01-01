import { REVERSAL_TACTICS } from "../../shared/cts-reversal/reversal.ts";
import { ExecEndSettings, HourSetsPanel, HourSetsSettings, StageGridPanel, StageGridSettings } from "@/components/stage-grid";
import execIndicationProfiles from "../../presets/exec-indication-profiles.json" with { type: "json" };
import {VolumeRatioSliders} from "../../shared/cts-volume/sliders.tsx";
import {PORTED_CATALOG,DEFAULT_TACTIC_SOURCES,DEFAULT_INVERSE_SOURCES} from "../../shared/cts-indications/catalog.ts";
import { stepPfRows } from "../lib/step-pf-view.ts";
import { AUTO_LOSS_RELATE, DEFAULT_RELATE_CONFIG, RELATE_SOURCES, type RelateConfig } from "@/lib/relate-config";
import { ROUND_AUTO_N_MAX, ROUND_COUNTS, ROUND_OFF, ROUND_STEPS_MAX, ROUND_MULT_MAX, ROUND_PAUSE_MAX, ROUND_RATIO_MAX, ROUND_RELATIONS, ROUND_RELATION_LABEL, blockRoundsMax, blockRoundsOf, roundSteps, withRoundSteps } from "@/lib/block-rounds";
import { RELATIONS, RELATION_LABEL, RELATION_MULT_MAX, RELATION_PF_FLOOR, RELATION_RATIO_MAX, RELATION_ROLE, relationLanesOf, relationMultiple } from "@/lib/relation-lanes";
import { DEFAULT_LAST_N_LANES, WINDOW_GRID_FIELDS, lastNLanes, type LastNLane } from "@/lib/lane-policy";
import { SetsOverview } from "@/components/sets-overview";
import { SignalConfigEditor } from "@/components/signal-config-editor";
import { createFileRoute } from "@tanstack/react-router";
import { SECTION_GROUPS, SECTION_LABEL, groupOf, type SettingsSection } from "@/lib/settings-menu";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  MIN_PF_FLOOR,
  MICRO_RANGE_PF_DEFAULT,
  BLOCK_COUNTS_MAX,
  BLOCK_RATIO_MAX,
  BLOCK_RATIO_MIN,
  BLOCK_RELATIONS,
  blockTable,
  bool,
  DEFAULT_OVERLAY,
  defaultOverlay,
  fetchCtsBundle,
  loadLocalOverlay,
  num,
  overlayFromCts,
  PF_TYPE_DEFAULTS,
  saveOverlay,
  snapSlToTp,
  SL_SET_RATIOS,
  SL_TP_RATIOS,
  TRAIL_VARIANTS,
  VOLUME_SIZING_DIVISOR,
  trailGiveFromArm,
  type CtsSettings,
  type PulseOverlay,
} from "@/lib/config-model";
import { fetchLiveStats, pickView, type LiveStats } from "@/lib/live-stats";
import { formatDuration } from "@/lib/analytics";
import { createSaveGate } from "@/lib/poll";
import { DeskShell } from "@/components/desk-shell";
import { useConnection } from "@/components/connection-provider";
import { CONNS, isConn } from "@/lib/connections";
import { SymbolPicker } from "@/components/symbol-picker";
import { CoveragePanel } from "@/components/coverage-overview";
import { CostEvidencePanel } from "@/components/evidence-panel";
import { secureMinimalPreset } from "@/lib/presets";
import {
  DEFAULT_INDICATION_CONFIG,
  GATE_MIN_PF_DEFAULT,
  INDICATION_TIMEFRAMES,
  INDICATION_SIGNAL_INTERVALS,
  indicationConfigList,
  MAX_SYMBOLS,
  DEFAULT_FORCED_SYMBOLS,
  minMode,
  PAUSE_MAX,
  PAUSE_MODES,
  SET_TYPES,
  staticMinimalPfRatio,
  TP_RANGES,
  LAST_N_FIELDS,
  lastNByRangeOf,
  BLOCK_KINDS,
  blockKindsOf,
  TP_STEP_MAX,
  TP_STEP_DEFAULT_MAX,
  TP_STEP_MIN,
  PF_RATIO_DEFAULT,
  PF_RATIO_MAX,
  minPfRatio,
  holdsByRange,
  manualFloor,
  ratioFloor,
  stageFloors,
  TP_UNIT_PCT,
  LOW_PRICE_SL_DISTANCES,
  PRICE_TRAIL_GAPS,
  priceDistancesOf,
  priceSlDistancesOf,
  TRAIL_SL_RATIOS,
  TRAIL_STEP_CEIL,
  TRAIL_STEP_MAX_DEFAULT,
  tpPctOfStep,
  type IndicationConfig,
  type TrailPick,
  type PauseMode,
  dcaAutoFracsOf,
} from "@/lib/config-model";
import { controlCoverage, hasControlCoverage } from "@/lib/control-coverage";

export const Route = createFileRoute("/settings")({ component: SettingsPage });

type SectionId = SettingsSection;

function slug(text: string): string {
  return "card-" + text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60);
}

/** The page's menus: the top menus with their sections (on a phone only the open menu's sections), then "On this page": a jump to every card of the section. */
function SettingsMenu({ section, onSection, pageRef }: { section: SectionId; onSection: (id: SectionId) => void; pageRef: React.RefObject<HTMLDivElement | null> }) {
  const active = groupOf(section);
  const [open, setOpen] = useState(active);
  useEffect(() => setOpen(active), [active]);
  const [cards, setCards] = useState<Array<{ id: string; title: string }>>([]);
  useEffect(() => {
    const read = () => {
      const els = Array.from(pageRef.current?.querySelectorAll<HTMLElement>("[data-card]") ?? []);
      setCards(els.map((el) => ({ id: el.id, title: el.dataset.card ?? "" })));
    };
    read();
    const t = window.setTimeout(read, 300);        // cards that render after the stats arrive
    return () => window.clearTimeout(t);
  }, [section, pageRef]);
  const openGroup = SECTION_GROUPS.find((g) => g.id === open) ?? SECTION_GROUPS[0];
  return (
    <>
      {/* every section, grouped by its menu (desktop); scrolls away with the page */}
      <nav className="hidden flex-wrap gap-x-4 gap-y-1 lg:flex" aria-label="Settings sections">
        {SECTION_GROUPS.map((g) => (
          <div key={g.id} className="flex min-w-0 items-center gap-1">
            <span className="shrink-0 font-mono text-[10px] uppercase text-muted">{g.label}</span>
            {g.sections.map((id) => (
              <button key={id} type="button" onClick={() => onSection(id)}
                className={`min-h-9 shrink-0 rounded-md px-2.5 text-left text-sm ${section === id ? "bg-bg2 text-fg ring-1 ring-primary" : "text-muted"}`}
                data-section={id} data-testid={`section-${id}`} aria-current={section === id ? "page" : undefined}>
                {SECTION_LABEL[id]}
              </button>
            ))}
          </div>
        ))}
      </nav>
      {/* the sticky bar: top menus, the open menu's submenu, and the cards of this section */}
      <div className="sticky top-0 z-20 -mx-1 space-y-1.5 rounded-radius border border-border bg-bg/95 px-1 py-1.5 backdrop-blur" data-testid="settings-menu">
        <nav className="flex gap-1 overflow-x-auto" aria-label="Settings menus">
          {SECTION_GROUPS.map((g) => (
            <button key={g.id} type="button" onClick={() => { setOpen(g.id); if (!g.sections.includes(section)) onSection(g.sections[0]); }}
              className={`min-h-9 shrink-0 rounded-lg px-3 text-sm font-medium ${active === g.id ? "bg-bg2 text-fg ring-1 ring-primary" : open === g.id ? "bg-bg2 text-fg" : "text-muted"}`}
              data-testid={`menu-${g.id}`} aria-expanded={open === g.id}>
              {g.label}
            </button>
          ))}
        </nav>
        <nav className="flex gap-1 overflow-x-auto" aria-label={`${openGroup.label} submenu`}>
          {openGroup.sections.map((id) => (
            <button key={id} type="button" onClick={() => onSection(id)}
              className={`min-h-8 shrink-0 rounded-md px-2.5 text-sm ${section === id ? "bg-bg2 text-fg ring-1 ring-primary" : "text-muted"}`}
              data-testid={`submenu-${id}`}>
              {SECTION_LABEL[id]}
            </button>
          ))}
        </nav>
        {cards.length > 1 ? (
          <nav className="flex gap-1 overflow-x-auto border-t border-border pt-1.5" aria-label="On this page" data-testid="settings-page-index">
            <span className="shrink-0 self-center font-mono text-[10px] uppercase text-muted">On this page</span>
            {cards.map((c) => (
              <button key={c.id} type="button" className="min-h-8 shrink-0 rounded-md border border-border px-2 text-xs text-muted hover:text-fg"
                onClick={() => document.getElementById(c.id)?.scrollIntoView({ behavior: "smooth", block: "start" })}>
                {c.title}
              </button>
            ))}
          </nav>
        ) : null}
      </div>
    </>
  );
}

function SettingsPage() {
  const { conn } = useConnection();
  const [cts, setCts] = useState<CtsSettings | null>(null);
  const [raw, setRaw] = useState<LiveStats | null>(null);
  const [overlay, setOverlay] = useState<PulseOverlay>(DEFAULT_OVERLAY);
  const [section, setSection] = useState<SectionId>("overview");
  const pageRef = useRef<HTMLDivElement | null>(null);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [ready, setReady] = useState(false);
  const dirtyRef = useRef(false);
  dirtyRef.current = dirty;
  // a poll started before a save must not overwrite the saved values when it returns (see lib/poll.ts)
  const saveGate = useRef(createSaveGate());

  useEffect(() => {
    let alive = true;
    setCts(null);
    setRaw(null);
    setDirty(false);
    dirtyRef.current = false;
    setSaveMsg(null);
    setReady(false);
    const local = loadLocalOverlay(conn);
    setOverlay(overlayFromCts({}, local || {}));
    const pull = async () => {
      const snap = saveGate.current.snapshot();
      const sP = fetchLiveStats(conn);
      const cP = fetchCtsBundle(conn);
      const s = await sP;
      if (!alive) return;
      setRaw(s);
      const c = await cP;
      if (!alive) return;
      setCts(c.cts);
      if (!dirtyRef.current && saveGate.current.fresh(snap)) {
        const stored = loadLocalOverlay(conn);
        setOverlay(overlayFromCts(c.cts ?? {}, { ...(stored || {}), ...(c.overlay || {}) }));
      }
      setReady(true);
    };
    let timer: ReturnType<typeof setTimeout> | null = null;
    const chain = async () => {
      await pull();
      if (alive) timer = setTimeout(chain, 4000);
    };
    void chain();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [conn]);
  const stats = pickView(raw, conn);

  const patch = <K extends keyof PulseOverlay>(k: K, v: PulseOverlay[K]) => {
    dirtyRef.current = true;
    setOverlay((o) => ({ ...o, [k]: v }));
    setDirty(true);
    setSaveMsg(null);
  };

  const coord = (cts?.coordination_settings ?? cts?.coordinationSettings ?? {}) as Record<
    string,
    unknown
  >;
  const strategies = (cts?.strategies ?? {}) as {
    main?: Record<string, { enabled?: boolean; min_profit_factor?: number; max_drawdown_time?: number; max_positions?: number }>;
    mainTradePfRatioSemantics?: string;
  };
  const defaultMinPf = num(strategies.main?.real?.min_profit_factor ?? cts?.realProfitFactor, GATE_MIN_PF_DEFAULT);
  const table = useMemo(
    () => blockTable(overlay.blockVolumeRatio, overlay.blockProfitFactorRatio, defaultMinPf, 1),
    [overlay.blockVolumeRatio, overlay.blockProfitFactorRatio, defaultMinPf],
  );

  const onSave = async (target = conn) => {
    if (target === "overall") {
      setSaveMsg("Pick Live or VST to save");
      return;
    }
    if (!ready) {
      setSaveMsg("Wait for overlay to load");
      return;
    }
    setSaving(true);
    saveGate.current.mark();   // polls that started before this save are now stale
    const r = await saveOverlay(overlay, target);
    setSaving(false);
    setSaveMsg(r.detail);
    if (r.ok) {
      dirtyRef.current = false;
      setDirty(false);
      if (r.overlay) setOverlay((o) => overlayFromCts(cts ?? {}, { ...o, ...r.overlay }));
    }
  };

  return (
    <DeskShell
      live={Boolean(stats?.running && !stats?.halted && !stats?.paused)}
      stale={Boolean(stats?.stale)}
      mode={stats?.paused ? "PAUSED" : stats?.mode}
      paused={Boolean(stats?.paused || stats?.haltReason === "paused")}
      statsType={stats?.connType}
      statsId={stats?.connection}
    >
      <div className="flex flex-col gap-4">
        <SettingsMenu section={section} onSection={setSection} pageRef={pageRef} />
        <div ref={pageRef} className="min-w-0 flex-1 space-y-4">
          <LiveApplied conn={conn} stats={stats} overlay={overlay} dirty={dirty} />
          {section === "overview" && (
            <Card title="Secure, Minimal" hint="Saved run preset · load it here, review it, then save to the selected connection">
              <p className="text-sm text-muted">
                Scans up to 50 symbols with at most two positions, 1× leverage, strict balance-relative sizing,
                a 3% modeled stop-plus-cost filter and a 3% session drawdown halt. Exchange minimums that exceed
                the entry budget are skipped. Actual fills and account losses can exceed modeled limits.
              </p>
              <button
                type="button"
                data-testid="load-secure-minimal"
                onClick={() => {
                  dirtyRef.current = true;
                  setOverlay(secureMinimalPreset());
                  setDirty(true);
                  setSaveMsg("Secure, Minimal loaded · unsaved");
                }}
                className="min-h-11 rounded-lg border border-primary px-4 text-sm text-fg"
              >
                Load Secure, Minimal
              </button>
            </Card>
          )}
          {section === "overview" && (
            <Card title="Coverage · controls · live overviews" hint="Scan, packs, indication types, block counts, set families, recon and order protection — all live">
              <CoveragePanel live={stats} />
              <Grid>
                <EnableSlider label="Indications" on={overlay.stratIndications} onChange={(v) => patch("stratIndications", v)} />
                <EnableSlider label="Normal Set entries" on={overlay.stratNormal} hint="Off disables new Normal entries; internal paper Sets and enabled additional strategy types continue processing." onChange={(v) => patch("stratNormal", v)} />
                <StrategyRangeProcessing value={overlay.strategyProcessingByRange} onChange={v=>patch("strategyProcessingByRange",v)} />
                <EnableSlider label="General pulse" on={overlay.stratGeneral} onChange={(v) => patch("stratGeneral", v)} />
                <EnableSlider label="Short Range" on={overlay.stratShortRange} onChange={(v) => patch("stratShortRange", v)} />
                <EnableSlider label="Trend (Sets and Base evaluation)" on={overlay.stratTrend} onChange={(v) => patch("stratTrend", v)} />
                <EnableSlider label="Breakout (Sets and Base evaluation)" on={overlay.stratBreakout} onChange={(v) => patch("stratBreakout", v)} />
                <EnableSlider label="Reversion (Sets and Base evaluation)" on={overlay.stratReversion} onChange={(v) => patch("stratReversion", v)} />
                <EnableSlider label="Flow (Sets and Base evaluation)" on={overlay.stratFlow} onChange={(v) => patch("stratFlow", v)} />
                <EnableSlider label="Multi (Sets and Base evaluation)" on={overlay.stratMulti} onChange={(v) => patch("stratMulti", v)} />
                <EnableSlider label="Signals (each source x range x timeframe its own pack)" on={overlay.stratSignals} hint="CTS-A-O sources (ema-cross, macd-cross, rsi, donchian, bb, cci, obv) as Set packs through Base, Main, Real and the lanes; floor minPfSignals." onChange={(v) => patch("stratSignals", v)} />
                <EnableSlider label="Block" on={overlay.stratBlock && overlay.blockEnabled} onChange={(v) => { patch("stratBlock", v); patch("blockEnabled", v); }} />
                <EnableSlider label="Trailing" on={overlay.stratTrailing} hint="Off disables trailing Sets, peak-following and recalculation. Existing protective stops remain managed." onChange={(v) => patch("stratTrailing", v)} />
                <EnableSlider label="DCA" on={overlay.dcaEnabled === true && overlay.stratDca === true} onChange={(v) => { patch("dcaEnabled", v); patch("stratDca", v); }} />
                <EnableSlider label="Control orders" on={overlay.controlOrders} onChange={(v) => patch("controlOrders", v)} />
                <EnableSlider label="Historic sets" on={overlay.histEnabled} onChange={(v) => patch("histEnabled", v)} />
                <EnableSlider label="Exit coordinator" on={overlay.exitEnabled} onChange={(v) => patch("exitEnabled", v)} />
              </Grid>
              {overlay.stratSignals && (
                <div className="mt-3">
                  <div className="mb-1 text-sm font-medium">Signals packs</div>
                  <SignalConfigEditor value={overlay.signalConfigs} onChange={(v) => patch("signalConfigs", v)} />
                </div>
              )}
              <p className="text-sm text-muted">
                These sliders write the overlay. Save on Live or VST persists every field — including DCA steps, modules and symbol universe — and the engine reloads the file.
              </p>
            </Card>
          )}
          {section === "connection" && (
            <Card title="Connection" hint={connHint(conn, stats)}>
              <Grid>
                <KV k="Selected" v={CONNS[conn].label} />
                <KV k="Name" v={CONNS[conn].name} />
                <KV k="Exchange" v={String(stats?.exchange ?? CONNS[conn].exchange)} />
                <KV k="Mode" v={String(stats?.mode ?? "—")} />
                <KV k="Position mode" v={String(cts?.position_mode ?? "hedge")} />
                <KV k="Margin" v={String(cts?.margin_mode ?? "cross")} />
                <KV k="Leverage % (CTS)" v={`${num(cts?.leveragePercentage, 100)}%`} />
                <KV k="Maximal leverage" v={bool(cts?.useMaximalLeverage) ? "on" : "off"} />
                <KV k="Live requested" v={bool(cts?.live_trade_requested) ? "yes" : "no"} />
                <KV k="CTS engine live flag" v={bool(cts?.live_trading_enabled) ? "on" : "off"} />
                <KV k="Close-only" v={bool(cts?.useSystemCloseOnly) ? "on" : "off"} />
                <KV k="PF semantics" v={String(cts?.mainTradePfRatioSemantics ?? "position-cost-net-v3")} />
                <KV k="Settings version" v={String(cts?.settings_version ?? "—")} />
                <KV k="Updated" v={String(cts?.updated_at ?? "—")} />
                <KV k="Pulse running" v={stats?.paused ? "paused" : stats?.running && !stats?.halted ? "yes" : stats?.haltReason || "halted"} />
                <KV k="Scan" v={`${fmtNum(stats?.scanMs, 1)} ms · cycle ${stats?.cycle ?? "—"}`} />
                <KV k="Configured volume factor" v={String(num(stats?.volumeFactor ?? overlay.volumeFactor, 0.05))} />
                <KV k="Effective volume factor" v={(stats?.sizingVolumeFactor ?? overlay.volumeFactor / VOLUME_SIZING_DIVISOR).toFixed(3)} />
                <KV k="Unit" v={String(stats?.unit ?? CONNS[conn].unit)} />
              </Grid>
              <p className="text-sm text-muted">
                This desk is independent of the CTS engine. Overlay saves apply only to the selected connection —
                Overall is a mixed view and will not write either book.
              </p>
            </Card>
          )}

          {section === "profit" && (
            <Card
              title="Profit factor · PositionCost"
              hint="PF = net gains ÷ net losses over the selected window"
            >
              <CostEvidencePanel stats={stats} />
              <Grid>
                <Num label="Fallback taker fee" value={overlay.takerFeeRate * 100}
                  min={0} max={5} step={0.001} unit="%"
                  hint="Used when the exchange has not supplied a current fee rate."
                  onChange={(v) => patch("takerFeeRate", v / 100)} />
                <Num label="Fallback maker fee" value={overlay.makerFeeRate * 100}
                  min={0} max={5} step={0.001} unit="%"
                  hint="Maker requires confirmed maker liquidity; LIMIT alone is not evidence."
                  onChange={(v) => patch("makerFeeRate", v / 100)} />
                <Num label="Paper slippage allowance" value={overlay.slippageFeeRatio * 100}
                  min={0} max={1000} step={1} unit="% of fees"
                  hint="Default 10%. The actual execution return already reflects the fill price."
                  onChange={(v) => patch("slippageFeeRatio", v / 100)} />
                <Slider
                  label="Min PF"
                  value={overlay.minPf}
                  min={MIN_PF_FLOOR}
                  max={2.3}
                  step={0.02}
                  hint={pfHint(overlay.minPf, overlay.positionCostPct)}
                  onChange={(v) => patch("minPf", v)}
                />
                <Toggle
                  label="Windows follow the overall validation N (PF, Set PF, Exit PF, SL:TP and trail recalc)"
                  on={overlay.windowsLinked !== false}
                  onChange={(v) => patch("windowsLinked", v)}
                />
                <Slider
                  label="PF window (own N when windows are unlinked)"
                  value={overlay.pfWindow}
                  min={8}
                  max={50}
                  step={1}
                  hint="Last N closed trades for the average Result-R."
                  onChange={(v) => patch("pfWindow", v)}
                />
                <PfWindowControls overlay={overlay} patch={patch} stats={stats} />
              </Grid>
              <div className="grid gap-3 sm:grid-cols-3">
                <KV k="PF 1.00" v="Net gains equal net losses" />
                <KV k="PF 1.10" v="Net gains are 1.10× net losses" />
                <KV
                  k={`Last ${overlay.pfWindow} live`}
                  v={pfLive(stats, overlay)}
                />
              </div>
              <p className="text-sm text-muted">
                Gates use profit factor after costs. Result-R and its return score are separate metrics.
                A selected paper PF and an executed PF measure different trades.
              </p>
            </Card>
          )}

          {section === "risk" && (
            <Card title="Set grid · TP and SL include PositionCost" hint="Every ratio below runs as its own Set, for every TP step and pack. Read-only.">
              <div className="flex flex-wrap gap-2 font-mono text-xs">
                {SL_SET_RATIOS.map((r) => (
                  <span key={r} className="rounded-md border border-border px-2 py-1 text-muted">
                    {r.toFixed(2)}
                  </span>
                ))}
              </div>
              <p className="font-mono text-xs text-muted">
                TP = {overlay.positionCostPct}% + k × {TP_UNIT_PCT}%. SL = {overlay.positionCostPct}% + k × {TP_UNIT_PCT}% × ratio, subject to the minimum stop. A stop also incurs trading costs at settlement.
              </p>
            </Card>
          )}
          {section === "risk" && (
            <Card title="Live SL:TP pick" hint="Live variant pick (auto-recalc) · grid 0.3–1.5 step 0.3 · separate from the Set grid below">
              <div className="flex flex-wrap gap-2">
                {SL_TP_RATIOS.map((r) => {
                  const active = Math.abs(overlay.slToTpRatio - r) < 1e-9;
                  const tp = overlay.positionCostPct * overlay.tpCostRatio;
                  const sl = tp * r;
                  return (
                    <button
                      key={r}
                      type="button"
                      data-ratio={r}
                      onClick={() => patch("slToTpRatio", snapSlToTp(r))}
                      className={`min-h-11 min-w-20 rounded-lg border px-3 py-2 font-mono text-sm ${
                        active ? "border-primary bg-primary-dim/40 text-fg" : "border-border text-muted"
                      }`}
                    >
                      <div>{r.toFixed(1)}</div>
                      <div className="text-[10px] tracking-wide uppercase">
                        RR {(1 / r).toFixed(2)} · SL {sl.toFixed(2)}%
                      </div>
                    </button>
                  );
                })}
              </div>
              <Grid>
                <Toggle label="Auto-recalc SL:TP" on={overlay.slToTpAuto} onChange={(v) => patch("slToTpAuto", v)} />
                <Slider
                  label="Recalc min samples"
                  value={overlay.slToTpRecalcN}
                  min={8}
                  max={20}
                  step={1}
                  hint="Last-N closes tagged with that ratio"
                  onChange={(v) => patch("slToTpRecalcN", v)}
                />
                <Slider
                  label="Recalc every N closes"
                  value={overlay.slToTpRecalcEvery}
                  min={3}
                  max={30}
                  step={1}
                  onChange={(v) => patch("slToTpRecalcEvery", v)}
                />
                <Slider label="SL min" value={overlay.slMinPct} min={0.05} max={1} step={0.01} unit="%" onChange={(v) => patch("slMinPct", v)} />
                <Slider label="SL max" value={overlay.slMaxPct} min={0.2} max={3} step={0.05} unit="%" onChange={(v) => patch("slMaxPct", v)} />
                <Slider label="TP min" value={overlay.tpMinPct} min={0.1} max={2} step={0.05} unit="%" onChange={(v) => patch("tpMinPct", v)} />
                <Slider label="TP max" value={overlay.tpMaxPct} min={0.4} max={6} step={0.05} unit="%" onChange={(v) => patch("tpMaxPct", v)} />
                <Slider
                  label="TP × PositionCost"
                  value={overlay.tpCostRatio}
                  min={1}
                  max={20}
                  step={1}
                  hint={`Default 5× → ${(overlay.positionCostPct * overlay.tpCostRatio).toFixed(2)}% TP`}
                  onChange={(v) => patch("tpCostRatio", v)}
                />
                <Slider label="Base TP" value={overlay.tpPct} min={0.2} max={4} step={0.05} unit="%" onChange={(v) => patch("tpPct", v)} />
              </Grid>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="font-mono text-xs text-muted">
                    <tr>
                      <th className="pb-2 font-medium">Ratio</th>
                      <th className="pb-2 font-medium">RR</th>
                      <th className="pb-2 font-medium">SL %</th>
                      <th className="pb-2 font-medium">TP %</th>
                      <th className="pb-2 font-medium">Win needed</th>
                    </tr>
                  </thead>
                  <tbody>
                    {SL_TP_RATIOS.map((r) => {
                      const tp = overlay.positionCostPct * overlay.tpCostRatio;
                      const sl = tp * r;
                      const wr = sl / (sl + tp);
                      const on = Math.abs(overlay.slToTpRatio - r) < 1e-9;
                      return (
                        <tr key={r} className={`border-t border-border font-mono ${on ? "text-primary" : ""}`}>
                          <td className="py-1.5">{r.toFixed(1)}</td>
                          <td className="py-1.5">{(1 / r).toFixed(2)}</td>
                          <td className="py-1.5">{sl.toFixed(2)}</td>
                          <td className="py-1.5">{tp.toFixed(2)}</td>
                          <td className="py-1.5">{(wr * 100).toFixed(0)}%</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <p className="text-sm text-muted">
                Active {overlay.slToTpRatio.toFixed(2)} · TP {(overlay.positionCostPct * overlay.tpCostRatio).toFixed(2)}% × ratio → SL{" "}
                {(overlay.positionCostPct * overlay.tpCostRatio * overlay.slToTpRatio).toFixed(2)}%. Auto picks the ratio with the best last-{overlay.slToTpRecalcN} PositionCost score.
              </p>
            </Card>
          )}

          {section === "packs" && (
            <Card title="Strategy types" hint="Each type runs independently · sliders ON=1 OFF=0">
              <Grid>
                <EnableSlider label="Indications" on={overlay.stratIndications} hint="State/Direction/Move/Active/Common/Signals" onChange={(v) => patch("stratIndications", v)} />
                <EnableSlider label="General pulse" on={overlay.stratGeneral} hint="score() pack" onChange={(v) => patch("stratGeneral", v)} />
                <EnableSlider label="Block strategy" on={overlay.stratBlock && overlay.blockEnabled} hint="all counts, 0 = unlimited" onChange={(v) => { patch("stratBlock", v); patch("blockEnabled", v); }} />
                <EnableSlider label="Trailing" on={overlay.stratTrailing} hint="independent trail Sets" onChange={(v) => patch("stratTrailing", v)} />
                <EnableSlider label="DCA" on={overlay.dcaEnabled === true && overlay.stratDca === true} hint="independent steps" onChange={(v) => { patch("dcaEnabled", v); patch("stratDca", v); }} />
              </Grid>
              <p className="text-sm text-muted">
                Indications and general run in parallel for entries. Block adds on a live parent for every count (max stack {overlay.blockMaxStack || "unlimited"}).
                Trailing only moves SL after min-step. Last-{overlay.pfWindow} PositionCost PF must pass before any new risk.
              </p>
            </Card>
          )}

          {section === "packs" && <Card title="Relational volume · Indication types"><VolumeRatioSliders overall value={overlay.relationalVolumeRatios} onChange={v=>patch("relationalVolumeRatios",v)} buckets={{indicationTypes:["general","indications","trend","break","revert","volume","price","tactic","inverse"]}}/></Card>}
          {section === "packs" && <Card title="Tactic / Inverse" hint="Independent CTS-A-O source calculations. Decline level, spacing, recovery and tactic are separate source identities. Every source keeps its own strategy configurations and Base/Main/Real qualification after costs."><PortedIndicationEditor value={overlay.indicationConfigs} onChange={v=>patch("indicationConfigs",v)}/></Card>}
          {section === "packs" && (
            <Card
              title="Indications by range"
              hint="Each entry builds indications from library families x ranges x timeframes x relations; every name it makes is its own strategy with its own Sets and its own Base validation, with this entry's TP-step range, SL ratios, types and pause. Combinations the library does not know are dropped and listed below. A wide entry multiplies the Set count: keep ranges and steps narrow."
            >
              <button type="button" className="mb-3 rounded border border-border px-3 py-2 text-sm"
                onClick={() => patch("indicationConfigs", indicationConfigList([
                  ...overlay.indicationConfigs.filter(entry => entry.label !== "Trend-Reversal"),
                  { ...structuredClone(DEFAULT_INDICATION_CONFIG), label: "Trend-Reversal",
                    families: REVERSAL_TACTICS.map(tactic => "trrev" + tactic.id), ranges: [6, 10, 16],
                    timeframes: [1, 5], relations: [""], stepMin: 5, stepMax: 10, slRatios: [.6, 1, 1.5] },
                ]))}>Add Trend-Reversal configurations</button>
              <IndicationConfigEditor
                value={overlay.indicationConfigs}
                onChange={(v) => patch("indicationConfigs", v)}
                report={stats?.sets?.indicationConfigs}
              />
            </Card>
          )}

          {section === "sets" && <Card title="Strategy processing · overall and by range" hint="Normal off retains calculation for the configured additional strategies. Trailing off disables trailing throughout the selected scope.">
            <Grid><EnableSlider label="Normal" on={overlay.stratNormal} onChange={v=>patch("stratNormal",v)} /><EnableSlider label="Trailing" on={overlay.stratTrailing} onChange={v=>patch("stratTrailing",v)} /><StrategyRangeProcessing value={overlay.strategyProcessingByRange} onChange={v=>patch("strategyProcessingByRange",v)} /></Grid>
          </Card>}
          {section === "sets" && <Card title="Relational volume · Strategy types & Ranges"><VolumeRatioSliders value={overlay.relationalVolumeRatios} onChange={v=>patch("relationalVolumeRatios",v)} buckets={{strategies:["normal","trailing","exit","axis","block","dca"],ranges:["micro","minimal","short","normal","long","wide","signals","exit"]}}/></Card>}
          {section === "sets" && <SetsOverview stats={stats} />}
          {section === "sets" && (
            <Card
              title="Long and short are independent"
              hint="Split (default): every Set exists once per trade direction. The long Set trades long signals only and the short Set short signals only, each with its own lane, tape, Base/Main/Real windows, pause after success and learned minimum PF, so one direction never moves the other's verdict. A signal is judged only by a Set of its direction. Both: one Set trades both directions and its single position couples them. Split doubles the Set count; the replay work grows far less, because every entry bar belongs to one side."
            >
              <Grid>
                <Toggle
                  label="Independent long and short Sets"
                  on={overlay.directionMode !== "both"}
                  onChange={(v) => patch("directionMode", v ? "split" : "both")}
                />
              </Grid>
            </Card>
          )}
          {section === "sets" && (
            <Card
              title="Pause after a close"
              hint="After a WINNING close (net of PositionCost above zero) a Set lane rests at least this long before its next entry, on top of the cooldown. Auto Mode picks the pause for every indication and symbol from a few reference Sets of that indication, using only results that closed before the moment of the choice; it needs enough orders and a clear lead over no extra rest, else the cooldown alone applies. A pause per indication below overrides the mode. Replay and live use the same rule."
            >
              <Grid>
                <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
                  <span className="font-mono text-xs text-muted">Mode</span>
                  <select
                    className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                    value={overlay.pauseMode}
                    onChange={(e) => patch("pauseMode", (PAUSE_MODES as string[]).includes(e.target.value) ? (e.target.value as PauseMode) : "off")}
                    data-testid="pause-mode"
                  >
                    <option value="off">off (cooldown only)</option>
                    <option value="auto">auto (best pause per indication and symbol)</option>
                    <option value="fixed">fixed (the same pause for every indication)</option>
                  </select>
                </label>
                <Slider
                  label="Fixed pause"
                  value={overlay.pauseFixedMin}
                  min={0}
                  max={PAUSE_MAX}
                  step={1}
                  unit=" min"
                  hint={overlay.pauseMode === "fixed" ? "rest after every winning close" : "used in fixed mode"}
                  onChange={(v) => patch("pauseFixedMin", v)}
                />
                <Slider
                  label="Auto: orders judged (max)"
                  value={overlay.pauseAutoMax}
                  min={10}
                  max={500}
                  step={5}
                  hint="newest pooled reference orders read per candidate"
                  onChange={(v) => patch("pauseAutoMax", v)}
                />
                <Slider
                  label="Auto: orders needed (min)"
                  value={overlay.pauseAutoMin}
                  min={8}
                  max={500}
                  step={1}
                  hint="below this a candidate cannot replace no extra rest"
                  onChange={(v) => patch("pauseAutoMin", v)}
                />
                <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
                  <span className="font-mono text-xs text-muted">Learned per</span>
                  <select
                    className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                    value={overlay.pauseScope}
                    onChange={(e) => patch("pauseScope", e.target.value === "range" ? "range" : "pack")}
                    data-testid="pause-scope"
                  >
                    <option value="pack">indication, symbol and direction</option>
                    <option value="range">indication, Set type, TP range, symbol and direction</option>
                  </select>
                </label>
                <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
                  <span className="font-mono text-xs text-muted">After a losing close</span>
                  <select
                    className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                    value={overlay.pauseLoss}
                    onChange={(e) => patch("pauseLoss", (PAUSE_MODES as string[]).includes(e.target.value) ? (e.target.value as PauseMode) : "off")}
                    data-testid="pause-loss"
                  >
                    <option value="off">off (cooldown only)</option>
                    <option value="auto">auto (learned from what followed losses)</option>
                    <option value="fixed">fixed</option>
                  </select>
                </label>
                {overlay.pauseLoss === "fixed" && <Slider
                  label="Fixed pause after a loss"
                  value={overlay.pauseLossFixedMin}
                  min={0}
                  max={PAUSE_MAX}
                  step={1}
                  unit=" min"
                  onChange={(v) => patch("pauseLossFixedMin", v)}
                />}
              </Grid>
              <Grid>
                <CsvField
                  label="Auto candidates (minutes)"
                  value={overlay.pauseCandidates.join(", ")}
                  hint={`whole minutes 1-${PAUSE_MAX}`}
                  onCommit={(t) => patch("pauseCandidates", t.split(/[,;\s]+/).map((x) => Math.round(Number(x))).filter((x) => x >= 1 && x <= PAUSE_MAX))}
                />
                <CsvField
                  label="Pause per indication (pack=minutes)"
                  value={Object.entries(overlay.pausePack).map(([k, m]) => `${k}=${m}`).join(", ")}
                  hint="e.g. general=15, extra.donch_n8_t5=30; wins over the mode"
                  onCommit={(t) => {
                    const out: Record<string, number> = {};
                    for (const part of t.split(",")) {
                      const [k, m] = part.split("=").map((x) => x.trim());
                      const n = Math.round(Number(m));
                      if (k && Number.isFinite(n) && n > 0) out[k] = Math.min(PAUSE_MAX, n);
                    }
                    patch("pausePack", out);
                  }}
                />
              </Grid>
              <PauseChosen stats={stats} />
            </Card>
          )}
          {section === "sets" && (
            <Card
              title="Hold time per step"
              hint="Hold time on: positions leave on a time exit of their own. Auto Mode picks it for every Set (pack × range × step, trailing pair) from that Set's own last orders (as many as it has, at most the limit); a step with its manual hold on keeps the manual value. Steps 1–5 allow 5–50 minutes and steps 6–12 allow 5–350 minutes. Replay and live use the same hold."
            >
              <Grid>
                <Toggle label="Hold time" on={overlay.holdEnabled !== false} onChange={(v) => patch("holdEnabled", v)} />
                <Toggle label="Auto Mode (best hold per Set, never on trailing Sets; off by default: measured worse than no hold)" on={overlay.holdEnabled !== false && overlay.holdAuto !== false} onChange={(v) => patch("holdAuto", v)} />
                <Slider
                  label="Auto: orders judged (max)"
                  value={overlay.holdAutoMax ?? 50}
                  min={10}
                  max={50}
                  step={1}
                  hint={`last ${overlay.holdAutoMax ?? 50} orders of the Set at most`}
                  onChange={(v) => patch("holdAutoMax", v)}
                />
                <Slider
                  label="Auto: orders needed (min)"
                  value={overlay.holdAutoMin ?? 10}
                  min={3}
                  max={50}
                  step={1}
                  hint={`below ${overlay.holdAutoMin ?? 10} orders a Set keeps the global stop`}
                  onChange={(v) => patch("holdAutoMin", v)}
                />
                <Slider
                  label="Auto: decide again after N orders"
                  value={overlay.holdAutoEvery}
                  min={0}
                  max={100}
                  step={1}
                  hint={overlay.holdAutoEvery ? `the Set keeps its hold until ${overlay.holdAutoEvery} further orders have closed` : "0 = at every entry"}
                  onChange={(v) => patch("holdAutoEvery", v)}
                />
              </Grid>
              <Grid>
                <CsvField
                  label="Default hold per TP range (range=minutes)"
                  value={Object.entries(overlay.holdByRange).map(([k, m]) => `${k}=${m}`).join(", ")}
                  hint={`${TP_RANGES.map((r) => r.id).join(", ")}; missing = the global time stop. Auto starts from it. Trailing Sets have none`}
                  onCommit={(t) => patch("holdByRange", Object.fromEntries(Object.entries(holdsByRange(Object.fromEntries(t.split(",").map((x) => x.split("=").map((y) => y.trim())).filter((x) => x.length === 2)))).map(([k, m]) => [k, m[0]])))}
                />
                <CsvField
                  label="Auto candidates per TP range (range=min/min/min)"
                  value={Object.entries(overlay.holdCandidatesByRange).map(([k, m]) => `${k}=${m.join("/")}`).join(", ")}
                  hint="e.g. micro=5/10/20/40; missing = the step tables"
                  onCommit={(t) => patch("holdCandidatesByRange", holdsByRange(Object.fromEntries(t.split(",").map((x) => x.split("=").map((y) => y.trim())).filter((x) => x.length === 2).map(([k, m]) => [k, m.split("/")]))))}
                />
              </Grid>
              <div className="grid gap-2 sm:grid-cols-2" data-testid="step-hold">
                {Array.from({ length: 12 }, (_, i) => {
                  const step = i + 1;
                  const [lo, hi] = step <= 5 ? [5, 50] : [5, 350];
                  const on = overlay.stepHoldOn?.[i] === true;
                  const raw = Number(overlay.stepHoldMin?.[i] ?? lo);
                  const minutes = Math.max(lo, Math.min(hi, Math.round(raw)));
                  const setAt = <T,>(arr: T[] | undefined, v: T, fill: T): T[] => {
                    const next = Array.from({ length: 12 }, (_, j) => (arr?.[j] ?? fill));
                    next[i] = v;
                    return next;
                  };
                  return (
                    <div key={step} className="rounded-lg border border-border bg-bg2 px-3 py-2" data-testid={`step-hold-${step}`}>
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-mono text-xs">Step {step}</span>
                        <label className="flex items-center gap-2 font-mono text-xs text-muted">
                          <input
                            type="checkbox"
                            checked={on}
                            data-testid={`step-hold-on-${step}`}
                            onChange={(e) => patch("stepHoldOn", setAt(overlay.stepHoldOn, e.target.checked, false))}
                          />
                          hold {on ? "on" : "off"}
                        </label>
                        <span className="font-mono text-xs">{on ? `${minutes} min` : "global"}</span>
                      </div>
                      <input
                        type="range"
                        className="mt-2 w-full"
                        min={lo}
                        max={hi}
                        step={1}
                        value={minutes}
                        disabled={!on}
                        data-testid={`step-hold-min-${step}`}
                        aria-label={`Step ${step} hold minutes`}
                        onChange={(e) => patch("stepHoldMin", setAt(overlay.stepHoldMin, Number(e.target.value), lo))}
                      />
                    </div>
                  );
                })}
              </div>
            </Card>
          )}
          {section === "sets" && (
            <Card
              title="Independent Sets · 1m historic"
              hint="Each pack × SL:TP × TP-step (2–30 × position cost) is its own book. Sets below Minimal Step Range are not calculated. Live losses raise min step to the count of positive/successful fills."
            >
              <Grid>
                <Toggle label="Historic 1m replay" on={overlay.histEnabled} onChange={(v) => patch("histEnabled", v)} />
                <Toggle label="Base gate (always on: entries open only under a Base-validated Set)" on={true} onChange={() => patch("setUseHistoricGate", true)} />
                <Slider
                  label="Lookback bars"
                  value={overlay.histLookbackBars}
                  min={120}
                  max={20160}
                  step={60}
                  hint={`${overlay.histLookbackBars} × 1m = ${(overlay.histLookbackBars / 60).toFixed(1)}h`}
                  onChange={(v) => patch("histLookbackBars", v)}
                />
                <Slider
                  label="Min bars"
                  value={overlay.histMinBars}
                  min={60}
                  max={480}
                  step={20}
                  onChange={(v) => patch("histMinBars", v)}
                />
                <Slider
                  label="Warmup bars"
                  value={overlay.histWarmup}
                  min={16}
                  max={80}
                  step={2}
                  onChange={(v) => patch("histWarmup", v)}
                />
                <Slider
                  label="Refresh"
                  value={overlay.histRefreshS}
                  min={30}
                  max={600}
                  step={10}
                  unit="s"
                  onChange={(v) => patch("histRefreshS", v)}
                />
                <Slider
                  label="PF window"
                  value={overlay.setPfWindow}
                  min={8}
                  max={40}
                  step={1}
                  hint="Last N historic+live fills for PositionCost PF"
                  onChange={(v) => patch("setPfWindow", v)}
                />
                <Slider
                  label="Deact window"
                  value={overlay.setDeactN}
                  min={10}
                  max={80}
                  step={1}
                  hint="Latest N live fills · overall average loss deactivates that Set"
                  onChange={(v) => patch("setDeactN", v)}
                />
                <Slider
                  label="Min TP step"
                  value={overlay.setMinStep}
                  min={TP_STEP_MIN}
                  max={TP_STEP_MAX}
                  step={1}
                  hint={`Step ${overlay.setMinStep} targets ${(overlay.positionCostPct + tpPctOfStep(overlay.setMinStep)).toFixed(3)}% including PositionCost.`}
                  onChange={(v) => patch("setMinStep", Math.max(TP_STEP_MIN, Math.min(TP_STEP_MAX, Math.round(v))))}
                />
                <Slider
                  label="Target after costs up to TP step"
                  value={overlay.tpAddCost}
                  min={1}
                  max={TP_STEP_MAX}
                  step={1}
                  hint={`Steps 1–${overlay.tpAddCost} place the target at step × ${TP_UNIT_PCT}% plus PositionCost, so a win keeps the full step. Step 1 always does.`}
                  onChange={(v) => patch("tpAddCost", Math.max(1, Math.min(TP_STEP_MAX, Math.round(v))))}
                />
                <Slider
                  label="Step max"
                  value={overlay.setStepMax}
                  min={2}
                  max={TP_STEP_MAX}
                  step={1}
                  hint={`Upper net TP step k. Default ${TP_STEP_DEFAULT_MAX} (${tpPctOfStep(TP_STEP_DEFAULT_MAX).toFixed(1)}%). Range ${TP_STEP_MIN}–${TP_STEP_MAX}.`}
                  onChange={(v) => patch("setStepMax", Math.max(overlay.setMinStep || TP_STEP_MIN, Math.min(TP_STEP_MAX, Math.round(v))))}
                />
                <Toggle
                  label="Adapt min step from live"
                  on={overlay.setStepAdapt === true}
                  onChange={(v) => patch("setStepAdapt", v)}
                />
                {TP_RANGES.map((r) => (
                  <Toggle
                    key={r.id}
                    label={`${r.label} range · net TP ${tpPctOfStep(r.lo).toFixed(1)}–${tpPctOfStep(r.hi).toFixed(1)}%${r.id === "wide" ? " (on extends the grid past Step max to 5.0 %)" : ""}`}
                    on={(overlay.tpRanges ?? {})[r.id] ?? r.id !== "wide"}
                    onChange={(v) => patch("tpRanges", { ...overlay.tpRanges, [r.id]: v })}
                  />
                ))}
                {TP_RANGES.map((r) => (
                  <Slider
                    key={`slmax-${r.id}`}
                    label={`${r.label} range · largest SL ratio (0 = no limit)`}
                    value={(overlay.slMaxByRange ?? {})[r.id] ?? 0}
                    min={0}
                    max={3.5}
                    step={0.25}
                    hint={`Sets of TP ${tpPctOfStep(r.lo).toFixed(1)}–${tpPctOfStep(r.hi).toFixed(1)}% are built only with SL ratio up to this. Default: Long and Wide 1.0, Medium none.`}
                    onChange={(v) => {
                      const next = { ...(overlay.slMaxByRange ?? {}) };
                      if (v < 0.2) delete next[r.id];
                      else next[r.id] = Math.round(v * 4) / 4;
                      patch("slMaxByRange", next);
                    }}
                  />
                ))}
                <details className="col-span-full">
                  <summary className="cursor-pointer">Maximum SL/TP by step</summary>
                  <p className="text-xs text-muted">Zero keeps the range settings. A step ceiling also checks the effective stop after minimum distance. Absolute price and trailing grids keep their own rules.</p>
                  <div className="grid gap-3 md:grid-cols-2">
                    {Array.from({ length: TP_STEP_MAX - TP_STEP_MIN + 1 }, (_, i) => i + TP_STEP_MIN).map((step) => (
                      <Slider key={step} label={`TP ${step} · ${tpPctOfStep(step).toFixed(1)}%`}
                        min={0} max={5} step={0.05} value={overlay.slMaxByStep?.[step] ?? 0}
                        onChange={(v) => {
                          const next = { ...overlay.slMaxByStep };
                          if (v < 0.05) delete next[step];
                          else next[step] = Math.round(v * 100) / 100;
                          patch("slMaxByStep", next);
                        }} />
                    ))}
                  </div>
                </details>
                <div className="col-span-full mt-2 font-mono text-[11px] text-muted">
                  Last N per TP range · each range its own Base / Main / Negative / Real windows (blank = the global window); the Real and Real Neg lanes take their own N
                </div>
                <div className="col-span-full overflow-x-auto">
                  <table className="w-full font-mono text-[11px]">
                    <thead>
                      <tr>
                        <th className="text-left">Range</th>
                        {LAST_N_FIELDS.map((f) => (
                          <th key={f.key} className="text-left">{f.label}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {TP_RANGES.map((r) => (
                        <tr key={`lastn-${r.id}`}>
                          <td>{r.label}</td>
                          {LAST_N_FIELDS.map((f) => {
                            const cur = (overlay.lastNByRange ?? {})[r.id]?.[f.key];
                            return (
                              <td key={f.key}>
                                <input
                                  className="w-20 rounded border border-line bg-transparent px-1"
                                  defaultValue={Array.isArray(cur) ? cur.join(",") : cur ?? ""}
                                  placeholder="global"
                                  onBlur={(e) => {
                                    const next = { ...(overlay.lastNByRange ?? {}) } as Record<string, Record<string, unknown>>;
                                    const row = { ...(next[r.id] ?? {}) };
                                    if (e.target.value.trim() === "") delete row[f.key];
                                    else row[f.key] = e.target.value;
                                    if (Object.keys(row).length) next[r.id] = row;
                                    else delete next[r.id];
                                    patch("lastNByRange", lastNByRangeOf(next));
                                  }}
                                />
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <Slider
                  label="Set min PF"
                  value={overlay.setMinPf}
                  min={MIN_PF_FLOOR}
                  max={2.3}
                  step={0.02}
                  hint={pfHint(overlay.setMinPf, overlay.positionCostPct)}
                  onChange={(v) => patch("setMinPf", v)}
                />
                <Slider
                  label="Max DD time (h)"
                  value={overlay.setMaxDdtHours}
                  min={2}
                  max={36}
                  step={2}
                  unit="h"
                  hint="A Set is eligible when the longest drawdown over its last gate-window positions is lower than this (default 24 h, owner 2026-10-29)."
                  onChange={(v) => patch("setMaxDdtHours", Math.max(2, Math.min(36, Math.round(v / 2) * 2)))}
                />
                <div className="col-span-full mt-2 font-mono text-[11px] tracking-wide text-muted uppercase">Stages · Base → Main → Real</div>
                <p className="col-span-full text-xs text-muted">
                  Each stage validates only on the orders the stage before it let through, and those orders form a new Set of the Base Set:
                  the Main Set (opened while Base passed), the Real Set (opened while Main passed) and the Real Negative Set (opened in a
                  Main dip). Execution uses Sets that pass Real; their orders mirror to the exchange.
                </p>
                <Toggle label="Stages after Base (off: the Base long window alone)" on={overlay.stagesEnabled !== false} onChange={(v) => patch("stagesEnabled", v)} />
                <label><input type="checkbox" checked={overlay.lastNDisjoint} onChange={e=>patch("lastNDisjoint",e.target.checked)}/> Separate long + short + minimal blocks (20 + 10 + 3 requires 33 closes)</label>
                {(["setGateShortMode","mainShortMode"] as const).map(key=><label key={key}>{key==="setGateShortMode"?"Base":"Main"} short condition<select value={overlay[key]} onChange={e=>patch(key,e.target.value as "positive"|"negative")}><option value="positive">Positive PF</option><option value="negative">Negative net</option></select></label>)}
                <Toggle
                  label="Stage windows need their full N orders (off, default: a window judges the orders it has, at least one; on: a Set with fewer never passes Main or Real)"
                  on={overlay.stageFullWindow === true}
                  onChange={(v) => patch("stageFullWindow", v)}
                />
                <Toggle
                  label="Last-N windows by count (on: the newest N orders of the configuration whatever their age; off, default: the newest N inside the lookback period)"
                  on={overlay.lastNBasis === "count"}
                  onChange={(v) => patch("lastNBasis", v ? "count" : "time")}
                />
                <PfWindowControls overlay={overlay} patch={patch} stats={stats} />
                <div className="col-span-full mt-1 font-mono text-[11px] text-muted">Base · coordinations, ranges and types on their own tape · both windows must pass</div>
                <Slider
                  label="Base · long window (last N orders)"
                  value={overlay.setGateWindow}
                  min={1}
                  max={200}
                  step={1}
                  hint="default 50 · each Set on its own last N orders, at the minimum PF, with the drawdown time"
                  onChange={(v) => patch("setGateWindow", v)}
                />
                <Slider
                  label="Base · short window (last N orders)"
                  value={Math.min(overlay.setGateShortN, overlay.lastNDisjoint ? 200 : Math.max(1, Math.floor(overlay.setGateWindow * overlay.setGateShortMaxRatio + 1e-9)))}
                  min={0}
                  max={overlay.lastNDisjoint ? 200 : Math.max(1, Math.floor(overlay.setGateWindow * overlay.setGateShortMaxRatio + 1e-9))}
                  step={1}
                  hint={`the second Base window, 0 = off · at most ${Math.max(1, Math.floor(overlay.setGateWindow * overlay.setGateShortMaxRatio + 1e-9))} with the long window ${overlay.setGateWindow} and the ratio below · default 25: best of the 24 h grid (scripts/base_window_grid.py)`}
                  onChange={(v) => patch("setGateShortN", v)}
                />
                <Slider
                  label="Base · minimal window (newest results)"
                  value={overlay.setGateMinN}
                  min={0}
                  max={10}
                  step={1}
                  hint="0 = off · newest 1–10 Base results coordinate entry using the selected sign or average below; this does not change PF validation"
                  onChange={(v) => patch("setGateMinN", v)}
                />
                <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
                  <span className="font-mono text-xs text-muted">Base · minimal window results</span>
                  <select
                    className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                    value={overlay.setGateMinMode}
                    onChange={(e) => patch("setGateMinMode", minMode(e.target.value))}
                  >
                    <option value="positive">positive (every one of the newest results above zero)</option>
                    <option value="negative">negative (every one of the newest results below zero)</option>
                    <option value="both">both (the newest results share one sign: all positive or all negative)</option>
                    <option value="avgpositive">average positive (the mean of the newest results above zero)</option>
                    <option value="avgnegative">average negative (the mean of the newest results below zero)</option>
                    <option value="avgboth">average both (the mean of the newest results above or below zero)</option>
                  </select>
                </label>
                <Slider
                  label="Base · short window max share of the long window"
                  value={overlay.setGateShortMaxRatio}
                  min={0.1}
                  max={1}
                  step={0.05}
                  hint="default 0.5 (50 %): long 40 allows a short window of at most 20; the engine clamps the short window to this share"
                  onChange={(v) => patch("setGateShortMaxRatio", v)}
                />
                <Slider
                  label="Base · min orders"
                  value={overlay.setGateMinTrades}
                  min={0}
                  max={100}
                  step={1}
                  hint="0 = off (default, owner 2026-10-29): a Set is judged on the orders it has. Above 0: fewer orders than this are not judged (at most the long window)."
                  onChange={(v) => patch("setGateMinTrades", v)}
                />
                <div className="col-span-full mt-1 font-mono text-[11px] text-muted">Main · additional strategies, coordinations, processings · the last-N validation, on the Main Set</div>
                <Toggle label="Main · stage (long and short PF, plus minimal coordination on each Main Set)" on={overlay.mainGateEnabled !== false} onChange={(v) => patch("mainGateEnabled", v)} />
                <Slider
                  label="Main · long window (last N Main orders)"
                  value={overlay.mainGateN}
                  min={1}
                  max={200}
                  step={1}
                  hint="default 25 · the first Main window, at the Base minimum PF"
                  onChange={(v) => patch("mainGateN", v)}
                />
                <Toggle label="Main · short window (each Set picks its own; the long and the short window must both pass)" on={overlay.mainShortEnabled !== false} onChange={(v) => patch("mainShortEnabled", v)} />
                <Slider
                  label="Main · short window max share of the long window"
                  value={overlay.mainShortMaxRatio}
                  min={0.1}
                  max={1}
                  step={0.05}
                  hint="default 0.5 (50 %): long 25 allows short windows of at most 12; candidates above it are dropped by the engine"
                  onChange={(v) => patch("mainShortMaxRatio", v)}
                />
                <WindowChips
                  label="Main · short candidates"
                  value={overlay.mainShortWindows}
                  options={[5, 8, 10, 11, 14, 15, 17, 20, 25]}
                  hint={overlay.lastNDisjoint ? "Short grid 5, 8, 11, 14, 17, 20; selected short follows the independent long block. Causal candidate selection is preserved." : `Candidate selection, not simultaneous independent lanes. Effective candidates: ${overlay.mainShortWindows.filter(n => n <= Math.floor(overlay.mainGateN * overlay.mainShortMaxRatio + 1e-9)).join(", ") || "none"}; excluded by ratio: ${overlay.mainShortWindows.filter(n => n > Math.floor(overlay.mainGateN * overlay.mainShortMaxRatio + 1e-9)).join(", ") || "none"}. Long reference ${overlay.mainGateN} remains if none qualify.`}
                  onChange={(v) => patch("mainShortWindows", v)}
                />
                <Slider
                  label="Main · short window min orders"
                  value={overlay.mainShortMin}
                  min={1}
                  max={50}
                  step={1}
                  hint="a candidate needs this many validated Main orders"
                  onChange={(v) => patch("mainShortMin", v)}
                />
                <Slider
                  label="Main · short window margin"
                  value={overlay.mainShortMargin}
                  min={1}
                  max={1.5}
                  step={0.01}
                  hint="a candidate must beat the long window's PF by this factor (default 1.02)"
                  onChange={(v) => patch("mainShortMargin", v)}
                />
                <Slider
                  label="Main · minimal window (newest results)"
                  value={overlay.mainMinN}
                  min={0}
                  max={10}
                  step={1}
                  hint="0 = off · newest 1–10 Main results coordinate entry using the selected sign or average below; this does not change PF validation"
                  onChange={(v) => patch("mainMinN", v)}
                />
                <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
                  <span className="font-mono text-xs text-muted">Main · minimal window results</span>
                  <select
                    className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                    value={overlay.mainMinMode}
                    onChange={(e) => patch("mainMinMode", minMode(e.target.value))}
                  >
                    <option value="positive">positive (every one of the newest results above zero)</option>
                    <option value="negative">negative (every one of the newest results below zero)</option>
                    <option value="both">both (the newest results share one sign: all positive or all negative)</option>
                    <option value="avgpositive">average positive (the mean of the newest results above zero)</option>
                    <option value="avgnegative">average negative (the mean of the newest results below zero)</option>
                    <option value="avgboth">average both (the mean of the newest results above or below zero)</option>
                  </select>
                </label>
                <Toggle label="Main · Negative lane (a dip opens Real Negative)" on={overlay.mainNegEnabled !== false} onChange={(v) => patch("mainNegEnabled", v)} />
                <WindowChips
                  label="Main · Negative windows"
                  value={overlay.mainNegWindows}
                  options={[1, 2, 5, 10]}
                  hint="Default 5 and 10 · a negative Main window opens a separate same-direction Real Negative tape. An independently simulated opposite-direction strategy is not yet connected."
                  onChange={(v) => patch("mainNegWindows", v)}
                />
                <div className="col-span-full mt-1 font-mono text-[11px] text-muted">Real · evals and overall strategies · Active execution and mirroring to the exchange</div>
                <Toggle label="Real · validation (last N of the lane's Real Set)" on={overlay.realGateEnabled !== false} onChange={(v) => patch("realGateEnabled", v)} />
                <Slider
                  label="Real · last N orders"
                  value={overlay.realGateN}
                  min={1}
                  max={50}
                  step={1}
                  hint="default 15 · single window, on the Real Set (positive lane) and on the Real Negative Set (Negative lane)"
                  onChange={(v) => patch("realGateN", v)}
                />
                <Toggle label="Real · overall strategies read the Real Sets' paper stream" on={overlay.realStagePaper !== false} onChange={(v) => patch("realStagePaper", v)} />
                <Toggle label="All validation gates use the Base minimum PF (Real, Exit, DCA, Block, coordinator)" on={overlay.minPfLinked !== false} onChange={(v) => patch("minPfLinked", v)} />
                <Toggle label="Pre-history grows when too many Sets lack samples" on={overlay.histLookbackAuto !== false} onChange={(v) => patch("histLookbackAuto", v)} />
                <Slider
                  label="Pre-history · target samples per Set"
                  value={overlay.histLookbackTargetN}
                  min={1}
                  max={50}
                  step={1}
                  hint="collection target only; does not change the admission minimum or PF gates"
                  onChange={(v) => patch("histLookbackTargetN", v)}
                />
                <Slider
                  label="Pre-history · max bars"
                  value={overlay.histLookbackMax}
                  min={480}
                  max={20160}
                  step={240}
                  hint="the lookback may grow up to this many 1m bars (20,160 = 14 days)"
                  onChange={(v) => patch("histLookbackMax", v)}
                />
                <Slider
                  label="Min samples"
                  value={overlay.setMinSamples}
                  min={5}
                  max={40}
                  step={1}
                  onChange={(v) => patch("setMinSamples", v)}
                />
                <Slider
                  label="Short Range · TP step min"
                  value={overlay.shortRangeStepMin}
                  min={2}
                  max={6}
                  step={1}
                  hint="Short Range (Low-Range signals) trades TP steps min..max, one step = 0.1 % of price (steps 2–6 = 0.2–0.6 %). Default 2–6."
                  onChange={(v) => patch("shortRangeStepMin", Math.max(2, Math.min(overlay.shortRangeStepMax || 6, Math.round(v))))}
                />
                <Slider
                  label="Short Range · TP step max"
                  value={overlay.shortRangeStepMax}
                  min={2}
                  max={6}
                  step={1}
                  onChange={(v) => patch("shortRangeStepMax", Math.max(overlay.shortRangeStepMin || 2, Math.min(6, Math.round(v))))}
                />
                <Slider
                  label="Short Range · min PF"
                  value={overlay.shortRangeMinPf}
                  min={MIN_PF_FLOOR}
                  max={2.3}
                  step={0.02}
                  hint={overlay.minPfByStep !== false ? "Not used now: with the minimum PF by TP step on, Short Range Sets ask their step floor (Auto or 1 + TP% x ratio) like every other Set." : overlay.minPfBySize !== false ? "Not used now: the window-size PF classes take precedence; turn them off to use this Short Range floor for its windows." : "PF floor for the Short Range strategy's windows (default 1.10); other strategies use the Set minimum."}
                  onChange={(v) => patch("shortRangeMinPf", v)}
                />
                <Slider label="Micro minimum SL (% of entry)" value={overlay.microMinSlDistancePct} min={0} max={10} step={0.01}
                  hint="Absolute Micro-only stop floor, shared by replay and live Set lanes. Costs are deducted once from returns."
                  onChange={(v) => patch("microMinSlDistancePct", v)} />
                <Slider label="Micro minimum trailing gap (% of entry)" value={overlay.microMinTrailDistancePct} min={0} max={10} step={0.01}
                  hint="Micro trailing gaps use their own ladder instead of the global cost-step floor."
                  onChange={(v) => patch("microMinTrailDistancePct", v)} />
                <Slider
                  label="Minimum SL above costs (%)"
                  value={overlay.minSlDistancePct}
                  min={0.1}
                  max={1}
                  step={0.1}
                  hint={`Initial SL floor = modeled costs + ${overlay.minSlDistancePct.toFixed(1)}% of entry price. Requested TP is unchanged.`}
                  onChange={(v) => patch("minSlDistancePct", Math.max(0.1, Math.min(1, v)))}
                />
                <Slider
                  label="Min trailing distance · steps over cost"
                  value={overlay.trailMinSteps}
                  min={1}
                  max={7}
                  step={1}
                  hint={`Minimum trailing distance = PositionCost + n steps = ${(((overlay.trailMinSteps ?? 2) + 1) * overlay.positionCostPct).toFixed(2)}% (default n = 2).`}
                  onChange={(v) => patch("trailMinSteps", Math.max(1, Math.min(7, Math.round(v))))}
                />
                <Slider
                  label="Min trailing lock · arm − give (%)"
                  value={overlay.trailMinLockPct}
                  min={0}
                  max={1}
                  step={0.05}
                  hint="A trailing pair whose arm minus give is under this builds no Set (0 = every pair). The stop of such a pair sits at the entry when it arms, so an exit through it pays the PositionCost: live x01 closed 53 pairs with a lock of 0.1 % or less, 4 won (PF 0.14)."
                  onChange={(v) => patch("trailMinLockPct", Math.max(0, Math.min(3, Math.round(v * 100) / 100)))}
                />
              </Grid>
              <SetsLiveTable stats={stats} overlay={overlay} />
              <p className="text-sm text-muted">
                Historic replay uses one-minute OHLC, SL first on the same bar, trailing after arm, and time/scratch stops.
                Paper validation and actual executions have separate samples and PFs for each Set and lane.
              </p>
            </Card>
          )}

          {section === "exits" && (
            <Card
              title="Best exits · optimal SL"
              hint="Closes independent of TP. Profit is taken by tightening SL to peak − optimal give. Best-of last-15 PF among lock / peak / reverse / time."
            >
              <Grid>
                <Toggle label="Exit coordinator" on={overlay.exitEnabled} onChange={(v) => patch("exitEnabled", v)} />
                <Toggle label="Ignore TP (SL takes profit)" on={overlay.exitIgnoreTp} onChange={(v) => patch("exitIgnoreTp", v)} />
                {["indications", "general", "shortrange"].map((pk) => (
                  <Toggle
                    key={pk}
                    label={`Exit Sets for ${pk} (no-TP Sets of this pack, their own lanes)`}
                    on={overlay.exitIgnoreTp !== false && (overlay.exitSetsByPack ?? {})[pk] !== false}
                    onChange={(v) => patch("exitSetsByPack", { ...(overlay.exitSetsByPack ?? {}), [pk]: v })}
                  />
                ))}
                <Toggle label="Best-of last-15 PF" on={overlay.exitBestOf} onChange={(v) => patch("exitBestOf", v)} />
                <Toggle label="Auto-deactivate lanes" on={overlay.exitAutoDeact} onChange={(v) => patch("exitAutoDeact", v)} />
                <Toggle label="Lock to breakeven" on={overlay.exitLockOn} onChange={(v) => patch("exitLockOn", v)} />
                <Toggle label="Peak optimal SL" on={overlay.exitPeakOn} onChange={(v) => patch("exitPeakOn", v)} />
                <Toggle label="Reverse indication" on={overlay.exitRevOn} onChange={(v) => patch("exitRevOn", v)} />
                <Toggle label="Time / scratch via SL" on={overlay.exitTimeOn} onChange={(v) => patch("exitTimeOn", v)} />
                <Slider
                  label="Lock after"
                  value={overlay.exitLockPct}
                  min={0.05}
                  max={0.8}
                  step={0.01}
                  unit="%"
                  hint="Move SL to BE + buffer once unrealized clears this"
                  onChange={(v) => patch("exitLockPct", v)}
                />
                <Slider
                  label="BE buffer"
                  value={overlay.exitBeBuffer}
                  min={0.01}
                  max={0.2}
                  step={0.01}
                  unit="%"
                  onChange={(v) => patch("exitBeBuffer", v)}
                />
                <Slider
                  label="Optimal SL from peak"
                  value={overlay.exitOptSlPct}
                  min={0.1}
                  max={0.9}
                  step={0.05}
                  unit="%"
                  hint="Giveback from peak that takes profit — not TP"
                  onChange={(v) => patch("exitOptSlPct", v)}
                />
                <Slider label="Opt SL min" value={overlay.exitOptSlMin} min={0.05} max={0.5} step={0.01} unit="%" onChange={(v) => patch("exitOptSlMin", v)} />
                <Slider label="Opt SL max" value={overlay.exitOptSlMax} min={0.2} max={1.5} step={0.05} unit="%" onChange={(v) => patch("exitOptSlMax", v)} />
                <Slider label="Min hold" value={overlay.exitMinHoldS} min={4} max={90} step={1} unit="s" onChange={(v) => patch("exitMinHoldS", v)} />
                <Slider label="Exit min samples" value={overlay.exitMinSamples} min={5} max={40} step={1} hint="default 8 · closes of a lane before it is judged" onChange={(v) => patch("exitMinSamples", v)} />
                <Slider label="Exit PF window" value={overlay.exitPfWindow} min={8} max={40} step={1} onChange={(v) => patch("exitPfWindow", v)} />
                <Slider label="Exit deact N" value={overlay.exitDeactN} min={10} max={80} step={1} onChange={(v) => patch("exitDeactN", v)} />
                <Slider
                  label="Exit min PF"
                  value={overlay.exitMinPf}
                  min={MIN_PF_FLOOR}
                  max={2.3}
                  step={0.02}
                  hint={pfHint(overlay.exitMinPf, overlay.positionCostPct)}
                  onChange={(v) => patch("exitMinPf", v)}
                />
              </Grid>
              <ExitLanesTable stats={stats} />
              <p className="text-sm text-muted">
                TP is only a far catastrophe cap. Hard SL always protects. Lock / peak / reverse / time compete;
                the lane with the best last-{overlay.exitPfWindow} PositionCost PF fires. Last {overlay.exitDeactN} average
                Result-R below 0 deactivates that lane.
              </p>
            </Card>
          )}

          {section === "stages" && (
            <Card title="Stage Last-N lanes" hint="Base → Main → Real → Exec → Live">
              <StageGridSettings value={overlay.stageLastN} onChange={(value) => patch("stageLastN", value)} />
              {overlay.stageLastN.enabled && (
                <ExecEndSettings all={overlay.execAllSets} value={overlay.execEnd} onAll={(value) => patch("execAllSets", value)} onChange={(value) => patch("execEnd", value)} />
              )}
              {overlay.stageLastN.enabled && overlay.execAllSets && (
                <label className="mt-3 flex items-center gap-2 text-sm font-medium">
                  <input type="checkbox" checked={overlay.hourSets.enabled} onChange={(e) => patch("hourSets", { ...overlay.hourSets, enabled: e.target.checked })} />
                  Volume-shock Sets (hourly and shorter candles)
                </label>
              )}
              {overlay.stageLastN.enabled && overlay.execAllSets && overlay.hourSets.enabled && (
                <HourSetsSettings value={overlay.hourSets} onChange={(value) => patch("hourSets", value)} />
              )}
              <div className="mt-3 space-y-3"><StageGridPanel live={stats} /><HourSetsPanel report={stats?.hourSets} /></div>
            </Card>
          )}
          {section === "stages" && !overlay.stageLastN.enabled && (
            <Card title="Stage coordinates" hint="Base / Main / Real PositionCost floors">
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="font-mono text-xs text-muted">
                    <tr>
                      <th className="pb-2 font-medium">Stage</th>
                      <th className="pb-2 font-medium">On</th>
                      <th className="pb-2 font-medium">Min PF</th>
                      <th className="pb-2 font-medium">Max DD time</th>
                      <th className="pb-2 font-medium">Max positions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(["base", "main", "real"] as const).map((st) => {
                      const row = strategies.main?.[st];
                      return (
                        <tr key={st} className="border-t border-border">
                          <td className="py-2 capitalize">{st}</td>
                          <td className="py-2">{row?.enabled ? "yes" : "no"}</td>
                          <td className="py-2 font-mono">{row?.min_profit_factor ?? "—"}</td>
                          <td className="py-2 font-mono">{row?.max_drawdown_time ?? "—"}</td>
                          <td className="py-2 font-mono">{row?.max_positions ?? "—"}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <Grid>
                <Slider label="Prev window" value={overlay.prevPosWindow} min={5} max={100} step={1} hint="closes the coordinator's previous-positions axis reads" onChange={(v) => patch("prevPosWindow", v)} />
                <Slider label="Prev min count" value={overlay.prevPosMinCount} min={1} max={50} step={1} hint="default 8" onChange={(v) => patch("prevPosMinCount", v)} />
                <Slider label="Main eval pos count" value={overlay.mainEvalPosCount} min={3} max={50} step={1} hint="default 20" onChange={(v) => patch("mainEvalPosCount", v)} />
                <Slider label="Real eval pos count" value={overlay.realEvalPosCount} min={3} max={50} step={1} hint="default 15" onChange={(v) => patch("realEvalPosCount", v)} />
                <KV k="Min step" v={String(overlay.minStep)} />
                <KV k="Trailing min step" v={String(overlay.trailingMinStep)} />
              </Grid>
            </Card>
          )}

          {section === "block" && (
            <Card
              title="Relation lanes"
              hint="Last-N lanes of the post-Base orders by relation, next to every configuration's own lane. A passing lane raises the volume of its Sets' positive-lane entries; it never opens, blocks or closes a position."
            >
              {(() => {
                const cfg = relationLanesOf(overlay.relationLanes);
                const update = (change: Partial<typeof cfg>) => patch("relationLanes", relationLanesOf({ ...cfg, ...change }));
                const all = RELATIONS.filter((r) => cfg.relations[r].on);
                return (
                  <div data-testid="relation-lanes-settings">
                    <Grid>
                      <Toggle label="Relation lanes" on={cfg.enabled} onChange={(enabled) => update({ enabled })} />
                      <Num label="Main window (entries)" value={cfg.mainN} min={1} max={200} step={1} hint="last N post-Base entries of the relation, each entry once" onChange={(mainN) => update({ mainN })} />
                      <Num label="Real window (entries)" value={cfg.realN} min={0} max={200} step={1} hint="entries opened while the Main window passed; 0 = no Real stage" onChange={(realN) => update({ realN })} />
                      <Num label="Minimum PF" value={cfg.minPf} min={RELATION_PF_FLOOR} max={10} step={0.01} onChange={(minPf) => update({ minPf })} />
                      <Num label="Volume multiple ceiling" value={cfg.maxMult} min={1} max={RELATION_MULT_MAX} step={0.25} hint="1 + the passing relations' ratios, never above this" onChange={(maxMult) => update({ maxMult })} />
                      <Toggle label="Windows need their full N" on={cfg.fullWindow} onChange={(fullWindow) => update({ fullWindow })} />
                    </Grid>
                    <div className="mt-3 overflow-x-auto">
                      <table className="w-full min-w-[520px] text-left text-sm">
                        <thead className="font-mono text-[11px] text-muted">
                          <tr>
                            <th className="pb-2 font-medium">Relation</th>
                            <th className="pb-2 font-medium">Lane type</th>
                            <th className="pb-2 font-medium">Built</th>
                            <th className="pb-2 font-medium">Volume ratio when passing</th>
                          </tr>
                        </thead>
                        <tbody>
                          {RELATIONS.map((name) => (
                            <tr key={name} className="border-t border-border">
                              <td className="py-1.5">{RELATION_LABEL[name]}</td>
                              <td className="py-1.5 font-mono text-xs text-muted">{RELATION_ROLE[name]}</td>
                              <td className="py-1.5">
                                <Toggle label={`Build ${name}`} on={cfg.relations[name].on} onChange={(on) => update({ relations: { ...cfg.relations, [name]: { ...cfg.relations[name], on } } })} />
                              </td>
                              <td className="py-1.5">
                                <Num label={`${name} ratio`} value={cfg.relations[name].ratio} min={0} max={RELATION_RATIO_MAX} step={0.05}
                                  onChange={(ratio) => update({ relations: { ...cfg.relations, [name]: { ...cfg.relations[name], ratio } } })} />
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <p className="mt-3 text-xs opacity-70">
                      With every built relation passing an entry opens at ×{relationMultiple({ ...cfg, enabled: true }, all).toFixed(2)} the volume factor's size; with none at ×1.00.
                      Ratio 0 = the lane is built and shown, and raises nothing. The Real Negative lane is never raised. The raise is rounded down to the lot step and stays under the size ceiling,
                      the book room and the available margin; when it does not fit, the entry opens at its base size. A larger volume weights results, it does not change a per-order PF.
                    </p>
                  </div>
                );
              })()}
            </Card>
          )}

          {section === "block" && (
            <Card
              title="Block rounds"
              hint="Block counts 1 to 12, each a lane of its own. After a losing block every further block opens one step larger, and the last step holds until that lane is net positive. Actual entries can combine requests."
            >
              {(() => {
                const cfg = blockRoundsOf(overlay.blockRounds);
                const update = (change: Partial<typeof cfg>) => patch("blockRounds", blockRoundsOf({ ...cfg, ...change }));
                const setCount = (n: number, change: Partial<(typeof cfg.counts)[string]>) => update({ counts: { ...cfg.counts, [String(n)]: { ...(cfg.counts[String(n)] ?? ROUND_OFF), ...change } } });
                return (
                  <div data-testid="block-rounds-settings">
                    <Grid>
                      <Toggle label="Block rounds" on={cfg.enabled} onChange={(enabled) => update({ enabled })} />
                      <Num label="Volume multiple ceiling" value={cfg.maxMult} min={1} max={ROUND_MULT_MAX} step={0.25} hint="1 + the raised procedures' ratio × level, never above this" onChange={(maxMult) => update({ maxMult })} />
                      <Num label="Volume of a step, times the step before (0 = ratio × level)" value={cfg.grow ?? 0} min={0} max={5} step={0.05}
                        hint="1.5: 1.5, 2.25, 3.4 … of the original volume; every finished block that leaves the lane behind is a step, and the last volume stays until net positive" onChange={(grow) => update({ grow })} />
                      <Toggle label="Auto: every block count decides by its own newest results" on={cfg.auto} onChange={(auto) => update({ auto })} />
                      <Num label="Auto · newest results judged (last N)" value={cfg.autoN} min={1} max={ROUND_AUTO_N_MAX} step={1}
                        hint="per Set, lane, relation group and count: level × net of positions opened while that procedure was raised, including paper observations"
                        onChange={(autoN) => update({ autoN, autoMin: Math.min(cfg.autoMin, autoN) })} />
                      <Num label="Auto · results needed (minimum)" value={cfg.autoMin} min={1} max={cfg.autoN} step={1}
                        hint="fewer results: the count's manual switch (Raises column) holds" onChange={(autoMin) => update({ autoMin })} />
                      <Num label="Auto · PF a count needs to raise" value={cfg.autoPf} min={0.5} max={3} step={0.05}
                        hint="1.00 = its raises at least paid for themselves" onChange={(autoPf) => update({ autoPf })} />
                      <Num label="Auto · ratio of a count without its own" value={cfg.autoRatio} min={0.05} max={ROUND_RATIO_MAX} step={0.05}
                        hint="a count Auto switches on whose own ratio is 0 raises by this × level of the original volume" onChange={(autoRatio) => update({ autoRatio })} />
                    </Grid>
                    <div className="mt-3 flex flex-wrap gap-3">
                      {ROUND_RELATIONS.map((name) => (
                        <Toggle key={name} label={ROUND_RELATION_LABEL[name]} on={cfg.relations.includes(name)}
                          onChange={(on) => update({ relations: ROUND_RELATIONS.filter((r) => (r === name ? on : cfg.relations.includes(r))) })} />
                      ))}
                    </div>
                    <div className="mt-3 overflow-x-auto">
                      <table className="w-full min-w-[620px] text-left text-sm">
                        <thead className="font-mono text-[11px] text-muted">
                          <tr>
                            <th className="pb-2 font-medium">Block count</th>
                            <th className="pb-2 font-medium">{cfg.auto ? "Raises (manual, until Auto has its minimum)" : "Raises"}</th>
                            <th className="pb-2 font-medium">Volume ratio</th>
                            <th className="pb-2 font-medium">Steps (blocks in a row)</th>
                            <th className="pb-2 font-medium">Pause (blocks)</th>
                            <th className="pb-2 font-medium">Active · skip deficit blocks</th>
                          </tr>
                        </thead>
                        <tbody>
                          {ROUND_COUNTS.map((n) => {
                            const c = cfg.counts[String(n)] ?? ROUND_OFF;
                            return (
                              <tr key={n} className="border-t border-border">
                                <td className="py-1.5 font-mono">{n}</td>
                                <td className="py-1.5"><Toggle label={`Count ${n} raises`} on={c.on} onChange={(on) => setCount(n, { on })} /></td>
                                <td className="py-1.5"><CellNum label={`Count ${n} ratio`} value={c.ratio} min={0} max={ROUND_RATIO_MAX} step={0.05} onChange={(ratio) => setCount(n, { ratio })} /></td>
                                <td className="whitespace-nowrap py-1.5">
                                  <CellNum label={`Count ${n} steps`} value={roundSteps(c)} min={2} max={ROUND_STEPS_MAX} step={1} onChange={(steps) => setCount(n, withRoundSteps(steps))} />
                                  <span className="ml-2 font-mono text-[11px] text-muted">{n} × {roundSteps(c)} = {n * roundSteps(c)} positions</span>
                                </td>
                                <td className="py-1.5"><CellNum label={`Count ${n} pause`} value={c.pause} min={0} max={ROUND_PAUSE_MAX} step={1} onChange={(pause) => setCount(n, { pause })} /></td>
                                <td className="py-1.5"><CellNum label={`Count ${n} active skip`} value={c.active ?? 0} min={0} max={5} step={1} onChange={(active) => setCount(n, { active })} /></td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                    <BlockRoundsAutoTable stats={stats ?? null} />
                    <p className="mt-3 text-xs opacity-70">
                      Largest multiple of one entry with these settings: ×{blockRoundsMax(cfg).toFixed(2)}. Counts run in parallel per symbol, Set and relation. Each full block waits for all its closes before starting another.
                      Historical results for the former pooled scope do not establish performance for these independent Set-level procedures. A raise changes monetary exposure and can change monetary PF.
                    </p>
                  </div>
                );
              })()}
            </Card>
          )}

          {section === "block" && (
            <Card title="Relate strategy" hint="Auto loss evaluates each Set, symbol, side and lane separately. It requires at least 200 closes and 20 after-loss observations. A sixth consecutive loss blocks increases.">
              {overlay.relateConfigs.map((cfg, index) => {
                const update = (change: Partial<RelateConfig>) => patch("relateConfigs", overlay.relateConfigs.map((c, i) => i === index ? { ...c, ...change } : c));
                return <fieldset key={cfg.id} className="mb-5 rounded-xl border border-white/10 p-4">
                  <legend className="px-2 text-sm font-medium">{cfg.id}</legend>
                  <Grid>
                    <Toggle label="Enable policy" on={cfg.enabled} onChange={enabled => update({ enabled })} />
                    {cfg.autoLoss ? <>
                    {cfg.autoLoss && <Num label="Active · skip losses" value={cfg.active ?? 0} min={0} max={Math.min(cfg.maxLossRun, cfg.steps) - 1} step={1} onChange={active => update({ active })} />}
                    <Num label="Maximum consecutive losses" value={cfg.maxLossRun} min={cfg.autoLoss ? (cfg.active ?? 0) + 1 : 0} max={cfg.autoLoss ? 5 : 12} step={1} onChange={maxLossRun => update({ maxLossRun })} />
                    <Num label={cfg.trigger + " steps"} value={cfg.steps} min={Math.max(2,(cfg.active ?? 0)+1)} max={cfg.autoLoss ? 5 : 15} step={1} onChange={steps => update({ steps })} />
                    <Num label="Increase ratio" value={cfg.ratio} min={.2} max={6} step={.2} onChange={ratio => update({ ratio })} />
                    <Num label="Maximum SL / TP" value={cfg.maxSlRatio} min={.01} max={1.25} step={.01} onChange={maxSlRatio => update({ maxSlRatio })} />
                    </> : <>
                    <label className="text-sm">Trigger
                      <select className="mt-1 block w-full rounded border p-2" value={cfg.trigger} onChange={e => {
                        const trigger = e.target.value === "win" || e.target.value === "every" ? e.target.value : "loss";
                        update(trigger === "loss" ? { trigger, lossVolumeMultiplier: cfg.lossVolumeMultiplier ?? 2.5 } : { trigger });
                      }}>
                        <option value="loss">Loss · next volume × N until a win</option>
                        <option value="win">Win · next volume steps up, a loss resets</option>
                        <option value="every">Every order · one step each close</option>
                      </select>
                    </label>
                    <Num label="Steps" value={cfg.steps} min={2} max={15} step={1} onChange={steps => update({ steps })} />
                    {cfg.trigger === "loss" ? (
                      <Num label="Loss volume multiplier" value={cfg.lossVolumeMultiplier ?? 2.5} min={1.25} max={8} step={0.25}
                        hint="Previous losing volume × this. Wide stops are reduced toward 1.25 from TP/SL."
                        onChange={lossVolumeMultiplier => update({ lossVolumeMultiplier })} />
                    ) : (
                      <Num label="Increase ratio" value={cfg.ratio} min={.2} max={6} step={.2} hint="Each step is the previous volume × (1 + ratio)." onChange={ratio => update({ ratio })} />
                    )}
                    <Num label="Maximum SL / TP" value={cfg.maxSlRatio} min={.01} max={1.25} step={.01}
                      hint="A wider stop is not raised. On a loss policy the factor is min(N, max(1.25, TP/SL))."
                      onChange={maxSlRatio => update({ maxSlRatio })} />
                    </>}
                    <Num label="Policy stack ceiling" value={cfg.maxStack} min={1} max={8} step={.25} hint="Parallel policies share a total 8× ceiling, including Block and DCA." onChange={maxStack => update({ maxStack })} />
                    <Num label="Minimum return PF" value={cfg.minPf} min={1.01} max={10} step={.01} onChange={minPf => update({ minPf })} />
                    <Num label="Last-N parent closes" value={cfg.lastN} min={cfg.minTrades} max={1000} step={1} onChange={lastN => update({ lastN })} />
                    <Num label="Minimum parent closes" value={cfg.minTrades} min={cfg.autoLoss ? 200 : 5} max={cfg.lastN} step={1} onChange={minTrades => update({ minTrades })} />
                    <label className="text-sm">Relation combination<select className="mt-1 block w-full rounded border p-2" value={cfg.mode} onChange={e => update({ mode: e.target.value === "additive" ? "additive" : "shared" })}><option value="shared">Shared average</option><option value="additive">Additive</option></select></label>
                    {!cfg.autoLoss && RELATE_SOURCES.map(source => <Toggle key={source} label={source} on={cfg.sources.includes(source)} onChange={on => {
                      const sources = on ? [...cfg.sources, source] : cfg.sources.filter(s => s !== source);
                      if (sources.length) update({ sources });
                    }} />)}
                  </Grid>
                  {overlay.relateConfigs.length > 1 && <button className="mt-3 text-sm underline" onClick={() => patch("relateConfigs", overlay.relateConfigs.filter((_, i) => i !== index))}>Remove policy</button>}
                </fieldset>;
              })}
              <button className="mr-3 rounded border px-3 py-2 text-sm" disabled={overlay.relateConfigs.length >= 12} onClick={() => {
                let n = 1; while (overlay.relateConfigs.some(c => c.id === `relate-loss-${n}`)) n++;
                patch("relateConfigs", [...overlay.relateConfigs, { ...structuredClone(AUTO_LOSS_RELATE), id: `relate-loss-${n}` }]);
              }}>Add Auto loss policy</button>
              <button className="rounded border px-3 py-2 text-sm" disabled={overlay.relateConfigs.length >= 12} onClick={() => {
                let n = 1; while (overlay.relateConfigs.some(c => c.id === `relate-${n}`)) n++;
                patch("relateConfigs", [...overlay.relateConfigs, { ...structuredClone(DEFAULT_RELATE_CONFIG), id: `relate-${n}` }]);
              }}>Add independent policy</button>
              <p className="mt-3 text-xs opacity-70">Policies start disabled. Only confirmed owned parent closes build this live record; simulated or sibling wins cannot stand in for it. A passing window does not guarantee subsequent profit.</p>
            </Card>
          )}

          {section === "block" && (
            <Card title="Block strategy" hint="Each Set, lane and group keeps its own evidence">
              {stats?.block?.setLanes?.guard?.legacyBlocked ? (
                <p className="mb-3 rounded border border-danger px-3 py-2 text-xs text-danger">Guarded adds are held because an earlier pooled deficit cannot be assigned to an individual Set and count. Reconcile the retained old record before resuming.</p>
              ) : null}
              {stats?.block?.setLanes?.error ? <p className="mb-3 text-xs text-danger">{stats.block.setLanes.error}</p> : null}
              {Boolean(stats?.block?.setLanes?.archivedLedgers) && (
                <p className="mb-3 text-xs text-muted">{stats?.block?.setLanes?.archivedLedgers} archived relation ledgers</p>
              )}
              {stats?.block?.setLanes?.guard ? <p className="mb-3 text-xs text-muted">Guard scopes: {stats.block.setLanes.guard.scopes ?? 0} · {stats.block.setLanes.guard.holding ? "one or more held" : "none held"}</p> : null}
              <Grid>
                <EnableSlider
                  label="Block enabled"
                  on={overlay.blockEnabled}
                  hint="default ON · all counts"
                  onChange={(v) => { patch("blockEnabled", v); patch("stratBlock", v); }}
                />
                <Toggle
                  label="Non-Set Live overlay"
                  on={overlay.blockActiveLive}
                  onChange={(v) => patch("blockActiveLive", v)}
                />
                <Toggle
                  label="Non-Set Real overlay"
                  on={overlay.blockActiveReal}
                  onChange={(v) => patch("blockActiveReal", v)}
                />
                <div className="col-span-full mt-2 font-mono text-[11px] tracking-wide text-muted uppercase">Set Block add counts</div>
                <p className="col-span-full text-xs text-muted">
                  Every count has its own step (PositionCosts after the count before: 2 + 2 + 2 = three counts at 2, 4 and 6), its own volume ratio of the parent's original
                  volume and its own evidence. Additive: each count adds its ratio. Shared: one budget (R × original
                  volume) split equally over the counts that are on. A count adds only when every selected relation shows enough observations at a PF above its threshold.
                </p>
                <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
                  <span className="font-mono text-xs text-muted">Stack type</span>
                  <select
                    className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                    value={overlay.blockStackType}
                    onChange={(ev) => patch("blockStackType", ev.target.value === "shared" ? "shared" : "additive")}
                  >
                    <option value="additive">Additive · each count adds its own ratio × original volume</option>
                    <option value="shared">Shared · one total budget split over the counts that are on</option>
                  </select>
                </label>
                {overlay.blockStackType === "shared" ? (
                  <Slider label="Shared budget R (× original volume)" value={overlay.blockSharedTotal} min={0.1} max={3} step={0.1}
                    hint="The whole add budget of one parent; each count that is on adds R / counts." onChange={(v) => patch("blockSharedTotal", Math.round(v * 10) / 10)} />
                ) : null}
                {overlay.blockCounts.map((c, i) => (
                  <div key={`bc-${i}`} className="col-span-full grid gap-2 rounded-lg border border-border bg-bg2 px-3 py-2 sm:grid-cols-[3rem_1fr_1fr_auto]">
                    <span className="self-center font-mono text-xs text-muted">count {i + 1}</span>
                    <Slider label="Step (PositionCosts)" value={c.step} min={0.5} max={10} step={0.5} hint={`trigger ${overlay.blockCounts.slice(0, i + 1).reduce((a, x) => a + x.step, 0)} PositionCosts in profit`}
                      onChange={(v) => patch("blockCounts", overlay.blockCounts.map((x, j) => (j === i ? { ...x, step: v } : x)))} />
                    <Slider label="Volume ratio" value={c.ratio} min={BLOCK_RATIO_MIN} max={BLOCK_RATIO_MAX} step={0.1} hint="× the parent's original volume (additive)"
                      onChange={(v) => patch("blockCounts", overlay.blockCounts.map((x, j) => (j === i ? { ...x, ratio: Math.round(v * 10) / 10 } : x)))} />
                    <div className="flex items-center gap-2">
                      <Toggle label="on" on={c.on} onChange={(v) => patch("blockCounts", overlay.blockCounts.map((x, j) => (j === i ? { ...x, on: v } : x)))} />
                      <button type="button" className="rounded border border-border px-2 py-1 font-mono text-xs" disabled={overlay.blockCounts.length <= 1}
                        onClick={() => patch("blockCounts", overlay.blockCounts.filter((_, j) => j !== i))}>remove</button>
                    </div>
                  </div>
                ))}
                <button type="button" className="col-span-full rounded border border-border px-3 py-1 text-left font-mono text-xs" disabled={overlay.blockCounts.length >= BLOCK_COUNTS_MAX}
                  onClick={() => patch("blockCounts", [...overlay.blockCounts, { ...(overlay.blockCounts[overlay.blockCounts.length - 1] ?? { step: 2, ratio: 0.5, on: true }) }])}>
                  + add a block count
                </button>
                <div className="col-span-full flex flex-wrap gap-2">
                  {BLOCK_RELATIONS.map((r) => (
                    <Toggle
                      key={`br-${r}`}
                      label={`relation ${r}${r === "set" ? " (Ordinary · Main Set parents)" : r === "step" ? " (Overall · Real, per TP step)" : ""}`}
                      on={overlay.blockRelations.includes(r)}
                      onChange={(v) => {
                        const next = v ? [...new Set([...overlay.blockRelations, r])] : overlay.blockRelations.filter((x) => x !== r);
                        patch("blockRelations", next.length ? next : ["set"]);
                      }}
                    />
                  ))}
                </div>
                <Num label="Min observations per count" value={overlay.blockMinObservations} min={1} max={200} step={1}
                  hint="A count adds only after its own record holds this many observations (a count, not a window)." onChange={(v) => patch("blockMinObservations", Math.max(1, Math.round(v)))} />
                <Num label="Add Auto Last-N (0 = cumulative)" value={overlay.blockAddLastN} min={0} max={100} step={1}
                  hint="Each Set, policy and count reads only its own most recent outcomes. Changing the policy starts its own history."
                  onChange={(v) => {
                    const n = v > 0 ? Math.max(3, Math.round(v)) : 0;
                    patch("blockAddLastN", n);
                    if (n && overlay.blockAddAutoMin > n) patch("blockAddAutoMin", n);
                  }} />
                {overlay.blockAddLastN > 0 ? (
                  <Num label="Add Auto minimum observations" value={Math.min(overlay.blockAddAutoMin, overlay.blockAddLastN)} min={3} max={overlay.blockAddLastN} step={1}
                    hint="A held count can build new paper evidence at qualifying prices. Actual fills stay in the execution ledger."
                    onChange={(v) => patch("blockAddAutoMin", Math.round(v))} />
                ) : null}
                <Toggle label="Carry: recover and pause independently for each count" on={overlay.blockCarry} onChange={(v) => patch("blockCarry", v)} />
                <Num label="Pause after the reset (parents)" value={overlay.blockPauseSteps} min={0} max={20} step={1} hint="Parents of the relation without adds after the net is back positive."
                  onChange={(v) => patch("blockPauseSteps", Math.max(0, Math.round(v)))} />
                <Num label="Skip the first x counts" value={overlay.blockSkipFirst} min={0} max={12} step={1} hint="Those counts never add; they still collect evidence."
                  onChange={(v) => patch("blockSkipFirst", Math.max(0, Math.round(v)))} />
                <Toggle label="Deficit guard: pause each Set, relation and count independently until its paper adds recover that count's deficit" on={overlay.blockGuard !== false} onChange={(v) => patch("blockGuard", v)} />
                {stats?.block?.setLanes?.guard?.byScope?.length ? (
                  <div className="col-span-full overflow-x-auto text-xs">
                    <p className="mb-1 text-muted">Guard results by Set, lane, relation and count (showing up to 200; held scopes first)</p>
                    <table className="w-full text-left"><thead><tr><th>Set / lane / side</th><th>Relation</th><th>Count</th><th>Executed net</th><th>Paper recovery</th><th>Status</th></tr></thead>
                      <tbody>{stats.block.setLanes.guard.byScope.map((g) => <tr key={JSON.stringify([g.set, g.lane, g.side, g.relation, g.group, g.count])}>
                        <td>{g.set} / {g.lane} / {g.side}</td><td>{g.relation} {g.group.join(" / ")}</td><td>{g.count}</td>
                        <td>{g.net.toFixed(4)}</td><td>{g.shadow.toFixed(4)}</td><td>{g.holding ? "held" : "open"}</td>
                      </tr>)}</tbody></table>
                  </div>
                ) : null}
                <Num label="Add only up to this share of the way to the target" value={overlay.blockTargetShare ?? 0.5} min={0} max={1} step={0.05} hint="Fixed-target parents. 0 = no rule; 0.5 = no add past the middle of the way."
                  onChange={(v) => patch("blockTargetShare", Math.max(0, Math.min(1, v)))} />
                {BLOCK_KINDS.map((kind) => (
                  <Toggle key={kind} label={`Adds on ${kind === "base" ? "base (target)" : kind === "exit" ? "Exit" : "trailing"} Set parents`} on={(overlay.blockKinds ?? ["base", "trail"]).includes(kind)}
                    onChange={(on) => patch("blockKinds", blockKindsOf(on ? [...(overlay.blockKinds ?? []), kind] : (overlay.blockKinds ?? []).filter((k) => k !== kind)))} />
                ))}
                <Num
                  label="Block min samples"
                  value={overlay.blockMinSamples}
                  min={1}
                  max={50}
                  step={1}
                  hint="Block's own count (default 8) — independent of the PF windows and the coordinator's prev counts"
                  onChange={(v) => patch("blockMinSamples", v)}
                />
                <Num
                  label="Block window"
                  value={overlay.blockWindow}
                  min={8}
                  max={100}
                  step={1}
                  hint="closes the Block evidence reads (default 25)"
                  onChange={(v) => patch("blockWindow", v)}
                />
                <Num
                  label="Max stack"
                  value={overlay.blockMaxStack}
                  min={0}
                  max={10000}
                  step={1}
                  hint="default 6 groups; 0 = unlimited"
                  onChange={(v) => patch("blockMaxStack", v)}
                />
                <Num
                  label="Volume ratio"
                  value={overlay.blockVolumeRatio}
                  min={0.25}
                  max={3}
                  step={0.05}
                  onChange={(v) => patch("blockVolumeRatio", v)}
                />
                <Toggle label="Deposits / withdrawals move the drawdown basis (not a gain or loss)" on={overlay.transferAdjust !== false}
                  onChange={(v) => patch("transferAdjust", v)} />
                <Num label="Rest after a manual close" value={overlay.manualCloseRestMin} min={0} max={10080} step={30} unit="min"
                  hint="A position closed by hand on the venue is not opened again in the same direction for this long; every other symbol and the other direction keep trading. 0 = off."
                  onChange={(v) => patch("manualCloseRestMin", v)} />
                <Num label="Set Block risk budget" value={overlay.blockRiskPctOfBalance}
                  min={0} max={5} step={0.05} unit="%"
                  hint="0 (default, owner 2026-11-04): no cap - each Block add is its count's ratio x the parent's ORIGINAL base volume. Above 0: maximum parent loss at its current stop, including costs, as a share of equity; adds are reduced to fit. Gaps can exceed it."
                  onChange={(v) => patch("blockRiskPctOfBalance", v)} />
                <Num
                  label="PF ratio"
                  value={overlay.blockProfitFactorRatio}
                  min={0.2}
                  max={5}
                  step={0.1}
                  onChange={(v) => patch("blockProfitFactorRatio", v)}
                />
                <Num
                  label="Pause count ratio"
                  value={overlay.blockPauseCountRatio}
                  min={0}
                  max={8}
                  step={1}
                  onChange={(v) => patch("blockPauseCountRatio", v)}
                />
                <KV k="Default min PF" v={String(defaultMinPf)} />
              </Grid>
              <p className="text-sm text-muted">
                Set parents: each qualified group adds at most the volume ratio × original base quantity.
                Its PF requirement stays at or above the default minimum. Risk and margin limits can reduce the add.
              </p>
              <p className="font-mono text-xs text-muted">
                Non-Set overlays: targetAdd = parentBase × (count × ratio) · requested = targetAdd − confirmedAdd ·
                minPF = 1 + (({defaultMinPf} − 1) × {overlay.blockProfitFactorRatio} × increment)
              </p>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="font-mono text-xs text-muted">
                    <tr>
                      <th className="pb-2 font-medium">N</th>
                      <th className="pb-2 font-medium">Increment</th>
                      <th className="pb-2 font-medium">Add (base=1)</th>
                      <th className="pb-2 font-medium">Total</th>
                      <th className="pb-2 font-medium">Min PF</th>
                    </tr>
                  </thead>
                  <tbody>
                    {table.map((r) => (
                      <tr key={r.n} className={`border-t border-border font-mono ${overlay.blockMaxStack > 0 && r.n > overlay.blockMaxStack ? "text-faint" : ""}`}>
                        <td className="py-1.5">{r.n}</td>
                        <td className="py-1.5">{r.inc.toFixed(2)}×</td>
                        <td className="py-1.5">{r.add.toFixed(2)}</td>
                        <td className="py-1.5">{r.tot.toFixed(2)}</td>
                        <td className="py-1.5">{r.minPf.toFixed(3)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}

          {section === "trailing" && (
            <Card title="Trailing · independent recals" hint="Own range, own scores — not coupled to SL:TP">
              <Grid>
                <Toggle
                  label="Trailing pack"
                  on={overlay.stratTrailing}
                  onChange={(v) => patch("stratTrailing", v)}
                />
                <Toggle label="Auto-recalc trail" on={overlay.trailAuto} onChange={(v) => patch("trailAuto", v)} />
                <Toggle
                  label="Recalc give from arm × factor"
                  on={overlay.trailRecalcGive}
                  onChange={(v) => {
                    patch("trailRecalcGive", v);
                    if (v) patch("trailGivePct", trailGiveFromArm(overlay.trailArmPct, overlay.trailGiveFactor, overlay.trailGiveMin, overlay.trailGiveMax));
                  }}
                />
              </Grid>
              <Slider
                label="Min trailing step"
                value={overlay.trailMinStep}
                min={2}
                max={8}
                step={1}
                hint="Smallest arm and give of a trail Set, in PositionCost units. Default 3, range 2–8. Every arm k and give j from this step up to 22 runs as a Set, with j ≤ k."
                onChange={(v) => patch("trailMinStep", Math.max(2, Math.min(8, Math.round(v))))}
              />
              <Slider
                label="Largest trailing arm (steps of 0.1 %)"
                value={overlay.trailStepMax ?? TRAIL_STEP_MAX_DEFAULT}
                min={2}
                max={TRAIL_STEP_CEIL}
                step={1}
                hint={`Every arm up to ${((overlay.trailStepMax ?? TRAIL_STEP_MAX_DEFAULT) * TP_UNIT_PCT).toFixed(1)}% runs as a trailing Set. Default ${TRAIL_STEP_MAX_DEFAULT} (2.2%), at most ${TRAIL_STEP_CEIL} (3.0%).`}
                onChange={(v) => patch("trailStepMax", Math.max(2, Math.min(TRAIL_STEP_CEIL, Math.round(v))))}
              />
              {TP_RANGES.map((r) => (
                <Toggle
                  key={`tr-${r.id}`}
                  label={`Trailing ${r.label} range · arms ${tpPctOfStep(r.lo).toFixed(1)}–${tpPctOfStep(r.hi).toFixed(1)}%`}
                  on={(overlay.trailRanges ?? {})[r.id] !== false}
                  onChange={(v) => patch("trailRanges", { ...overlay.trailRanges, [r.id]: v })}
                />
              ))}
              <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
                <span className="font-mono text-xs text-muted">Trailing Sets compete with base / Exit Sets</span>
                <select
                  className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                  value={overlay.trailPick ?? "after"}
                  onChange={(ev) => patch("trailPick", ev.target.value as TrailPick)}
                >
                  <option value="after">after: only when no base / Exit Set of the pack is valid (default)</option>
                  <option value="together">together: every valid Set of the lane by rank</option>
                  <option value="first">first: trailing Sets before base / Exit Sets (per lane)</option>
                  <option value="first-any">first-any: a trailing Set valid on any lane before base / Exit Sets</option>
                </select>
              </label>
              {(
                [
                  ["group:trend", "Trend signals (trend pack, trend families)"],
                  ["group:break", "Break signals (breakout pack, break families)"],
                  ["group:revert", "Reversion signals"],
                ] as const
              ).map(([key, label]) => (
                <label key={key} className="rounded-lg border border-border bg-bg2 px-3 py-3">
                  <span className="font-mono text-xs text-muted">{label} · trailing order</span>
                  <select
                    className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                    value={(overlay.trailPickByPack ?? {})[key] ?? ""}
                    onChange={(ev) => {
                      const next = { ...(overlay.trailPickByPack ?? {}) };
                      if (ev.target.value) next[key] = ev.target.value as TrailPick;
                      else delete next[key];
                      patch("trailPickByPack", next);
                    }}
                  >
                    <option value="">as above</option>
                    <option value="after">after</option>
                    <option value="together">together</option>
                    <option value="first">first</option>
                    <option value="first-any">first-any</option>
                  </select>
                </label>
              ))}
              <p className="font-mono text-xs text-muted">Own volume multiples · size = volume factor size × pack × type × range (each 0.1–5, under the size ceiling)</p>
              {(
                [
                  ["volumeByPack", ["indications", "general", "shortrange"]],
                  ["volumeByKind", ["base", "exit", "trail"]],
                  ["volumeByRange", ["micro", "minimal", "short", "normal", "long", "wide", "trail"]],
                ] as const
              ).map(([key, names]) =>
                names.map((n) => (
                  <Slider
                    key={`${key}:${n}`}
                    label={`${key === "volumeByPack" ? "Pack" : key === "volumeByKind" ? "Type" : "Range"} ${n} · volume ×`}
                    value={(overlay[key] ?? {})[n] ?? 1}
                    min={0.1}
                    max={5}
                    step={0.1}
                    hint="1 = the volume factor's size; the hard size ceiling and the venue minimum lot still apply."
                    onChange={(v) => patch(key, { ...(overlay[key] ?? {}), [n]: Math.max(0.1, Math.min(5, Math.round(v * 10) / 10)) })}
                  />
                )),
              )}
              <Slider
                label="Indications trailing · volume × (on top of the multiples above)"
                value={(overlay.volumeByPackKind ?? {})["indications:trail"] ?? 1}
                min={0.1}
                max={5}
                step={0.1}
                hint="Default 3 (owner 2026-11-03): an indications trailing Set opens at 3 × the volume factor's size; the hard size ceiling and the venue minimum lot still apply."
                onChange={(v) => patch("volumeByPackKind", { ...(overlay.volumeByPackKind ?? {}), "indications:trail": Math.max(0.1, Math.min(5, Math.round(v * 10) / 10)) })}
              />
              <label className="flex flex-wrap items-center gap-2 font-mono text-xs text-muted">
                Set trailing distance
                <select className="rounded-md border bg-background p-1.5 text-foreground" value={overlay.setTrailingDistance}
                  onChange={event => patch("setTrailingDistance", event.target.value as typeof overlay.setTrailingDistance)}>
                  <option value="dynamic">Dynamic, measured from peak</option>
                  <option value="fixed">Fixed, measured from entry</option>
                  <option value="both">Both, evaluated independently</option>
                </select>
              </label>
              <p className="font-mono text-xs text-muted">Trailing stop families · each builds every arm / give pair again with the initial stop at r × the arm</p>
              <div className="flex flex-wrap gap-2">
                {TRAIL_SL_RATIOS.map((r) => (
                  <Toggle
                    key={r}
                    label={`stop ${r} × arm`}
                    on={(overlay.trailSlRatios ?? []).includes(r)}
                    onChange={(v) =>
                      patch("trailSlRatios", v ? [...new Set([...(overlay.trailSlRatios ?? []), r])].sort((a, b) => a - b) : (overlay.trailSlRatios ?? []).filter((x) => x !== r))
                    }
                  />
                ))}
              </div>
              <p className="font-mono text-xs text-muted">Live CTS variants · arm:give · filtered by optimal range</p>
              <div className="flex flex-wrap gap-2">
                {(Array.isArray(cts?.strategyBaseTrailingVariants) ? cts!.strategyBaseTrailingVariants : [...TRAIL_VARIANTS]).map((t) => {
                  const raw = String(t);
                  const [a, g] = raw.split(":");
                  const arm = Number(a) || 0;
                  const give = overlay.trailRecalcGive
                    ? trailGiveFromArm(arm, overlay.trailGiveFactor, overlay.trailGiveMin, overlay.trailGiveMax)
                    : Number(g) || 0;
                  const inRange =
                    arm + 1e-9 >= overlay.trailArmMin &&
                    arm - 1e-9 <= overlay.trailArmMax &&
                    give + 1e-9 >= overlay.trailGiveMin &&
                    give - 1e-9 <= overlay.trailGiveMax;
                  const active =
                    Math.abs(arm - overlay.trailArmPct) < 1e-6 &&
                    Math.abs(give - overlay.trailGivePct) < 0.02;
                  return (
                    <button
                      key={raw}
                      type="button"
                      data-trail={raw}
                      disabled={!inRange}
                      onClick={() => {
                        patch("trailArmPct", arm);
                        patch("trailGivePct", give);
                      }}
                      className={`min-h-11 rounded-lg border px-3 font-mono text-sm ${
                        active
                          ? "border-primary bg-primary-dim/40 text-fg"
                          : inRange
                            ? "border-border text-muted"
                            : "border-border text-faint opacity-40"
                      }`}
                    >
                      {arm.toFixed(1)}:{give.toFixed(1)}
                    </button>
                  );
                })}
              </div>
              <Grid>
                <Slider label="Arm min" value={overlay.trailArmMin} min={0.3} max={1.5} step={0.3} unit="%" onChange={(v) => patch("trailArmMin", v)} />
                <Slider label="Arm max" value={overlay.trailArmMax} min={0.3} max={1.5} step={0.3} unit="%" onChange={(v) => patch("trailArmMax", v)} />
                <Slider label="Give min" value={overlay.trailGiveMin} min={0.05} max={0.5} step={0.05} unit="%" onChange={(v) => patch("trailGiveMin", v)} />
                <Slider label="Give max" value={overlay.trailGiveMax} min={0.1} max={0.8} step={0.05} unit="%" onChange={(v) => patch("trailGiveMax", v)} />
                <Slider
                  label="Give factor"
                  value={overlay.trailGiveFactor}
                  min={0.2}
                  max={0.6}
                  step={0.01}
                  hint={`give = arm × factor → ${trailGiveFromArm(overlay.trailArmPct, overlay.trailGiveFactor, overlay.trailGiveMin, overlay.trailGiveMax).toFixed(2)}%`}
                  onChange={(v) => {
                    patch("trailGiveFactor", v);
                    if (overlay.trailRecalcGive) {
                      patch("trailGivePct", trailGiveFromArm(overlay.trailArmPct, v, overlay.trailGiveMin, overlay.trailGiveMax));
                    }
                  }}
                />
                <Slider label="Arm %" value={overlay.trailArmPct} min={0.3} max={1.5} step={0.3} unit="%" onChange={(v) => {
                  patch("trailArmPct", v);
                  if (overlay.trailRecalcGive) {
                    patch("trailGivePct", trailGiveFromArm(v, overlay.trailGiveFactor, overlay.trailGiveMin, overlay.trailGiveMax));
                  }
                }} />
                <Slider label="Giveback %" value={overlay.trailGivePct} min={0.05} max={0.8} step={0.05} unit="%" onChange={(v) => patch("trailGivePct", v)} />
                <Slider label="Recalc min samples" value={overlay.trailRecalcN} min={8} max={20} step={1} onChange={(v) => patch("trailRecalcN", v)} />
                <Slider label="Recalc every N closes" value={overlay.trailRecalcEvery} min={3} max={30} step={1} onChange={(v) => patch("trailRecalcEvery", v)} />
              </Grid>
              <p className="text-sm text-muted">
                Live uses {overlay.trailArmPct.toFixed(1)}:{overlay.trailGivePct.toFixed(1)} locked on the fill. Recals only pick for new entries. Scores are independent of the SL:TP book.
              </p>
            </Card>
          )}

          {section === "timeframes" && (
            <Card title="Timeframes 1 / 5 / 15" hint="Each TF is an independent Signal lane · combined is a separate Indication">
              <Grid>
                <Toggle label="1 minute" on={overlay.tf1m} onChange={(v) => patch("tf1m", v)} />
                <Toggle label="5 minutes" on={overlay.tf5m} onChange={(v) => patch("tf5m", v)} />
                <Toggle label="15 minutes" on={overlay.tf15m} onChange={(v) => patch("tf15m", v)} />
                <Toggle label="Combined consensus" on={overlay.tfCombined} onChange={(v) => patch("tfCombined", v)} />
                <Slider
                  label="Min TFs to agree"
                  value={overlay.tfMinAgree}
                  min={2}
                  max={3}
                  step={1}
                  hint="Combined fires only when this many independent TFs share a side"
                  onChange={(v) => patch("tfMinAgree", v)}
                />
              </Grid>
              <div className="grid gap-2 sm:grid-cols-3">
                {(
                  [
                    { tf: "1m", on: overlay.tf1m, hint: "fast · noise lane", w: "0.85" },
                    { tf: "5m", on: overlay.tf5m, hint: "structure lane", w: "1.00" },
                    { tf: "15m", on: overlay.tf15m, hint: "bias lane", w: "1.20" },
                  ] as const
                ).map((row) => (
                  <div key={row.tf} className="rounded-lg border border-border bg-bg2 px-3 py-2">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-sm">{row.tf}</span>
                      <span className={`font-mono text-xs ${row.on ? "text-primary" : "text-faint"}`}>{row.on ? "ON" : "OFF"}</span>
                    </div>
                    <p className="mt-1 text-xs text-muted">{row.hint}</p>
                    <p className="font-mono text-[10px] text-faint">weight {row.w}</p>
                  </div>
                ))}
              </div>
              <p className="text-sm text-muted">
                Direct TF Indications stay visible even when combined is on. Combined is preferred for entries. Extra venues stay on 1m.
              </p>
            </Card>
          )}

          {section === "dca" && (
            <Card title="DCA" hint="Independent of Block · adds against a position · scored on its own adds (last-15 PF / last-25 deact) · off by default">
              <Toggle
                label="DCA enabled"
                on={overlay.dcaEnabled === true}
                onChange={(v) => { patch("dcaEnabled", v); patch("stratDca", v); }}
              />
              <Toggle
                label="Auto calculation (rungs from each position's own stop, one small rung, exposure ceiling)"
                on={overlay.dcaAuto !== false}
                onChange={(v) => patch("dcaAuto", v)}
              />
              <Toggle
                label="Also on Set positions (the Set keeps its own stop and TP; the Set is scored on its base result)"
                on={overlay.dcaOnSets === true}
                onChange={(v) => patch("dcaOnSets", v)}
              />
              <Toggle
                label="Also on Axis-admitted positions (only while an Axis is on and the coordinator allows)"
                on={overlay.dcaOnAxis === true}
                onChange={(v) => patch("dcaOnAxis", v)}
              />
              <Grid>
                <Num
                  label="Max exposure × base size (auto; 0 = no ceiling)"
                  value={overlay.dcaMaxExposureX}
                  min={0}
                  max={8}
                  step={0.5}
                  onChange={(v) => patch("dcaMaxExposureX", v)}
                />
                <CsvField
                  label="Auto rungs (fractions of the position's stop distance)"
                  value={(overlay.dcaAutoFracs ?? [0.4]).join(", ")}
                  hint="0.02 .. 0.9, up to 12; 0.4 = one late rung (default); 0.1, 0.15, 0.2 = three early rungs"
                  onCommit={(t) => patch("dcaAutoFracs", dcaAutoFracsOf(t))}
                />
                <Num
                  label="Auto rung size × original base"
                  value={overlay.dcaAutoMult ?? 0.5}
                  min={0.05}
                  max={2}
                  step={0.05}
                  onChange={(v) => patch("dcaAutoMult", v)}
                />
              </Grid>
              <Toggle
                label="Auto-deact on last-25 avg loss"
                on={overlay.dcaAutoDeact !== false}
                onChange={(v) => patch("dcaAutoDeact", v)}
              />
              <details className="mt-3" open={overlay.dcaAuto === false} data-testid="dca-manual">
              <summary className="cursor-pointer font-mono text-xs text-muted">Manual static settings (used when Auto calculation is off)</summary>
              <Grid>
                <Num
                  label="Max steps"
                  value={overlay.dcaMaxSteps}
                  min={0}
                  max={10000}
                  step={1}
                  hint="0 = unlimited"
                  onChange={(v) => patch("dcaMaxSteps", v)}
                />
                <Num
                  label="Cooldown s"
                  value={overlay.dcaCooldownSeconds}
                  min={5}
                  max={180}
                  step={5}
                  onChange={(v) => patch("dcaCooldownSeconds", v)}
                />
                <Num
                  label="Breakeven +"
                  value={overlay.dcaBreakevenProfitPct}
                  min={0.05}
                  max={1}
                  step={0.05}
                  onChange={(v) => patch("dcaBreakevenProfitPct", v)}
                />
                <Num
                  label="Min PF"
                  value={overlay.dcaMinPf}
                  min={MIN_PF_FLOOR}
                  max={1.5}
                  step={0.05}
                  onChange={(v) => patch("dcaMinPf", v)}
                />
                <Num
                  label="DCA PF window"
                  value={overlay.dcaPfWindow ?? overlay.pfWindow}
                  min={5}
                  max={40}
                  step={1}
                  onChange={(v) => patch("dcaPfWindow", v)}
                />
                <Num
                  label="DCA deact N"
                  value={overlay.dcaDeactN ?? overlay.setDeactN}
                  min={10}
                  max={80}
                  step={1}
                  onChange={(v) => patch("dcaDeactN", v)}
                />
              </Grid>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
                  <div className="font-mono text-xs text-muted">Take profit mode</div>
                  <select
                    className="mt-2 min-h-11 w-full rounded-lg border border-border bg-surface px-2 font-mono text-sm"
                    value={overlay.dcaTakeProfitMode || "average"}
                    onChange={(e) => patch("dcaTakeProfitMode", e.target.value)}
                  >
                    <option value="average">average entry</option>
                    <option value="last">last fill</option>
                    <option value="first">first fill</option>
                  </select>
                </label>
              </div>
              <p className="mt-3 font-mono text-xs text-muted">Step distances % from average entry</p>
              <Grid>
                {(overlay.dcaStepDistancesPct || [0.5, 1, 1.5, 2]).slice(0, overlay.dcaMaxSteps || undefined).map((d, i) => (
                  <Num
                    key={`dist-${i}`}
                    label={`Distance #${i + 1}`}
                    value={d}
                    min={0.1}
                    max={8}
                    step={0.1}
                    unit="%"
                    onChange={(v) => {
                      const next = [...(overlay.dcaStepDistancesPct || [])];
                      next[i] = v;
                      patch("dcaStepDistancesPct", next);
                    }}
                  />
                ))}
              </Grid>
              <p className="mt-3 font-mono text-xs text-muted">Volume multipliers vs parent</p>
              <Grid>
                {(overlay.dcaStepVolumeMultipliers || [1.5, 2, 2.3, 2.5]).slice(0, overlay.dcaMaxSteps || undefined).map((m, i) => (
                  <Num
                    key={`mult-${i}`}
                    label={`Vol × #${i + 1}`}
                    value={m}
                    min={0.5}
                    max={8}
                    step={0.1}
                    onChange={(v) => {
                      const next = [...(overlay.dcaStepVolumeMultipliers || [])];
                      next[i] = v;
                      patch("dcaStepVolumeMultipliers", next);
                    }}
                  />
                ))}
              </Grid>
              </details>
            </Card>
          )}

          {section === "axes" && (
            <Card title="Coordination · rearrangements · thresholds" hint="CTS Main-stage axes live on pulse">
              <Num label="Axis recovery volume ratio" value={overlay.axisRecoveryRatio} min={1} max={1.5} step={.05}
                hint="After one or two losses, requires qualified Core and PF above 1.20 over 20 closes. Three losses reduce size to half. Set 1 to disable."
                onChange={v => patch("axisRecoveryRatio", v)} />
              <div className="space-y-2">
                <LiveAxis
                  name="Previous"
                  range="4–12 step 2"
                  enabled={overlay.axisPrevEnabled}
                  window={overlay.axisPrevMaxWindow}
                  min={4}
                  max={12}
                  step={2}
                  onEn={(v) => patch("axisPrevEnabled", v)}
                  onWin={(v) => patch("axisPrevMaxWindow", v)}
                />
                <LiveAxis
                  name="Last"
                  range="1–10"
                  enabled={overlay.axisLastEnabled}
                  window={overlay.axisLastMaxWindow}
                  min={1}
                  max={10}
                  step={1}
                  onEn={(v) => patch("axisLastEnabled", v)}
                  onWin={(v) => patch("axisLastMaxWindow", v)}
                />
                <LiveAxis
                  name="Continuous"
                  range="1–8"
                  enabled={overlay.axisContEnabled}
                  window={overlay.axisContMaxWindow}
                  min={1}
                  max={8}
                  step={1}
                  onEn={(v) => patch("axisContEnabled", v)}
                  onWin={(v) => patch("axisContMaxWindow", v)}
                />
                <LiveAxis
                  name="Pause"
                  range="1–8"
                  enabled={overlay.axisPauseEnabled}
                  window={overlay.axisPauseMaxWindow}
                  min={1}
                  max={8}
                  step={1}
                  onEn={(v) => patch("axisPauseEnabled", v)}
                  onWin={(v) => patch("axisPauseMaxWindow", v)}
                />
              </div>
              <Grid>
                <Num label="Min PF" value={overlay.minPf} min={0.8} max={3} step={0.05} onChange={(v) => patch("minPf", v)} />
                <Num label="Noise" value={overlay.noise} min={0.01} max={0.2} step={0.01} onChange={(v) => patch("noise", v)} />
                <Num label="Vol weight" value={overlay.volWeight} min={0.05} max={1} step={0.05} onChange={(v) => patch("volWeight", v)} />
                <Num label="Min step" value={overlay.minStep} min={1} max={12} step={1} onChange={(v) => patch("minStep", v)} />
                {!overlay.stageLastN.enabled && <Slider label="Execution last N (end of Real)" value={overlay.execGateN} min={0} max={60} step={5} hint="the newest N results of the lane's Real Set must pass the minimum PF again right before execution; 0 = off (10 .. 35 tested)" onChange={(v) => patch("execGateN", v)} />}
                <EnableSlider label="Absolute price-distance Sets" on={overlay.setPriceDistanceGrid} hint="Each stop and trailing gap gets its own Set and PF evidence. Existing cost and protection floors still apply." onChange={(value) => patch("setPriceDistanceGrid", value)} />
                {overlay.setPriceDistanceGrid && <>
                  <div className="space-y-2">
                    <CsvField label="SL distances (%)" value={overlay.setPriceSlDistances.join(", ")} hint="0.10–0.80% in 0.05% steps, then 0.90–2.20% in 0.10% steps" onCommit={(value) => patch("setPriceSlDistances", priceSlDistancesOf(value.trim() ? value.split(/[,;\s]+/) : undefined))} />
                    <button type="button" className="text-xs text-muted underline hover:text-fg" onClick={() => patch("setPriceSlDistances", LOW_PRICE_SL_DISTANCES)}>
                      Use 0.10–0.80% in 0.05% steps
                    </button>
                  </div>
                  <CsvField label="Trailing gaps (%)" value={overlay.setPriceTrailGaps.join(", ")} hint="0.2–2.6% in 0.1% steps" onCommit={(value) => patch("setPriceTrailGaps", priceDistancesOf(value.trim() ? value.split(/[,;\s]+/) : undefined, PRICE_TRAIL_GAPS))} />
                </>}
                <EnableSlider label="Auto SL range per TP step" on={overlay.slAutoRange} hint="each TP step (and direction) learns its min / max SL ratio from the orders closed before the window it judges; a Set outside it is not valid (trailing Sets never); without enough orders the manual grid below stands" onChange={(v) => patch("slAutoRange", v)} />
                <Slider label="Auto SL range: orders a range needs" value={overlay.slAutoMin} min={1} max={500} step={1} onChange={(v) => patch("slAutoMin", v)} />
                <Slider label="Auto SL range: tolerance to the best PF (%)" value={overlay.slAutoTol} min={0} max={50} step={1} hint="the widest range whose PF is within this of the best" onChange={(v) => patch("slAutoTol", v)} />
                <Slider label="Min TP step of the TP / Exit Sets" value={overlay.tpStepMin} min={0} max={32} step={1} hint={`no TP Set under ${(overlay.tpStepMin * 0.1).toFixed(1)}% (0 = the grid's min step); trailing stops do not move. Live x02 (11-12 .. 11-15): TP Sets from 2.6 % read PF 1.04 on 92 closes, all of them 0.77 on 264`} onChange={(v) => patch("tpStepMin", v)} />
                <Slider label="Min trailing arm (TP steps)" value={overlay.trailStepMin} min={0} max={20} step={1} hint={`no trailing Set arms under ${(overlay.trailStepMin * 0.1).toFixed(1)}% (0 = every arm the grid builds)`} onChange={(v) => patch("trailStepMin", v)} />
                <Slider label="Min SL ratio" value={overlay.setSlMinRatio} min={0} max={2} step={0.25} hint="no Set is built with a stop under this ratio x TP (0 = off)" onChange={(v) => patch("setSlMinRatio", v)} />
                <Slider label="Exit Set hold" value={overlay.exitSetHoldBars} min={0} max={720} step={30} unit="min" hint="time exit of Exit Sets (no TP); 0 = the global time stop" onChange={(v) => patch("exitSetHoldBars", v)} />
                <Toggle label="Time exit on trailing Sets (on by default; off: no max hold, they leave by stop and trail only)" on={overlay.trailTimeExit} onChange={(v) => patch("trailTimeExit", v)} />
                <Slider label="Trailing Sets' own max hold" value={overlay.trailHoldBars} min={0} max={1440} step={30} unit="min" hint="with the time exit on: 0 = the global time stop" onChange={(v) => patch("trailHoldBars", v)} />
                <Toggle label="Trailing stop moves once per completed 1m candle (off: on every tick live, which the replay cannot prove)" on={overlay.trailOnClose} onChange={(v) => patch("trailOnClose", v)} />
                <Slider label="Min PF of a window's parts (long, short, minimal)" value={overlay.stageBlockPf} min={0} max={3} step={0.05} hint="the whole window asks the Set's minimum PF; 0 = every part asks it too" onChange={(v) => patch("stageBlockPf", v > 0 ? Math.max(1, v) : 0)} />
                <SwitchedOff label="Longest drawdown time per TP step (step:hours; other steps read the general limit)" value={Object.entries(overlay.maxDdtByStep).map(([k, v]) => `${k}:${v}`).join(", ")} placeholder="e.g. 5:6, 20:16"
                  onSave={(xs) => patch("maxDdtByStep", Object.fromEntries(xs.map((x) => x.split(":").map(Number)).filter(([k, v]) => Number.isInteger(k) && k > 0 && v > 0)))} />
                <SwitchedOff label="TP steps switched off" value={overlay.tpStepsOff.join(", ")} placeholder="e.g. 5, 7, 19" onSave={(xs) => patch("tpStepsOff", xs.map(Number).filter((k) => Number.isInteger(k) && k >= 1))} />
                <SwitchedOff label="Indication directions switched off" value={overlay.packSidesOff.join(", ")} placeholder="e.g. flow:L, reversion:S" onSave={(xs) => patch("packSidesOff", xs.filter((k) => /^.+:[LS]$/.test(k)))} />
                <Toggle label="No time exit once a trail has armed (the max hold applies only while unarmed)" on={overlay.trailHoldArmedFree} onChange={(v) => patch("trailHoldArmedFree", v)} />
                {(["micro", "minimal", "short", "normal", "long", "wide"] as const).map((rg) => {
                  const xs = overlay.slRatiosByRange?.[rg] ?? [];
                  const own = xs.length > 0;
                  const lo = own ? xs[0] : 0.5;
                  const hi = own ? xs[xs.length - 1] : 1.25;
                  const setRange = (a: number, b: number) => {
                    const from = Math.min(a, b), to = Math.max(a, b);
                    const list: number[] = [];
                    for (let r = from; r <= to + 1e-9; r += 0.1) list.push(Math.round(r * 100) / 100);
                    patch("slRatiosByRange", { ...overlay.slRatiosByRange, [rg]: list });
                  };
                  const clear = () => {
                    const next = { ...overlay.slRatiosByRange };
                    delete next[rg];
                    patch("slRatiosByRange", next);
                  };
                  return (
                    <div key={rg} className="grid grid-cols-[1fr_1fr_auto] items-end gap-2">
                      <Num label={`${rg} SL min ${own ? "" : "(global grid)"}`} value={lo} min={0.1} max={2} step={0.1} onChange={(v) => setRange(v, hi)} />
                      <Num label={`${rg} SL max`} value={hi} min={0.1} max={2} step={0.1} onChange={(v) => setRange(lo, v)} />
                      <button type="button" className="mb-1 text-xs text-muted hover:text-fg" disabled={!own} onClick={clear}>global</button>
                    </div>
                  );
                })}
                <Num label="Max SL ratio" value={overlay.maxStopLossRatio} min={0.25} max={5} step={0.1} onChange={(v) => patch("maxStopLossRatio", v)} />
                <Num label="Trail min step" value={overlay.trailingMinStep} min={1} max={30} step={1} onChange={(v) => patch("trailingMinStep", v)} />
                <Num
                  label="Pos-count vol ratio"
                  value={overlay.posCountsVolumeRatio}
                  min={0}
                  max={0.3}
                  step={0.01}
                  onChange={(v) => patch("posCountsVolumeRatio", v)}
                />
                <Num
                  label="Rearrange gap"
                  value={overlay.rearrangeGap}
                  min={0.05}
                  max={0.6}
                  step={0.01}
                  onChange={(v) => patch("rearrangeGap", v)}
                />
              </Grid>
              <Toggle label="Rearrange weak slots" on={overlay.rearrange} onChange={(v) => patch("rearrange", v)} />
              <p className="text-sm text-muted">
                Last/Prev PF gates entries. Pause halts on a loss streak. Cont caps live slots.
                Rearrange frees a weak open for a stronger signal when the confidence gap clears.
              </p>
            </Card>
          )}

          {section === "volume" && (
            <Card title="Volume" hint="USDT type · factors · position cost">
              <Grid>
                <KV k="Volume type" v={String(cts?.volume_type ?? "usdt")} />
                <KV k="Base volume factor" v={String(num(cts?.baseVolumeFactor ?? cts?.volume_factor, 1))} />
                <KV k="Live volume factor" v={String(num(cts?.volume_factor_live ?? cts?.live_volume_factor, 1))} />
                <KV k="Preset volume factor" v={String(num(cts?.volume_factor_preset, 1))} />
                <KV k="Signal volume factor" v={String(num(cts?.volume_factor_signal, 1))} />
                <KV k="Volume step ratio" v={String(num(cts?.volume_step_ratio, 0.6))} />
                <KV k="Pos-count volume ratio" v={String(overlay.posCountsVolumeRatio)} />
                <KV k="Exchange position cost" v={String(overlay.positionCostPct)} />
                <Slider
                  label="Volume factor"
                  value={overlay.volumeFactor ?? 0.05}
                  min={0.05}
                  max={5}
                  step={0.05}
                  hint={`Effective sizing factor ×${(overlay.volumeFactor / VOLUME_SIZING_DIVISOR).toFixed(3)} before venue lot minimums`}
                  onChange={(v) => patch("volumeFactor", v)}
                />
                <Num
                  label="Pulse notional USDT"
                  value={overlay.targetNotional}
                  min={1}
                  max={20}
                  step={0.05}
                  onChange={(v) => patch("targetNotional", v)}
                />
                <Num
                  label="Max position USDT"
                  value={overlay.sizeMaxNotional ?? 25}
                  min={0.2}
                  max={5000}
                  step={0.5}
                  hint="Hard ceiling for one position's notional, whatever the balance or the factor."
                  onChange={(v) => patch("sizeMaxNotional", v)}
                />
                <Num
                  label="Max entry slippage %"
                  value={overlay.maxEntrySlipPct ?? 0.75}
                  min={0.05}
                  max={5}
                  step={0.05}
                  hint="A fill farther than this from the price the entry was decided at is closed at once and the symbol rests 30 min."
                  onChange={(v) => patch("maxEntrySlipPct", v)}
                />
                <Num
                  label="Drawdown halt %"
                  value={overlay.ddHaltPct ?? 80}
                  min={0}
                  max={90}
                  step={1}
                  hint="Entries halt when equity falls this far below the start equity of the active session (owner default 80). 0 = off (no drawdown protection)."
                  onChange={(v) => patch("ddHaltPct", v)}
                />
                <Toggle
                  label="Drawdown halt measures from the active session's start (off: the stored start equity)"
                  on={(overlay.ddHaltBasis ?? "session") === "session"}
                  onChange={(v) => patch("ddHaltBasis", v ? "session" : "start")}
                />
                <Num
                  label="Size % of balance"
                  value={overlay.sizePctOfBalance ?? 1}
                  min={0}
                  max={25}
                  step={0.1}
                  hint="Position notional = balance x this % x volume factor (raised to the exchange minimum). 0 = fixed pulse notional."
                  onChange={(v) => patch("sizePctOfBalance", v)}
                />
                <Toggle
                  label="Strict entry budget (skip instead of exceeding the balance-relative amount)"
                  on={overlay.strictSizeCap}
                  onChange={(v) => patch("strictSizeCap", v)}
                />
                <Num
                  label="Max modeled stop loss + cost %"
                  value={overlay.maxModeledStopLossPct}
                  min={0}
                  max={100}
                  step={0.1}
                  hint="0 = off. Filters Sets by initial stop distance plus modeled cost; live losses can exceed it."
                  onChange={(v) => patch("maxModeledStopLossPct", v)}
                />
                <KV
                  k="Effective notional before venue minimum"
                  v={
                    Math.min(
                      (overlay.sizePctOfBalance ?? 0) > 0 && Number(stats?.equity) > 0
                        ? ((Number(stats?.equity) * (overlay.sizePctOfBalance ?? 0)) / 100) * (overlay.volumeFactor / VOLUME_SIZING_DIVISOR)
                        : overlay.targetNotional * (overlay.volumeFactor / VOLUME_SIZING_DIVISOR),
                      overlay.sizeMaxNotional ?? 25,
                    ).toFixed(2)
                  }
                />
                <Toggle
                  label="Always max leverage"
                  on={overlay.useMaxLeverage !== false}
                  onChange={(v) => patch("useMaxLeverage", v)}
                />
                <Toggle
                  label="Lower the leverage to keep liquidation beyond the Set's stop (off, default: always the exchange maximum; on: 1 / (2 × stop + 0.5 %))"
                  on={overlay.leverageStopCap === true}
                  onChange={(v) => patch("leverageStopCap", v)}
                />
                <Num
                  label={overlay.useMaxLeverage !== false ? "Fallback leverage" : "Pulse leverage"}
                  value={overlay.leverage}
                  min={1}
                  max={150}
                  step={1}
                  onChange={(v) => patch("leverage", v)}
                />
              </Grid>
            </Card>
          )}

          {section === "controls" && (
            <Card title="Control orders" hint="Per-order SL+TP plus symbol+direction security range · hedge, no reduceOnly">
              <Toggle
                label="Place SL/TP on exchange"
                on={overlay.controlOrders}
                onChange={(v) => patch("controlOrders", v)}
              />
              <Grid>
                <Num label="Stop %" value={overlay.slPct} min={0.1} max={5} step={0.02} onChange={(v) => patch("slPct", v)} />
                <Num label="Take profit %" value={overlay.tpPct} min={0.1} max={8} step={0.05} onChange={(v) => patch("tpPct", v)} />
                <KV k="CTS SL cost ratios" v={arrJoin(cts?.activeStopLossPositionCostRatios, "2, 3, 5")} />
                <KV k="CTS TP multipliers" v={arrJoin(cts?.activeTakeProfitMultipliers, "1.25, 1.5, 1")} />
                <KV k="CTS control_orders" v={bool(cts?.control_orders, true) ? "1" : "0"} />
                <KV k="Working type" v="MARK_PRICE" />
              </Grid>
              <ControlsLive stats={stats} />
              <p className="text-sm text-muted">
                After every parent fill and every Block add, protection is rebuilt for the exact
                aggregate quantity. Trail replaces the live STOP_MARKET. Security SL/TP always exist
                on the symbol+direction book using the widest order range.
              </p>
            </Card>
          )}

          {section === "indication" && (
            <Card title="Indications" hint="CTS types: State is the consensus Indication · Direction / Move / Active / Common / Signals run independently">
              <Grid>
                <EnableSlider label="Indications on" on={overlay.indEnabled} onChange={(v) => patch("indEnabled", v)} />
                <EnableSlider label="State" on={overlay.indTypeState !== false} hint="tf_combined + low-stop consensus — the Indication" onChange={(v) => patch("indTypeState", v)} />
                <EnableSlider label="Direction" on={overlay.indTypeDirection !== false} hint="post-reversal two-window, independent Long/Short" onChange={(v) => patch("indTypeDirection", v)} />
                <EnableSlider label="Move" on={overlay.indTypeMove !== false} hint="same-dir displacement, independent Long/Short" onChange={(v) => patch("indTypeMove", v)} />
                <EnableSlider label="Active" on={overlay.indTypeActive !== false} hint="outbreak 3/5/10 vs previous window" onChange={(v) => patch("indTypeActive", v)} />
                <EnableSlider label="Common" on={overlay.indTypeCommon !== false} hint="RSI + MACD + EMA + Bollinger" onChange={(v) => patch("indTypeCommon", v)} />
                <EnableSlider label="Signals" on={overlay.indTypeSignals !== false} hint="per-TF evaluateSignalCandles" onChange={(v) => patch("indTypeSignals", v)} />
                <EnableSlider label="Extra venues (Binance/Bybit)" on={overlay.indExtraSources} onChange={(v) => patch("indExtraSources", v)} />
                <Num label="Min sources" value={overlay.indMinSources} min={2} max={8} step={1} onChange={(v) => patch("indMinSources", v)} />
                <Num label="Min agreement" value={overlay.indMinAgreement} min={0.5} max={0.95} step={0.05} onChange={(v) => patch("indMinAgreement", v)} />
                <Num label="Min confidence" value={overlay.indMinConfidence} min={0.5} max={0.95} step={0.05} onChange={(v) => patch("indMinConfidence", v)} />
                <Num label="Min strength" value={overlay.indMinStrength} min={0.05} max={0.6} step={0.05} onChange={(v) => patch("indMinStrength", v)} />
                <Num label="SL min %" value={overlay.indStopMinPct} min={0.1} max={1} step={0.05} onChange={(v) => patch("indStopMinPct", v)} />
                <Num label="SL max %" value={overlay.indStopMaxPct} min={0.4} max={3} step={0.05} onChange={(v) => patch("indStopMaxPct", v)} />
                <Num label="ATR × SL" value={overlay.indAtrMult} min={0.4} max={2} step={0.05} onChange={(v) => patch("indAtrMult", v)} />
                <Num label="Reward / risk" value={overlay.indRewardRisk} min={1.05} max={4} step={0.1} onChange={(v) => patch("indRewardRisk", v)} />
                <KV k="Outbreak ranges" v={arrJoin(cts?.activeOutbreakRanges, "3, 5, 10")} />
                <KV k="Noise filter" v={String(num(cts?.activeNoiseFilter, 0.05))} />
              </Grid>
              <p className="mt-3 text-xs text-muted">
                State is the actual Indication (combined TF + multi-source consensus). Direction, Move, Active, Common and Signals
                process additionally and independently when their slider is ON.
              </p>
            </Card>
          )}

          {section === "pulse" && (
            <Card title="Pulse overlay" hint="Always max leverage per contract. Order qty is raised to exchange min lot / min USDT if the target is smaller.">
              <Grid>
                <Num label="Max open" value={overlay.maxOpen} min={0} max={10000} step={1} hint="0 = unlimited" onChange={(v) => patch("maxOpen", v)} />
                <Num label="Max per group" value={overlay.maxPerGroup} min={0} max={10000} step={1} hint="0 = unlimited" onChange={(v) => patch("maxPerGroup", v)} />
                <Num label="Cycle s" value={overlay.scanS} min={0.2} max={8} step={0.05} onChange={(v) => patch("scanS", v)} />
                <Num label="Cooldown s" value={overlay.cooldownS} min={0} max={60} step={1} onChange={(v) => patch("cooldownS", v)} />
                <Num label="Stagger s" value={overlay.staggerS} min={0.05} max={5} step={0.01} onChange={(v) => patch("staggerS", v)} />
                <Num label="Max hold s" value={overlay.timeStopS} min={300} max={21600} step={60} hint="hard cap 6h" onChange={(v) => patch("timeStopS", v)} />
                <Num label="Scratch s" value={overlay.scratchS} min={20} max={1800} step={5} onChange={(v) => patch("scratchS", v)} />
                <Num label="Scratch min %" value={overlay.scratchMinPct} min={0.05} max={1} step={0.01} onChange={(v) => patch("scratchMinPct", v)} />
              </Grid>
            </Card>
          )}

          {section === "symbols" && (
            <Card title="Symbols" hint={`Default rank · max leverage then Volatility 1H · cap ${MAX_SYMBOLS > 0 ? MAX_SYMBOLS : "unlimited"}`}>
              <div className="mb-4 text-sm">
                <Toggle label="Forced · prioritize in dynamic scan" on={(overlay.forcedSymbols ?? DEFAULT_FORCED_SYMBOLS).length > 0}
                  onChange={on => patch("forcedSymbols", on ? [...DEFAULT_FORCED_SYMBOLS] : [])} />
                <p className="mt-1 text-xs opacity-70">{(overlay.forcedSymbols ?? DEFAULT_FORCED_SYMBOLS).join(", ")} · Open positions take priority. Only listed contracts count toward the cap. Entry checks still apply.</p>
              </div>
              <Toggle
                label="All USDT-M swaps"
                on={overlay.symbolsAll || overlay.symbols.includes("*") || overlay.symbols.includes("ALL")}
                onChange={(v) => {
                  patch("symbolsAll", v);
                  patch("symbols", v ? ["*"] : [...overlay.symbols.filter((s) => s !== "*" && s !== "ALL")]);
                }}
              />
              <div className="mt-3">
                <Grid>
                  <Num label="Dynamic cap" value={overlay.symbolCap} min={0} max={10000} step={1} hint="0 = unlimited. With Dynamic on, the engine keeps every USDT-M name (ranked max leverage then 1H vol) plus any open positions." onChange={(v) => patch("symbolCap", Math.max(0, Math.round(v)))} />
                </Grid>
              </div>
              <div className="mt-3">
                <SymbolPicker
                  selected={overlay.symbols}
                  sort={overlay.symbolSort}
                  dynamic={overlay.symbolsDynamic !== false}
                  onSortChange={(s) => patch("symbolSort", s)}
                  onDynamicChange={(v) => patch("symbolsDynamic", v)}
                  onCap={(n) => {
                    patch("symbolCap", n);
                    patch("symbolsAll", false);
                  }}
                  onChange={(next) => {
                    patch("symbols", next);
                    patch("symbolsAll", next.includes("*") || next.includes("ALL"));
                  }}
                />
              </div>
            </Card>
          )}

          <div className="sticky bottom-2 z-10 flex flex-wrap items-center gap-3 rounded-radius border border-border bg-surface px-4 py-3">
            {conn === "overall" ? (
              <>
                <button
                  type="button"
                  onClick={() => onSave("live")}
                  data-testid="save-overlay-live"
                  disabled={saving || !ready}
                  className="min-h-11 rounded-lg bg-primary px-4 text-sm font-medium text-bg disabled:opacity-40"
                >
                  {saving ? "Saving…" : "Save to Live"}
                </button>
                <button
                  type="button"
                  onClick={() => onSave("vst")}
                  data-testid="save-overlay-vst"
                  disabled={saving || !ready}
                  className="min-h-11 rounded-lg bg-primary px-4 text-sm font-medium text-bg disabled:opacity-40"
                >
                  {saving ? "Saving…" : "Save to VST"}
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={() => onSave(conn)}
                data-testid="save-overlay"
                disabled={saving || !ready}
                className="min-h-11 rounded-lg bg-primary px-4 text-sm font-medium text-bg disabled:opacity-40"
              >
                {saving ? "Saving…" : "Save overlay"}
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                dirtyRef.current = true;
                setOverlay(overlayFromCts(cts ?? {}));
                setDirty(true);
                setSaveMsg("Reset to CTS defaults");
              }}
              className="min-h-11 rounded-lg border border-border px-4 text-sm text-muted"
            >
              Reset from CTS
            </button>
            <button
              type="button"
              data-testid="reset-defaults"
              title="Restore all settings as unsaved values; review before saving"
              onClick={() => {
                dirtyRef.current = true;
                setOverlay(defaultOverlay());
                setDirty(true);
                setSaveMsg("Defaults restored · unsaved");
              }}
              className="min-h-11 rounded-lg border border-border px-4 text-sm text-muted"
            >
              Reset defaults
            </button>
            <span className="text-sm text-muted" data-testid="save-status">
              {saving
                ? "Saving…"
                : dirty
                  ? saveMsg || "Unsaved overlay"
                  : saveMsg || (conn === "overall" ? "Save writes Live or VST independently" : `Live values · ${conn}`)}
            </span>
          </div>
        </div>
      </div>
    </DeskShell>
  );
}

function StepPfTable({ overlay, stats }: { overlay: PulseOverlay; stats: LiveStats | null }) {
  const live = stats?.sets?.stepPf;
  const rows = stepPfRows(overlay, live?.steps);
  return (
    <details className="col-span-full rounded-lg border border-border bg-bg2 px-3 py-2" data-testid="step-pf-table">
      <summary className="cursor-pointer font-mono text-xs text-muted">
        Shared PF by TP step and direction (0.1–5.0%) · targets above 3.5% use the final Auto bucket
      </summary>
      <p className="mt-2 text-xs text-muted">Each direction keeps its own learned evidence. This shared table shows range overrides before pooled Auto. Independent Sets use their own learned PF first, then their configured fallback.</p>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-left font-mono text-xs">
          <thead className="text-muted">
            <tr>
              <th className="py-1">TP</th>
              <th>Direction</th>
              <th>Static</th>
              <th>Fallback</th>
              <th>Auto</th>
              <th>Used</th>
              <th>Source</th>
              <th>Orders read</th>
              <th>Admitted</th>
              <th>PF admitted</th>
              <th>PF all</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(({ step, tp, side, manual, fallback, used, source, evidence: r }) => {
              return (
                <tr key={`${step}:${side}`} className="border-t border-border">
                  <td className="py-0.5">{tp.toFixed(1)}%</td>
                  <td>{side > 0 ? "Long" : side < 0 ? "Short" : "Both"}</td>
                  <td>{manual.toFixed(3)}</td>
                  <td>{fallback.toFixed(3)}</td>
                  <td>{r?.auto != null ? r.auto.toFixed(2) : "–"}</td>
                  <td>{used.toFixed(3)}</td>
                  <td>{source}</td>
                  <td>{r?.orders ?? "–"}</td>
                  <td>{r?.admitted ?? "–"}</td>
                  <td>{r && r.orders ? r.pfAdmitted.toFixed(2) : "–"}</td>
                  <td>{r && r.orders ? r.pfAll.toFixed(2) : "–"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function PfWindowControls({
  overlay,
  patch,
  stats,
}: {
  overlay: PulseOverlay;
  patch: <K extends keyof PulseOverlay>(key: K, value: PulseOverlay[K]) => void;
  stats?: LiveStats | null;
}) {
  const byStep = overlay.minPfByStep !== false;
  return (
    <>
      <div className="col-span-full mt-1 font-mono text-[11px] text-muted">
        {overlay.stageLastN.enabled
          ? "Minimum PF by TP step sets the fallback for each Set. Auto PF can learn a separate floor for each parent lane and Last-N block from its own settled history."
          : "Minimum PF by TP step sets one floor per Set for the legacy stages and the Axis, Block and DCA gates on that Set’s own stream."}
      </div>
      <Toggle
        label="Minimum PF by TP step (on: replaces the window-size classes below)"
        on={byStep}
        onChange={(v) => patch("minPfByStep", v)}
      />
      {byStep ? <>
        <Toggle label="Use a separate Micro range PF floor"
          on={overlay.minPfByRange?.micro != null}
          onChange={(on) => {
            const floors = { ...overlay.minPfByRange };
            if (on) floors.micro = MICRO_RANGE_PF_DEFAULT;
            else delete floors.micro;
            patch("minPfByRange", floors);
          }} />
        {overlay.minPfByRange?.micro != null ? <Slider
          label="Micro range · minimum PF"
          value={overlay.minPfByRange.micro} min={1.001} max={2} step={0.001} digits={3}
          hint="Micro's own manual floor (TP steps 2–3) across Base, Main, Real and their strategy gates. With Auto per config Set on, a Micro Set with its own learned floor asks that; every other Micro Set asks this value, never a floor learned on other ranges. PF 1.000 is break-even after modeled costs."
          onChange={(value) => patch("minPfByRange", { ...overlay.minPfByRange, micro: value })} /> : null}
      </> : null}
      <Slider
        label="Signals packs · own minimum PF"
        value={overlay.minPfSignals}
        min={2.2}
        max={3}
        step={0.01}
        hint="The own manual floor of every Signals pack Set (sig-*) in every window and stage, whatever the step or window-size setting. With Auto per config Set on, a Signals Set's own learned floor first and this value as its fallback (never a floor learned on other packs). Minimum 2.20."
        onChange={(v) => patch("minPfSignals", v)}
      />
      <div className="col-span-full font-mono text-[11px] text-muted">
        Which floor a Set asks: Auto on → its own learned floor (per config Set) → its configuration's own manual floor (Signals, Micro range, an indication entry's lane policy) → the step's learned floor → 1 + TP% × ratio. Auto off → own manual floor → 1 + TP% × ratio. The Sets overview and the Stages table show the source of each floor.
      </div>
      <Toggle
        label="Exit Sets (no take-profit, leave by stop / time): off by default since 2026-11-15 (they lost on both windows)"
        on={overlay.exitSets === true}
        onChange={(v) => patch("exitSets", v)}
      />
      <Toggle
        label="Choose among valid Sets by the lane's own Set (Real / Real Negative orders), not the raw Base tape"
        on={overlay.rankByLane !== false}
        onChange={(v) => patch("rankByLane", v)}
      />
      <Toggle
        label="Profit group gate: a group (indication × type × TP range × lane) opens positions only while its own newest executed results are profitable (PF ≥ the floor below, judged on the results it has)"
        on={overlay.groupGate === true}
        onChange={(v) => patch("groupGate", v)}
      />
      {overlay.groupGate === true ? (
        <Grid>
          <Slider label="Group gate · newest executed results" value={overlay.groupGateN} min={1} max={50} step={1}
            hint="At most this many of the group's newest executed results are judged (fewer if it has fewer)."
            onChange={(v) => patch("groupGateN", Math.max(1, Math.min(200, Math.round(v))))} />
          <Slider label="Group gate · minimum PF" value={overlay.groupGatePf} min={0.5} max={2} step={0.05}
            hint="1.00 = break-even after costs. A group below it opens nothing new; its open positions run on."
            onChange={(v) => patch("groupGatePf", Math.max(0.5, Math.min(3, Math.round(v * 100) / 100)))} />
          <Slider label="Group gate · window (hours)" value={overlay.groupGateHours} min={1} max={72} step={1}
            hint="Results older than this are forgotten, so a blocked group re-tests itself."
            onChange={(v) => patch("groupGateHours", Math.max(1, Math.min(72, Math.round(v))))} />
          <Slider label="Group gate · results needed to judge" value={overlay.groupGateMin} min={1} max={10} step={1}
            hint="1 = judged on the results it has (owner rule: no minimum-orders gate); more lets a group lose that many times before it is blocked."
            onChange={(v) => patch("groupGateMin", Math.max(1, Math.min(50, Math.round(v))))} />
        </Grid>
      ) : null}
      <Toggle
        label="Config gate: one configuration Set (Set × lane) opens positions only while its own newest executed results are profitable"
        on={overlay.configGate === true}
        onChange={(v) => patch("configGate", v)}
      />
      {overlay.configGate === true ? (
        <Grid>
          <Slider label="Config gate · newest executed results" value={overlay.configGateN} min={1} max={50} step={1}
            hint="Shipped 5 (measured: N 3 / 5 / 10 identical; development 1.054 -> 1.129, sealed equal)." onChange={(v) => patch("configGateN", Math.max(1, Math.min(200, Math.round(v))))} />
          <Slider label="Config gate · minimum PF" value={overlay.configGatePf} min={0.5} max={2} step={0.05}
            hint="1.00 = break-even after costs." onChange={(v) => patch("configGatePf", Math.max(0.5, Math.min(3, Math.round(v * 100) / 100)))} />
          <Slider label="Config gate · window (hours)" value={overlay.configGateHours} min={1} max={72} step={1}
            hint="Results older than this are forgotten." onChange={(v) => patch("configGateHours", Math.max(1, Math.min(72, Math.round(v))))} />
        </Grid>
      ) : null}
      <Toggle
        label="Gate recovery: a blocked group or configuration reopens as soon as its Set's own paper results after its last executed result pass the same rule (never stuck until its results age out)"
        on={overlay.gateRecovery === true}
        onChange={(v) => patch("gateRecovery", v)}
      />
      <Toggle
        label="Scratch exit on Set lanes (off: a Set leaves only by its own stop, target and time; the global +0.16 % scratch cut every range's winners)"
        on={overlay.setScratchEnabled === true}
        onChange={(v) => patch("setScratchEnabled", v)}
      />
      <Toggle
        label={overlay.stageLastN.enabled ? "Auto PF · independent Stage and Last-N windows" : "Auto: learn the best floor for every step 0.1–3.5%"}
        on={byStep && overlay.minPfStepAuto !== false}
        onChange={(v) => patch("minPfStepAuto", v)}
      />
      <Slider
        label="Static Minimal PF Ratio"
        value={overlay.staticMinimalPfRatio}
        min={1} max={10} step={0.2}
        hint={`Base PF = 1 + TP% × ratio / 10. Before limits: ${[1, 2, 5, 10, 20, 50].map(k => `TP ${k} → ${ratioFloor(k * TP_UNIT_PCT, overlay.staticMinimalPfRatio).toFixed(3)}`).join(" · ")}`}
        onChange={v => patch("staticMinimalPfRatio", staticMinimalPfRatio(v))}
      />
      <Slider
        label="Auto minimal PF Ratio"
        value={overlay.minPfRatio}
        min={0} max={PF_RATIO_MAX} step={1}
        hint={overlay.minPfRatio ? `Higher ratios favor PF over order count. Admitted share exponent ${((10-overlay.minPfRatio)/10).toFixed(1)}. Default ${PF_RATIO_DEFAULT}.` : "Use the custom order weight below."}
        onChange={v => patch("minPfRatio", minPfRatio(v))}
      />
      <Slider
        label="Min PF: rise per stage (× 10 %)"
        value={overlay.minPfStageIncrease}
        min={0} max={10} step={0.1}
        hint={`TP 2 before limits · Base / Main / Real / Exec: ${stageFloors(ratioFloor(.2, overlay.staticMinimalPfRatio), overlay.minPfStageIncrease).map(f=>f.toFixed(4)).join(" / ")}`}
        onChange={v => patch("minPfStageIncrease", Math.max(0, Math.min(10, Math.round(v * 10) / 10)))}
      />
      <Slider
        label="Auto: last N orders selected on"
        value={overlay.minPfStepAutoN}
        min={3}
        max={50}
        step={1}
        hint="the Set's PF over its last N closed orders at entry (default 10) is what a floor is tried on"
        onChange={(v) => patch("minPfStepAutoN", v)}
      />
      {!overlay.stageLastN.enabled && <Slider
        label="Auto: orders a floor needs"
        value={overlay.minPfStepAutoMin}
        min={1}
        max={5000}
        step={10}
        hint="admitted orders (one per distinct Set tape) a floor needs before Auto can choose it; with too few on a step Auto uses its direction's pooled floor, and only without any the manual value"
        onChange={(v) => patch("minPfStepAutoMin", v)}
      />}
      {!overlay.stageLastN.enabled && <label className="flex items-center gap-2 text-xs">
        <input
          type="checkbox"
          checked={overlay.minPfStepAutoScope === "set"}
          onChange={(e) => patch("minPfStepAutoScope", e.target.checked ? "set" : "step")}
        />
        Use per-Set Auto PF for ordinary Sets. Configured Last-N profiles always learn from their own closes and use their manual floor while warming up.
      </label>}
      <Slider
        label="Auto per Set: orders a Set needs"
        value={overlay.minPfSetAutoMin}
        min={1}
        max={200}
        step={1}
        hint={overlay.stageLastN.enabled ? "Each window learns from its own parent Set before the last completed hour. Both chronological halves need sample support. Otherwise its fallback applies." : "admitted orders of the Set itself before its own floor is used; fewer = the defaults"}
        onChange={(v) => patch("minPfSetAutoMin", v)}
      />
      <Slider
        label="Auto per Set: re-fit after N new samples (0 = hourly)"
        value={overlay.minPfSetAutoEvery ?? 0}
        min={0}
        max={200}
        step={1}
        hint="each Set fits its own floor once it has its minimal samples, then pauses until this many new closed samples exist (fewer fits, same causal rule)"
        onChange={(v) => patch("minPfSetAutoEvery", v)}
      />
      {overlay.minPfRatio === 0 && <Slider
        label="Auto: relation factor PF vs orders"
        value={overlay.minPfAutoOrdersFactor ?? 0}
        min={0}
        max={3}
        step={0.05}
        hint={overlay.stageLastN.enabled ? "Higher values favour candidates that keep more of the Set's own observations. At 0, Auto scores the weaker of the two historical periods." : "0 selects the lowest floor within the tolerance of the best PF. Higher values favour more orders."}
        onChange={(v) => patch("minPfAutoOrdersFactor", Math.max(0, Math.min(3, Math.round(v * 100) / 100)))}
      />}
      <Slider
        label="Auto: tolerance to the best PF (%)"
        value={overlay.minPfStepAutoTol}
        min={1}
        max={20}
        step={1}
        hint={overlay.stageLastN.enabled ? "The required score improvement over this Set's fallback." : "Auto takes the lowest floor within this much of the best delivered PF."}
        onChange={(v) => patch("minPfStepAutoTol", v)}
      />
      <Slider
        label="Auto: lowest floor it may choose"
        value={overlay.minPfStepAutoLow ?? 1}
        min={1}
        max={3}
        step={0.01}
        hint="Auto never chooses a floor under this. At 1.00 it can admit break-even Sets after costs (x02 showed 1.00 for most steps above 1.6 %)."
        onChange={(v) => patch("minPfStepAutoLow", Math.max(1, Math.min(3, Math.round(v * 100) / 100)))}
      />
      <Slider
        label="Highest floor a TP step may ask"
        value={overlay.minPfStepAutoHigh ?? 2}
        min={1}
        max={3}
        step={0.01}
        hint="Caps the learned Auto floor and the manual 1 + TP % x ratio at this value in every stage (owner 2026-11-04: 1.27). A configuration's own manual floor (Signals 2.20, Micro range) is not capped. 2.00 = no cap."
        onChange={(v) => patch("minPfStepAutoHigh", Math.max(1, Math.min(3, Math.round(v * 100) / 100)))}
      />
      {overlay.stageLastN.enabled ? (
        <div className="col-span-full space-y-2">
          {stats?.sets?.setFloors && <p className="text-xs text-muted">{stats.sets.setFloors.learned ?? 0} Sets using learned floors · {stats.sets.setFloors.defaults ?? 0} using defaults</p>}
          <Grid>
            {TP_RANGES.map(({ id, label, lo }) => (
              <Num key={id} label={`${label} Auto PF fallback`} value={overlay.autoPfDefaultByRange[id] ?? manualFloor(lo * TP_UNIT_PCT, overlay)}
                min={1} max={2} step={0.01} hint="Used when the Set has too few samples or Auto finds no improvement. Set-specific floors take precedence."
                onChange={(value) => patch("autoPfDefaultByRange", { ...overlay.autoPfDefaultByRange, [id]: value })} />
            ))}
          </Grid>
        </div>
      ) : <StepPfTable overlay={overlay} stats={stats ?? null} />}
      <div className="col-span-full mt-2 font-mono text-[11px] text-muted">
        Minimum PF by last-N window size · used when the TP-step floor is off
      </div>
      <Toggle
        label="Minimum PF by window size (off = the one Set min PF for every window)"
        on={overlay.minPfBySize !== false}
        onChange={(v) => patch("minPfBySize", v)}
      />
      {(
        [
          ["Micro", "minPfMicro", "minPfMicroN"],
          ["Minimal", "minPfMinimal", "minPfMinimalN"],
          ["Short", "minPfShort", "minPfShortN"],
          ["Medium", "minPfMedium", "minPfMediumN"],
        ] as const
      ).map(([name, pfKey, nKey]) => (
        <div key={pfKey} className="contents">
          <Slider
            label={`Window ${name} · min PF`}
            value={overlay[pfKey]}
            min={MIN_PF_FLOOR}
            max={2.5}
            step={0.01}
            hint={`default ${PF_TYPE_DEFAULTS[pfKey].toFixed(2)} · windows of up to ${overlay[nKey]} orders`}
            onChange={(v) => patch(pfKey, v)}
          />
          <Slider
            label={`Window ${name} · up to N orders`}
            value={overlay[nKey]}
            min={1}
            max={100}
            step={1}
            hint="the largest window of this class"
            onChange={(v) => patch(nKey, v)}
          />
        </div>
      ))}
      <Slider
        label="Window Long · min PF"
        value={overlay.minPfLong}
        min={MIN_PF_FLOOR}
        max={3}
        step={0.01}
        hint={`default 1.50 · windows of more than ${overlay.minPfMediumN} orders`}
        onChange={(v) => patch("minPfLong", v)}
      />
    </>
  );
}

function CsvField({ label, value, hint, onCommit }: { label: string; value: string; hint?: string; onCommit: (v: string) => void }) {
  const [text, setText] = useState(value);
  useEffect(() => setText(value), [value]);
  return (
    <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
      <span className="font-mono text-xs text-muted">{label}</span>
      <input
        className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => onCommit(text)}
        onKeyDown={(e) => {
          if (e.key === "Enter") onCommit(text);
        }}
      />
      {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
    </label>
  );
}

function PauseChosen({ stats }: { stats: LiveStats | null }) {
  const chosen = stats?.sets?.pause?.chosen ?? {};
  const rows = Object.entries(chosen).sort((a, b) => b[1].median - a[1].median).slice(0, 24);
  if (!rows.length) return <p className="text-sm text-muted">No automatic choice yet: it appears after the next replay with the mode on auto.</p>;
  return (
    <div className="overflow-x-auto" data-testid="pause-chosen">
      <table className="w-full text-left font-mono text-xs">
        <thead className="text-muted">
          <tr>
            <th className="py-1">Indication</th>
            <th>Symbols</th>
            <th>With a pause</th>
            <th>Median min</th>
            <th>Max min</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([pack, r]) => (
            <tr key={pack} className="border-t border-border">
              <td className="py-1">{pack}</td>
              <td>{r.symbols}</td>
              <td>{r.withPause}</td>
              <td>{r.median}</td>
              <td>{r.max}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LastNLaneEditor({value,onChange}:{value:LastNLane[];onChange:(value:LastNLane[])=>void}) {
  const [error,setError]=useState("");
  const update=(i:number,patch:Partial<LastNLane>)=>{
    try { onChange(lastNLanes(value.map((p,k)=>k===i?{...p,...patch}:p)));setError(""); }
    catch(e) { setError(e instanceof Error?e.message:"Invalid window settings"); }
  };
  const numbers=(text:string)=>text.split(/[,;\s]+/).filter(Boolean).map(Number);
  return <details className="rounded border border-border p-3" data-testid="last-n-lane-editor">
    <summary className="cursor-pointer text-sm">Independent Last-N profiles ({value.length || "global windows"})</summary>
    <p className="my-2 text-xs text-muted">Each profile evaluates its own prior results. Changing a profile rebuilds its qualification history. Recent-loss filters pause new entries; held positions retain their exits.</p>
    {value.map((p,i)=><details key={p.id} className="my-2 rounded border border-border p-2">
      <summary className="cursor-pointer text-sm">{p.id} · {p.role}</summary>
      <Grid>
        <label className="text-xs">Role<select className="mt-1 block w-full rounded border border-border bg-bg p-2" value={p.role}
          onChange={e=>update(i,{role:e.target.value as LastNLane['role']})}>
          {['major','minor','independent','additional'].map(r=><option key={r}>{r}</option>)}
        </select></label>
        {([['baseLong','Base N',30],['baseShort','Base secondary N (0 = off)',15],['mainLong','Main N',20],['realN','Real N',12],['realNegN','Real negative N',12]] as const).map(([key,label,fallback])=>
          <Slider key={key} label={label} value={p.lastN[key]??fallback} min={key==='baseShort'?0:1} max={200} step={1}
            onChange={v=>update(i,{lastN:{...p.lastN,[key]:v}})} />)}
        {WINDOW_GRID_FIELDS.map(key => <CsvField key={key} label={`${key} independent windows`} value={(p.windowGrid?.[key] ?? []).join(", ")}
          hint="Enter one or more sample counts. Empty uses the profile window." onCommit={text=>{
            const windowGrid = {...p.windowGrid}, selected=numbers(text);
            if (selected.length) windowGrid[key]=selected; else delete windowGrid[key];
            update(i,{windowGrid:Object.keys(windowGrid).length ? windowGrid : undefined});
          }} />)}
        <CsvField label="Main short candidates" value={(p.lastN.mainShort??[5,10]).join(', ')} hint="1–200; limited by the configured short/long ratio"
          onCommit={text=>update(i,{lastN:{...p.lastN,mainShort:numbers(text)}})} />
        <CsvField label="Negative recovery windows" value={(p.lastN.negWindows??[5,10]).join(', ')} hint="1–200; the negative lane still needs its own positive Real PF"
          onCommit={text=>update(i,{lastN:{...p.lastN,negWindows:numbers(text)}})} />
        <Toggle label="Recent-loss filter" on={!!p.negativeFilter} onChange={on=>update(i,{negativeFilter:on?{windows:[3,5],mode:'all',maxPf:1}:null})} />
        {p.negativeFilter && <>
          <CsvField label="Loss windows" value={p.negativeFilter.windows.join(', ')} hint="1–200; complete own Main and Real windows required"
            onCommit={text=>update(i,{negativeFilter:{...p.negativeFilter!,windows:numbers(text)}})} />
          <label className="text-xs">Pause when<select className="mt-1 block w-full rounded border border-border bg-bg p-2" value={p.negativeFilter.mode}
            onChange={e=>update(i,{negativeFilter:{...p.negativeFilter!,mode:e.target.value as 'any'|'all'}})}>
            <option value="any">Any loss window is negative</option><option value="all">All loss windows are negative</option>
          </select></label>
          <Slider label="Negative PF threshold" value={p.negativeFilter.maxPf} min={0} max={1} step={.05}
            onChange={v=>update(i,{negativeFilter:{...p.negativeFilter!,maxPf:v}})} />
        </>}
      </Grid>
      <button type="button" className="mt-2 rounded border border-border px-2 py-1 text-xs" onClick={()=>onChange(value.filter((_,k)=>k!==i))}>Remove profile</button>
    </details>)}
    {error && <p role="alert" className="text-sm text-red-500">{error}</p>}
    <button type="button" disabled={value.length>=8} className="mt-2 rounded border border-border px-2 py-1 text-xs disabled:opacity-50" onClick={()=>{
      let n=1;while(value.some(p=>p.id===`lane-${n}`))n++;
      onChange([...value,{...structuredClone(DEFAULT_LAST_N_LANES[2]),id:`lane-${n}`}]);
    }}>Add independent profile</button>
  </details>;
}

function IndicationConfigEditor({
  value,
  onChange,
  report,
}: {
  value: IndicationConfig[];
  onChange: (v: IndicationConfig[]) => void;
  report?: NonNullable<NonNullable<LiveStats["sets"]>["indicationConfigs"]>;
}) {
  const set = (i: number, part: Partial<IndicationConfig>) => onChange(indicationConfigList(value.map((e, k) => (k === i ? { ...e, ...part } : e))));
  const list = (t: string) => t.split(/[,;]/).map((x) => x.trim());
  const profileGroups = [
    { label: "Add RSI and Parabolic SAR profiles", profiles: execIndicationProfiles.rsiSar },
    { label: "Add trend, retest and channel profiles", profiles: execIndicationProfiles.confirmed },
    { label: "Add inverse Exec comparison profiles", profiles: execIndicationProfiles.inverseExec },
    { label: "Add CTS-C technical profiles", profiles: execIndicationProfiles.ctsC },
    { label: "Add standard indicators with short windows", profiles: execIndicationProfiles.common },
  ];
  return (
    <div className="space-y-3" data-testid="indication-configs">
      <div className="flex flex-wrap gap-2">
        {profileGroups.map(({ label, profiles }) => {
          const missing = profiles.filter((profile) => !value.some((entry) => entry.label === profile.label));
          return missing.length ? (
            <button key={label} type="button" className="rounded border border-border px-3 py-2 text-sm" onClick={() => onChange(indicationConfigList([
              ...value, ...missing.map((profile) => ({ ...DEFAULT_INDICATION_CONFIG, ...profile, lastNLanes: [] })),
            ]))}>{label}</button>
          ) : null;
        })}
      </div>
      {value.map((e, i) => (
        <div key={i} className="space-y-2 rounded-lg border border-border bg-bg2 p-3">
          <div className="flex flex-wrap items-center gap-2">
            <Toggle label="On" on={e.enabled} onChange={(v) => set(i, { enabled: v })} />
            <CsvField label="Label" value={e.label} onCommit={(t) => set(i, { label: t })} />
            <button type="button" className="rounded border border-border px-2 py-1 font-mono text-xs" onClick={() => onChange(value.filter((_, k) => k !== i))}>
              Remove
            </button>
          </div>
          <Grid>
            <CsvField label="Families" value={e.families.join(", ")} hint="e.g. donch, kelt, brk" onCommit={(t) => set(i, { families: list(t).filter(Boolean) })} />
            <CsvField label="Exact names" value={e.names.join(", ")} hint="group votes or composites, e.g. g_trend_min" onCommit={(t) => set(i, { names: list(t).filter(Boolean) })} />
            <CsvField label="Ranges" value={e.ranges.join(", ")} hint="2-60, e.g. 5, 8, 14, 21" onCommit={(t) => set(i, { ranges: t.split(/[,;\s]+/).map(Number).filter((x) => x >= 2 && x <= 60) })} />
            <CsvField
              label="Timeframes"
              value={e.timeframes.join(", ")}
              hint={`${INDICATION_TIMEFRAMES.join(" / ")} minutes; c = vote over 1/5/15, x = over 1/5/15/30`}
              onCommit={(t) => set(i, { timeframes: t.split(/[,;\s]+/).filter(Boolean).map((x) => (x === "c" || x === "x" ? x : Number(x))) as IndicationConfig["timeframes"] })}
            />
            <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
              <span className="font-mono text-xs text-muted">Evaluate on UTC close</span>
              <select className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                value={e.signalIntervalMinutes ?? 1} onChange={(event) => set(i, { signalIntervalMinutes: Number(event.target.value) })}>
                {INDICATION_SIGNAL_INTERVALS.map((minutes) => <option key={minutes} value={minutes}>{minutes} min</option>)}
              </select>
            </label>
            <CsvField label="Hold limit (minutes)" value={e.holdMinutes === undefined ? "" : String(e.holdMinutes)}
              hint="5–720, blank uses the Set's hold settings" onCommit={(text) => set(i, { holdMinutes: Number(text) })} />
            <CsvField label="Relations" value={e.relations.join(", ")} hint="empty = none; trend T5 / B15 / M30; RSI regime RS5 / rs5 (dip); drawdown DR240 / dr240; recovery RC240 / rc240; VWAP VW240 / vw240; past PR480 / YD1440; average MA60 / ma60; I inverts. Upper case with the direction, lower case against it." onCommit={(t) => set(i, { relations: t.split(",").map((x) => x.trim()) })} />
            <CsvField label="SL ratios" value={e.slRatios.join(", ")} hint="0.25–3.5" onCommit={(t) => set(i, { slRatios: t.split(/[,;\s]+/).map(Number) })} />
            <Slider label="TP step from" value={e.stepMin} min={TP_STEP_MIN} max={TP_STEP_MAX} step={1} hint={`${tpPctOfStep(e.stepMin).toFixed(1)}%`} onChange={(v) => set(i, { stepMin: v, stepMax: Math.max(v, e.stepMax) })} />
            <Slider label="TP step to" value={e.stepMax} min={TP_STEP_MIN} max={TP_STEP_MAX} step={1} hint={`${tpPctOfStep(e.stepMax).toFixed(1)}%`} onChange={(v) => set(i, { stepMax: v, stepMin: Math.min(v, e.stepMin) })} />
            <Slider label="Trailing arm from (0 = every arm)" value={e.trailStepMin ?? 0} min={0} max={TP_STEP_MAX} step={1} hint={e.trailStepMin ? `${tpPctOfStep(e.trailStepMin).toFixed(1)}%` : "every arm up to the TP step to"} onChange={(v) => set(i, { trailStepMin: v < 2 ? 0 : v, trailStepMax: v < 2 ? e.trailStepMax : Math.max(v, e.trailStepMax ?? 0) })} />
            <Slider label="Trailing arm to (0 = TP step to)" value={e.trailStepMax ?? 0} min={0} max={TP_STEP_MAX} step={1} hint={e.trailStepMax ? `${tpPctOfStep(e.trailStepMax).toFixed(1)}%` : "up to the TP step to"} onChange={(v) => set(i, { trailStepMax: v < 2 ? 0 : v, trailStepMin: v < 2 ? e.trailStepMin : Math.min(v, e.trailStepMin || v) })} />
            <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
              <span className="font-mono text-xs text-muted">Pause after success</span>
              <select
                className="mt-1 w-full rounded border border-border bg-bg px-2 py-1 font-mono text-sm"
                value={e.pause === "auto" ? "auto" : String(e.pause)}
                onChange={(ev) => set(i, { pause: ev.target.value === "auto" ? "auto" : Number(ev.target.value) })}
              >
                <option value="auto">follow the mode</option>
                <option value="0">none</option>
                {[5, 10, 15, 30, 60, 120].map((m) => (
                  <option key={m} value={String(m)}>
                    {m} min
                  </option>
                ))}
              </select>
            </label>
          </Grid>
          <LastNLaneEditor value={e.lastNLanes??[]} onChange={lastNLanes=>set(i,{lastNLanes})} />
          <div className="flex flex-wrap gap-3 font-mono text-xs">
            {SET_TYPES.map((t) => (
              <label key={t} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={e.types.includes(t)}
                  onChange={(ev) => set(i, { types: ev.target.checked ? [...e.types, t] : e.types.filter((x) => x !== t) })}
                />
                {t}
              </label>
            ))}
            {report?.entries?.[i] && (
              <span className="text-muted">
                engine: {report.entries[i].names} names x {report.entries[i].steps} steps
              </span>
            )}
          </div>
        </div>
      ))}
      <button
        type="button"
        className="rounded border border-border px-3 py-1.5 font-mono text-xs"
        onClick={() => onChange([...value, { ...DEFAULT_INDICATION_CONFIG, label: `entry ${value.length + 1}` }])}
        data-testid="add-indication-config"
      >
        Add entry
      </button>
      {report && (report.dropped?.length ?? 0) > 0 && (
        <details className="text-xs text-muted">
          <summary>{report.dropped?.length} combinations dropped by the engine</summary>
          <ul className="mt-1 list-disc pl-5 font-mono">
            {report.dropped?.slice(0, 40).map((d, k) => (
              <li key={k}>
                {d.entry}: {d.name} ({d.reason})
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

type RoundsAutoRow = { waiting?: boolean; effectiveLevel?: number; symbol?: string; set?: string; lane?: string; side?: string; policy?: string; relation: string; key?: string; count: number; raises: boolean; source: string; pf: number | null; results: number; ratio: number };

/** The live Auto verdict of every block count (execution.blockRounds.auto from the engine): which counts raise now, on what evidence. */
function BlockRoundsAutoTable({ stats }: { stats: LiveStats | null }) {
  const rounds = stats?.execution?.blockRounds as { auto?: RoundsAutoRow[]; autoTotal?: number; legacyGroups?: number; inactivePolicyGroups?: number; scopeCoverage?: { procedures: number; withBlock: number; autoDecided: number; raisingNow: number; sets: number } } | undefined;
  const raw = rounds?.auto;
  if (!Array.isArray(raw) || !raw.length) return <p className="mt-3 font-mono text-[11px] text-muted">Auto verdicts appear once the engine reports them.</p>;
  return (
    <div className="mt-3 overflow-x-auto" data-testid="block-rounds-auto">
      <p className="mb-2 font-mono text-[11px] text-muted">Showing {raw.length} of {rounds?.autoTotal ?? raw.length} current verdicts. Archived scopes: {(rounds?.legacyGroups ?? 0) + (rounds?.inactivePolicyGroups ?? 0)}.{rounds?.scopeCoverage ? ` Set scope: ${rounds.scopeCoverage.sets} Sets, ${rounds.scopeCoverage.procedures} procedures, ${rounds.scopeCoverage.withBlock} with a completed block, ${rounds.scopeCoverage.autoDecided} Auto-decided, ${rounds.scopeCoverage.raisingNow} raising now.` : ''}</p>
      <table className="w-full min-w-[740px] text-left text-sm">
        <thead className="font-mono text-[11px] text-muted">
          <tr>
            <th className="pb-2 font-medium">Symbol / Set / lane / side</th>
            <th className="pb-2 font-medium">Relation / group</th>
            <th className="pb-2 font-medium">Count</th>
            <th className="pb-2 font-medium">Results</th>
            <th className="pb-2 font-medium">PF of its raises</th>
            <th className="pb-2 font-medium">Decided by</th>
            <th className="pb-2 font-medium">Eligible</th>
            <th className="pb-2 font-medium">Block status</th>
            <th className="pb-2 font-medium">Ratio</th>
          </tr>
        </thead>
        <tbody>
          {raw.map((r) => (
            <tr key={JSON.stringify([r.symbol, r.set, r.lane, r.side, r.policy, r.relation, r.key, r.count])} className="border-t border-border font-mono tabular-nums">
              <td className="py-1">{r.symbol ?? "—"} / {r.set ?? "legacy scope"} / {r.lane ?? "—"} / {r.side ?? "—"}</td>
              <td className="py-1">{r.relation} / {r.key ?? "—"}</td>
              <td className="py-1">{r.count}</td>
              <td className="py-1">{r.results}</td>
              <td className="py-1">{r.results && r.pf != null ? r.pf.toFixed(3) : "—"}</td>
              <td className="py-1">{r.source}</td>
              <td className={`py-1 ${r.raises ? "text-fg" : "text-muted"}`}>{r.raises ? "yes" : "no"}</td>
              <td className="py-1">{r.waiting ? "Waiting for closes" : r.effectiveLevel == null ? "—" : r.raises && r.effectiveLevel > 0 && r.ratio > 0 ? `Level ${r.effectiveLevel}` : "Base volume"}</td>
              <td className="py-1">{r.ratio.toFixed(2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Card({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section id={slug(title)} data-card={title} className="scroll-mt-36 space-y-4 rounded-radius border border-border bg-surface p-4">
      <div>
        <h2 className="text-sm font-medium tracking-wide text-muted uppercase">{title}</h2>
        {hint ? <p className="mt-1 text-sm text-muted">{hint}</p> : null}
      </div>
      {children}
    </section>
  );
}

function Grid({ children }: { children: React.ReactNode }) {
  return <div className="grid gap-3 sm:grid-cols-2">{children}</div>;
}

function KV({ k, v }: { k: string; v: string }) {
  return (
    <div className="rounded-lg border border-border bg-bg2 px-3 py-2">
      <div className="font-mono text-xs text-muted">{k}</div>
      <div className="mt-0.5 break-all text-sm">{v || "—"}</div>
    </div>
  );
}

function EnableSlider({
  label,
  on,
  hint,
  onChange,
}: {
  label: string;
  on: boolean;
  hint?: string;
  onChange: (v: boolean) => void;
}) {
  return (
    <Slider
      label={label}
      value={on ? 1 : 0}
      min={0}
      max={1}
      step={1}
      hint={hint ? `${on ? "ON" : "OFF"} · ${hint}` : on ? "ON" : "OFF"}
      onChange={(v) => onChange(v >= 0.5)}
    />
  );
}

function Slider({
  label,
  value,
  min,
  max,
  step,
  unit = "",
  digits = 2,
  hint,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  unit?: string;
  digits?: number;
  hint?: string;
  onChange: (n: number) => void;
}) {
  const pct = max === min ? 0 : ((value - min) / (max - min)) * 100;
  return (
    <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-mono text-xs text-muted">{label}</span>
        <span className="flex items-center gap-1 font-mono text-sm tabular-nums">
          <input
            type="number"
            min={min}
            max={max}
            step={step}
            value={Number.isInteger(step) && step >= 1 ? value : Number(value.toFixed(digits))}
            onChange={(e) => {
              const n = Number(e.target.value);
              if (!Number.isFinite(n)) return;
              onChange(Math.min(max, Math.max(min, n)));
            }}
            className="w-16 rounded border border-border bg-surface px-1 py-0.5 text-right font-mono text-sm"
            suppressHydrationWarning
          />
          {unit}
        </span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="mt-2 w-full"
        style={{ ["--fill" as string]: `${pct}%` }}
        suppressHydrationWarning
      />
      {hint ? <p className="mt-1 text-xs text-muted">{hint}</p> : null}
    </label>
  );
}

function pfHint(pf: number, _cost: number) {
  return `Requires net gains of at least ${pf.toFixed(2)}× net losses in this window.`;
}

function pfLive(stats: LiveStats | null, overlay: PulseOverlay) {
  const p = (stats as LiveStats & { pfCost?: { pf?: number; avgR?: number; count?: number; pass?: boolean } })?.pfCost;
  if (!p) return "waiting";
  return `PF ${(p.pf ?? 0).toFixed(2)} · R ${(p.avgR ?? 0).toFixed(2)} · n ${p.count ?? 0} · ${p.pass ? "pass" : "block"}`;
}

/** A number in a table cell: the field alone, its name for screen readers. */
function CellNum({ label, value, min, max, step, onChange }: { label: string; value: number; min: number; max: number; step: number; onChange: (n: number) => void }) {
  return (
    <input type="number" aria-label={label} min={min} max={max} step={step} value={value} suppressHydrationWarning
      onChange={(e) => { const n = Number(e.target.value); if (Number.isFinite(n)) onChange(Math.min(max, Math.max(min, n))); }}
      className="w-20 rounded border border-border bg-surface px-2 py-1 text-right font-mono text-sm tabular-nums" />
  );
}

function Num({
  label,
  value,
  min,
  max,
  step,
  unit = "",
  hint,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  unit?: string;
  hint?: string;
  onChange: (n: number) => void;
}) {
  const n = Number.isFinite(value) ? value : min;
  const clamped = Math.min(max, Math.max(min, n));
  const pct = max === min ? 0 : ((clamped - min) / (max - min)) * 100;
  const digits = Number.isInteger(step) && step >= 1 ? 0 : step < 0.05 ? 2 : 2;
  return (
    <label className="rounded-lg border border-border bg-bg2 px-3 py-3">
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-mono text-xs text-muted">{label}</span>
        <span className="flex items-center gap-1 font-mono text-sm tabular-nums">
          <input
            type="number"
            min={min}
            max={max}
            step={step}
            value={Number(clamped.toFixed(digits))}
            onChange={(e) => {
              const n = Number(e.target.value);
              if (!Number.isFinite(n)) return;
              onChange(Math.min(max, Math.max(min, n)));
            }}
            className="w-16 rounded border border-border bg-surface px-1 py-0.5 text-right font-mono text-sm"
            suppressHydrationWarning
          />
          {unit}
        </span>
      </div>
      {max - min <= 200 ? (
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={clamped}
        onChange={(e) => onChange(Number(e.target.value))}
        className="mt-2 w-full"
        style={{ ["--fill" as string]: `${pct}%` }}
        suppressHydrationWarning
      />
      ) : null}
      {hint ? <p className="mt-1 text-xs text-muted">{hint}</p> : null}
    </label>
  );
}

function WindowChips({
  label,
  value,
  options,
  hint,
  onChange,
}: {
  label: string;
  value: number[] | undefined;
  options: number[];
  hint?: string;
  onChange: (v: number[]) => void;
}) {
  const on = new Set(value ?? options);
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-border bg-bg2 px-3 py-2 text-sm">
      <span>{label}</span>
      <div className="flex flex-wrap gap-1.5">
        {options.map((n) => (
          <button
            key={n}
            type="button"
            aria-pressed={on.has(n)}
            onClick={() => {
              const next = new Set(on);
              if (next.has(n)) next.delete(n);
              else next.add(n);
              if (next.size) onChange([...next].sort((a, b) => a - b));
            }}
            className={`min-h-9 min-w-11 rounded-md border px-2 font-mono text-xs ${on.has(n) ? "border-primary text-primary" : "border-border text-muted"}`}
          >
            {n}
          </button>
        ))}
      </div>
      {hint ? <span className="text-xs text-muted">{hint}</span> : null}
    </div>
  );
}

/** A comma separated list saved when the field is left. */
function SwitchedOff({ label, value, placeholder, onSave }: { label: string; value: string; placeholder: string; onSave: (xs: string[]) => void }) {
  return (
    <label className="block text-xs text-muted">
      {label}
      <input key={value} defaultValue={value} placeholder={placeholder} className="mt-1 min-h-11 w-full rounded-lg border border-border bg-bg2 px-3 font-mono text-xs text-fg"
        onBlur={(e) => { if (e.target.value !== value) onSave(e.target.value.split(",").map((x) => x.trim()).filter(Boolean)); }} />
    </label>
  );
}

function Toggle({
  label,
  on,
  onChange,
  locked,
}: {
  label: string;
  on: boolean;
  onChange: (v: boolean) => void;
  locked?: boolean;
}) {
  return (
    <button
      type="button"
      disabled={locked}
      onClick={() => onChange(!on)}
      className="flex min-h-11 items-center justify-between rounded-lg border border-border bg-bg2 px-3 text-left text-sm disabled:opacity-70"
    >
      <span>
        {label}
        {locked ? <span className="ml-2 font-mono text-xs text-faint">CTS</span> : null}
      </span>
      <span className={`font-mono text-xs ${on ? "text-primary" : "text-muted"}`}>{on ? "ON" : "OFF"}</span>
    </button>
  );
}

function LiveAxis({
  name,
  range,
  enabled,
  window,
  min,
  max,
  step,
  onEn,
  onWin,
}: {
  name: string;
  range: string;
  enabled: boolean;
  window: number;
  min: number;
  max: number;
  step: number;
  onEn: (v: boolean) => void;
  onWin: (v: number) => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-bg2 px-3 py-2">
      <Toggle label={`${name} · ${range}`} on={enabled} onChange={onEn} />
      <Num label="Window" value={window} min={min} max={max} step={step} onChange={onWin} />
    </div>
  );
}

function AxisRow({
  name,
  enabled,
  window,
  range,
}: {
  name: string;
  enabled: boolean;
  window: number;
  range: string;
}) {
  return (
    <div className="flex items-center justify-between rounded-lg border border-border bg-bg2 px-3 py-2 text-sm">
      <span>
        {name} <span className="font-mono text-xs text-muted">{range}</span>
      </span>
      <span className="font-mono text-xs text-muted">
        {enabled ? "on" : "off"} · window {window}
      </span>
    </div>
  );
}

function SetsLiveTable({ stats, overlay }: { stats: LiveStats | null; overlay: PulseOverlay }) {
  const sets = stats?.sets;
  const p = sets?.progress;
  const rows = sets?.rows ?? [];
  const pct = Math.max(0, Math.min(100, p?.pct ?? 0));
  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-border bg-bg2 px-3 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-xs">
          <span className={p?.ready ? "text-primary" : "text-warn"}>{p?.phase ?? "idle"}</span>
          <span className="text-muted">
            {sets?.activeCount ?? 0}/{sets?.setCount ?? 0} active · {sets?.histFills ?? 0} hist fills · last {fmtNum(p?.lastRunMs, 0)}ms
          </span>
        </div>
        <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-border">
          <div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} />
        </div>
        <p className="mt-2 font-mono text-[11px] text-muted">
          {p?.detail || "waiting 1m bars"} {p?.symbol ? `· ${p.symbol.replace("-USDT", "")}` : ""} {p?.error ? `· ${p.error}` : ""}
        </p>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[720px] text-left text-sm">
          <thead className="font-mono text-[11px] text-muted">
            <tr>
              <th className="pb-2 font-medium">Set</th>
              <th className="pb-2 font-medium">On</th>
              <th className="pb-2 text-right font-medium">n</th>
              <th className="pb-2 text-right font-medium">Gate PF</th>
              <th className="pb-2 text-right font-medium">Last {overlay.setDeactN} R</th>
              <th className="pb-2 text-right font-medium">Max DDt</th>
              <th className="pb-2 font-medium">Why</th>
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-6 text-center text-muted">
                  Historic 1m replay will fill this grid
                </td>
              </tr>
            ) : (
              rows.slice(0, 40).map((r) => (
                <tr key={r.id} className="border-t border-border font-mono text-xs">
                  <td className="py-1.5">
                    {r.pack} · {r.priceSlPct == null ? `SL ratio ${r.slRatio.toFixed(1)}` : `SL ${r.priceSlPct.toFixed(1)}%`} · st{r.step ?? "—"} · {r.trailKey}
                  </td>
                  <td className={r.active ? "py-1.5 text-primary" : "py-1.5 text-danger"}>{r.active ? "on" : "off"}</td>
                  <td className="py-1.5 text-right">
                    {r.n}
                    {r.liveN ? `+${r.liveN}` : ""}
                  </td>
                  <td className={`py-1.5 text-right ${r.pf + 1e-9 >= overlay.setMinPf ? "text-primary" : "text-danger"}`}>
                    {r.pf.toFixed(2)}
                  </td>
                  <td className={`py-1.5 text-right ${r.last25AvgR < 0 ? "text-danger" : "text-primary"}`}>
                    {r.last25AvgR.toFixed(2)}
                  </td>
                  <td className="py-1.5 text-right">{formatDuration(r.maxDdS * 1000)}</td>
                  <td className="py-1.5 text-muted">{r.deactReason || "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ExitLanesTable({ stats }: { stats: LiveStats | null }) {
  const ex = stats?.exits;
  const lanes = ex?.lanes ?? [];
  return (
    <div className="space-y-3">
      <div className="grid gap-2 sm:grid-cols-3">
        <KV k="Mode" v={ex?.ignoreTp === false ? "TP allowed" : "SL takes profit"} />
        <KV k="Last pick" v={String(ex?.lastPick ?? "—")} />
        <KV k="Opt SL" v={`${Number(ex?.optSlPct ?? 0).toFixed(2)}% from peak`} />
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="font-mono text-[11px] text-muted">
            <tr>
              <th className="pb-2 font-medium">Lane</th>
              <th className="pb-2 font-medium">On</th>
              <th className="pb-2 text-right font-medium">n</th>
              <th className="pb-2 text-right font-medium">Last 15 PF</th>
              <th className="pb-2 text-right font-medium">Last 25 R</th>
              <th className="pb-2 text-right font-medium">Max DDt</th>
              <th className="pb-2 font-medium">Why</th>
            </tr>
          </thead>
          <tbody>
            {lanes.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-6 text-center text-muted">
                  Exit lanes score as closes stream
                </td>
              </tr>
            ) : (
              lanes.map((r) => (
                <tr key={r.key} className="border-t border-border font-mono text-xs">
                  <td className={`py-1.5 ${r.selected ? "text-primary" : ""}`}>{r.key}</td>
                  <td className={r.active ? "py-1.5 text-primary" : "py-1.5 text-danger"}>{r.active ? "on" : "off"}</td>
                  <td className="py-1.5 text-right">{r.n}</td>
                  <td className="py-1.5 text-right">{r.last15Pf.toFixed(2)}</td>
                  <td className={`py-1.5 text-right ${r.last25AvgR < 0 ? "text-danger" : "text-primary"}`}>{r.last25AvgR.toFixed(2)}</td>
                  <td className="py-1.5 text-right">{formatDuration(r.maxDdS * 1000)}</td>
                  <td className="py-1.5 text-muted">{r.deactReason || "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function arrJoin(v: unknown, fallback: string) {
  return Array.isArray(v) ? v.join(", ") : fallback;
}

function fmtNum(n: number | null | undefined, d = 1) {
  if (n == null || Number.isNaN(n)) return "—";
  return n.toFixed(d);
}

function connHint(conn: string, stats: LiveStats | null) {
  if (isConn(conn) && conn !== "overall") return `${CONNS[conn].name} · hedge · crossed`;
  return `Overall · ${stats?.lanes?.length ?? 2} independent desks`;
}

function ControlsLive({ stats }: { stats: LiveStats | null }) {
  const c = stats?.coverage?.controls;
  const open = stats?.open ?? [];
  const missing = open.filter((p) => !hasControlCoverage(p));
  const ok = c?.ok ?? open.filter((p) => p.controls).length;
  const sec = c?.security ?? open.filter((p) => p.secSlOid && p.secTpOid).length;
  return (
    <div className="rounded-lg border border-border bg-bg2 px-3 py-3 font-mono text-xs" data-testid="controls-live">
      <div className="flex flex-wrap justify-between gap-2">
        <span className={missing.length || c?.missing || !stats ? "text-warn" : "text-primary"}>
          live controls · {ok}/{c?.open ?? open.length} SL+TP · {sec} security
        </span>
        <span className="text-muted">missing {c?.missing ?? missing.length}</span>
      </div>
      {missing.length ? (
        <div className="mt-2 flex flex-wrap gap-2 text-danger">
          {missing.slice(0, 12).map((p) => (
            <span key={`${p.symbol}-${p.side}`}>
              {p.symbol.replace("-USDT", "")} {p.side === "LONG" ? "L" : "S"} {controlCoverage(p)}
            </span>
          ))}
        </div>
      ) : (
        <p className="mt-2 text-muted">{open.length ? "Coverage reported for listed positions; not a fresh independent venue check." : "No open-position evidence in this snapshot."}</p>
      )}
    </div>
  );
}

function LiveApplied({
  conn,
  stats,
  overlay,
  dirty,
}: {
  conn: string;
  stats: LiveStats | null;
  overlay: PulseOverlay;
  dirty: boolean;
}) {
  const p = (stats?.pulse ?? {}) as PulseOverlay & Record<string, unknown>;
  const v = stats?.variants;
  const sl = v?.slRatio ?? p.slToTpRatio ?? overlay.slToTpRatio;
  const trail = v?.trailKey ?? `${Number(p.trailArmPct ?? overlay.trailArmPct).toFixed(1)}:${Number(p.trailGivePct ?? overlay.trailGivePct).toFixed(1)}`;
  const tf = [
    p.tf1m === false ? "1m off" : "1m",
    p.tf5m === false ? "5m off" : "5m",
    p.tf15m === false ? "15m off" : "15m",
    p.tfCombined === false ? "comb off" : "combined",
  ].join(" · ");
  const fails = (stats?.tests ?? []).filter((t) => !t.pass).slice(0, 3);
  return (
    <div className="rounded-radius border border-border bg-surface px-4 py-3 font-mono text-xs" data-testid="live-applied">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className={stats?.paused ? "text-warn" : stats?.running && !stats?.halted ? "text-primary" : "text-danger"}>
          {stats?.paused ? "paused" : stats?.running && !stats?.halted ? "live" : stats?.halted ? "halted" : "offline"} {conn} · SL:TP {Number(sl).toFixed(2)} · tr {trail} · vol ×{(stats?.sizingVolumeFactor ?? overlay.volumeFactor / VOLUME_SIZING_DIVISOR).toFixed(3)}
        </span>
        <span className="text-muted">
          {dirty ? "unsaved overlay" : "applied"} · cycle {stats?.cycle ?? "—"} · {fmtNum(stats?.engine?.hotMs ?? stats?.scanMs, 0)}ms
        </span>
      </div>
      <div className="mt-1 flex flex-wrap gap-2 text-muted">
        <span>{tf}</span>
        <span>auto sl {v?.slAuto ? "on" : "off"} / tr {v?.trailAuto ? "on" : "off"}</span>
        <span>
          qa {stats?.engine?.qaPass ?? 0}P / {stats?.engine?.qaFail ?? 0}F
        </span>
      </div>
      {stats?.haltReason ? <p className="mt-1 text-danger">{stats.haltReason}</p> : null}
      {stats?.lastError ? <p className="mt-1 text-danger">{stats.lastError}</p> : null}
      {fails.length ? (
        <p className="mt-1 text-danger">
          fail {fails.map((t) => t.name).join(", ")}
        </p>
      ) : (
        <p className="mt-1 text-muted">in-process tests holding</p>
      )}
    </div>
  );
}

function StrategyRangeProcessing({value,onChange}:{value:PulseOverlay["strategyProcessingByRange"];onChange:(value:PulseOverlay["strategyProcessingByRange"])=>void}) {
  return <div className="col-span-full space-y-2">
    <p className="text-sm text-muted">Coordination / Range · overall and range switches both apply. Plain Normal and Trailing entries require Normal; configured Axis, Block and DCA processing stays independent.</p>
    {[...TP_RANGES.map(r=>({id:r.id as string,label:r.label})),{id:"signals",label:"Signals"},{id:"exit",label:"Exit"}].map(r=><div key={r.id} className="grid gap-2 sm:grid-cols-3"><span>{r.label}</span>{(["normal","trailing"] as const).map(key=><Toggle key={key} label={`${r.label} ${key} processing`} on={value?.[r.id]?.[key] !== false} onChange={v=>onChange({...value,[r.id]:{...value?.[r.id],[key]:v}})} />)}</div>)}
  </div>;
}

function PortedIndicationEditor({value,onChange}:{value:IndicationConfig[];onChange:(value:IndicationConfig[])=>void}){
 const label="Tactic / Inverse sources",entry=value.find(e=>e.label===label);
 const selected=[...new Set((entry?.names??[]).map(n=>/^ao__(.+)__t(?:1|5|15|30)$/.exec(n)?.[1]).filter((n):n is string=>Boolean(n)))];
 const [newFrames,setFrames]=useState<number[]>([1,5,15]);
 const frames=entry?.names.length?[...new Set(entry.names.map(n=>Number(/__t(1|5|15|30)$/.exec(n)?.[1])).filter(n=>Number.isFinite(n)))]:newFrames;
 const save=(ids:string[],tfs=frames)=>{
  const names=ids.flatMap(id=>tfs.filter(tf=>tf!==30||!id.startsWith("inverse-")).map(tf=>`ao__${id}__t${tf}`));
  if(names.length>128)return;
  const next={...(entry??structuredClone(DEFAULT_INDICATION_CONFIG)),label,enabled:true,names};
  onChange(entry?value.map(e=>e===entry?next:e):[...value,next]);
 };
 return <div className="space-y-3" data-testid="ported-indications">
  <p className="text-sm text-muted">{PORTED_CATALOG.filter(s=>s.kind==='tactic').length} Tactic and {PORTED_CATALOG.filter(s=>s.kind==='inverse').length} Inverse sources. Pair and market sources require matching reference candles. No entry is produced when those data are unavailable.</p>
  <button type="button" className="rounded border border-border px-3 py-2 text-sm" onClick={()=>save([...DEFAULT_TACTIC_SOURCES,...DEFAULT_INVERSE_SOURCES])}>Add Tactic / Inverse examples</button>
  <div className="flex gap-4">{[1,5,15,30].map(tf=><label key={tf} className="text-sm"><input type="checkbox" checked={frames.includes(tf)} onChange={ev=>{const next=ev.target.checked?[...frames,tf]:frames.filter(x=>x!==tf);if(!next.length||selected.length*next.length>128)return;setFrames(next);if(entry)save(selected,next);}}/> {tf}m</label>)}</div>
  <label className="block text-sm">Source configurations (up to 128 timeframe lanes)<select multiple size={8} className="mt-2 w-full rounded border border-border bg-bg p-2 font-mono text-xs" value={selected} onChange={ev=>save(Array.from(ev.target.selectedOptions,o=>o.value))}>{PORTED_CATALOG.map(source=><option key={source.id} value={source.id}>{source.label}</option>)}</select></label>
  <p className="text-xs text-muted">{entry?.names.length??0}/128 source lanes. Distances, ratios, strategy types, last N and pause are editable in the matching entry below.</p>
 </div>;
}
