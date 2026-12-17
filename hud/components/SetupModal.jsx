'use client';
import { useEffect, useRef, useState } from 'react';
import { getBridgeBase } from '../lib/useTelemetry';

const Field = ({ label, hint, children }) => (
  <div className="mb-2.5">
    <div className="mb-1 flex items-baseline justify-between gap-2 text-[11px] uppercase tracking-wider">
      <span className="shrink-0">{label}</span>
      {hint ? <span className="dim truncate text-[10px] normal-case">{hint}</span> : null}
    </div>
    {children}
  </div>
);

const inputCls = 'w-full border border-white/25 bg-black px-2.5 py-1.5 text-xs text-white focus:border-cyan-400 focus:outline-none';

export default function SetupModal({ open, initialConfig, hasGeminiKey, hasComposioKey, isFirstRun, onClose }) {
  const [cfg, setCfg] = useState(initialConfig || {});
  const [geminiKey, setGeminiKey] = useState('');
  const [composioKey, setComposioKey] = useState('');
  const [options, setOptions] = useState({ mics: [], ollama: { installed: false, running: false, models: [] }, voices: [], wakeword_found: false });
  const [geminiTest, setGeminiTest] = useState(null);
  const [ttsTest, setTtsTest] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const wasOpenRef = useRef(false);

  const base = getBridgeBase();

  const fetchOptions = async () => {
    try {
      const res = await fetch(`${base}/setup/options`, { cache: 'no-store' });
      const data = await res.json();
      setOptions(data);
    } catch { /* ignore */ }
  };

  useEffect(() => {
    if (open && !wasOpenRef.current) {
      if (initialConfig) setCfg(initialConfig);
      setGeminiTest(null);
      setTtsTest(null);
      setSaveError('');
      fetchOptions();
    }
    wasOpenRef.current = open;
  }, [open, initialConfig]);

  useEffect(() => {
    if (!open || isFirstRun) return;
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, isFirstRun, onClose]);

  if (!open) return null;

  const llm = cfg.llm || {};
  const stt = cfg.stt || {};
  const wake = cfg.wakeword || {};
  const tts = cfg.tts || {};
  const hud = cfg.hud || {};

  const patch = (section, key, value) => {
    setCfg((prev) => ({
      ...prev,
      [section]: { ...(prev[section] || {}), [key]: value },
    }));
  };

  const testGemini = async () => {
    setGeminiTest({ ok: null, message: 'Testing...' });
    try {
      const res = await fetch(`${base}/setup/test-gemini`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ api_key: geminiKey, model: llm.gemini_model || 'gemini-3.5-flash-lite' }),
      });
      setGeminiTest(await res.json());
    } catch (e) {
      setGeminiTest({ ok: false, message: String(e) });
    }
  };

  const testVoice = async () => {
    setTtsTest({ ok: null, message: 'Speaking sample...' });
    try {
      const res = await fetch(`${base}/setup/test-tts`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ voice: tts.voice || 'en-US-JennyNeural' }),
      });
      setTtsTest(await res.json());
    } catch (e) {
      setTtsTest({ ok: false, message: String(e) });
    }
  };

  const handleSave = async () => {
    setSaving(true);
    setSaveError('');
    try {
      const res = await fetch(`${base}/setup/save`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          config: cfg,
          gemini_api_key: geminiKey || null,
          composio_api_key: composioKey || null,
        }),
      });
      const data = await res.json();
      if (!data.ok) throw new Error(data.message || 'Failed to save');
      setGeminiKey('');
      setComposioKey('');
      onClose();
    } catch (e) {
      setSaveError(String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={isFirstRun ? 'Allice First-Run Setup' : 'Allice Settings'}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
    >
      <div className="line flex max-h-[90vh] w-full max-w-2xl flex-col bg-black text-xs">
        <div className="flex items-center justify-between border-b border-white/15 px-5 py-3.5">
          <div>
            <h2 className="text-sm uppercase tracking-[0.3em]">
              {isFirstRun ? 'ALLICE FIRST-RUN SETUP' : 'ALLICE SETTINGS'}
            </h2>
            <p className="dim mt-0.5 text-[11px]">
              Choose Gemini (cloud) or Ollama (local). You can switch anytime.
            </p>
          </div>
          {!isFirstRun ? (
            <button onClick={onClose} className="line px-2.5 py-1 text-[11px] uppercase">
              CLOSE
            </button>
          ) : null}
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4">
          {/* 1. LLM Provider */}
          <section className="mb-4 border-b border-white/10 pb-3.5">
            <div className="dim mb-2 text-[11px] uppercase tracking-[0.25em]">1. LLM Provider</div>
            <div className="mb-3 flex gap-2">
              <button
                onClick={() => patch('llm', 'provider', 'gemini')}
                className={`line px-3 py-1.5 uppercase tracking-widest ${(llm.provider || 'gemini') === 'gemini' ? 'fill !text-black' : ''}`}
              >
                Gemini API (Cloud)
              </button>
              <button
                onClick={() => patch('llm', 'provider', 'ollama')}
                className={`line px-3 py-1.5 uppercase tracking-widest ${llm.provider === 'ollama' ? 'fill !text-black' : ''}`}
              >
                Ollama (Local)
              </button>
            </div>

            {(llm.provider || 'gemini') === 'gemini' ? (
              <div className="grid grid-cols-1 gap-x-3 sm:grid-cols-2">
                <Field label="Gemini API Key" hint={hasGeminiKey ? 'Saved in .env' : 'aistudio.google.com'}>
                  <input
                    type="password"
                    className={inputCls}
                    value={geminiKey}
                    onChange={(e) => setGeminiKey(e.target.value)}
                    placeholder={hasGeminiKey ? '•••••••••••• (saved)' : 'AIza...'}
                  />
                </Field>
                <Field label="Gemini Model">
                  <div className="flex gap-2">
                    <input
                      type="text"
                      className={inputCls}
                      value={llm.gemini_model || 'gemini-3.5-flash-lite'}
                      onChange={(e) => patch('llm', 'gemini_model', e.target.value)}
                    />
                    <button onClick={testGemini} className="line shrink-0 px-2.5 py-1.5 uppercase tracking-wider">
                      Test
                    </button>
                  </div>
                  {geminiTest ? (
                    <div className={`mt-1 text-[11px] ${geminiTest.ok ? 'text-emerald-400' : geminiTest.ok === false ? 'text-rose-400' : 'dim'}`}>
                      {geminiTest.message}
                    </div>
                  ) : null}
                </Field>
              </div>
            ) : (
              <div className="mb-2.5 space-y-2 border border-white/15 p-3">
                <div className="flex items-center justify-between">
                  <span>
                    Ollama status:{' '}
                    <strong className={options.ollama?.running ? 'text-emerald-400' : 'text-amber-400'}>
                      {options.ollama?.running ? 'Running' : options.ollama?.installed ? 'Installed (not running)' : 'Not detected'}
                    </strong>
                  </span>
                  <button onClick={fetchOptions} className="line px-2 py-0.5 text-[10px] uppercase">
                    Refresh
                  </button>
                </div>
                {options.ollama?.models?.length ? (
                  <Field label="Pulled Local Model">
                    <select
                      className={inputCls}
                      value={llm.ollama_model || options.ollama.models[0]}
                      onChange={(e) => patch('llm', 'ollama_model', e.target.value)}
                    >
                      {options.ollama.models.map((m) => (
                        <option key={m} value={m}>{m}</option>
                      ))}
                    </select>
                  </Field>
                ) : (
                  <div className="dim space-y-1 text-[11px]">
                    <div>1. Install Ollama from <span className="text-white">ollama.com</span> and start it.</div>
                    <div>2. Pull a model: <code className="text-white">ollama pull {llm.ollama_model || 'llama3.2'}</code></div>
                    <Field label="Model Name">
                      <input
                        type="text"
                        className={inputCls}
                        value={llm.ollama_model || 'llama3.2'}
                        onChange={(e) => patch('llm', 'ollama_model', e.target.value)}
                      />
                    </Field>
                  </div>
                )}
              </div>
            )}

            <Field label="Composio Key (Optional)" hint={hasComposioKey ? 'Saved in .env' : 'Gmail / app MCP tools'}>
              <input
                type="password"
                className={inputCls}
                value={composioKey}
                onChange={(e) => setComposioKey(e.target.value)}
                placeholder={hasComposioKey ? '•••••••••••• (saved)' : 'ak_... or ck_... (optional)'}
              />
            </Field>
          </section>

          {/* 2. STT & Trigger */}
          <section className="mb-4 border-b border-white/10 pb-3.5">
            <div className="dim mb-2 text-[11px] uppercase tracking-[0.25em]">
              2. Speech-to-Text &amp; Trigger
            </div>
            <div className="grid grid-cols-1 gap-x-3 sm:grid-cols-2">
              <Field label="Whisper Model" hint="Auto-downloads">
                <select
                  className={inputCls}
                  value={stt.model_size || 'base.en'}
                  onChange={(e) => patch('stt', 'model_size', e.target.value)}
                >
                  <option value="tiny.en">tiny.en (fastest)</option>
                  <option value="base.en">base.en (recommended)</option>
                  <option value="small.en">small.en (most accurate)</option>
                </select>
              </Field>
              <Field label="Compute Device">
                <select
                  className={inputCls}
                  value={`${stt.device || 'cpu'}:${stt.compute_type || 'int8'}`}
                  onChange={(e) => {
                    const [dev, ct] = e.target.value.split(':');
                    setCfg((prev) => ({ ...prev, stt: { ...(prev.stt || {}), device: dev, compute_type: ct } }));
                  }}
                >
                  <option value="cpu:int8">CPU (int8 — default)</option>
                  <option value="cuda:float16">CUDA GPU (float16)</option>
                </select>
              </Field>
            </div>

            <Field label="Microphone Input">
              <select
                className={inputCls}
                value={stt.mic_device ?? ''}
                onChange={(e) => patch('stt', 'mic_device', e.target.value === '' ? null : Number(e.target.value))}
              >
                <option value="">System Default Microphone</option>
                {(options.mics || []).map((m) => (
                  <option key={m.index} value={m.index}>
                    [{m.index}] {m.name}{m.is_default ? ' (Default)' : ''}
                  </option>
                ))}
              </select>
            </Field>

            <div className="grid grid-cols-1 gap-x-3 sm:grid-cols-2">
              <Field
                label="Activation Mode"
                hint={options.wakeword_found ? 'Wake word ready' : 'Hotkey / HUD fallback'}
              >
                <select
                  className={inputCls}
                  value={wake.mode || 'auto'}
                  onChange={(e) => patch('wakeword', 'mode', e.target.value)}
                >
                  <option value="auto">Auto (Wake word or Hotkey/HUD)</option>
                  <option value="wakeword">Custom Wake Word</option>
                  <option value="hotkey">Push-to-Talk Hotkey / HUD</option>
                </select>
              </Field>
              <Field label="Push-to-Talk Hotkey">
                <input
                  type="text"
                  className={inputCls}
                  value={wake.hotkey || 'f8'}
                  onChange={(e) => patch('wakeword', 'hotkey', e.target.value)}
                />
              </Field>
            </div>
          </section>

          {/* 3. TTS & 4. Ports */}
          <section className="grid grid-cols-1 gap-x-4 sm:grid-cols-2">
            <div>
              <div className="dim mb-2 text-[11px] uppercase tracking-[0.25em]">3. Text-to-Speech</div>
              <Field label="edge-tts Voice">
                <div className="flex gap-2">
                  <select
                    className={inputCls}
                    value={tts.voice || 'en-US-JennyNeural'}
                    onChange={(e) => patch('tts', 'voice', e.target.value)}
                  >
                    {(options.voices || []).map((v) => (
                      <option key={v.id} value={v.id}>{v.label}</option>
                    ))}
                  </select>
                  <button onClick={testVoice} className="line shrink-0 px-2.5 py-1.5 uppercase tracking-wider">
                    Test
                  </button>
                </div>
                {ttsTest ? (
                  <div className={`mt-1 text-[11px] ${ttsTest.ok ? 'text-emerald-400' : ttsTest.ok === false ? 'text-rose-400' : 'dim'}`}>
                    {ttsTest.message}
                  </div>
                ) : null}
              </Field>
            </div>

            <div>
              <div className="dim mb-2 text-[11px] uppercase tracking-[0.25em]">4. Ports &amp; HUD</div>
              <div className="grid grid-cols-2 gap-2">
                <Field label="Bridge Port">
                  <input
                    type="number"
                    className={inputCls}
                    value={hud.bridge_port || 8765}
                    onChange={(e) => patch('hud', 'bridge_port', Number(e.target.value) || 8765)}
                  />
                </Field>
                <Field label="HUD Port">
                  <input
                    type="number"
                    className={inputCls}
                    value={hud.hud_port || 3000}
                    onChange={(e) => patch('hud', 'hud_port', Number(e.target.value) || 3000)}
                  />
                </Field>
              </div>
            </div>
          </section>

          <label className="mt-1 flex cursor-pointer items-center gap-2 text-[11px]">
            <input
              type="checkbox"
              checked={hud.fullscreen_second_monitor !== false}
              onChange={(e) => patch('hud', 'fullscreen_second_monitor', e.target.checked)}
            />
            <span>Open fullscreen HUD on second monitor automatically (uncheck for single-screen setups)</span>
          </label>
        </div>

        <div className="flex items-center justify-between border-t border-white/15 px-5 py-3">
          <div className="text-[11px] text-rose-400">{saveError}</div>
          <div className="flex gap-2">
            {!isFirstRun ? (
              <button onClick={onClose} className="line px-4 py-1.5 uppercase tracking-widest">
                Cancel
              </button>
            ) : null}
            <button
              onClick={handleSave}
              disabled={saving}
              className="fill px-5 py-1.5 text-xs font-bold uppercase tracking-widest !text-black disabled:opacity-50"
            >
              {saving ? 'Saving...' : isFirstRun ? 'Save & Start Allice' : 'Save Settings'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
