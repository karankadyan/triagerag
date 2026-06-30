import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Vite — Library Mode
 * Compiles the embeddable chat widget to a single self-contained JS bundle.
 *
 * Usage on any web page:
 *   <script src="http://localhost:5173/medical-chat.js"></script>
 *   <medical-chat doctor-id="..." api-base="http://localhost:8000"></medical-chat>
 */
export default defineConfig({
  plugins: [react()],
  build: {
    lib: {
      entry: 'src/main.tsx',
      name: 'MedicalChat',
      fileName: 'medical-chat',
      formats: ['iife'],  // self-executing bundle — no module system needed
    },
    rollupOptions: {
      // Don't externalize React — bundle everything into one file
      output: {
        inlineDynamicImports: true,
      },
    },
    cssCodeSplit: false,
  },
});
