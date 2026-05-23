export default function DiagnosisCard({ diagnosis }) {
  if (!diagnosis) return null;

  const sections = [
    { label: 'Root Cause',      value: diagnosis.root_cause,      color: 'text-red-400'     },
    { label: 'Evidence',        value: diagnosis.evidence,        color: 'text-amber-400'   },
    { label: 'Recommended Fix', value: diagnosis.recommended_fix, color: 'text-emerald-400' },
  ];

  const similarIncidents = diagnosis.similar_incidents ?? [];

  return (
    <div className="mb-8 animate-scale-in">
      {/* Section header */}
      <div className="flex items-center gap-3 mb-4">
        <span
          className="text-xs font-semibold uppercase tracking-widest text-emerald-600"
          style={{ fontFamily: "'JetBrains Mono', monospace" }}
        >
          Diagnosis
        </span>
        <div className="flex-1 h-px bg-emerald-900/40" />
        <span className="text-emerald-600 text-sm">✓</span>
      </div>

      <div className="rounded-xl border border-emerald-500/15 bg-emerald-500/[0.03] p-5 space-y-5">
        {sections.map(({ label, value, color }) => {
          if (!value) return null;
          const items = Array.isArray(value) ? value : [value];
          return (
            <div key={label}>
              <p
                className={`text-xs font-semibold uppercase tracking-wider mb-2 ${color}`}
                style={{ fontFamily: "'JetBrains Mono', monospace" }}
              >
                {label}
              </p>
              {items.length === 1 ? (
                <p className="text-sm text-gray-300 leading-relaxed">{items[0]}</p>
              ) : (
                <ul className="space-y-1.5">
                  {items.map((item, i) => (
                    <li key={i} className="flex gap-2 text-sm text-gray-300 leading-relaxed">
                      <span className={`mt-1 w-1.5 h-1.5 rounded-full flex-shrink-0 ${color.replace('text-', 'bg-')}`} />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          );
        })}

        {/* Similar past incidents */}
        {similarIncidents.length > 0 && (
          <div>
            <p
              className="text-xs font-semibold uppercase tracking-wider mb-2 text-gray-500"
              style={{ fontFamily: "'JetBrains Mono', monospace" }}
            >
              Similar Incidents
            </p>
            <div className="flex flex-wrap gap-2">
              {similarIncidents.map((incident, i) => {
                const title = typeof incident === 'string' ? incident : incident.title ?? String(incident);
                return (
                  <span
                    key={i}
                    className="px-2.5 py-1 text-xs rounded-md bg-gray-800/60 border border-gray-700/40 text-gray-400"
                    style={{ fontFamily: "'JetBrains Mono', monospace" }}
                  >
                    {title}
                  </span>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
