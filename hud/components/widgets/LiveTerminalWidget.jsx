'use client';
import { useState, useRef, useEffect } from 'react';

export default function LiveTerminalWidget({ tool, onClose, onTogglePin, pinned }) {
  const output = String(tool.output || '');
  const [scrolled, setScrolled] = useState(true);
  const endRef = useRef(null);

  useEffect(() => {
    if (scrolled && endRef.current) {
      endRef.current.scrollIntoView({ behavior: 'smooth', block: 'end' });
    }
  }, [output, scrolled]);

  const lines = output.split('\n');
  const commandLine = String(tool.args?.command || '');

  return (
    <article
      className="line rounded-lg p-2.5 mb-2 text-xs pointer-events-auto group bg-black/40"
    >
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <span className="inline-block h-2 w-2 rounded-full bg-cyan-400 animate-pulse" />
          <span className="font-bold uppercase tracking-wider text-cyan-400">LIVE TERMINAL</span>
        </div>
        <div className="flex items-center gap-1">
          <button
            onClick={onTogglePin}
            className="line px-1.5 py-0.5 rounded text-[10px] hover:fill hover:text-black transition-colors"
            title={pinned ? 'Unpin' : 'Pin'}
          >
            {pinned ? '📌' : '📍'}
          </button>
          <button
            onClick={onClose}
            className="line px-1.5 py-0.5 rounded text-[10px] hover:fill hover:text-black transition-colors"
            title="Close"
          >
            ✕
          </button>
        </div>
      </div>

      {/* Command bar */}
      <div className="mb-2 p-1.5 rounded bg-white/5 border border-white/10">
        <span className="dim text-[10px] mr-1.5">$</span>
        <span className="text-[10px] truncate">{commandLine || 'command'}</span>
      </div>

      {/* Output area */}
      <div
        className="max-h-48 overflow-y-auto font-mono text-[10px] leading-tight"
        onScroll={() => setScrolled(false)}
      >
        {lines.map((line, i) => (
          <div key={i} className="whitespace-pre break-all">
            {line}
          </div>
        ))}
        <span ref={endRef} />
      </div>
    </article>
  );
}