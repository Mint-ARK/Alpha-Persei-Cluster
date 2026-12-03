import { useEffect, useState, useSyncExternalStore } from 'react'
import { AlertCircle, AlertTriangle, CheckCircle2, Info, X } from 'lucide-react'
import { cn } from '@heroui/react'

export type ToastTone = 'success' | 'warning' | 'danger' | 'info'

export interface ToastItem {
  id: number
  tone: ToastTone
  message: string
  title?: string
  duration: number
}

type ShowOptions = {
  tone?: ToastTone
  title?: string
  duration?: number
}

let nextId = 1
let toasts: ToastItem[] = []
const listeners = new Set<() => void>()

function emit() {
  for (const listener of listeners) {
    listener()
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

function getSnapshot() {
  return toasts
}

function dismissToast(id: number) {
  const next = toasts.filter((t) => t.id !== id)
  if (next.length !== toasts.length) {
    toasts = next
    emit()
  }
}

function pushToast(message: string, options: ShowOptions = {}) {
  const text = String(message || '').trim()
  if (!text) return 0

  const tone: ToastTone = options.tone ?? 'info'
  const duration = options.duration ?? (tone === 'danger' || tone === 'warning' ? 5200 : 3800)

  // 去重：短时间内连续触发完全相同的提示时，刷新为最新一条避免刷屏
  const deduped = toasts.filter((item) => !(item.message === text && item.tone === tone))
  const id = nextId++
  const entry: ToastItem = { id, tone, message: text, title: options.title, duration }
  toasts = [...deduped.slice(-4), entry]
  emit()
  return id
}

export const toast = {
  show: (message: string, tone: ToastTone = 'info', duration?: number) =>
    pushToast(message, { tone, duration }),
  success: (message: string, title?: string) =>
    pushToast(message, { tone: 'success', title }),
  warning: (message: string, title?: string) =>
    pushToast(message, { tone: 'warning', title }),
  danger: (message: string, title?: string) =>
    pushToast(message, { tone: 'danger', title }),
  error: (message: string, title?: string) =>
    pushToast(message, { tone: 'danger', title }),
  info: (message: string, title?: string) =>
    pushToast(message, { tone: 'info', title }),
  dismiss: dismissToast,
  clear: () => {
    toasts = []
    emit()
  },
}

const TONE_META: Record<
  ToastTone,
  {
    borderClass: string
    barClass: string
    badgeClass: string
    defaultTitle: string
    Icon: typeof CheckCircle2
  }
> = {
  success: {
    borderClass: 'border-success/35',
    barClass: 'bg-success',
    badgeClass: 'bg-success-soft text-success',
    defaultTitle: '操作成功',
    Icon: CheckCircle2,
  },
  warning: {
    borderClass: 'border-warning/40',
    barClass: 'bg-warning',
    badgeClass: 'bg-warning-soft text-warning',
    defaultTitle: '提示警告',
    Icon: AlertTriangle,
  },
  danger: {
    borderClass: 'border-danger/40',
    barClass: 'bg-danger',
    badgeClass: 'bg-danger-soft text-danger',
    defaultTitle: '操作失败',
    Icon: AlertCircle,
  },
  info: {
    borderClass: 'border-accent/35',
    barClass: 'bg-accent',
    badgeClass: 'bg-accent-soft text-accent',
    defaultTitle: '系统提示',
    Icon: Info,
  },
}

function ToastCard({ item }: { item: ToastItem }) {
  const [paused, setPaused] = useState(false)
  const meta = TONE_META[item.tone]
  const Icon = meta.Icon

  useEffect(() => {
    if (paused || item.duration <= 0) return
    const timer = window.setTimeout(() => {
      dismissToast(item.id)
    }, item.duration)
    return () => window.clearTimeout(timer)
  }, [item.id, item.duration, paused])

  return (
    <div
      role="status"
      aria-live={item.tone === 'danger' ? 'assertive' : 'polite'}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      className={cn(
        'cp-toast-enter pointer-events-auto relative flex items-start gap-2.5 overflow-hidden rounded-2xl border bg-surface/95 px-3.5 py-2.5 shadow-xl backdrop-blur-xl',
        meta.borderClass,
      )}
    >
      <span className={cn('absolute inset-y-2 left-0 w-1 rounded-r-full', meta.barClass)} />
      <span className={cn('ml-1 grid size-7 shrink-0 place-items-center rounded-xl', meta.badgeClass)}>
        <Icon className="size-4" />
      </span>
      <div className="min-w-0 flex-1 py-0.5">
        {item.title && (
          <div className="text-[11px] font-semibold leading-4 text-foreground">{item.title}</div>
        )}
        <p className="break-words text-xs font-medium leading-relaxed text-foreground">
          {item.message}
        </p>
      </div>
      <button
        type="button"
        aria-label="关闭通知"
        onClick={() => dismissToast(item.id)}
        className="mt-0.5 grid size-6 shrink-0 cursor-pointer place-items-center rounded-lg text-muted transition-colors hover:bg-default/70 hover:text-foreground"
      >
        <X className="size-3.5" />
      </button>
    </div>
  )
}

/** 全局浮动通知视口：挂载于应用根节点 */
export function ToastViewport() {
  const items = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)
  if (!items.length) return null

  return (
    <div
      aria-label="全局浮动消息"
      className="pointer-events-none fixed top-16 right-4 z-[95] flex w-[min(390px,calc(100vw-2rem))] flex-col gap-2 sm:right-6"
    >
      {items.map((item) => (
        <ToastCard key={item.id} item={item} />
      ))}
    </div>
  )
}
