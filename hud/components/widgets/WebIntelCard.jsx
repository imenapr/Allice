'use client';
import { useState } from 'react';

function parseSearchResults(output) {
  const results = [];

  // Match each numbered result block: "1. Title\n   URL\n   Snippet"
  const blocks = output.match(/\d+\.\s*.+?(?=\n\d+\.\s*|$)/gs) || [];

  for (const block of blocks) {
    const trimmed = block.trim();
    if (!trimmed) continue;

    // Extract URL
    const urlMatch = trimmed.match(/(https?:\/\/[^\s]+)/);
    const url = urlMatch ? urlMatch[1].trim() : '';

    // Title is everything between the number and the URL
    let title = '';
    if (url) {
      title = trimmed.slice(0, urlMatch.index).replace(/^\d+\.\s*/, '').trim();
    } else {
      title = trimmed.replace(/^\d+\.\s*/, '').trim();
    }

    // Snippet is text after the URL line
    let snippet = '';
    if (url) {
      const urlIndex = trimmed.indexOf(url);
      snippet = trimmed.slice(urlIndex + url.length).trim();
    }

    if (!title) title = '(no title)';
    results.push({ title, url, snippet });
  }

  // Fallback: treat whole output as one result
  if (results.length === 0 && output.trim()) {
    results.push({ title: 'Search results', url: '', snippet: output.trim().slice(0, 300) });
  }
  return results;
}

function faviconFor(url) {
  try {
    const hostname = new URL(url).hostname;
    return `https://www.google.com/s2/favicons?domain=${hostname}&sz=32`;
  } catch {
    return '';
  }
}

export default function WebIntelCard({ tool, onClose, onTogglePin, pinned }) {
  const results = parseSearchResults(String(tool.output || ''));
  const queryLine = String(tool.output || '').split('\n')[0] || 'Web search';
  const [expanded, setExpanded] = useState(true);

  return (
    <article className="line rounded-lg p-3 mb-2 text-xs pointer-events-auto group">
      <div className="flex items-center justify-between mb-3">
        <div className="flex items-center gap-2">
          <span className="inline-block h-2 w-2 rounded-full bg-blue-400 animate-pulse" />
          <span className="font-bold uppercase tracking-wider text-blue-400">WEB INTEL</span>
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

      <div className="dim text-[10px] mb-2 truncate max-w-[240px]">{queryLine}</div>

      <div className={`space-y-2 ${!expanded ? 'hidden' : ''}`}>
        {results.map((r, i) => (
          <div key={i} className="p-2 rounded border border-white/10 bg-white/5 hover:bg-white/10 transition-colors group">
            {r.url ? (
              <a
                href={r.url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-start gap-2 block"
              >
                <img
                  src={faviconFor(r.url)}
                  alt=""
                  className="w-4 h-4 rounded mt-0.5"
                  onError={(e) => { e.target.style.display = 'none'; }}
                />
                <div>
                  <div className="text-[10px] font-medium truncate max-w-[220px]">{r.title}</div>
                  <div className="text-[9px] dim truncate max-w-[220px]">{r.url}</div>
                </div>
              </a>
            ) : (
              <div className="text-[10px] font-medium">{r.title}</div>
            )}
            {r.snippet && (
              <div className="mt-1 text-[9px] leading-tight opacity-85">{r.snippet}</div>
            )}
          </div>
        ))}
      </div>

      {results.length > 3 && (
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