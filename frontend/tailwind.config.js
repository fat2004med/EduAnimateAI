/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        brand: { 50: '#eef4ff', 100: '#dbe6ff', 200: '#bfd3ff', 300: '#93b4fd', 400: '#608bfa', 500: '#3b66f5', 600: '#2549ea', 700: '#1d38d0', 800: '#1e31a8', 900: '#1e2f84' },
      },
      fontFamily: { sans: ['"Segoe UI"', 'Inter', 'system-ui', 'sans-serif'] },
    },
  },
  plugins: [],
}
