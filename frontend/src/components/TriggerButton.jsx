import { useState, useEffect, useRef } from 'react';

const FALLBACK_SCENARIOS = [
  { id: 'db_driver_regression', name: 'Database driver regression' },
  { id: 'cert_expiry',          name: 'Certificate expiry' },
  { id: 'rate_limit',           name: 'Upstream rate limit change' },
  { id: 'memory_leak',          name: 'Memory leak in search cache' },
];

export default function TriggerButton({ onTrigger, status }) {
  const [scenarios, setScenarios] = useState(FALLBACK_SCENARIOS);
  const [selected, setSelected] = useState('db_driver_regression');
  const [isOpen, setIsOpen] = useState(false);
  const dropdownRef = useRef(null);

  // Load scenarios from the API once on mount
  useEffect(() => {
    fetch('/scenarios')
      .then((r) => r.json())
      .then((data) => {
        if (Array.isArray(data.scenarios) && data.scenarios.length > 0) {
          setScenarios(data.scenarios);
        }
      })
      .catch(() => { /* fallback already set */ });
  }, []);

  // Close dropdown when clicking outside
  useEffect(() => {
    const handleClick = (e) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target)) {
        setIsOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClick);
    return () => document.removeEventListener('mousedown', handleClick);
  }, []);

  const isDisabled = status === 'running' || status === 'connecting';
  const selectedScenario = scenarios.find((s) => s.id === selected);

  return (
    <div className="flex items-center gap-2">
      {/* Scenario dropdown */}
      <div className="relative" ref={dropdownRef}>
        <button
          onClick={() => !isDisabled && setIsOpen((o) => !o)}
          disabled={isDisabled}
          className={`
            px-3 py-2 text-sm bg-gray-800/50 border border-gray-700/50 rounded-lg
            text-gray-300 transition-colors min-w-[210px] text-left flex justify-between items-center gap-2
            disabled:opacity-40 disabled:cursor-not-allowed
            ${!isDisabled ? 'hover:bg-gray-800 hover:border-gray-600/50' : ''}
          `}
          style={{ fontFamily: "'JetBrains Mono', monospace" }}
        >
          <span className="truncate text-xs">{selectedScenario?.name ?? selected}</span>
          <svg
            className={`w-3.5 h-3.5 flex-shrink-0 transition-transform ${isOpen ? 'rotate-180' : ''}`}
            fill="none" stroke="currentColor" viewBox="0 0 24 24"
          >
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
          </svg>
        </button>

        {isOpen && (
          <div className="absolute top-full mt-1 right-0 w-full bg-[#111118] border border-gray-700/50 rounded-lg shadow-xl z-50 overflow-hidden">
            {scenarios.map((s) => (
              <button
                key={s.id}
                onClick={() => { setSelected(s.id); setIsOpen(false); }}
                className={`
                  w-full px-3 py-2.5 text-xs text-left transition-colors
                  ${s.id === selected
                    ? 'text-amber-400 bg-amber-500/10'
                    : 'text-gray-400 hover:bg-gray-800/60 hover:text-gray-200'}
                `}
                style={{ fontFamily: "'JetBrains Mono', monospace" }}
              >
                {s.name}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Trigger button */}
      <button
        onClick={() => !isDisabled && onTrigger(selected)}
        disabled={isDisabled}
        className={`
          px-4 py-2 text-xs font-medium rounded-lg transition-all tracking-wide
          disabled:cursor-not-allowed
          ${isDisabled
            ? 'bg-gray-800/50 text-gray-500 border border-gray-700/30'
            : 'bg-amber-500/15 text-amber-400 border border-amber-500/30 hover:bg-amber-500/25 hover:border-amber-500/50 active:scale-95'}
        `}
        style={{ fontFamily: "'JetBrains Mono', monospace" }}
      >
        {status === 'connecting' ? (
          <span className="flex items-center gap-2">
            <span className="w-1.5 h-1.5 bg-amber-400 rounded-full animate-pulse" />
            Connecting...
          </span>
        ) : status === 'running' ? (
          <span className="flex items-center gap-2">
            <span className="w-1.5 h-1.5 bg-amber-400 rounded-full animate-pulse" />
            Investigating...
          </span>
        ) : (
          'Trigger Incident'
        )}
      </button>
    </div>
  );
}
