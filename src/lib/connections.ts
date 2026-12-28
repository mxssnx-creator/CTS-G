export type ConnType = "overall" | "live" | "vst" | "bybit" | "bybit-demo" | "pionex" | "orangex";

/** What the desk calls a connection. `prefix` starts the client ids of its orders. Bybit, Pionex and OrangeX show once they are set up on the engine's machine; Pionex and OrangeX have no demo. */
export type ConnInfo = { label: string; name: string; hint: string; exchange: string; unit: string; mode: string; id: string; prefix: string };
export const CONNS: Record<ConnType, ConnInfo> = {
  overall: { label: "Overall", name: "All desks", hint: "all", exchange: "All", unit: "MIXED", mode: "OVERALL", id: "overall", prefix: "" },
  live: { label: "Live", name: "BingX X01 · live mainnet", hint: "USDT", exchange: "BingX", unit: "USDT", mode: "LIVE_MAINNET", id: "bingx-x01", prefix: "Gx01" },
  vst: { label: "VST demo", name: "BingX X02 · VST demo", hint: "VST", exchange: "BingX VST", unit: "VST", mode: "VST_DEMO", id: "bingx-x02", prefix: "Gx02" },
  bybit: { label: "Bybit", name: "Bybit X01 · live mainnet", hint: "USDT", exchange: "Bybit", unit: "USDT", mode: "LIVE_MAINNET", id: "bybit-x01", prefix: "Gb01" },
  "bybit-demo": { label: "Bybit demo", name: "Bybit X02 · demo trading", hint: "demo", exchange: "Bybit demo", unit: "USDT", mode: "VST_DEMO", id: "bybit-x02", prefix: "Gb02" },
  pionex: { label: "Pionex", name: "Pionex X01 · live mainnet", hint: "USDT", exchange: "Pionex", unit: "USDT", mode: "LIVE_MAINNET", id: "pionex-x01", prefix: "Gp01" },
  orangex: { label: "OrangeX", name: "OrangeX X01 · live mainnet", hint: "USDT", exchange: "OrangeX", unit: "USDT", mode: "LIVE_MAINNET", id: "orangex-x01", prefix: "Go01" },
};

export function isConn(v: unknown): v is ConnType {
  return typeof v === "string" && Object.hasOwn(CONNS, v);
}

/** The connections to choose from: Overall and both BingX ones always, the others when the engine's machine has them. */
export function offeredConns(catalog: ConnCatalog | null, selected: ConnType): ConnType[] {
  const there = new Set((catalog?.types ?? []).map((t) => t.type));
  return (Object.keys(CONNS) as ConnType[]).filter((c) => c === "overall" || c === "live" || c === "vst" || c === selected || there.has(c));
}

export type ConnLane = {
  type: ConnType | string;
  id?: string;
  label: string;
  unit?: string;
  blurb?: string;
  running?: boolean;
  halted?: boolean;
  equity?: number;
  openCount?: number;
  alive?: boolean;
  exchange?: string;
  wins?: number;
  losses?: number;
  pf?: number;
  sessionPnl?: number;
  haltReason?: string;
  paused?: boolean;
  progressPct?: number;
  progressPhase?: string;
  progressReady?: boolean;
  hotMs?: number;
  pfCost?: number;
  controlsOk?: number;
  controlsMissing?: number;
  symbolCount?: number;
};

export type ConnCatalog = {
  selectedDefault: string;
  types: ConnLane[];
  slots: Array<{ type: string; label: string; ready?: boolean }>;
  lanes: ConnLane[];
};

const KEY = "pulse.connType";
let mem: ConnType | null = null;

export function sessionConn(): ConnType {
  return mem ?? "overall";
}

export function readStoredConn(): ConnType {
  if (mem) return mem;
  try {
    const v = localStorage.getItem(KEY);
    if (isConn(v)) {
      mem = v;
      return v;
    }
  } catch {
    /* ssr */
  }
  return "overall";
}

export function storeConn(v: ConnType) {
  mem = v;
  try {
    localStorage.setItem(KEY, v);
  } catch {
    /* ignore */
  }
}

async function fetchJson(url: string, timeoutMs: number): Promise<unknown | null> {
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), timeoutMs);
  try {
    const r = await fetch(url, { cache: "no-store", signal: ac.signal });
    if (!r.ok) return null;
    const j = await r.json();
    return j && typeof j === "object" ? j : null;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchConnections(): Promise<ConnCatalog | null> {
  const snapP = fetchJson("/live-stats.json", 4000);
  const live = (await fetchJson("/connections.json", 1600)) as ConnCatalog | null;
  if (live && Array.isArray(live.types) && live.types.length) return live;
  const s = (await snapP) as { lanes?: ConnLane[]; slots?: ConnCatalog["slots"]; running?: boolean; openCount?: number; equity?: number } | null;
  if (!s) return null;
  const lanes = Array.isArray(s.lanes) ? s.lanes : [];
  const types: ConnLane[] = [
    {
      type: "overall",
      label: "Overall",
      unit: "MIXED",
      running: Boolean(s.running),
      equity: s.equity,
      openCount: s.openCount,
      alive: true,
    },
    ...lanes.map((l) => ({
      ...l,
      type: l.type,
      label: l.label,
      running: l.running,
      equity: l.equity,
      openCount: l.openCount,
      alive: l.alive,
    })),
  ];
  return { selectedDefault: "overall", types, slots: s.slots || [], lanes };
}

export function statsUrl(conn: ConnType | string) {
  return `/stats.json?conn=${encodeURIComponent(conn)}`;
}

export function configUrl(conn: ConnType | string) {
  return `/config.json?conn=${encodeURIComponent(conn)}`;
}

export async function postControl(conn: ConnType | string, action: "start" | "stop" | "pause" | "resume") {
  const r = await fetch(`/control.json?conn=${encodeURIComponent(conn)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action }),
  });
  const j = await r.json().catch(() => ({}));
  return { ok: r.ok && Boolean((j as { ok?: boolean }).ok), detail: String((j as { detail?: string }).detail || r.status) };
}
