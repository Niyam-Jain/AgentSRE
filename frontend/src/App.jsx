import { useInvestigation } from './hooks/useInvestigation';
import TriggerButton from './components/TriggerButton';
import InvestigationTimeline from './components/InvestigationTimeline';
import DiagnosisCard from './components/DiagnosisCard';
import StatsBar from './components/StatsBar';

function App() {
  const { steps, diagnosis, investigation, status, error, startInvestigation } =
    useInvestigation();

  const isRunning = status === 'running' || status === 'connecting';

  return (
    <div className="min-h-screen bg-[#0a0a0f] text-gray-100" style={{ fontFamily: "'IBM Plex Sans', sans-serif" }}>
      {/* ── Header ──────────────────────────────────────────────────────── */}
      <header className="border-b border-gray-800/50 px-6 py-4 sticky top-0 bg-[#0a0a0f]/95 backdrop-blur z-10">
        <div className="max-w-4xl mx-auto flex items-center justify-between">
          <div>
            <h1
              className="text-xl font-semibold tracking-tight text-gray-100"
              style={{ fontFamily: "'JetBrains Mono', monospace" }}
            >
              AgentSRE
            </h1>
            <p className="text-xs text-gray-500 mt-0.5">Autonomous incident investigation</p>
          </div>
          <TriggerButton onTrigger={startInvestigation} status={status} />
        </div>
      </header>

      {/* ── Main ────────────────────────────────────────────────────────── */}
      <main className="max-w-4xl mx-auto px-6 py-8">

        {/* Error banner */}
        {error && (
          <div className="mb-6 p-4 rounded-lg bg-red-900/20 border border-red-800/30 text-red-300 text-sm animate-fade-in">
            <span className="font-medium" style={{ fontFamily: "'JetBrains Mono', monospace" }}>Error: </span>
            {error}
          </div>
        )}

        {/* Idle state */}
        {status === 'idle' && !error && (
          <div className="text-center py-24 text-gray-700 animate-fade-in">
            <div
              className="text-4xl mb-4 opacity-30"
              style={{ fontFamily: "'JetBrains Mono', monospace" }}
            >
              ◆
            </div>
            <p
              className="text-base text-gray-500"
              style={{ fontFamily: "'JetBrains Mono', monospace" }}
            >
              No active investigation
            </p>
            <p className="text-sm text-gray-600 mt-2">
              Select a scenario and trigger an incident to start
            </p>
          </div>
        )}

        {/* Connecting state with no steps yet */}
        {status === 'connecting' && steps.length === 0 && (
          <div className="text-center py-24 animate-fade-in">
            <div className="flex items-center justify-center gap-2 text-amber-400">
              <span
                className="w-2 h-2 bg-amber-400 rounded-full animate-pulse"
              />
              <span
                className="text-sm"
                style={{ fontFamily: "'JetBrains Mono', monospace" }}
              >
                Connecting to agent...
              </span>
            </div>
          </div>
        )}

        {/* Investigation timeline */}
        {steps.length > 0 && (
          <InvestigationTimeline steps={steps} isRunning={isRunning} />
        )}

        {/* Diagnosis card */}
        {diagnosis && <DiagnosisCard diagnosis={diagnosis} />}

        {/* Stats bar */}
        {investigation && status === 'complete' && (
          <StatsBar investigation={investigation} />
        )}
      </main>
    </div>
  );
}

export default App;
