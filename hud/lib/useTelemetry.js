'use client';
import { useEffect, useState } from 'react';

export function getBridgeBase() {
  if (typeof window !== 'undefined') {
    const param = new URLSearchParams(window.location.search).get('bridge');
    if (param) return param.replace(/\/+$/, '').replace(/\/state$/, '');
  }
  const envUrl = process.env.NEXT_PUBLIC_ALLICE_BRIDGE || 'http://127.0.0.1:8765/state';
  return envUrl.replace(/\/state$/, '');
}

const NAMES = ['Allice'];
const EMPTY = {
  source: 'offline', cpu: null, ram: null, vram: null, emotion: null, busy: false, ts: 0,
  activity: 'idle', level: 0, heard: '', reply: '', line: '', line_i: 0, lines: [], lang: 'en', voice: 'off', mic: false, think: null,
  active_model: 'GEMINI', use_local: false, gemini_locked: false,
  needs_setup: false, wakeword_available: false, config: null, has_gemini_key: false, has_composio_key: false,
  tools: {},
  models: NAMES.map((name) => ({ name, status: 'unactive' })),
};

export async function sendCommand(cmd) {
  try {
    await fetch(`${getBridgeBase()}/command`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Allice-HUD': '1' },
      body: JSON.stringify(cmd),
    });
  } catch { /* HUD shows offline when main.py is not running */ }
}

export function useTelemetry() {
  const [data, setData] = useState(EMPTY);
  useEffect(() => {
    let alive = true;
    let timer;
    const base = getBridgeBase();
    const stateUrl = `${base}/state`;

    const tick = async () => {
      let delay = 250;
      try {
        const res = await fetch(stateUrl, { cache: 'no-store' });
        const body = await res.json();
        if (alive) {
          setData((prev) => ({
            ...EMPTY,
            ...body,
            cpu: body.cpu > 0 ? body.cpu : (prev.source === 'live' ? prev.cpu : null),
            source: 'live',
          }));
        }
        if (body.activity === 'listening' || body.activity === 'speaking' || body.activity === 'thinking') {
          delay = 80;
        }
      } catch {
        if (alive) setData(EMPTY);
        delay = 500;
      }
      if (alive) timer = setTimeout(tick, delay);
    };
    tick();
    const onClose = () => {
      try {
        navigator.sendBeacon(`${base}/command`, JSON.stringify({ type: 'shutdown' }));
      } catch { /* ignore */ }
    };
    window.addEventListener('pagehide', onClose);
    window.addEventListener('beforeunload', onClose);
    return () => {
      alive = false;
      clearTimeout(timer);
      window.removeEventListener('pagehide', onClose);
      window.removeEventListener('beforeunload', onClose);
    };
  }, []);
  return data;
}
