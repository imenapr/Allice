// Static export: `npm run build` writes the app to hud/out, which Tauri can load as its frontend.
/** @type {import('next').NextConfig} */
export default { output: 'export', images: { unoptimized: true }, reactStrictMode: true };
