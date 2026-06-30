import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'MedChat — Ask Your Doctor\'s AI',
  description: 'Get evidence-based answers from your doctor\'s knowledge base, available 24/7.',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
