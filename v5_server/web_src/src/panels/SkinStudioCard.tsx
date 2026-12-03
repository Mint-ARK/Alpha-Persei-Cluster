import { useRef, useState, type ChangeEvent } from 'react'
import {
  Check,
  ImagePlus,
  Layers,
  Palette,
  RotateCcw,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { Button, Card, Chip, Separator, cn } from '@heroui/react'
import { IconBadge, Section } from '../components/kit'
import {
  ACCENT_SWATCHES,
  BACKDROP_OPTIONS,
  SKIN_PRESETS,
  normalizeHexColor,
  useSkin,
  type BorderStyleMode,
} from '../lib/skin'
import { useTheme } from '../lib/theme'
import { toast } from '../lib/toast'

const BORDER_OPTIONS: readonly { id: BorderStyleMode; label: string; desc: string }[] = [
  { id: 'subtle', label: '柔和隐边', desc: '轻量无压迫卡片层次' },
  { id: 'crisp', label: '精雕细边', desc: '1px 清晰锐利边界线' },
  { id: 'glow', label: '主题微光', desc: '随强调色泛起微光描边' },
]

const RADIUS_QUICK_STOPS = [4, 8, 12, 16] as const

export function SkinStudioSection() {
  const {
    skin,
    wallpaperUrl,
    hasWallpaper,
    updateSkin,
    applyPreset,
    setWallpaperFile,
    clearWallpaper,
    resetSkin,
  } = useSkin()
  const { resolved } = useTheme()
  const fileInputRef = useRef<HTMLInputElement>(null)
  const [uploading, setUploading] = useState(false)

  const activePreset = SKIN_PRESETS.find((p) => p.id === skin.presetId)
  const isDark = resolved === 'dark'

  const handleWallpaperPick = async (ev: ChangeEvent<HTMLInputElement>) => {
    const file = ev.target.files?.[0]
    ev.target.value = ''
    if (!file) return
    if (!file.type.startsWith('image/')) {
      toast.warning('请选择 PNG、JPG、WEBP 等图片文件作为背景壁纸')
      return
    }
    if (file.size > 25 * 1024 * 1024) {
      toast.warning('壁纸文件请控制在 25MB 以内，以保持页面秒开流畅')
      return
    }
    setUploading(true)
    try {
      await setWallpaperFile(file)
      toast.success('本地背景壁纸已导入并持久化保存（已自动开启柔和磨砂透卡）')
    } catch (err: any) {
      toast.danger(err?.message || '导入背景壁纸失败')
    } finally {
      setUploading(false)
    }
  }

  return (
    <Section
      title="外观与皮肤工作室"
      description="自定义全站主题皮肤预设、强调色、卡片圆角与描边质感，并支持本地背景壁纸与毛玻璃调节"
    >
      <Card className="p-5 space-y-5">
        {/* 顶栏操作条 */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <IconBadge icon={Palette} tone="accent" size="sm" />
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-foreground">皮肤风格与材质参数</span>
                <Chip size="sm" variant="soft" color="accent">
                  <Chip.Label>{activePreset ? `预设 · ${activePreset.name}` : '自定义调校'}</Chip.Label>
                </Chip>
              </div>
              <p className="text-xs text-muted">
                参数实时生效并自动持久化；弹窗与下拉菜单自动保留高不透明度以确保文字清晰可读
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif,image/*"
              className="hidden"
              onChange={(e) => void handleWallpaperPick(e)}
            />
            <Button
              size="sm"
              variant="secondary"
              className="gap-1.5"
              isDisabled={uploading}
              onPress={() => fileInputRef.current?.click()}
            >
              <ImagePlus className="size-3.5" />
              {uploading ? '导入中…' : hasWallpaper ? '更换背景壁纸' : '导入本地壁纸'}
            </Button>
            {hasWallpaper && (
              <Button
                size="sm"
                variant="ghost"
                className="gap-1.5 text-danger"
                onPress={() => {
                  void clearWallpaper().then(() => toast.info('已移除本地背景壁纸'))
                }}
              >
                <Trash2 className="size-3.5" />
                清除壁纸
              </Button>
            )}
            <Button
              size="sm"
              variant="ghost"
              className="gap-1.5"
              onPress={() => {
                resetSkin()
                toast.info('皮肤风格已恢复为经典纯净默认配置')
              }}
            >
              <RotateCcw className="size-3.5" />
              还原默认皮肤
            </Button>
          </div>
        </div>

        <Separator className="opacity-50" />

        {/* 第一行：实时微缩效果视窗 + 6 套预设风格卡片 */}
        <div className="grid gap-4 lg:grid-cols-12">
          {/* 左侧：实时微缩效果视窗 */}
          <div className="lg:col-span-5 flex flex-col gap-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-foreground">实时皮肤预览</span>
              <span className="font-mono text-[11px] text-muted">
                {isDark ? '暗夜模式' : '白昼模式'} · 透度 {skin.surfaceOpacity}% · {skin.radiusPx}px
              </span>
            </div>

            <div className="relative h-[168px] overflow-hidden rounded-2xl border border-separator/80 bg-background p-3 select-none">
              {/* 缩略图背景模拟 */}
              {skin.backdropType === 'wallpaper' && wallpaperUrl ? (
                <div
                  className="absolute inset-0 bg-cover bg-center"
                  style={{
                    backgroundImage: `url("${wallpaperUrl}")`,
                    filter: `blur(${Math.min(12, skin.wallpaperBlurPx * 0.5)}px)`,
                    transform: 'scale(1.08)',
                  }}
                />
              ) : skin.backdropType !== 'none' ? (
                <div
                  className="absolute inset-0"
                  style={{
                    background:
                      skin.backdropType === 'sunset'
                        ? 'radial-gradient(circle at 20% 20%, rgba(244,63,94,0.32), transparent 65%), radial-gradient(circle at 80% 80%, rgba(168,85,247,0.28), transparent 65%)'
                        : skin.backdropType === 'mesh_indigo'
                          ? 'radial-gradient(circle at 20% 20%, rgba(99,102,241,0.30), transparent 65%), radial-gradient(circle at 80% 80%, rgba(245,158,11,0.24), transparent 65%)'
                          : skin.backdropType === 'grid'
                            ? 'radial-gradient(rgba(148,163,184,0.35) 1px, transparent 1px)'
                            : 'radial-gradient(circle at 20% 20%, rgba(6,182,212,0.32), transparent 65%), radial-gradient(circle at 80% 80%, rgba(16,185,129,0.25), transparent 65%)',
                    backgroundSize: skin.backdropType === 'grid' ? '12px 12px' : undefined,
                  }}
                />
              ) : null}

              {skin.backdropType !== 'none' && (
                <div
                  className="absolute inset-0"
                  style={{
                    backgroundColor: isDark
                      ? `rgba(9, 10, 14, ${(skin.wallpaperDim / 100).toFixed(2)})`
                      : `rgba(248, 250, 252, ${(skin.wallpaperDim / 100).toFixed(2)})`,
                  }}
                />
              )}

              {/* 缩略图内部模拟卡片 */}
              <div className="relative z-10 flex h-full gap-2.5">
                <div
                  data-skin-surface="true"
                  className="flex w-20 flex-col gap-1.5 bg-surface p-2 shadow-surface"
                  style={{ borderRadius: `${Math.min(18, skin.radiusPx * 1.4)}px` }}
                >
                  <div className="h-2.5 w-10 rounded-full bg-foreground/20" />
                  <div
                    className="h-5 w-full rounded-md bg-accent px-1.5 flex items-center text-[9px] font-semibold"
                    style={{
                      color: 'var(--accent-foreground)',
                      borderRadius: `${Math.max(4, skin.radiusPx * 0.75)}px`,
                    }}
                  >
                    总览
                  </div>
                  <div className="h-4 w-full rounded-md bg-default/70" />
                  <div className="h-4 w-full rounded-md bg-default/50" />
                </div>

                <div className="flex flex-1 flex-col gap-2">
                  <div
                    data-skin-surface="true"
                    className="flex flex-1 flex-col justify-between bg-surface p-2.5 shadow-surface"
                    style={{ borderRadius: `${Math.min(20, skin.radiusPx * 1.5)}px` }}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-semibold text-foreground">示例卡片视窗</span>
                      <span
                        className="px-1.5 py-0.5 text-[9px] font-medium bg-accent-soft text-accent-soft-foreground"
                        style={{ borderRadius: `${Math.max(4, skin.radiusPx * 0.8)}px` }}
                      >
                        已启用主题色
                      </span>
                    </div>
                    <div className="space-y-1.5">
                      <div className="h-2 w-3/4 rounded-full bg-foreground/12" />
                      <div className="h-2 w-1/2 rounded-full bg-foreground/10" />
                    </div>
                    <div className="flex items-center justify-end gap-1.5">
                      <span
                        className="px-2 py-0.5 text-[9px] font-medium bg-default text-foreground"
                        style={{ borderRadius: `${Math.max(4, skin.radiusPx * 0.8)}px` }}
                      >
                        次级按钮
                      </span>
                      <span
                        className="px-2 py-0.5 text-[9px] font-medium bg-accent"
                        style={{
                          color: 'var(--accent-foreground)',
                          borderRadius: `${Math.max(4, skin.radiusPx * 0.8)}px`,
                        }}
                      >
                        主确认
                      </span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>

          {/* 右侧：6 套精选预设 */}
          <div className="lg:col-span-7 flex flex-col gap-2">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-foreground">预设主题皮肤方案</span>
              <span className="text-[11px] text-muted">套用后仍可自由微调下方所有参数</span>
            </div>

            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
              {SKIN_PRESETS.map((preset) => {
                const selected = skin.presetId === preset.id
                return (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => {
                      applyPreset(preset.id)
                      toast.info(`已切换皮肤预设「${preset.name}」`)
                    }}
                    className={cn(
                      'group relative flex flex-col items-start gap-1.5 rounded-xl border p-3 text-left transition-all cursor-pointer',
                      selected
                        ? 'border-accent bg-accent-soft/45 shadow-xs'
                        : 'border-separator/70 bg-surface-secondary/35 hover:border-separator hover:bg-surface-secondary/75',
                    )}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <span
                          className="size-3.5 rounded-full ring-1 ring-black/10"
                          style={{ backgroundColor: preset.previewSwatch[0] }}
                        />
                        <span
                          className="size-3.5 -ml-2.5 rounded-full ring-1 ring-black/10"
                          style={{ backgroundColor: preset.previewSwatch[1] }}
                        />
                        <span className="text-xs font-semibold text-foreground">{preset.name}</span>
                      </div>
                      {selected && <Check className="size-3.5 shrink-0 text-accent" />}
                    </div>
                    <p className="line-clamp-2 text-[11px] leading-snug text-muted">
                      {preset.tagline}
                    </p>
                  </button>
                )
              })}
            </div>
          </div>
        </div>

        <Separator className="opacity-50" />

        {/* 第二行：细节质感调节 + 背景壁纸与毛玻璃调节 */}
        <div className="grid gap-6 lg:grid-cols-2">
          {/* 左栏：强调色 + 圆角 + 描边 */}
          <div className="space-y-4">
            <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
              <Sparkles className="size-3.5 text-accent" />
              <span>细节色调与轮廓质感</span>
            </div>

            {/* 强调色快选与自定义取色 */}
            <div className="space-y-2 rounded-xl border border-separator/70 bg-surface-secondary/30 p-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-foreground">全局强调色 (Accent)</span>
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[11px] uppercase text-muted">{skin.accentHex}</span>
                  <label
                    className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-separator bg-surface px-2 py-0.5 text-[11px] font-medium text-foreground hover:border-accent/60"
                    title="打开系统取色器"
                  >
                    <span
                      className="size-3 rounded-full border border-black/15"
                      style={{ backgroundColor: skin.accentHex }}
                    />
                    自定义
                    <input
                      type="color"
                      value={normalizeHexColor(skin.accentHex)}
                      onChange={(e) => updateSkin({ accentHex: e.target.value })}
                      className="sr-only"
                    />
                  </label>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2 pt-0.5">
                {ACCENT_SWATCHES.map((sw) => {
                  const active = skin.accentHex.toLowerCase() === sw.hex.toLowerCase()
                  return (
                    <button
                      key={sw.hex}
                      type="button"
                      title={sw.label}
                      aria-label={sw.label}
                      onClick={() => updateSkin({ accentHex: sw.hex })}
                      className={cn(
                        'size-6 rounded-full transition-transform cursor-pointer flex items-center justify-center ring-1 ring-black/15',
                        active ? 'scale-110 ring-2 ring-foreground ring-offset-2 ring-offset-surface' : 'hover:scale-105',
                      )}
                      style={{ backgroundColor: sw.hex }}
                    >
                      {active && <Check className="size-3 text-white drop-shadow" />}
                    </button>
                  )
                })}
              </div>
            </div>

            {/* 圆角尺度调节 */}
            <div className="space-y-2.5 rounded-xl border border-separator/70 bg-surface-secondary/30 p-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-foreground">卡片与控件圆角尺度</span>
                <div className="flex items-center gap-1">
                  {RADIUS_QUICK_STOPS.map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => updateSkin({ radiusPx: r })}
                      className={cn(
                        'rounded-md px-1.5 py-0.5 font-mono text-[10px] transition-colors cursor-pointer',
                        skin.radiusPx === r
                          ? 'bg-accent text-accent-foreground'
                          : 'bg-surface/80 text-muted hover:text-foreground',
                      )}
                    >
                      {r}px
                    </button>
                  ))}
                </div>
              </div>
              <input
                type="range"
                min={2}
                max={16}
                step={1}
                value={skin.radiusPx}
                onChange={(e) => updateSkin({ radiusPx: Number(e.target.value) })}
                className="skin-slider"
                aria-label="全局圆角半径"
              />
            </div>

            {/* 卡片描边质感 */}
            <div className="space-y-2 rounded-xl border border-separator/70 bg-surface-secondary/30 p-3.5">
              <span className="text-xs font-medium text-foreground">卡片描边与投影风格</span>
              <div className="grid grid-cols-3 gap-1.5">
                {BORDER_OPTIONS.map((opt) => {
                  const active = skin.borderStyle === opt.id
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => updateSkin({ borderStyle: opt.id })}
                      className={cn(
                        'rounded-lg border px-2.5 py-2 text-left transition-all cursor-pointer',
                        active
                          ? 'border-accent bg-accent-soft/45 text-foreground'
                          : 'border-separator/60 bg-surface/70 text-muted hover:text-foreground',
                      )}
                    >
                      <div className="text-xs font-semibold">{opt.label}</div>
                      <div className="mt-0.5 text-[10px] leading-tight opacity-80">{opt.desc}</div>
                    </button>
                  )
                })}
              </div>
            </div>
          </div>

          {/* 右栏：背景氛围 / 本地壁纸 / 磨砂参数 */}
          <div className="space-y-4">
            <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
              <Layers className="size-3.5 text-accent" />
              <span>背景氛围、本地壁纸与毛玻璃材质</span>
            </div>

            {/* 背景底座与壁纸选择 */}
            <div className="space-y-2 rounded-xl border border-separator/70 bg-surface-secondary/30 p-3.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-foreground">背景画面来源</span>
                <span className="text-[11px] text-muted">配合下方透卡不透明度展示效果更佳</span>
              </div>

              <div className="grid grid-cols-3 gap-1.5">
                {BACKDROP_OPTIONS.map((opt) => {
                  const active = skin.backdropType === opt.id
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => updateSkin({ backdropType: opt.id })}
                      className={cn(
                        'rounded-lg border px-2.5 py-1.5 text-left transition-all cursor-pointer',
                        active
                          ? 'border-accent bg-accent-soft/45 text-foreground'
                          : 'border-separator/60 bg-surface/70 text-muted hover:text-foreground',
                      )}
                    >
                      <div className="text-xs font-semibold truncate">{opt.label}</div>
                      <div className="text-[10px] text-muted truncate">{opt.desc}</div>
                    </button>
                  )
                })}

                {hasWallpaper && wallpaperUrl && (
                  <button
                    type="button"
                    onClick={() => updateSkin({ backdropType: 'wallpaper' })}
                    className={cn(
                      'relative overflow-hidden rounded-lg border px-2.5 py-1.5 text-left transition-all cursor-pointer',
                      skin.backdropType === 'wallpaper'
                        ? 'border-accent ring-1 ring-accent'
                        : 'border-separator/60 hover:border-separator',
                    )}
                  >
                    <div
                      className="absolute inset-0 bg-cover bg-center opacity-50"
                      style={{ backgroundImage: `url("${wallpaperUrl}")` }}
                    />
                    <div className="relative z-10 text-xs font-semibold text-foreground drop-shadow-xs">
                      我的壁纸
                    </div>
                    <div className="relative z-10 text-[10px] text-foreground/80">本地已缓存</div>
                  </button>
                )}
              </div>
            </div>

            {/* 4 项精细磨砂与遮罩滑块 */}
            <div className="grid gap-3 rounded-xl border border-separator/70 bg-surface-secondary/30 p-3.5 sm:grid-cols-2">
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-foreground font-medium">卡片不透明度</span>
                  <span className="font-mono text-[11px] text-muted">{skin.surfaceOpacity}%</span>
                </div>
                <input
                  type="range"
                  min={55}
                  max={100}
                  step={1}
                  value={skin.surfaceOpacity}
                  onChange={(e) => updateSkin({ surfaceOpacity: Number(e.target.value) })}
                  className="skin-slider"
                  aria-label="卡片不透明度"
                />
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-foreground font-medium">卡片毛玻璃模糊</span>
                  <span className="font-mono text-[11px] text-muted">{skin.cardBlurPx}px</span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={28}
                  step={1}
                  value={skin.cardBlurPx}
                  onChange={(e) => updateSkin({ cardBlurPx: Number(e.target.value) })}
                  className="skin-slider"
                  aria-label="卡片毛玻璃模糊"
                />
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-foreground font-medium">壁纸/氛围模糊度</span>
                  <span className="font-mono text-[11px] text-muted">{skin.wallpaperBlurPx}px</span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={32}
                  step={1}
                  value={skin.wallpaperBlurPx}
                  onChange={(e) => updateSkin({ wallpaperBlurPx: Number(e.target.value) })}
                  className="skin-slider"
                  aria-label="壁纸背景模糊度"
                />
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-foreground font-medium">背景护眼遮罩</span>
                  <span className="font-mono text-[11px] text-muted">{skin.wallpaperDim}%</span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={80}
                  step={2}
                  value={skin.wallpaperDim}
                  onChange={(e) => updateSkin({ wallpaperDim: Number(e.target.value) })}
                  className="skin-slider"
                  aria-label="背景护眼遮罩"
                />
              </div>
            </div>
          </div>
        </div>
      </Card>
    </Section>
  )
}
