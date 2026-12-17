'use client';
import dynamic from 'next/dynamic';
import { useEffect, useState } from 'react';
import { useTelemetry, sendCommand } from '../lib/useTelemetry';
import { T } from '../lib/i18n';
import ToolHUD from './widgets/ToolHUD';
import SetupModal from './SetupModal';

function LoadingSphere({ label = 'INITIALIZING ALLICE' }) {
  return (
    <div className="flex h-full w-full flex-col items-center justify-center bg-black">
      <div className="relative flex h-44 w-44 items-center justify-center">
        <div className="absolute inset-0 rounded-full border border-white/15 animate-ping" />
        <div className="absolute inset-4 rounded-full border border-white/30 animate-spin" style={{ animationDuration: '3s' }} />
        <div className="absolute inset-9 rounded-full border border-white/50 animate-pulse" />
        <div className="h-3 w-3 rounded-full bg-white/90 animate-pulse" />
      </div>
      <div className="mt-6 text-xs uppercase tracking-[0.35em] text-white/60 animate-pulse">
        {label}
      </div>
    </div>
  );
}

const Sphere = dynamic(() => import('./Sphere'), {
  ssr: false,
  loading: () => <LoadingSphere label="LOADING HUD" />,
});
const MOODS = ['calm', 'thinking', 'mad'];

const Panel = ({ title, children }) => (
  <section className="line p-3">
    <h2 className="dim mb-2 text-[11px] uppercase tracking-[0.25em]">{title}</h2>
    {children}
  </section>
);

const Bar = ({ label, value, text }) => (
  <div className="mb-2">
    <div className="flex justify-between text-xs">
      <span>{label}</span>
      <span>{text ?? (value == null || value <= 0 ? 'n/a' : `${value.toFixed(0)}%`)}</span>
    </div>
    <div className="line mt-1 h-1.5">
      <div className="fill h-full transition-all duration-700" style={{ width: `${value ?? 0}%` }} />
    </div>
  </div>
);

const Btn = ({ on, ...props }) => (
  <button {...props} className={`line px-2 py-1 text-xs uppercase tracking-widest ${on ? 'fill !text-black' : ''}`} />
);

function Lyric({ reply, lines, index }) {
  const [prev, current, next] = lyricWindow(lines, reply, index);
  const row = 'break-words text-sm leading-snug';
  return (
    <div className="space-y-1">
      <div className={`${row} min-h-[1.25rem] opacity-50`}>{prev}</div>
      <div className={`${row} min-h-[1.25rem]`}>{current}</div>
      <div className={`${row} min-h-[1.25rem] opacity-50`}>{next}</div>
    </div>
  );
}

function sentencesOf(text) {
  return String(text || '').split(/(?<=[.!?])\s+/).map((part) => part.trim()).filter(Boolean);
}

function lyricWindow(lines, text, index) {
  const sentences = Array.isArray(lines) && lines.length ? lines : sentencesOf(text);
  if (!sentences.length) return ['', '', ''];
  const at = Math.max(0, Math.min(Number(index) || 0, sentences.length - 1));
  return [
    at > 0 ? sentences[at - 1] : '',
    sentences[at],
    at + 1 < sentences.length ? sentences[at + 1] : '',
  ];
}

export default function Allice() {
  const [speechLang, setSpeechLang] = useState('en');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const tele = useTelemetry();
  const [now, setNow] = useState(null);
  const t = T.en;

  useEffect(() => {
    setNow(new Date());
    const id = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    if (tele.source === 'live' && (tele.lang === 'en' || tele.lang === 'ka')) {
      setSpeechLang(tele.lang);
    }
  }, [tele.source, tele.lang]);

  const live = tele.source === 'live';
  const activity = live ? (tele.activity || (tele.busy ? 'thinking' : 'idle')) : 'idle';
  const mood = activity === 'thinking' || tele.busy
    ? 'thinking'
    : (MOODS.includes(tele.emotion) ? tele.emotion : 'calm');
  const vramPct = tele.vram ? (tele.vram.used / tele.vram.total) * 100 : null;
  const vramText = tele.vram ? `${(tele.vram.used / 1024).toFixed(1)} / ${(tele.vram.total / 1024).toFixed(1)} GB` : 'n/a';
  const activeBackendLabel = live ? (tele.active_model || 'GEMINI') : 'OFFLINE';
  const showSetup = live && (tele.needs_setup || settingsOpen);

  const switchSpeechLang = (nextLang) => {
    setSpeechLang(nextLang);
    if (live) sendCommand({ type: 'lang', lang: nextLang });
  };

  return (
    <main data-mood={mood} className="relative h-screen w-screen overflow-hidden bg-black">
      <div className="absolute inset-0">
        <div className={`h-full w-full transition-all duration-700 ease-out ${live ? 'opacity-100 scale-100' : 'opacity-0 scale-95'}`}>
          <Sphere mood={mood} activity={activity} level={live ? tele.level : 0} />
        </div>
        <div className={`pointer-events-none absolute inset-0 transition-all duration-700 ease-out ${live ? 'opacity-0 scale-110' : 'opacity-100 scale-100'}`}>
          <LoadingSphere label="CONNECTING TO ALLICE ENGINE" />
        </div>
      </div>

      <SetupModal
        open={showSetup}
        initialConfig={tele.config}
        hasGeminiKey={tele.has_gemini_key}
        hasComposioKey={tele.has_composio_key}
        isFirstRun={Boolean(tele.needs_setup)}
        onClose={() => setSettingsOpen(false)}
      />

      {/* Corner tool-HUD widgets — spawn when a tool runs, auto-dismiss after 4s */}
      <ToolHUD tools={tele.tools} />

      <header className="absolute inset-x-0 top-0 flex items-center justify-between p-4">
        <h1 className="text-lg tracking-[0.5em]">ALLICE</h1>
        <span className={`line px-2 py-0.5 text-xs uppercase ${live ? '' : 'blink'}`}>
          {live ? `${t.live} · ${t[activity] || activity}` : t.offline}
        </span>
        <div className="flex items-center gap-2">
          <button
            onClick={() => setSettingsOpen(true)}
            disabled={!live}
            className="line px-2.5 py-0.5 text-xs uppercase tracking-widest disabled:opacity-40"
          >
            SETTINGS
          </button>
          <span className="line px-2.5 py-0.5 text-xs uppercase tracking-widest">
            {activeBackendLabel}
          </span>
        </div>
      </header>

      <aside className="absolute left-4 top-16 w-72 space-y-3">
        <Panel title={t.time}>
          <div className="text-2xl">{now ? now.toLocaleTimeString(t.locale) : '--:--:--'}</div>
          <div className="dim text-xs">{now ? now.toLocaleDateString(t.locale, { dateStyle: 'full' }) : ''}</div>
        </Panel>
        <Panel title={t.system}>
          <Bar label={t.cpu} value={tele.cpu} />
          <Bar label={t.ram} value={tele.ram} />
          <Bar label={t.vram} value={vramPct} text={vramText} />
        </Panel>
      </aside>

      <aside className="absolute right-4 top-16 w-72 space-y-3">
        <Panel title={t.models}>
          {tele.models.map((m) => (
            <div key={m.name} className="flex items-center justify-between py-1 text-sm">
              <span>{m.name}</span>
              <span className="flex items-center gap-2 text-xs uppercase">
                <i className={`fill inline-block h-2 w-2 rounded-full ${m.status === 'working' ? 'blink' : ''} ${m.status === 'unactive' ? 'opacity-25' : ''}`} />
                {t[m.status] || m.status}
              </span>
            </div>
          ))}
        </Panel>
        <Panel title="AI BACKEND">
          <div className="flex items-center justify-between text-xs uppercase">
            <span>ENGINE</span>
            <span className="flex gap-2">
              <Btn
                on={!tele.use_local}
                disabled={!live || tele.gemini_locked}
                onClick={() => sendCommand({ type: 'backend', use_local: false })}
              >
                GEMINI
              </Btn>
              <Btn
                on={tele.use_local}
                disabled={!live || tele.gemini_locked}
                onClick={() => sendCommand({ type: 'backend', use_local: true })}
              >
                OLLAMA
              </Btn>
            </span>
          </div>
          {tele.gemini_locked ? (
            <div className="dim mt-2 text-[10px] uppercase tracking-wider">
              GEMINI LOCKED · USING LOCAL OLLAMA
            </div>
          ) : null}
        </Panel>
        <Panel title="VOICE &amp; TRIGGER">
          <div className="flex items-center justify-between text-xs uppercase">
            <span className="flex gap-1">
              <Btn on={speechLang === 'en'} onClick={() => switchSpeechLang('en')}>EN</Btn>
              <Btn on={speechLang === 'ka'} onClick={() => switchSpeechLang('ka')}>ქარ</Btn>
            </span>
            <Btn disabled={!live} onClick={() => sendCommand({ type: 'trigger' })}>
              TALK
            </Btn>
          </div>
        </Panel>
      </aside>
      <footer className="absolute inset-x-0 bottom-5 mx-auto w-[26rem] xl:w-[36rem] max-w-[calc(100vw-2.5rem)] px-4 text-center pointer-events-none">
        {live && (tele.heard || tele.reply) ? (
          <div className="line inline-block w-full rounded-lg px-4 py-2.5">
            {tele.heard ? <div className="dim mb-1.5 text-xs break-words">› {tele.heard}</div> : null}
            {tele.reply ? (
              <Lyric reply={tele.reply} lines={tele.lines} index={tele.line_i} />
            ) : null}
          </div>
        ) : null}
      </footer>
    </main>
  );
}
