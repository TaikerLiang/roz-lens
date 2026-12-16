import react from '@vitejs/plugin-react'
export default { plugins: [react()], build: { chunkSizeWarningLimit: 5000, assetsInlineLimit: 0, modulePreload: { polyfill: false } } }
