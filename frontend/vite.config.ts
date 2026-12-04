import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The Python app (python -m app) serves the built front end and the API on one port.
// `npm run dev` proxies the API and the live WebSocket to it.
const apiTarget = process.env.TWIN_API_TARGET || 'http://127.0.0.1:8090'

export default defineConfig({
  plugins: [react()],
  css: { postcss: './postcss.config.cjs' },
  server: {
    proxy: {
      '/api': { target: apiTarget, changeOrigin: true },
      '/ws': { target: apiTarget.replace(/^http/, 'ws'), ws: true },
    },
  },
  build: { outDir: 'dist', chunkSizeWarningLimit: 1200 },
})
