import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

export type BorderStyleMode = 'subtle' | 'crisp' | 'glow'
export type BackdropType = 'none' | 'aurora' | 'sunset' | 'mesh_indigo' | 'grid' | 'wallpaper'

export interface SkinConfig {
  presetId: string
  accentHex: string
  radiusPx: number
  borderStyle: BorderStyleMode
  surfaceOpacity: number
  cardBlurPx: number
  backdropType: BackdropType
  wallpaperBlurPx: number
  wallpaperDim: number
}

export interface SkinPreset {
  id: string
  name: string
  tagline: string
  previewSwatch: [string, string]
  config: Omit<SkinConfig, 'presetId'>
}

export const SKIN_STORAGE_KEY = 'gm_skin_config'
const WALLPAPER_DB_NAME = 'gm_skin_assets'
const WALLPAPER_STORE_NAME = 'wallpapers'
const WALLPAPER_RECORD_KEY = 'active_wallpaper'

export const DEFAULT_SKIN_CONFIG: SkinConfig = {
  presetId: 'default',
  accentHex: '#2563eb',
  radiusPx: 8,
  borderStyle: 'subtle',
  surfaceOpacity: 100,
  cardBlurPx: 14,
  backdropType: 'none',
  wallpaperBlurPx: 10,
  wallpaperDim: 22,
}

export const ACCENT_SWATCHES: readonly { hex: string; label: string }[] = [
  { hex: '#2563eb', label: '苍穹蓝' },
  { hex: '#06b6d4', label: '以太青' },
  { hex: '#7c3aed', label: '星渊紫' },
  { hex: '#e11d48', label: '绯樱红' },
  { hex: '#ec4899', label: '蔷薇粉' },
  { hex: '#d97706', label: '天垣金' },
  { hex: '#059669', label: '森屿绿' },
  { hex: '#0d9488', label: '青瓷碧' },
  { hex: '#4f46e5', label: '暮夜靛' },
  { hex: '#52525b', label: '钛金灰' },
]

export const SKIN_PRESETS: readonly SkinPreset[] = [
  {
    id: 'default',
    name: '经典纯净',
    tagline: '高可读实底与原生 HeroUI 苍蓝',
    previewSwatch: ['#2563eb', '#f4f4f5'],
    config: {
      accentHex: '#2563eb',
      radiusPx: 8,
      borderStyle: 'subtle',
      surfaceOpacity: 100,
      cardBlurPx: 14,
      backdropType: 'none',
      wallpaperBlurPx: 10,
      wallpaperDim: 22,
    },
  },
  {
    id: 'aether',
    name: '深空以太',
    tagline: '冰青微光透卡 · 极光流影底纹',
    previewSwatch: ['#06b6d4', '#38bdf8'],
    config: {
      accentHex: '#06b6d4',
      radiusPx: 11,
      borderStyle: 'glow',
      surfaceOpacity: 84,
      cardBlurPx: 18,
      backdropType: 'aurora',
      wallpaperBlurPx: 12,
      wallpaperDim: 24,
    },
  },
  {
    id: 'sakura',
    name: '绯樱漫雪',
    tagline: '温柔大圆角毛玻璃 · 暮色樱霞',
    previewSwatch: ['#e11d48', '#f472b6'],
    config: {
      accentHex: '#e11d48',
      radiusPx: 14,
      borderStyle: 'subtle',
      surfaceOpacity: 86,
      cardBlurPx: 16,
      backdropType: 'sunset',
      wallpaperBlurPx: 10,
      wallpaperDim: 20,
    },
  },
  {
    id: 'amber',
    name: '天垣鎏金',
    tagline: '温润琥珀金边 · 雅致精雕框线',
    previewSwatch: ['#d97706', '#f59e0b'],
    config: {
      accentHex: '#d97706',
      radiusPx: 10,
      borderStyle: 'crisp',
      surfaceOpacity: 92,
      cardBlurPx: 12,
      backdropType: 'mesh_indigo',
      wallpaperBlurPx: 14,
      wallpaperDim: 28,
    },
  },
  {
    id: 'emerald',
    name: '苍翠森屿',
    tagline: '清透薄荷翡翠 · 舒缓护眼呼吸感',
    previewSwatch: ['#059669', '#34d399'],
    config: {
      accentHex: '#059669',
      radiusPx: 12,
      borderStyle: 'subtle',
      surfaceOpacity: 88,
      cardBlurPx: 16,
      backdropType: 'aurora',
      wallpaperBlurPx: 12,
      wallpaperDim: 22,
    },
  },
  {
    id: 'obsidian',
    name: '极简工坊',
    tagline: '利落微方圆角 · 精密工程点阵',
    previewSwatch: ['#4f46e5', '#71717a'],
    config: {
      accentHex: '#4f46e5',
      radiusPx: 5,
      borderStyle: 'crisp',
      surfaceOpacity: 94,
      cardBlurPx: 10,
      backdropType: 'grid',
      wallpaperBlurPx: 6,
      wallpaperDim: 18,
    },
  },
]

export const BACKDROP_OPTIONS: readonly {
  id: Exclude<BackdropType, 'wallpaper'>
  label: string
  desc: string
}[] = [
  { id: 'none', label: '纯净纯底', desc: '零干扰极简底色' },
  { id: 'aurora', label: '极光流影', desc: '冷青浅蓝柔和气雾' },
  { id: 'sunset', label: '暮色樱霞', desc: '绯粉紫罗兰晚霞' },
  { id: 'mesh_indigo', label: '深空靛金', desc: '微光星云靛琥珀' },
  { id: 'grid', label: '精密点阵', desc: '工程坐标系微点网格' },
]

function clamp(n: number, min: number, max: number): number {
  if (!Number.isFinite(n)) return min
  return Math.min(max, Math.max(min, Math.round(n)))
}

export function normalizeHexColor(raw: unknown, fallback = '#2563eb'): string {
  if (typeof raw !== 'string') return fallback
  const trimmed = raw.trim()
  if (/^#[0-9a-fA-F]{6}$/.test(trimmed)) return trimmed.toLowerCase()
  if (/^#[0-9a-fA-F]{3}$/.test(trimmed)) {
    const r = trimmed[1]
    const g = trimmed[2]
    const b = trimmed[3]
    return `#${r}${r}${g}${g}${b}${b}`.toLowerCase()
  }
  return fallback
}

/**
 * 基于 WCAG 相对亮度计算纯白 / 深黑高对比文字色，确保任意自定义强调色按钮清晰可读。
 */
export function getContrastForeground(hex: string): string {
  const clean = normalizeHexColor(hex, '#2563eb').slice(1)
  const r = parseInt(clean.slice(0, 2), 16) / 255
  const g = parseInt(clean.slice(2, 4), 16) / 255
  const b = parseInt(clean.slice(4, 6), 16) / 255
  const toLinear = (c: number) => (c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4))
  const luminance = 0.2126 * toLinear(r) + 0.7152 * toLinear(g) + 0.0722 * toLinear(b)
  return luminance > 0.48 ? '#09090b' : '#ffffff'
}

export function sanitizeSkinConfig(raw: unknown): SkinConfig {
  const obj = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {}
  const borderRaw = obj.borderStyle
  const borderStyle: BorderStyleMode =
    borderRaw === 'subtle' || borderRaw === 'crisp' || borderRaw === 'glow'
      ? borderRaw
      : DEFAULT_SKIN_CONFIG.borderStyle

  const bdRaw = obj.backdropType
  const backdropType: BackdropType =
    bdRaw === 'none' ||
    bdRaw === 'aurora' ||
    bdRaw === 'sunset' ||
    bdRaw === 'mesh_indigo' ||
    bdRaw === 'grid' ||
    bdRaw === 'wallpaper'
      ? bdRaw
      : DEFAULT_SKIN_CONFIG.backdropType

  return {
    presetId: typeof obj.presetId === 'string' && obj.presetId ? obj.presetId : DEFAULT_SKIN_CONFIG.presetId,
    accentHex: normalizeHexColor(obj.accentHex, DEFAULT_SKIN_CONFIG.accentHex),
    radiusPx: clamp(Number(obj.radiusPx ?? DEFAULT_SKIN_CONFIG.radiusPx), 2, 16),
    borderStyle,
    surfaceOpacity: clamp(Number(obj.surfaceOpacity ?? DEFAULT_SKIN_CONFIG.surfaceOpacity), 55, 100),
    cardBlurPx: clamp(Number(obj.cardBlurPx ?? DEFAULT_SKIN_CONFIG.cardBlurPx), 0, 28),
    backdropType,
    wallpaperBlurPx: clamp(Number(obj.wallpaperBlurPx ?? DEFAULT_SKIN_CONFIG.wallpaperBlurPx), 0, 32),
    wallpaperDim: clamp(Number(obj.wallpaperDim ?? DEFAULT_SKIN_CONFIG.wallpaperDim), 0, 80),
  }
}

export function applySkinVariablesToRoot(skin: SkinConfig): void {
  if (typeof document === 'undefined') return
  const root = document.documentElement
  const isGlass = skin.surfaceOpacity < 100 || skin.backdropType !== 'none'

  root.dataset.skin = skin.presetId
  root.dataset.skinBorder = skin.borderStyle
  root.dataset.skinGlass = skin.surfaceOpacity < 100 ? 'true' : 'false'
  root.dataset.skinBackdrop = skin.backdropType
  root.dataset.skinHasBackdrop = isGlass && skin.backdropType !== 'none' ? 'true' : 'false'

  root.style.setProperty('--accent', skin.accentHex)
  root.style.setProperty('--accent-foreground', getContrastForeground(skin.accentHex))
  root.style.setProperty('--radius', `${skin.radiusPx}px`)
  root.style.setProperty('--skin-surface-alpha', `${skin.surfaceOpacity}%`)
  root.style.setProperty('--skin-surface-sec-alpha', `${Math.max(40, skin.surfaceOpacity - 14)}%`)
  root.style.setProperty('--skin-card-blur', `${skin.cardBlurPx}px`)
}

function openWallpaperDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    if (typeof window === 'undefined' || !window.indexedDB) {
      reject(new Error('当前环境不支持 IndexedDB 本地图片存储'))
      return
    }
    const req = window.indexedDB.open(WALLPAPER_DB_NAME, 1)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(WALLPAPER_STORE_NAME)) {
        db.createObjectStore(WALLPAPER_STORE_NAME)
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error || new Error('无法打开壁纸缓存库'))
  })
}

async function idbLoadWallpaper(): Promise<Blob | null> {
  const db = await openWallpaperDb()
  try {
    return await new Promise<Blob | null>((resolve, reject) => {
      const tx = db.transaction(WALLPAPER_STORE_NAME, 'readonly')
      const req = tx.objectStore(WALLPAPER_STORE_NAME).get(WALLPAPER_RECORD_KEY)
      req.onsuccess = () => resolve(req.result instanceof Blob ? req.result : null)
      req.onerror = () => reject(req.error)
    })
  } finally {
    db.close()
  }
}

async function idbSaveWallpaper(blob: Blob): Promise<void> {
  const db = await openWallpaperDb()
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(WALLPAPER_STORE_NAME, 'readwrite')
      const req = tx.objectStore(WALLPAPER_STORE_NAME).put(blob, WALLPAPER_RECORD_KEY)
      req.onsuccess = () => resolve()
      req.onerror = () => reject(req.error)
    })
  } finally {
    db.close()
  }
}

async function idbClearWallpaper(): Promise<void> {
  const db = await openWallpaperDb()
  try {
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction(WALLPAPER_STORE_NAME, 'readwrite')
      const req = tx.objectStore(WALLPAPER_STORE_NAME).delete(WALLPAPER_RECORD_KEY)
      req.onsuccess = () => resolve()
      req.onerror = () => reject(req.error)
    })
  } finally {
    db.close()
  }
}

interface SkinContextValue {
  skin: SkinConfig
  wallpaperUrl: string | null
  hasWallpaper: boolean
  updateSkin: (patch: Partial<SkinConfig>, options?: { keepPreset?: boolean }) => void
  applyPreset: (presetId: string) => void
  setWallpaperFile: (file: File) => Promise<void>
  clearWallpaper: () => Promise<void>
  resetSkin: () => void
}

const SkinContext = createContext<SkinContextValue>({
  skin: DEFAULT_SKIN_CONFIG,
  wallpaperUrl: null,
  hasWallpaper: false,
  updateSkin: () => {},
  applyPreset: () => {},
  setWallpaperFile: async () => {},
  clearWallpaper: async () => {},
  resetSkin: () => {},
})

export function SkinProvider({ children }: { children: ReactNode }) {
  const [skin, setSkin] = useState<SkinConfig>(() => {
    if (typeof window === 'undefined') return DEFAULT_SKIN_CONFIG
    try {
      const raw = window.localStorage.getItem(SKIN_STORAGE_KEY)
      if (raw) return sanitizeSkinConfig(JSON.parse(raw))
    } catch {
      // ignore storage errors
    }
    return DEFAULT_SKIN_CONFIG
  })

  const [wallpaperUrl, setWallpaperUrl] = useState<string | null>(null)

  useEffect(() => {
    applySkinVariablesToRoot(skin)
    try {
      window.localStorage.setItem(SKIN_STORAGE_KEY, JSON.stringify(skin))
    } catch {
      // ignore storage quota errors
    }
  }, [skin])

  useEffect(() => {
    let activeUrl: string | null = null
    let cancelled = false
    idbLoadWallpaper()
      .then((blob) => {
        if (cancelled || !blob) return
        activeUrl = URL.createObjectURL(blob)
        setWallpaperUrl(activeUrl)
      })
      .catch(() => {})
    return () => {
      cancelled = true
      if (activeUrl) URL.revokeObjectURL(activeUrl)
    }
  }, [])

  const updateSkin = useCallback((patch: Partial<SkinConfig>, options?: { keepPreset?: boolean }) => {
    setSkin((prev) =>
      sanitizeSkinConfig({
        ...prev,
        ...patch,
        presetId: options?.keepPreset ? patch.presetId ?? prev.presetId : 'custom',
      }),
    )
  }, [])

  const applyPreset = useCallback((presetId: string) => {
    const preset = SKIN_PRESETS.find((p) => p.id === presetId)
    if (!preset) return
    setSkin((prev) =>
      sanitizeSkinConfig({
        ...preset.config,
        presetId: preset.id,
        // 若用户刚用着自定义壁纸，保留壁纸参数选项或允许随时切回
        wallpaperBlurPx: preset.config.wallpaperBlurPx ?? prev.wallpaperBlurPx,
      }),
    )
  }, [])

  const setWallpaperFile = useCallback(async (file: File) => {
    await idbSaveWallpaper(file)
    const nextUrl = URL.createObjectURL(file)
    setWallpaperUrl((prevUrl) => {
      if (prevUrl) URL.revokeObjectURL(prevUrl)
      return nextUrl
    })
    setSkin((prev) =>
      sanitizeSkinConfig({
        ...prev,
        presetId: 'custom',
        backdropType: 'wallpaper',
        surfaceOpacity: prev.surfaceOpacity >= 98 ? 84 : prev.surfaceOpacity,
      }),
    )
  }, [])

  const clearWallpaper = useCallback(async () => {
    await idbClearWallpaper().catch(() => {})
    setWallpaperUrl((prevUrl) => {
      if (prevUrl) URL.revokeObjectURL(prevUrl)
      return null
    })
    setSkin((prev) =>
      sanitizeSkinConfig({
        ...prev,
        backdropType: prev.backdropType === 'wallpaper' ? 'none' : prev.backdropType,
      }),
    )
  }, [])

  const resetSkin = useCallback(() => {
    setSkin(DEFAULT_SKIN_CONFIG)
  }, [])

  const value = useMemo<SkinContextValue>(
    () => ({
      skin,
      wallpaperUrl,
      hasWallpaper: Boolean(wallpaperUrl),
      updateSkin,
      applyPreset,
      setWallpaperFile,
      clearWallpaper,
      resetSkin,
    }),
    [skin, wallpaperUrl, updateSkin, applyPreset, setWallpaperFile, clearWallpaper, resetSkin],
  )

  return <SkinContext value={value}>{children}</SkinContext>
}

export function useSkin() {
  return useContext(SkinContext)
}
