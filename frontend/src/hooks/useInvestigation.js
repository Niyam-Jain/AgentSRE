import { useState, useCallback, useRef, useEffect } from 'react';

export function useInvestigation() {
  const [steps, setSteps] = useState([]);
  const [diagnosis, setDiagnosis] = useState(null);
  const [investigation, setInvestigation] = useState(null);
  const [status, setStatus] = useState('idle'); // idle | connecting | running | complete | error
  const [error, setError] = useState(null);

  const wsRef = useRef(null);
  const pollRef = useRef(null);

  // ── Helpers ────────────────────────────────────────────────────────────

  const stopPolling = () => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const closeWs = () => {
    if (wsRef.current) {
      wsRef.current.onclose = null; // prevent re-entrant handling
      wsRef.current.close();
      wsRef.current = null;
    }
  };

  // Fallback: poll GET /investigation/{id} when WS drops mid-investigation
  const startPolling = useCallback((investigationId) => {
    stopPolling();
    pollRef.current = setInterval(async () => {
      try {
        const res = await fetch(`/investigation/${investigationId}`);
        if (!res.ok) return;
        const inv = await res.json();

        // Sync any new steps the WS may have missed
        setSteps(inv.steps ?? []);

        if (inv.status === 'complete') {
          setInvestigation(inv);
          setDiagnosis(inv.diagnosis);
          setStatus('complete');
          stopPolling();
        } else if (inv.status === 'error') {
          setError(inv.error ?? 'Investigation failed');
          setStatus('error');
          stopPolling();
        }
      } catch {
        // Network error — keep polling
      }
    }, 2000);
  }, []);

  // ── Main action ────────────────────────────────────────────────────────

  const startInvestigation = useCallback(async (scenario = 'db_driver_regression') => {
    // Tear down any prior investigation
    closeWs();
    stopPolling();
    setSteps([]);
    setDiagnosis(null);
    setInvestigation(null);
    setError(null);
    setStatus('connecting');

    try {
      const res = await fetch('/demo/trigger', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scenario }),
      });

      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail ?? `HTTP ${res.status}: ${res.statusText}`);
      }

      const data = await res.json();
      const investigationId = data.investigation_id;

      // WebSocket connection
      const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const ws = new WebSocket(
        `${wsProtocol}//${window.location.host}/ws/investigation/${investigationId}`
      );
      wsRef.current = ws;

      ws.onopen = () => {
        setStatus('running');
      };

      ws.onmessage = (event) => {
        let msg;
        try {
          msg = JSON.parse(event.data);
        } catch {
          return; // malformed frame — ignore
        }

        if (msg.type === 'step') {
          setSteps((prev) => {
            // Deduplicate by step_number in case of reconnect replay
            const exists = prev.some((s) => s.step_number === msg.step.step_number);
            return exists ? prev : [...prev, msg.step];
          });
        } else if (msg.type === 'complete') {
          stopPolling();
          setInvestigation(msg.investigation);
          setDiagnosis(msg.investigation?.diagnosis ?? null);
          setStatus('complete');
          closeWs();
        } else if (msg.type === 'error') {
          stopPolling();
          setError(msg.error ?? 'Investigation failed');
          setStatus('error');
          closeWs();
        }
        // Ignore 'ping' frames
      };

      ws.onerror = () => {
        // Don't set error status here — onclose fires next and we fall back to polling
      };

      ws.onclose = () => {
        wsRef.current = null;
        // If investigation is still running when WS drops, fall back to polling
        setStatus((prev) => {
          if (prev === 'running') {
            startPolling(investigationId);
            return 'running'; // keep "running" until polling resolves it
          }
          return prev;
        });
      };
    } catch (err) {
      setError(err.message);
      setStatus('error');
    }
  }, [startPolling]);

  // ── Cleanup on unmount ──────────────────────────────────────────────────

  useEffect(() => {
    return () => {
      closeWs();
      stopPolling();
    };
  }, []);

  return {
    steps,
    diagnosis,
    investigation,
    status,
    error,
    startInvestigation,
  };
}
