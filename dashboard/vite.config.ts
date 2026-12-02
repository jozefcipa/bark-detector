import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { VitePWA } from 'vite-plugin-pwa'

// In dev, /api goes to the mock server (npm run mock, :8090) or a real Pi via API_URL=http://bark-detector:8080
export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: 'autoUpdate',
      includeAssets: ['icon.svg', 'apple-touch-icon.png'],
      manifest: {
        name: 'Bark Detector',
        short_name: 'Barks',
        description: 'When the dog barked, for how long, and relay controls',
        lang: 'en',
        start_url: '/',
        display: 'standalone',
        background_color: '#eef1f5',
        theme_color: '#1b2535',
        icons: [
          { src: 'pwa-192.png', sizes: '192x192', type: 'image/png' },
          { src: 'pwa-512.png', sizes: '512x512', type: 'image/png' },
          { src: 'pwa-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
        ],
      },
      workbox: {
        // App shell works offline; live data always comes from the network
        navigateFallbackDenylist: [/^\/api\//],
      },
    }),
  ],
  server: {
    proxy: {
      '/api': process.env.API_URL ?? 'http://localhost:8090',
    },
  },
})
