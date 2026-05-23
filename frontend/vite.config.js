import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
  ],
  server: {
    port: 5173,
    proxy: {
      '/api':          'http://localhost:8000',
      '/demo':         'http://localhost:8000',
      '/investigate':  'http://localhost:8000',
      '/investigation':'http://localhost:8000',
      '/scenarios':    'http://localhost:8000',
      '/ws': {
        target: 'ws://localhost:8000',
        ws: true,
      },
    },
  },
})
