import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev: the UI runs on :5173 and forwards /api to the Python backend on :8000.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': 'http://127.0.0.1:8000' } },
})
