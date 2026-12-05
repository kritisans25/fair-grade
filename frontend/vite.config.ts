import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [react()],
  // Monaco is large by nature; this is a local tool, so one bundle is fine.
  build: { chunkSizeWarningLimit: 5000 },
  server: {
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
})
