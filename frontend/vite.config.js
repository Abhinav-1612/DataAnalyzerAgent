import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'

const proxy = {
  '/api': {
    target: process.env.INSIGHTFORGE_DEV_API_TARGET || 'http://localhost:8000',
  },
}
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { host: 'localhost', proxy },
  preview: { proxy },
})
