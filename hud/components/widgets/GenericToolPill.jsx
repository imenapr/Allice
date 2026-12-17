'use client';
import { useState } from 'react';

const STATUS_STYLE = {
  running:  { color: '#22d3ee', glow: '0 0 10px rgba(34, 211, 238, 0.35)' },
  complete: { color: '#4ade80', glow: '0 0 10px rgba(74, 222, 128, 0.35)' },
  error:    { color: '#f87171', glow: '0 0 10px rgba(248, 113, 113, 0.35)' },
  blocked:  { color: '#fbbf24', glow: '0 0 10px rgba(251, 191, 36, 0.35)' },
};

const STATUS_LABEL = {
  running:  'RUNNING',
  complete: 'COMPLETE',
  error:    'ERROR',
  blocked:  'BLOCKED',
};

export default function GenericToolPill({ tool, onClose, onTogglePin, pinned }) {
  const [hovered, setHovered] = useState(false);
  const st = STATUS_STYLE[tool.status] || STATUS_STYLE.running;
  const label = STATUS_LABEL[tool.status] || tool.status;
  const started = tool.ts ? new Date(tool.ts * 1000) : null;
  const timeText = started ? started.toLocaleTimeString(undefined, { hour12: false }) : '';
  const elapsed = tool.elapsed_ms != null ? ` ${tool.elapsed_ms}ms` : '';

  return (
    <article
      className="line rounded-lg p-2.5 mb-2 text-xs pointer-events-auto group"
      style={{ borderColor: hovered ? st.color : 'inherit' }}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      <div className="flex items-center justify-between mb-1">
        <div className="flex items-center gap-2">
          <span className={`inline-block h-2 w-2 rounded-full animate-pulse ${tool.status === 'running' ? 'bg-cyan-400' : tool.status === 'complete' ? 'bg-emerald-400' : tool.status === 'error' ? 'bg-rose-400' : 'bg-amber-400'}`} />
          <span className={`font-bold uppercase tracking-wider text-[10px] ${hovered ? st.color : ''}`}>{label}</span>
          <span className="dim text-[10px]">{tool.name}{elapsed}</span>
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
      {timeText && (
        <div className="dim text-[10px] mb-1">{timeText}</div>
      )}
      {tool.output && (
        <div className="text-[10px] leading-tight break-all max-h-24 overflow-hidden">
          {clipText(String(tool.output), 200)}
        </div>
      )}
    </article>
  );
}

function clipText(text, limit) {
  if (text.length <= limit) return text;
  return text.slice(0, limit) + '…';
}