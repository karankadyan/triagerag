import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'MedRAG Admin — Doctor Portal',
  description: 'Medical RAG platform admin dashboard for doctors. Manage your knowledge base, review flagged answers, and monitor AI performance.',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
