import type { CSSProperties } from 'react'

/** CSS custom properties for a style attribute: vars({ v: 0.4 }) -> { '--v': 0.4 } */
export const vars = (values: Record<string, string | number | undefined>) =>
  Object.fromEntries(Object.entries(values).map(([k, v]) => [`--${k}`, v])) as CSSProperties
