import StepCard from './StepCard';

export default function InvestigationTimeline({ steps, isRunning }) {
  return (
    <div className="mb-8">
      {/* Section header */}
      <div className="flex items-center gap-3 mb-6">
        <span
          className="text-xs font-semibold uppercase tracking-widest text-gray-600"
          style={{ fontFamily: "'JetBrains Mono', monospace" }}
        >
          Investigation
        </span>
        <div className="flex-1 h-px bg-gray-800/60" />
        {isRunning && (
          <span
            className="text-xs text-amber-500/70 flex items-center gap-1.5"
            style={{ fontFamily: "'JetBrains Mono', monospace" }}
          >
            <span className="w-1.5 h-1.5 bg-amber-500 rounded-full animate-pulse inline-block" />
            live
          </span>
        )}
      </div>

      {/* Timeline */}
      <div className="relative">
        {/* Vertical connector line */}
        <div className="absolute left-[26px] top-0 bottom-0 w-px bg-gray-800/60" />

        <div className="space-y-3">
          {steps.map((step, i) => (
            <StepCard
              key={step.step_number ?? i}
              step={step}
              isLatest={isRunning && i === steps.length - 1}
              animationDelay={0}
            />
          ))}
        </div>

        {/* Running indicator at the end of the timeline */}
        {isRunning && (
          <div className="relative pl-14 mt-3">
            <div className="absolute left-[18px] top-2.5 w-5 h-5 rounded-full border-2 border-gray-700/50 bg-[#0a0a0f] flex items-center justify-center">
              <span className="w-1.5 h-1.5 bg-gray-600 rounded-full animate-pulse" />
            </div>
            <p
              className="text-xs text-gray-700 py-2"
              style={{ fontFamily: "'JetBrains Mono', monospace" }}
            >
              investigating…
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
