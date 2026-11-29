import type { IconProps } from './icons/props.ts'
import { GLYPH_QUAN } from './brandGlyphs.ts'

/** Native viewBox of the 权聚 mark (square). */
export const QUANJU_LOGO_VIEWBOX = { width: 24, height: 24 }

/**
 * Render the 权聚 mark: a bold red official seal carrying the white 权
 * character, centered and large so it stays legible at small sizes.
 * @param props.size - width in px (default 24; the mark is square).
 * @param props.className - extra class for layout placement.
 * @returns the mark svg (aria-hidden; pair with the wordmark for accessibility).
 */
export function QuanJuLogo({ size = 24, className }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      className={className}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
    >
      {/* 印章主体：圆角方章 */}
      <rect x="2" y="2" width="20" height="20" rx="4.5" fill="#B03A2E" />
      {/* 章内细边框，仿真实印章 */}
      <rect
        x="3.4"
        y="3.4"
        width="17.2"
        height="17.2"
        rx="3.2"
        fill="none"
        stroke="#FFFFFF"
        strokeOpacity="0.55"
        strokeWidth="0.5"
      />
      {/* 白色『权』字，居中放大 */}
      <g fill="#FFFFFF" transform="translate(4.45 2.42) scale(0.8)">
        <path d={GLYPH_QUAN} />
      </g>
    </svg>
  )
}
