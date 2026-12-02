/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./app.html",
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        brand: {
          50: '#ffffff',
          100: '#f6f6f6',
          200: '#e5e5e5',
          300: '#cccccc',
          400: '#a3a3a3',
          500: '#737373',
          600: '#4a4949',
          700: '#262626',
          800: '#161616',
          900: '#0d0d0d',
          950: '#000000',
        },
        quest: {
          bg: '#000000',
          surface: '#0A0A0A',
          card: '#0D0D0D',
          elevated: '#141414',
          border: '#1F1F1F',
          borderStrong: '#333333',
          accent: '#FFFFFF',
          silver: '#E5E5E5',
          cream: '#F6F6F6',
          muted: '#737373',
          subtle: '#A3A3A3',
        },
      },
      fontFamily: {
        serif: ['Playfair Display', 'Georgia', 'serif'],
        sans: ['Plus Jakarta Sans', 'system-ui', '-apple-system', 'sans-serif'],
        display: ['Overpass', 'Plus Jakarta Sans', 'sans-serif'],
        mono: ['Overpass Mono', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      transitionTimingFunction: {
        silk: 'cubic-bezier(0.22, 1, 0.36, 1)',
        'cred-spring': 'cubic-bezier(0.47, 1.64, 0.41, 0.8)',
        pioneer: 'cubic-bezier(0.22, 1, 0.36, 1)',
        'pioneer-soft': 'cubic-bezier(0.25, 1, 0.5, 1)',
      },
      keyframes: {
        pioneerFade: {
          '0%': { opacity: '0', transform: 'scale(0.992)' },
          '100%': { opacity: '1', transform: 'scale(1)' },
        },
        pioneerSlideUp: {
          '0%': { opacity: '0', transform: 'translate3d(0, 14px, 0)' },
          '100%': { opacity: '1', transform: 'translate3d(0, 0, 0)' },
        },
        shimmer: {
          '0%': { transform: 'translateX(-100%)' },
          '100%': { transform: 'translateX(200%)' },
        },
      },
      animation: {
        'pioneer-fade': 'pioneerFade 0.35s cubic-bezier(0.22, 1, 0.36, 1) both',
        'pioneer-slide-up': 'pioneerSlideUp 0.45s cubic-bezier(0.22, 1, 0.36, 1) both',
        shimmer: 'shimmer 2.2s infinite linear',
      },
      boxShadow: {
        'cred-glass': '0 24px 60px -16px rgba(0, 0, 0, 0.85), inset 0 1px 0 rgba(255, 255, 255, 0.06)',
        'card-pioneer': '0 12px 36px -12px rgba(0, 0, 0, 0.85), inset 0 1px 0 rgba(255, 255, 255, 0.04)',
        'card-pioneer-hover': '0 20px 48px -14px rgba(0, 0, 0, 0.92), inset 0 1px 0 rgba(255, 255, 255, 0.08)',
      },
    },
  },
  plugins: [],
}
