'use client';
import { useEffect, useState } from 'react';

import FileExplorerWidget from './FileExplorerWidget';
import LiveTerminalWidget from './LiveTerminalWidget';
import WebIntelCard from './WebIntelCard';
import GenericToolPill from './GenericToolPill';

const WIDGET_FOR = {
  list_directory: FileExplorerWidget,
  run_command:    LiveTerminalWidget,
  web_search:     WebIntelCard,
};

const DISMISS_MS = 3000; // auto-dismiss 3s after complete/error — doesn't linger

export default function ToolHUD({ tools }) {
  const [widgets, setWidgets] = useState({});

  // Merge new tools from telemetry
  useEffect(() => {
    setWidgets(prev => {
      let changed = false;
      const next = { ...prev };
      for (const [name, tool] of Object.entries(tools || {})) {
        if (!prev[name] || prev[name].tool.ts !== tool.ts || prev[name].tool.status !== tool.status) {
          next[name] = { tool, pinned: false };
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [tools]);

  // Auto-dismiss timer
  useEffect(() => {
    const id = setInterval(() => {
      const now = Date.now();
      setWidgets(prev => {
        let changed = false;
        const next = {};
        for (const [name, w] of Object.entries(prev)) {
          const complete = w.tool.status === 'complete' || w.tool.status === 'error' || w.tool.status === 'blocked';
          const tsMs = w.tool.ts ? w.tool.ts * 1000 : 0;
          const expired = complete && !w.pinned && now - tsMs > DISMISS_MS;
          if (expired) { changed = true; continue; }
          next[name] = w;
        }
        return changed ? next : prev;
      });
    }, 1000);
    return () => clearInterval(id);
  }, []);

  return (
    <div className="absolute bottom-4 left-4 w-64 max-h-[30vh] overflow-y-auto flex flex-col gap-2 pointer-events-none z-40">
      {Object.entries(widgets).map(([name, w]) => {
        const Widget = WIDGET_FOR[name] || GenericToolPill;
        return (
          <div key={name} className="pointer-events-auto">
            <Widget
              tool={w.tool}
              pinned={w.pinned}
              onClose={() => setWidgets(prev => { const n = { ...prev }; delete n[name]; return n; })}
              onTogglePin={() => setWidgets(prev => {
                const n = { ...prev };
                if (n[name]) n[name].pinned = !n[name].pinned;
                return n;
              })}
            />
          </div>
        );
      })}
    </div>
  );
}