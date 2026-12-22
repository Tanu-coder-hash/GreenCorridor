import { useCallback, useEffect, useMemo, useRef, useState } from "react";

type Scenario = "verified" | "duplicate" | "tampered";
type ApiState = "warming" | "ready" | "fallback";

interface CorridorEvent {
  event_id: string;
  vehicle_id: string;
  corridor_route: string[];
  target_junction: string;
  eta_s: number;
  timestamp_s: number;
  status: string;
  confidence: number;
  source: string;
}

interface HealthResponse {
  status: string;
  postgres_configured?: boolean;
}

interface DemoVerifyResponse {
  scenario: Scenario;
  accepted: boolean;
  reason: string;
  storage: string;
  signature_valid?: boolean;
  signature_preview?: string;
  corridor_wave?: string[];
  event_id?: string;
  replays_sent?: number;
  inserted?: number;
  suppressed?: number;
  message?: string;
  tampered_field?: string;
  original_value?: string;
  tampered_value?: string;
  db_warning?: string;
  verification?: {
    verification_id: string;
    trace_id: string;
    camera_id: string;
    detected_ms: number;
    confidence: number;
    trip_id?: string | null;
    vehicle_id?: string | null;
  };
  verifier_check?: {
    accepted: boolean;
    reason: string;
    confidence: number;
    detected_ms: number;
  };
}

const API_URL = (
  (import.meta.env.VITE_API_URL as string | undefined) ||
  "https://greencorridor-api.onrender.com"
).replace(/\/+$/, "");

const GITHUB_URL = "https://github.com/Tanu-coder-hash/GreenCorridor";

// Paste your YouTube embed URL once recorded, e.g.:
// "https://www.youtube.com/embed/YOUR_VIDEO_ID"
const DEMO_VIDEO_EMBED_URL = "";

const FALLBACK_EVENTS: CorridorEvent[] = [
  {
    event_id: "ver_da90fd8839_001",
    vehicle_id: "amb_0",
    corridor_route: ["J1", "J2", "J3"],
    target_junction: "J1",
    eta_s: 20.0,
    timestamp_s: 42.0,
    status: "ACTIVE",
    confidence: 0.68,
    source: "vision_coordinator",
  },
  {
    event_id: "ver_da90fd8839_002",
    vehicle_id: "amb_0",
    corridor_route: ["J1", "J2", "J3"],
    target_junction: "J2",
    eta_s: 45.0,
    timestamp_s: 42.0,
    status: "ACTIVE",
    confidence: 0.68,
    source: "vision_coordinator",
  },
  {
    event_id: "ver_da90fd8839_003",
    vehicle_id: "amb_0",
    corridor_route: ["J1", "J2", "J3"],
    target_junction: "J3",
    eta_s: 70.0,
    timestamp_s: 42.0,
    status: "ACTIVE",
    confidence: 0.68,
    source: "vision_coordinator",
  },
];

const JUNCTIONS: Record<string, number> = {
  J1: 195,
  J2: 410,
  J3: 625,
};

const JUNCTION_ORDER = ["J1", "J2", "J3"] as const;

function isClearedStatus(status: string): boolean {
  return /CLEAR|PASS|EXIT|DONE|COMPLETE|RELEASE|CANCEL|INACTIVE|NORMAL|RESET/i.test(
    status,
  );
}

function parseJsonl(text: string): CorridorEvent[] {
  const rows: CorridorEvent[] = [];
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    try {
      const parsed = JSON.parse(line) as Partial<CorridorEvent>;
      if (parsed.event_id && parsed.target_junction) {
        rows.push({
          event_id: String(parsed.event_id),
          vehicle_id: String(parsed.vehicle_id ?? "amb_0"),
          corridor_route: Array.isArray(parsed.corridor_route)
            ? parsed.corridor_route.map(String)
            : ["J1", "J2", "J3"],
          target_junction: String(parsed.target_junction),
          eta_s: Number(parsed.eta_s ?? 0),
          timestamp_s: Number(parsed.timestamp_s ?? 42),
          status: String(parsed.status ?? "ACTIVE"),
          confidence: Number(parsed.confidence ?? 0.68),
          source: String(parsed.source ?? "vision_coordinator"),
        });
      }
    } catch {
      // Skip malformed lines cleanly.
    }
  }
  return rows;
}

export default function App() {
  const [events, setEvents] = useState<CorridorEvent[]>(FALLBACK_EVENTS);
  const [eventsSource, setEventsSource] = useState<string>("loading");
  const [stepIdx, setStepIdx] = useState<number>(0);
  const [playing, setPlaying] = useState<boolean>(true);

  const [apiState, setApiState] = useState<ApiState>("warming");
  const [pgConnected, setPgConnected] = useState<boolean>(false);

  const [activeScenario, setActiveScenario] = useState<Scenario | null>(null);
  const [loadingScenario, setLoadingScenario] = useState<Scenario | null>(null);
  const [slowWake, setSlowWake] = useState<boolean>(false);
  const [apiResult, setApiResult] = useState<DemoVerifyResponse | null>(null);
  const [apiError, setApiError] = useState<string | null>(null);

  const healthAbortRef = useRef<AbortController | null>(null);

  const pingHealth = useCallback(async () => {
    healthAbortRef.current?.abort();
    const controller = new AbortController();
    healthAbortRef.current = controller;
    setApiState("warming");

    const timeoutId = window.setTimeout(() => controller.abort(), 65000);
    try {
      const res = await fetch(`${API_URL}/health`, {
        signal: controller.signal,
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = (await res.json()) as HealthResponse;
      setApiState("ready");
      setPgConnected(Boolean(data.postgres_configured));
    } catch {
      setApiState("fallback");
    } finally {
      window.clearTimeout(timeoutId);
    }
  }, []);

  useEffect(() => {
    void pingHealth();
    return () => {
      healthAbortRef.current?.abort();
    };
  }, [pingHealth]);

  useEffect(() => {
    let cancelled = false;
    fetch("/vision_events.jsonl")
      .then((res) => {
        if (!res.ok) throw new Error("missing");
        return res.text();
      })
      .then((text) => {
        if (cancelled) return;
        const parsed = parseJsonl(text);
        if (parsed.length > 0) {
          setEvents(parsed);
          setEventsSource("data/vision_events.jsonl");
        } else {
          setEventsSource("embedded fallback");
        }
      })
      .catch(() => {
        if (!cancelled) setEventsSource("embedded fallback");
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!playing || events.length <= 1) return;
    const timer = window.setInterval(() => {
      setStepIdx((prev) => (prev + 1) % events.length);
    }, 1250);
    return () => window.clearInterval(timer);
  }, [playing, events.length]);

  const corridorState = useMemo(() => {
    const jStates: Record<
      string,
      { active: boolean; cleared: boolean; eta: number | null; status: string }
    > = {
      J1: { active: false, cleared: false, eta: null, status: "NORMAL" },
      J2: { active: false, cleared: false, eta: null, status: "NORMAL" },
      J3: { active: false, cleared: false, eta: null, status: "NORMAL" },
    };

    const maxIdx = Math.min(stepIdx, events.length - 1);
    for (let i = 0; i <= maxIdx; i += 1) {
      const ev = events[i];
      if (!ev || !(ev.target_junction in jStates)) continue;
      const cleared = isClearedStatus(ev.status);
      jStates[ev.target_junction] = {
        active: !cleared,
        cleared,
        eta: ev.eta_s,
        status: ev.status,
      };
    }

    const verifiedWave =
      apiResult?.scenario === "verified" && apiResult.accepted
        ? new Set(apiResult.corridor_wave ?? [])
        : null;

    let ambX = 78;
    const activeOrder = JUNCTION_ORDER.filter(
      (j) => jStates[j].active && (jStates[j].eta ?? 0) > 0,
    );
    if (activeOrder.length > 0) {
      const target = activeOrder[0];
      const eta = jStates[target].eta ?? 15;
      if (target === "J1") {
        ambX = JUNCTIONS.J1 - Math.min(1, Math.max(0.08, eta / 30)) * 105;
      } else if (target === "J2") {
        ambX = JUNCTIONS.J2 - Math.min(1, Math.max(0.08, eta / 45)) * 195;
      } else {
        ambX = JUNCTIONS.J3 - Math.min(1, Math.max(0.08, eta / 45)) * 195;
      }
    } else {
      const clearedOrder = JUNCTION_ORDER.filter((j) => jStates[j].cleared);
      if (clearedOrder.length > 0) {
        const lastCleared = clearedOrder[clearedOrder.length - 1];
        ambX = Math.min(735, JUNCTIONS[lastCleared] + 95);
      } else {
        const current = events[maxIdx];
        if (current && current.target_junction in JUNCTIONS) {
          ambX = JUNCTIONS[current.target_junction] - 28;
        }
      }
    }

    return {
      junctions: jStates,
      verifiedWave,
      ambX,
      currentEvent: events[maxIdx],
    };
  }, [events, stepIdx, apiResult]);

  const runScenario = async (scenario: Scenario) => {
    setActiveScenario(scenario);
    setLoadingScenario(scenario);
    setApiError(null);
    setSlowWake(false);

    const slowTimer = window.setTimeout(() => setSlowWake(true), 3500);
    const controller = new AbortController();
    const timeoutId = window.setTimeout(() => controller.abort(), 65000);

    try {
      const res = await fetch(`${API_URL}/demo/verify`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ scenario }),
        signal: controller.signal,
      });
      if (!res.ok) {
        throw new Error(`API returned HTTP ${res.status}`);
      }
      const data = (await res.json()) as DemoVerifyResponse;
      setApiResult(data);
      setApiState("ready");
      if (data.storage === "neon-postgres") setPgConnected(true);
    } catch (err) {
      setApiError(
        err instanceof Error && err.name === "AbortError"
          ? "Render free instance timed out while waking up. Tap the button again in a few seconds."
          : err instanceof Error
            ? err.message
            : "Could not reach the cloud API.",
      );
      setApiState("fallback");
    } finally {
      window.clearTimeout(slowTimer);
      window.clearTimeout(timeoutId);
      setLoadingScenario(null);
      setSlowWake(false);
    }
  };

  const statusPillLabel =
    apiState === "ready"
      ? pgConnected
        ? "Live API online · Neon Postgres"
        : "Live API online"
      : apiState === "warming"
        ? "Live API warming up…"
        : "API slow — replay active";

  const current = corridorState.currentEvent;

  return (
    <>
      <header className="topbar">
        <div className="container topbar-inner">
          <a href="#top" className="brand">
            <span className="brand-dot" aria-hidden="true" />
            <span>GreenCorridor</span>
          </a>
          <div style={{ display: "flex", alignItems: "center", gap: "0.6rem", flexWrap: "wrap" }}>
            <span className={`status-pill ${apiState}`} aria-live="polite">
              <span className="status-dot" aria-hidden="true" />
              {statusPillLabel}
            </span>
            {apiState === "fallback" && (
              <button type="button" className="btn btn-sm" onClick={() => void pingHealth()}>
                Retry API
              </button>
            )}
          </div>
        </div>
      </header>

      <main id="top">
        <section className="hero">
          <div className="container">
            <span className="eyebrow">Computer Vision · Distributed Systems · SUMO Control</span>
            <h1>Verified Emergency Green Corridors — Without Unsafe Blind Preemption</h1>
            <p className="lead">
              Blind signal preemption causes false green waves, gridlock, and unsafe conflicts.
              GreenCorridor pairs YOLOv8m detection with dispatch verification, Ed25519 signing,
              crash-safe WAL/PostgreSQL syncing, and a zero-violation SUMO SafetyMonitor.
            </p>
            <div className="cta-row">
              <a href="#sandbox" className="btn btn-primary">
                Try Live Sandbox
              </a>
              <a href={GITHUB_URL} target="_blank" rel="noreferrer" className="btn">
                View GitHub Repo
              </a>
            </div>

            <div className="grid-3">
              <article className="card">
                <span className="step-num">01 · DETECT</span>
                <h3>YOLOv8m (CUDA)</h3>
                <p>
                  Flags ambulance candidates in real time (~50–52 fps, ~17 ms p95 on an RTX 3050 A
                  Laptop GPU). Edinburgh clip detected at 9405 ms (0.68 conf).
                </p>
              </article>
              <article className="card">
                <span className="step-num">02 · VERIFY &amp; SIGN</span>
                <h3>Dispatch + Ed25519</h3>
                <p>
                  Cross-checks camera, approach, and time window against dispatch records, signs
                  payloads with Ed25519, and persists idempotently via SQLite WAL to PostgreSQL.
                </p>
              </article>
              <article className="card">
                <span className="step-num">03 · PREEMPT SAFELY</span>
                <h3>SUMO SafetyMonitor</h3>
                <p>
                  Triggers green waves across J1 → J2 → J3 only through a zero-violation signal
                  monitor (0 violations across 100k property tests).
                </p>
              </article>
            </div>
          </div>
        </section>

        <section id="sandbox">
          <div className="container">
            <h2>Interactive Corridor &amp; Security Sandbox</h2>
            <p className="section-sub">
              Watch the recorded <code>{eventsSource}</code> replay drive the J1 → J2 → J3 green
              wave, then send real requests to our deployed FastAPI + Neon Postgres backend.
            </p>

            <div className="corridor-shell">
              <div className="corridor-toolbar">
                <div className="controls">
                  <button
                    type="button"
                    className="btn btn-sm btn-primary"
                    onClick={() => setPlaying((p) => !p)}
                  >
                    {playing ? "Pause Replay" : "Play Replay"}
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      setPlaying(false);
                      setStepIdx((prev) => (prev + 1) % events.length);
                    }}
                  >
                    Step Event
                  </button>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      setStepIdx(0);
                      setPlaying(true);
                    }}
                  >
                    Reset
                  </button>
                </div>
                <span className="timeline-meta">
                  Event {Math.min(stepIdx + 1, events.length)} / {events.length} ·{" "}
                  {current ? `t = ${current.timestamp_s.toFixed(1)}s` : "ready"}
                </span>
              </div>

              <div className="svg-wrap" role="img" aria-label="Animated J1 to J3 green corridor replay">
                <svg viewBox="0 0 820 220" xmlns="http://www.w3.org/2000/svg">
                  <rect width="820" height="220" fill="#080f1a" />
                  <line
                    x1="25"
                    y1="118"
                    x2="795"
                    y2="118"
                    stroke="#1e2d45"
                    strokeWidth="42"
                    strokeLinecap="round"
                  />
                  <line
                    x1="40"
                    y1="118"
                    x2="780"
                    y2="118"
                    stroke="#334155"
                    strokeWidth="2"
                    strokeDasharray="12 12"
                  />

                  <line
                    x1={Math.max(40, corridorState.ambX)}
                    y1="94"
                    x2="725"
                    y2="94"
                    stroke={
                      apiResult?.scenario === "tampered" && !apiResult.accepted
                        ? "#f43f5e"
                        : "#10b981"
                    }
                    strokeWidth="4"
                    strokeLinecap="round"
                    opacity={
                      JUNCTION_ORDER.some((j) => corridorState.junctions[j].active) ||
                      corridorState.verifiedWave
                        ? 0.9
                        : 0.25
                    }
                  />

                  {JUNCTION_ORDER.map((jid) => {
                    const x = JUNCTIONS[jid];
                    const jInfo = corridorState.junctions[jid];
                    const isGreen =
                      jInfo.active || (corridorState.verifiedWave?.has(jid) ?? false);
                    const isTampered =
                      apiResult?.scenario === "tampered" &&
                      !apiResult.accepted &&
                      jid === "J1";
                    const lampColor = isTampered
                      ? "#f43f5e"
                      : isGreen
                        ? "#10b981"
                        : jInfo.cleared
                          ? "#38bdf8"
                          : "#f59e0b";
                    const stateLabel = isTampered
                      ? "BLOCKED"
                      : isGreen
                        ? "GREEN WAVE"
                        : jInfo.cleared
                          ? "CLEARED"
                          : "NORMAL";

                    return (
                      <g key={jid}>
                        <rect x={x - 18} y="44" width="36" height="148" fill="#132033" opacity="0.85" />
                        <rect x={x - 20} y="95" width="40" height="46" fill="#1e2d45" />
                        <circle cx={x} cy="54" r="12" fill={lampColor} opacity="0.22" />
                        <circle cx={x} cy="54" r="7" fill={lampColor} />
                        <text
                          x={x}
                          y="30"
                          textAnchor="middle"
                          fill="#eef3fb"
                          fontSize="14"
                          fontWeight="700"
                          fontFamily="ui-monospace, monospace"
                        >
                          {jid}
                        </text>
                        <text
                          x={x}
                          y="174"
                          textAnchor="middle"
                          fill={lampColor}
                          fontSize="10.5"
                          fontWeight="700"
                          fontFamily="ui-monospace, monospace"
                        >
                          {stateLabel}
                        </text>
                        <text
                          x={x}
                          y="191"
                          textAnchor="middle"
                          fill="#93a4be"
                          fontSize="10"
                          fontFamily="ui-monospace, monospace"
                        >
                          {jInfo.eta !== null ? `ETA ${jInfo.eta.toFixed(0)}s` : "waiting"}
                        </text>
                      </g>
                    );
                  })}

                  <g
                    style={{
                      transform: `translateX(${corridorState.ambX}px)`,
                      transition: "transform 0.9s ease-in-out",
                    }}
                  >
                    <rect x="-26" y="104" width="52" height="28" rx="6" fill="#eef3fb" />
                    <rect x="6" y="108" width="16" height="12" rx="2" fill="#38bdf8" />
                    <rect x="-15" y="114" width="14" height="4" rx="1" fill="#f43f5e" />
                    <rect x="-10" y="109" width="4" height="14" rx="1" fill="#f43f5e" />
                    <circle
                      cx="-13"
                      cy="133"
                      r="4.5"
                      fill="#0f172a"
                      stroke="#cbd5e1"
                      strokeWidth="1.5"
                    />
                    <circle
                      cx="13"
                      cy="133"
                      r="4.5"
                      fill="#0f172a"
                      stroke="#cbd5e1"
                      strokeWidth="1.5"
                    />
                    <circle cx="0" cy="103" r="3" fill="#f43f5e" />
                    <text
                      x="0"
                      y="86"
                      textAnchor="middle"
                      fill="#6ee7b7"
                      fontSize="10.5"
                      fontWeight="700"
                      fontFamily="ui-monospace, monospace"
                    >
                      amb_0
                    </text>
                  </g>
                </svg>
              </div>

              {current && (
                <div className="event-strip">
                  <span>
                    event_id: <strong>{current.event_id}</strong>
                  </span>
                  <span>
                    junction: <strong>{current.target_junction}</strong>
                  </span>
                  <span>
                    status: <strong>{current.status}</strong>
                  </span>
                  <span>
                    eta_s: <strong>{current.eta_s.toFixed(1)}</strong>
                  </span>
                  <span>
                    conf: <strong>{current.confidence.toFixed(2)}</strong>
                  </span>
                  <span>
                    source: <strong>{current.source}</strong>
                  </span>
                </div>
              )}

              <div className="sandbox-actions">
                <button
                  type="button"
                  disabled={loadingScenario !== null}
                  className={`sandbox-btn verified ${activeScenario === "verified" ? "active" : ""}`}
                  onClick={() => void runScenario("verified")}
                >
                  <strong>
                    {loadingScenario === "verified" ? "Sending…" : "1. Send Verified Dispatch"}
                  </strong>
                  <small>
                    Checks dispatch match, signs with Ed25519, writes to Neon Postgres, lights J1–J3.
                  </small>
                </button>

                <button
                  type="button"
                  disabled={loadingScenario !== null}
                  className={`sandbox-btn duplicate ${activeScenario === "duplicate" ? "active" : ""}`}
                  onClick={() => void runScenario("duplicate")}
                >
                  <strong>
                    {loadingScenario === "duplicate" ? "Replaying…" : "2. Replay 10× Duplicate Event"}
                  </strong>
                  <small>
                    Fires the same event ID 10 times; Postgres UNIQUE constraint suppresses replays.
                  </small>
                </button>

                <button
                  type="button"
                  disabled={loadingScenario !== null}
                  className={`sandbox-btn tampered ${activeScenario === "tampered" ? "active" : ""}`}
                  onClick={() => void runScenario("tampered")}
                >
                  <strong>
                    {loadingScenario === "tampered" ? "Verifying…" : "3. Tamper Ed25519 / Low Conf"}
                  </strong>
                  <small>
                    Spoofs target_junction to J3_SPOOFED and returns live verifier rejection codes.
                  </small>
                </button>
              </div>

              {(loadingScenario || apiResult || apiError) && (
                <div className="result-panel" aria-live="polite">
                  {loadingScenario && (
                    <div className="result-head">
                      <span className="badge badge-warn">
                        {slowWake
                          ? "Waking Render free instance (~50s cold start)…"
                          : `Calling ${API_URL}/demo/verify`}
                      </span>
                    </div>
                  )}

                  {!loadingScenario && apiError && (
                    <div className="result-head">
                      <span className="badge badge-bad">API Error</span>
                      <span style={{ color: "#fda4af", fontSize: "0.88rem" }}>{apiError}</span>
                    </div>
                  )}

                  {!loadingScenario && apiResult && (
                    <>
                      <div className="result-head">
                        <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                          <span
                            className={`badge ${
                              apiResult.scenario === "duplicate"
                                ? "badge-info"
                                : apiResult.accepted
                                  ? "badge-ok"
                                  : "badge-bad"
                            }`}
                          >
                            {apiResult.scenario === "duplicate"
                              ? `SUPPRESSED ${apiResult.suppressed ?? 0}/${apiResult.replays_sent ?? 10}`
                              : apiResult.accepted
                                ? "ACCEPTED"
                                : "REJECTED"}
                          </span>
                          <span className="badge badge-warn">{apiResult.reason}</span>
                        </div>
                        <span className="timeline-meta">storage: {apiResult.storage}</span>
                      </div>
                      <pre className="json-box">{JSON.stringify(apiResult, null, 2)}</pre>
                    </>
                  )}
                </div>
              )}
            </div>
          </div>
        </section>

        <section>
          <div className="container">
            <h2>Synchronized Pipeline Demo</h2>
            <p className="section-sub">
              45–60s walkthrough pairing the annotated Edinburgh detection clip (9405 ms, 0.68
              conf), SUMO-GUI tracking <code>amb_0</code> across J1 → J2 → J3, and live Grafana
              backend metrics.
            </p>
            <div className="video-frame">
              {DEMO_VIDEO_EMBED_URL ? (
                <iframe
                  src={DEMO_VIDEO_EMBED_URL}
                  title="GreenCorridor Synchronized Demo"
                  allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                  allowFullScreen
                />
              ) : (
                <div>
                  <h3>Demo Video Slot Ready</h3>
                  <p style={{ color: "var(--muted)", maxWidth: "48ch", margin: "0.4rem auto 0" }}>
                    Upload your 45–60s side-by-side clip to YouTube (Unlisted or Public) and paste
                    its embed URL into <code>DEMO_VIDEO_EMBED_URL</code> in{" "}
                    <code>web/src/App.tsx</code>.
                  </p>
                </div>
              )}
            </div>
          </div>
        </section>

        <section>
          <div className="container">
            <h2>Architecture &amp; Honest Benchmarks</h2>
            <p className="section-sub">
              A strict schema boundary isolates computer vision and backend infrastructure from
              SUMO traffic control—no TraCI imports leak into <code>vision_systems/</code> or{" "}
              <code>infra/</code>.
            </p>

            <div className="card" style={{ marginBottom: "1rem" }}>
              <div className="arch-row">
                <div className="arch-node">
                  <h3>vision_systems/ &amp; infra/</h3>
                  <p>
                    YOLOv8m CUDA → verifier.py → Ed25519 signing → MQTT / SQLite WAL → Neon Postgres
                  </p>
                </div>
                <span className="arch-arrow" aria-hidden="true">
                  ──▶
                </span>
                <div className="arch-node contract">
                  <h3>contracts/</h3>
                  <p>EmergencyEvent JSONL / MQTT contract isolating both tracks</p>
                </div>
                <span className="arch-arrow" aria-hidden="true">
                  ──▶
                </span>
                <div className="arch-node">
                  <h3>traffic_ml/</h3>
                  <p>Corridor controller → SafetyMonitor → SUMO intersections J1 → J2 → J3</p>
                </div>
              </div>
            </div>

            <div className="grid-4" style={{ marginBottom: "1rem" }}>
              <div className="card">
                <div className="metric-val">~50–52 fps</div>
                <h3>CUDA Detection</h3>
                <p>~17 ms p95 latency on an RTX 3050 A Laptop GPU.</p>
              </div>
              <div className="card">
                <div className="metric-val">5,000 / 5,000</div>
                <h3>MQTT QoS 1</h3>
                <p>0% message loss across Mosquitto stress tests.</p>
              </div>
              <div className="card">
                <div className="metric-val">7 / 7</div>
                <h3>Reliability Drills</h3>
                <p>WAL persistence, replay suppression, and PostgreSQL recovery.</p>
              </div>
              <div className="card">
                <div className="metric-val">134.0 s</div>
                <h3>Live Joint Run</h3>
                <p>Ambulance travel time with safety_violations: 0 (100k property tests).</p>
              </div>
            </div>

            <div className="grid-2">
              <div className="card">
                <h3>Current Limitations (Honest Boundary)</h3>
                <ul className="clean-list">
                  <li>SUMO traffic demand is synthetic rather than live city loop-detector counts.</li>
                  <li>
                    Vision was benchmarked on 2 public clips: Edinburgh detected (0.68 conf); Poznan
                    missed at the 0.60 threshold.
                  </li>
                  <li>Live MQTT currently runs one-way without enforced mTLS.</li>
                  <li>Render Free spins down after 15 min idle (~50s cold start on first ping).</li>
                </ul>
              </div>
              <div className="card">
                <h3>What a Municipal Pilot Adds Next</h3>
                <ul className="clean-list">
                  <li>City CCTV feeds paired with real junction turning-movement counts.</li>
                  <li>Bidirectional MQTT with enforced mTLS client certificates and key rotation.</li>
                  <li>Hardware-in-the-loop signal controller testing before any field rollout.</li>
                  <li>Expanded multi-weather, night-time, and occluded-siren vision benchmarks.</li>
                </ul>
              </div>
            </div>
          </div>
        </section>
      </main>

      <footer className="footer">
        <div className="container footer-inner">
          <span>GreenCorridor · React + Vite (Vercel) · FastAPI (Render) · Neon Postgres</span>
          <div className="footer-links">
            <a href={GITHUB_URL} target="_blank" rel="noreferrer">
              GitHub
            </a>
            <a href={`${API_URL}/health`} target="_blank" rel="noreferrer">
              API /health
            </a>
            <a href={`${API_URL}/docs`} target="_blank" rel="noreferrer">
              OpenAPI /docs
            </a>
          </div>
        </div>
      </footer>
    </>
  );
}