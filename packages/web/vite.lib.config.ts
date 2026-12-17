import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

// Embed library build: `src/embed.ts` as one ESM bundle, React left external
// so the host page owns a single copy of the runtime.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: 'dist-lib',
    emptyOutDir: true,
    lib: {
      entry: 'src/embed.ts',
      name: 'DistillStudioEmbed',
      formats: ['es'],
      fileName: 'embed',
    },
    rollupOptions: {
      external: ['react', 'react-dom', 'react-dom/client'],
    },
  },
});
