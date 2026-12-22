import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

// /api 요청은 Django로 넘긴다. 주소는 frontend/.env 의 VITE_PROXY_TARGET으로 바꿀 수 있다 (기본 8000번).
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd())
  return {
    plugins: [vue()],
    server: {
      port: 5173,
      proxy: { '/api': env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000' },
    },
  }
})
