import { useSkin } from '../lib/skin'
import { useTheme } from '../lib/theme'

/**
 * 全局皮肤氛围背景层（固定定位在 z-0，独立于内容流之外）。
 * 支持 built-in 极光/晚霞/星云/点阵 以及 IndexedDB 持久化本地壁纸 + 自适应护眼遮罩。
 */
export function SkinBackdrop() {
  const { skin, wallpaperUrl } = useSkin()
  const { resolved } = useTheme()

  const activeType =
    skin.backdropType === 'wallpaper' && !wallpaperUrl ? 'none' : skin.backdropType

  if (activeType === 'none') {
    return null
  }

  const isDark = resolved === 'dark'
  const blurPx = skin.wallpaperBlurPx
  const dimAlpha = Math.min(0.85, Math.max(0, skin.wallpaperDim / 100))

  // 护眼遮罩：白天温和米白纱，暗夜深邃墨黑纱
  const scrimColor = isDark
    ? `rgba(9, 10, 14, ${Math.min(0.88, dimAlpha + 0.14).toFixed(2)})`
    : `rgba(248, 250, 252, ${Math.min(0.88, dimAlpha + 0.08).toFixed(2)})`

  return (
    <div
      aria-hidden="true"
      className="pointer-events-none fixed inset-0 z-0 overflow-hidden select-none"
    >
      {activeType === 'wallpaper' && wallpaperUrl && (
        <div
          className="absolute -inset-6 bg-cover bg-center bg-no-repeat transition-[filter] duration-300"
          style={{
            backgroundImage: `url("${wallpaperUrl}")`,
            filter: blurPx > 0 ? `blur(${blurPx}px)` : undefined,
            transform: blurPx > 0 ? 'scale(1.06)' : undefined,
          }}
        />
      )}

      {activeType === 'aurora' && (
        <div
          className="absolute -inset-6 transition-[filter] duration-300"
          style={{
            filter: blurPx > 0 ? `blur(${Math.max(24, blurPx * 1.5)}px)` : 'blur(24px)',
            background: isDark
              ? 'radial-gradient(60% 50% at 15% 15%, rgba(6, 182, 212, 0.24) 0%, transparent 70%), radial-gradient(55% 45% at 85% 20%, rgba(56, 189, 248, 0.18) 0%, transparent 72%), radial-gradient(60% 50% at 55% 88%, rgba(16, 185, 129, 0.14) 0%, transparent 72%)'
              : 'radial-gradient(60% 50% at 15% 15%, rgba(56, 189, 248, 0.26) 0%, transparent 70%), radial-gradient(55% 45% at 85% 20%, rgba(125, 211, 252, 0.22) 0%, transparent 72%), radial-gradient(60% 50% at 55% 88%, rgba(52, 211, 153, 0.18) 0%, transparent 72%)',
          }}
        />
      )}

      {activeType === 'sunset' && (
        <div
          className="absolute -inset-6 transition-[filter] duration-300"
          style={{
            filter: blurPx > 0 ? `blur(${Math.max(24, blurPx * 1.5)}px)` : 'blur(24px)',
            background: isDark
              ? 'radial-gradient(58% 48% at 18% 14%, rgba(244, 63, 94, 0.22) 0%, transparent 72%), radial-gradient(52% 46% at 86% 24%, rgba(168, 85, 247, 0.20) 0%, transparent 74%), radial-gradient(60% 50% at 45% 88%, rgba(251, 146, 60, 0.14) 0%, transparent 74%)'
              : 'radial-gradient(58% 48% at 18% 14%, rgba(251, 113, 133, 0.24) 0%, transparent 72%), radial-gradient(52% 46% at 86% 24%, rgba(192, 132, 252, 0.22) 0%, transparent 74%), radial-gradient(60% 50% at 45% 88%, rgba(253, 186, 116, 0.20) 0%, transparent 74%)',
          }}
        />
      )}

      {activeType === 'mesh_indigo' && (
        <div
          className="absolute -inset-6 transition-[filter] duration-300"
          style={{
            filter: blurPx > 0 ? `blur(${Math.max(24, blurPx * 1.5)}px)` : 'blur(24px)',
            background: isDark
              ? 'radial-gradient(55% 48% at 20% 18%, rgba(99, 102, 241, 0.22) 0%, transparent 70%), radial-gradient(48% 45% at 82% 16%, rgba(245, 158, 11, 0.15) 0%, transparent 72%), radial-gradient(58% 52% at 50% 88%, rgba(139, 92, 246, 0.18) 0%, transparent 74%)'
              : 'radial-gradient(55% 48% at 20% 18%, rgba(129, 140, 248, 0.22) 0%, transparent 70%), radial-gradient(48% 45% at 82% 16%, rgba(251, 191, 36, 0.20) 0%, transparent 72%), radial-gradient(58% 52% at 50% 88%, rgba(167, 139, 250, 0.18) 0%, transparent 74%)',
          }}
        />
      )}

      {activeType === 'grid' && (
        <div
          className="absolute inset-0"
          style={{
            backgroundImage: isDark
              ? 'radial-gradient(rgba(255, 255, 255, 0.12) 1px, transparent 1px)'
              : 'radial-gradient(rgba(15, 23, 42, 0.10) 1px, transparent 1px)',
            backgroundSize: '22px 22px',
            filter: blurPx > 4 ? `blur(${Math.min(4, Math.floor(blurPx / 6))}px)` : undefined,
          }}
        />
      )}

      {/* 自适应护眼遮罩层 */}
      <div
        className="absolute inset-0 transition-colors duration-300"
        style={{ backgroundColor: scrimColor }}
      />
    </div>
  )
}
