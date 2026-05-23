function Stat({ label, value, color = 'text-gray-300' }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span
        className="text-xs text-gray-600 uppercase tracking-wider"
        style={{ fontFamily: "'JetBrains Mono', monospace" }}
      >
        {label}
      </span>
      <span
        className={`text-sm font-medium ${color}`}
        style={{ fontFamily: "'JetBrains Mono', monospace" }}
      >
        {value}
      </span>
    </div>
  );
}

function formatDuration(ms) {
  if (ms < 1000) return `${ms}ms`;
  const s = (ms / 1000).toFixed(1);
  return `${s}s`;
}

function formatTokens(n) {
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

export default function StatsBar({ investigation }) {
  if (!investigation) return null;

  const stepCount   = investigation.steps?.length ?? 0;
  const duration    = investigation.total_duration_ms ?? 0;
  const tokens      = investigation.total_tokens ?? 0;
  const iterations  = investigation.iterations ?? 0;

  return (
    <div className="animate-fade-in">
      <div className="flex items-center gap-3 mb-3">
        <span
          className="text-xs font-semibold uppercase tracking-widest text-gray-700"
          style={{ fontFamily: "'JetBrains Mono', monospace" }}
        >
          Summary
        </span>
        <div className="flex-1 h-px bg-gray-800/60" />
      </div>

      <div className="flex flex-wrap gap-x-8 gap-y-3 px-1">
        <Stat label="Duration"   value={formatDuration(duration)} color="text-gray-300" />
        <Stat label="Steps"      value={stepCount}                color="text-gray-300" />
        <Stat label="Iterations" value={iterations}               color="text-gray-300" />
        <Stat label="Tokens"     value={formatTokens(tokens)}     color="text-gray-500" />
        <Stat
          label="Status"
          value={investigation.status ?? 'complete'}
          color="text-emerald-400"
        />
      </div>
    </div>
  );
}
