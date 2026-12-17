import './globals.css';

export const metadata = { title: 'ALLICE HUD' };

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
