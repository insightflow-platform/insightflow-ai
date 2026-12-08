export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden>
      <defs>
        <linearGradient id="if-mark" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#5352ED" />
          <stop offset="1" stopColor="#3FB8F5" />
        </linearGradient>
        <linearGradient id="if-shine" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fff" stopOpacity=".35" />
          <stop offset=".5" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#if-mark)" />
      <rect width="32" height="32" rx="9" fill="url(#if-shine)" />
      <circle cx="9" cy="20.5" r="2.2" fill="#fff" fillOpacity=".75" />
      <circle cx="16" cy="13.5" r="2.2" fill="#fff" fillOpacity=".85" />
      <circle cx="23" cy="9" r="2.6" fill="#fff" />
      <path d="M9 20.5 16 13.5 23 9" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeOpacity=".9" />
    </svg>
  )
}

export function Logo() {
  return (
    <div className="flex items-center gap-2.5">
      <LogoMark />
      <span dir="ltr" className="text-[17px] font-semibold tracking-[-0.02em] text-fg">
        InsightFlow <span className="font-medium text-muted">AI</span>
      </span>
    </div>
  )
}
