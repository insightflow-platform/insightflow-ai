import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// Dev proxy: /api/* -> FastAPI (default http://127.0.0.1:8000, override with VITE_PROXY_TARGET in .env.local);
// the /api prefix is stripped.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', 'VITE_')
  return {
    plugins: [react()],
    build: {
      rollupOptions: {
        output: {
          manualChunks(id: string) {
            if (!id.includes('node_modules')) return undefined
            if (id.includes('recharts') || id.includes('d3-') || id.includes('victory-vendor')) return 'charts'
            if (id.includes('@xyflow') || id.includes('d3-zoom') || id.includes('d3-drag') || id.includes('d3-selection')) return 'flow'
            if (id.includes('framer-motion') || id.includes('motion-')) return 'motion'
            if (id.includes('@radix-ui')) return 'radix'
            if (id.includes('react-dom') || id.includes('react-router') || id.includes('/react/') || id.includes('scheduler')) return 'react'
            return undefined
          },
        },
      },
    },
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
          rewrite: (path: string) => path.replace(/^\/api/, ''),
        },
      },
    },
  }
})
