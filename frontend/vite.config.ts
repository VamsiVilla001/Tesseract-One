import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// Built into the Frappe app's public folder and served under /assets/tesseract_central/frontend/
export default defineConfig({
  plugins: [vue()],
  base: '/assets/tesseract_central/frontend/',
  build: { manifest: true, outDir: '../apps/tesseract_central/tesseract_central/public/frontend', emptyOutDir: true },
  server: { port: 5173, proxy: { '/api': 'http://localhost:8000' } },
  test: { environment: 'jsdom' },
})
