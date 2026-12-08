import { fileURLToPath, URL } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const proxy = {
    '/api': {
      // Central Manager by default; set USM_API_TARGET=http://127.0.0.1:7420 to use one local agent
      target: env.USM_API_TARGET || 'http://127.0.0.1:7400',
      ws: true,
      changeOrigin: true,
    },
  }

  return {
    plugins: [react(), tailwindcss()],
    resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
    server: { port: 5156, strictPort: true, proxy },
    preview: { port: 5156, strictPort: true, proxy },
  }
})
