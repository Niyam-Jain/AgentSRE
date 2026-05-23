function getStepStyle(step) {
  if (step.type === 'diagnosis') {
    return {
      colorClass:  'text-emerald-400',
      bgClass:     'bg-emerald-500/5',
      borderClass: 'border-emerald-500/20',
      dotBorder:   'border-emerald-500/50',
      icon:        '✓',
      label:       'Diagnosis',
    };
  }

  if (step.type === 'reasoning') {
    return {
      colorClass:  'text-violet-400',
      bgClass:     'bg-violet-500/5',
      borderClass: 'border-violet-500/20',
      dotBorder:   'border-violet-500/50',
      icon:        '◆',
      label:       'Reasoning',
    };
  }

  const tool = step.tool_name ?? '';
  const isResult = step.type === 'tool_result';

  if (tool.startsWith('datadog_')) {
    return {
      colorClass:  'text-amber-400',
      bgClass:     isResult ? 'bg-amber-500/[0.03]' : 'bg-amber-500/5',
      borderClass: 'border-amber-500/20',
      dotBorder:   'border-amber-500/50',
      icon:        isResult ? '◇' : '◆',
      label:       isResult ? 'Datadog result' : 'Datadog',
    };
  }

  if (tool.startsWith('clickhouse_')) {
    return {
      colorClass:  'text-teal-400',
      bgClass:     isResult ? 'bg-teal-500/[0.03]' : 'bg-teal-500/5',
      borderClass: 'border-teal-500/20',
      dotBorder:   'border-teal-500/50',
      icon:        isResult ? '◇' : '◆',
      label:       isResult ? 'ClickHouse result' : 'ClickHouse',
    };
  }

  if (tool.startsWith('nimble_')) {
    return {
      colorClass:  'text-blue-400',
      bgClass:     isResult ? 'bg-blue-500/[0.03]' : 'bg-blue-500/5',
      borderClass: 'border-blue-500/20',
      dotBorder:   'border-blue-500/50',
      icon:        isResult ? '◇' : '◆',
      label:       isResult ? 'Nimble result' : 'Nimble',
    };
  }

  return {
    colorClass:  'text-gray-400',
    bgClass:     'bg-gray-500/5',
    borderClass: 'border-gray-700/30',
    dotBorder:   'border-gray-600/50',
    icon:        '•',
    label:       step.type,
  };
}

export default function StepCard({ step, isLatest, animationDelay = 0 }) {
  const { colorClass, bgClass, borderClass, dotBorder, icon, label } = getStepStyle(step);

  return (
    <div
      className="relative pl-14 animate-slide-in"
      style={{ animationDelay: `${animationDelay}s` }}
    >
      {/* Timeline dot */}
      <div
        className={`
          absolute left-[18px] top-3 w-5 h-5 rounded-full border-2
          flex items-center justify-center text-[10px]
          bg-[#0a0a0f] ${dotBorder}
          ${isLatest ? `ring-2 ring-offset-2 ring-offset-[#0a0a0f] ring-current animate-pulse ${colorClass}` : ''}
        `}
      >
        <span className={colorClass}>{icon}</span>
      </div>

      {/* Card */}
      <div className={`p-4 rounded-lg border ${bgClass} ${borderClass} transition-all`}>
        {/* Header row */}
        <div className="flex items-start justify-between gap-2 mb-1.5">
          <div className="flex items-center gap-2 flex-wrap">
            <span
              className={`text-xs font-semibold uppercase tracking-wider ${colorClass}`}
              style={{ fontFamily: "'JetBrains Mono', monospace" }}
            >
              {label}
            </span>
            {step.tool_name && step.type !== 'tool_result' && (
              <span
                className="text-xs text-gray-600"
                style={{ fontFamily: "'JetBrains Mono', monospace" }}
              >
                {step.tool_name}
              </span>
            )}
          </div>
          {step.duration_ms > 0 && (
            <span
              className="text-xs text-gray-700 flex-shrink-0"
              style={{ fontFamily: "'JetBrains Mono', monospace" }}
            >
              {step.duration_ms}ms
            </span>
          )}
        </div>

        {/* Summary — clamped to 3 lines for very long tool outputs */}
        <p className={`text-sm text-gray-400 leading-relaxed line-clamp-3 ${step.type === 'reasoning' ? 'text-gray-300' : ''}`}>
          {step.summary}
        </p>

        {/* Tool input key–value preview for tool_call steps */}
        {step.type === 'tool_call' && step.tool_input && (
          <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
            {Object.entries(step.tool_input).slice(0, 4).map(([k, v]) => (
              <span
                key={k}
                className="text-xs text-gray-600"
                style={{ fontFamily: "'JetBrains Mono', monospace" }}
              >
                <span className="text-gray-700">{k}=</span>
                <span className="text-gray-500">
                  {typeof v === 'string' ? `"${v.slice(0, 40)}${v.length > 40 ? '…' : ''}"` : String(v)}
                </span>
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
