/** @type {import('tailwindcss').Config} */

// Every colour is a CSS variable (RGB channels, see src/index.css) so light and dark mode flip at runtime
// and Tailwind's /alpha modifiers keep working.
const v = (name) => `rgb(var(--${name}) / <alpha-value>)`

// Legacy palette classes used across the v1/v2 pages (text-slate-400, text-emerald-400, bg-rose-500 ...)
// resolve to theme-aware tones instead of fixed dark-mode hexes.
// shade <= 200 -> "hi" (strongest contrast), 300-400 -> "txt", >= 500 -> "base" (fills, dots).
const hue = (name) => {
  const out = {}
  for (const s of [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950]) {
    out[s] = v(`${name}-${s <= 200 ? 'hi' : s <= 400 ? 'txt' : 'base'}`)
  }
  return out
}
const slate = {}
for (const s of [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950]) slate[s] = v(`slate-${s}`)

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['"Geist Variable"', '"IBM Plex Sans Arabic"', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'Tahoma', 'sans-serif'],
        display: ['"Geist Variable"', '"IBM Plex Sans Arabic"', 'ui-sans-serif', 'system-ui', 'sans-serif'],
        mono: ['"Geist Mono Variable"', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      colors: {
        bg: v('bg'),
        side: v('side'),
        card: v('card'),
        surface: v('surface'),
        line: v('line'),
        primary: v('primary'),
        'on-primary': v('on-primary'),
        cyan: { DEFAULT: v('cyan'), ...hue('cyan') },
        purple: { DEFAULT: v('purple'), ...hue('purple') },
        ok: v('ok'),
        warn: v('warn'),
        crit: v('crit'),
        fg: v('fg'),
        muted: v('muted'),
        white: v('white'),
        slate,
        gray: slate,
        blue: hue('blue'),
        indigo: hue('blue'),
        sky: hue('cyan'),
        violet: hue('purple'),
        emerald: hue('green'),
        green: hue('green'),
        rose: hue('red'),
        red: hue('red'),
        amber: hue('amber'),
        orange: hue('amber'),
        yellow: hue('amber'),
        ink: { 950: v('bg'), 900: v('side'), 800: v('card') },
        brand: { blue: v('primary'), purple: v('purple'), cyan: v('cyan') },
      },
      boxShadow: {
        card: 'var(--shadow-card)',
        glow: '0 0 0 1px rgb(var(--primary) / 0.35), 0 10px 40px -10px rgb(var(--primary) / 0.45)',
        float: 'var(--shadow-float)',
      },
      keyframes: {
        shimmer: { '100%': { transform: 'translateX(100%)' } },
        fadeUp: { from: { opacity: '0', transform: 'translateY(6px)' }, to: { opacity: '1', transform: 'none' } },
        pulseDot: { '0%,100%': { opacity: '1' }, '50%': { opacity: '.45' } },
      },
      animation: { fadeUp: 'fadeUp .3s cubic-bezier(.16,1,.3,1) both', pulseDot: 'pulseDot 1.8s ease-in-out infinite' },
    },
  },
  plugins: [],
}
