'use client';
import { useMemo, useRef } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import * as THREE from 'three';

const COUNT = 7000;
const COLORS = { calm: '#f5f5f5', mad: '#e11d48', cyan: '#22d3ee', amber: '#fbbf24' };
const { damp, lerp } = THREE.MathUtils;

// Where each activity wants the sphere to be. Nothing jumps there: every value glides toward its goal.
const GOALS = {
  idle:      { base: 1.70, amp: 0.015, freq: 1 },
  thinking:  { base: 1.66, amp: 0.020, freq: 2 },
  listening: { base: 1.80, amp: 0.060, freq: 3 },
  speaking:  { base: 1.76, amp: 0.100, freq: 14 },
};
const SPIN = { calm: 0.15, thinking: 0.35, mad: 0.5 };

function Cloud({ mood, activity, level = 0 }) {
  const points = useRef();
  const material = useRef();
  const now = useRef({ base: 1.7, amp: 0.015, freq: 1, phase: 0, spin: 0.15, lv: 0, mix: 0, jit: 0, size: 0.012, scale: 1.7 });
  const positions = useMemo(() => {
    const out = new Float32Array(COUNT * 3);
    const golden = Math.PI * (3 - Math.sqrt(5));      // Fibonacci sphere: even spread of dots
    for (let i = 0; i < COUNT; i++) {
      const y = 1 - (i / (COUNT - 1)) * 2;
      const r = Math.sqrt(1 - y * y);
      out.set([Math.cos(golden * i) * r, y, Math.sin(golden * i) * r], i * 3);
    }
    return out;
  }, []);
  const target = useMemo(() => new THREE.Color(), []);
  const alt = useMemo(() => new THREE.Color(), []);

  useFrame((state, delta) => {
    const dt = Math.min(delta, 0.05);
    const t = state.clock.elapsedTime;
    const s = now.current;
    const goal = GOALS[activity] || GOALS.idle;
    s.base = damp(s.base, goal.base, 3, dt);                          // size glides from one state's size to the next
    s.amp = damp(s.amp, goal.amp, 4, dt);
    s.freq = damp(s.freq, goal.freq, 4, dt);
    s.phase += dt * s.freq;                                           // phase keeps counting, so a speed change has no jump
    s.spin = damp(s.spin, SPIN[mood] ?? 0.15, 2.5, dt);
    s.lv = damp(s.lv, Math.max(0, Math.min(1, level || 0)), 2.2, dt);   // 0..1 loudness eases in; it does not snap
    s.mix = damp(s.mix, level > 0.02 ? 1 : 0, 2, dt);                    // fade between breathing and real loudness
    s.jit = damp(s.jit, mood === 'mad' ? 0.02 : 0, 3, dt);
    s.size = damp(s.size, 0.012 + (activity === 'speaking' ? 0.004 : 0), 4, dt);

    const breathing = s.amp * (0.5 + 0.5 * Math.sin(s.phase));
    const pulse = lerp(breathing, 0.12 * s.lv, s.mix) + s.jit * Math.sin(t * 40);
    const goalScale = s.base * (1 + pulse);
    s.scale = damp(s.scale, goalScale, 3, dt);                        // final size eases even if the level jumps
    points.current.rotation.y += dt * s.spin;
    points.current.rotation.x = Math.sin(t * 0.2) * 0.15;
    points.current.scale.setScalar(s.scale);

    if (mood === 'thinking') target.set(COLORS.cyan).lerp(alt.set(COLORS.amber), 0.5 + 0.5 * Math.sin(t * 1.5));
    else target.set(COLORS[mood]);
    material.current.color.lerp(target, 1 - Math.exp(-dt * 2.5));     // colour glides too
    material.current.size = s.size;
  });

  return (
    <points ref={points}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial ref={material} size={0.012} sizeAttenuation transparent opacity={0.9} depthWrite={false} blending={THREE.AdditiveBlending} />
    </points>
  );
}

export default function Sphere(props) {
  return (
    <Canvas camera={{ position: [0, 0, 5], fov: 45 }} dpr={[1, 2]} gl={{ antialias: true }}>
      <Cloud {...props} />
    </Canvas>
  );
}
