'use client';
import { useState } from 'react';

const ICONS = {
  dir:   '📁',
  py:    '🐍',
  js:    '📄',
  jsx:   '📄',
  ts:    '📘',
  tsx:   '📘',
  json:  '📋',
  md:    '📝',
  css:   '🎨',
  html:  '🌐',
  png:   '🖼️',
  jpg:   '🖼️',
  jpeg:  '🖼️',
  gif:   '🖼️',
  webp:  '🖼️',
  mp4:   '🎬',
  mp3:   '🎵',
  wav:   '🎵',
  zip:   '📦',
  tar:   '📦',
  gz:    '📦',
  pdf:   '📕',
  txt:   '📄',
  bat:   '⚙️',
  ps1:   '⚙️',
  sh:    '⚙️',
  toml:  '⚙️',
  yaml:  '⚙️',
  yml:   '⚙️',
  lock:  '🔒',
  git:   '🌿',
};

function iconFor(name) {
  const suffix = name.split('.').pop()?.toLowerCase();
  return suffix && ICONS[suffix] ? ICONS[suffix] : '📄';
}

function humanSize(bytes) {
  if (bytes == null || bytes === '?') return '?';
  // Tool output format: "47,500 bytes" — strip everything but digits and dot.
  let n = typeof bytes === 'string' ? Number(bytes.replace(/[^\d.]/g, '')) : bytes;
  if (!Number.isFinite(n)) return '?';
  const step = 1024;
  for (const unit of ['B', 'KB', 'MB', 'GB', 'TB']) {
    if (Math.abs(n) < step) return n === Math.floor(n) ? `${n} ${unit}` : `${n.toFixed(1)} ${unit}`;
    n /= step;
  }
  return `${n.toFixed(1)} PB`;
}

function parseListDirectory(output) {
  const entries = [];
  const dirLine = /^\[\s*DIR\s*\]\s+(.+)$/;
  const fileLine = /^\[\s*FILE\s*\]\s+(.+?)\s+\(([^)]*)\)\s*$/;

  for (const raw of output.split('\n')) {
    const line = raw.trim();
    if (!line) continue;

    const d = line.match(dirLine);
    if (d) {
      entries.push({ kind: 'dir', name: d[1].trim().replace(/\/$/, ''), size: null });
      continue;
    }

    const f = line.match(fileLine);
    if (f) {
      entries.push({ kind: 'file', name: f[1].trim(), size: humanSize(f[2].trim()) });
      continue;
    }
  }
  return entries;
}

export default function FileExplorerWidget({ tool, onClose, onTogglePin, pinned }) {
  const entries = parseListDirectory(String(tool.output || ''));
  const [expanded, setExpanded] = useState(true);

  const header = String(tool.output || '').split('\n')[0] || 'Directory listing';
  const dirCount = entries.filter(e => e.kind === 'dir').length;
  const fileCount = entries.filter(e => e.kind === 'file').length;

  return (
    <article className="line rounded-lg p-3 mb-2 text-xs pointer-events-auto group">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <span className="inline-block h-2 w-2 rounded-full bg-emerald-400 animate-pulse" />
          <span className="font-bold uppercase tracking-wider text-emerald-400">FILE EXPLORER</span>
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
      <div className="dim text-[10px] mb-2 truncate">{header}</div>
      <div className="flex items-center gap-1 text-[10px] mb-2">
        <span className="dim">{dirCount}</span> <span className="dim opacity-75">folders</span>
        <span className="dim mx-1">•</span>
        <span className="dim">{fileCount}</span> <span className="dim opacity-75">files</span>
      </div>
      <div className={`max-h-40 overflow-y-auto ${!expanded ? 'hidden' : ''}`}>
        <table className="w-full text-left border-collapse">
          <tbody>
            {entries.map((e, i) => (
              <tr key={`${e.kind}-${e.name}-${i}`} className="hover:bg-white/5 transition-colors">
                <td className="py-0.5 pr-1">{e.kind === 'dir' ? ICONS.dir : iconFor(e.name)}</td>
                <td className="py-0.5 truncate max-w-[200px]">
                  {e.kind === 'dir' ? <span className="font-medium">{e.name}/</span> : e.name}
                </td>
                <td className="py-0.5 dim text-right w-20 truncate">
                  {e.kind === 'dir' ? '—' : e.size}
                </td>
              </tr>
            ))}
            {entries.length === 0 && (
              <tr><td colSpan={3} className="py-1 dim italic">(empty)</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {entries.length > 8 && (
        <button
          onClick={() => setExpanded(!expanded)}
          className="mt-1.5 line px-2 py-0.5 rounded text-[10px] hover:fill hover:text-black transition-colors"
        >
          {expanded ? 'Collapse' : 'Expand'}
        </button>
      )}
    </article>
  );
}