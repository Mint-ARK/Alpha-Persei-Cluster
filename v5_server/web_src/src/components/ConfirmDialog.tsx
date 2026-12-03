import { useState, useSyncExternalStore, type ReactNode } from 'react'
import { AlertTriangle, Trash2, X } from 'lucide-react'
import { Button, Modal, cn } from '@heroui/react'

export type ConfirmTone = 'danger' | 'warning' | 'accent'

export interface ConfirmOptions {
  title: string
  message: ReactNode
  detail?: ReactNode
  confirmText?: string
  cancelText?: string
  tone?: ConfirmTone
  onConfirm?: () => Promise<void> | void
}

interface PendingConfirm {
  options: ConfirmOptions
  resolve: (confirmed: boolean) => void
}

let activeConfirm: PendingConfirm | null = null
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
  return activeConfirm
}

/** 发起全局二级确认弹窗；返回 Promise<boolean> */
export function confirmAction(options: ConfirmOptions): Promise<boolean> {
  if (activeConfirm) {
    activeConfirm.resolve(false)
    activeConfirm = null
  }
  return new Promise<boolean>((resolve) => {
    activeConfirm = { options, resolve }
    emit()
  })
}

export function ConfirmDialogHost() {
  const pending = useSyncExternalStore(subscribe, getSnapshot, getSnapshot)
  const [busy, setBusy] = useState(false)

  if (!pending) return null

  const { options, resolve } = pending
  const tone: ConfirmTone = options.tone ?? 'danger'

  const finish = (result: boolean) => {
    if (busy) return
    activeConfirm = null
    emit()
    resolve(result)
  }

  const handleConfirm = async () => {
    if (busy) return
    if (!options.onConfirm) {
      finish(true)
      return
    }
    setBusy(true)
    try {
      await options.onConfirm()
      activeConfirm = null
      emit()
      resolve(true)
    } catch {
      activeConfirm = null
      emit()
      resolve(false)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal.Root
      isOpen={Boolean(pending)}
      onOpenChange={(open) => {
        if (!open && !busy) finish(false)
      }}
    >
      <Modal.Backdrop
        isDismissable={!busy}
        isKeyboardDismissDisabled={busy}
        className="fixed inset-0 z-[90] flex items-center justify-center bg-black/60 backdrop-blur-xs p-4"
      >
        <Modal.Container className="w-full max-w-md flex flex-col pointer-events-none">
          <Modal.Dialog className="relative w-full pointer-events-auto bg-surface border border-separator rounded-2xl shadow-2xl p-6 flex flex-col overflow-hidden">
            <Modal.Header className="flex items-center justify-between pb-3.5 border-b border-separator shrink-0">
              <div className="flex items-center gap-2.5 min-w-0">
                <div
                  className={cn(
                    'grid size-8 shrink-0 place-items-center rounded-xl',
                    tone === 'danger' && 'bg-danger-soft text-danger',
                    tone === 'warning' && 'bg-warning-soft text-warning',
                    tone === 'accent' && 'bg-accent-soft text-accent',
                  )}
                >
                  {tone === 'danger' ? <Trash2 className="size-4" /> : <AlertTriangle className="size-4" />}
                </div>
                <Modal.Heading className="text-sm font-semibold text-foreground truncate">
                  {options.title}
                </Modal.Heading>
              </div>
              <Button
                isIconOnly
                size="sm"
                variant="ghost"
                aria-label="关闭确认框"
                isDisabled={busy}
                onPress={() => finish(false)}
              >
                <X className="size-4" />
              </Button>
            </Modal.Header>

            <Modal.Body className="py-4 space-y-3">
              <div className="text-xs text-foreground leading-relaxed">{options.message}</div>
              {options.detail && (
                <div
                  className={cn(
                    'rounded-xl border p-3 text-[11px] space-y-1',
                    tone === 'danger'
                      ? 'border-danger/30 bg-danger-soft/55 text-foreground'
                      : 'border-warning/30 bg-warning-soft/65 text-foreground',
                  )}
                >
                  <p className={cn('font-semibold', tone === 'danger' ? 'text-danger' : 'text-warning')}>
                    敏感操作提示
                  </p>
                  <div className="leading-relaxed text-muted">{options.detail}</div>
                </div>
              )}
            </Modal.Body>

            <Modal.Footer className="flex items-center justify-end gap-2 border-t border-separator pt-3.5 shrink-0">
              <Button
                autoFocus
                size="sm"
                variant="secondary"
                isDisabled={busy}
                onPress={() => finish(false)}
              >
                {options.cancelText || '取消'}
              </Button>
              <Button
                size="sm"
                variant={tone === 'danger' ? 'danger' : 'primary'}
                isDisabled={busy}
                onPress={() => void handleConfirm()}
              >
                {busy ? '正在处理…' : options.confirmText || '确认继续'}
              </Button>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </Modal.Root>
  )
}
