import { useState } from 'react'
import { Button, Card, Chip, Modal, cn } from '@heroui/react'
import {
  ExternalLink,
  Play,
  Radio,
  Square,
  Terminal,
  Trash2,
} from 'lucide-react'
import { StatusDot, type Tone } from './kit'
import { useDesktopHost, type HostPortConflict, type HostPortInfo } from '../lib/desktopHost'
import { toast } from '../lib/toast'

function portBadgeMeta(info: HostPortInfo): { tone: Tone; text: string } {
  switch (info.state) {
    case 'listening':
      return { tone: 'success', text: '监听就绪' }
    case 'booting':
      return { tone: 'accent', text: '启动中' }
    case 'conflict':
      return { tone: 'danger', text: '端口被占用' }
    case 'disabled':
      return { tone: 'default', text: '已关闭' }
    default:
      return { tone: 'default', text: '空闲' }
  }
}

export default function DesktopRuntimeCards({
  onOpenTerminal,
  onOpenCapture,
}: {
  onOpenTerminal?: () => void
  onOpenCapture?: () => void
}) {
  const {
    isDesktopHost,
    hostState,
    startServer,
    stopServer,
    scanPorts,
    killPorts,
    openExternalBrowser,
  } = useDesktopHost()

  const [busyAction, setBusyAction] = useState<'toggle' | 'scan' | 'kill' | null>(null)
  const [conflicts, setConflicts] = useState<HostPortConflict[] | null>(null)

  if (!isDesktopHost || !hostState) return null

  const { serverRunning, serverAttached, serverStarting, pid, serverDir, ports } = hostState
  const isBusy = busyAction !== null || serverStarting || hostState.busy.redeployingCert || hostState.busy.preparingCert

  const portList: HostPortInfo[] = [
    ports.gw8102,
    ports.game8105,
    ports.https443,
    ports.web80,
    ports.battle6105,
  ]

  const hasConflict = !serverRunning && (ports.hasConflict ?? portList.some((p) => p.state === 'conflict'))
  const recoverable = conflicts?.find((process) => process.recoverable)

  const handleToggleServer = async () => {
    setBusyAction('toggle')
    try {
      if (serverRunning) {
        await stopServer()
        toast.info('Python 本地服务端已停止')
      } else {
        await startServer()
        toast.success('服务端启动指令已下发')
      }
    } catch (err: any) {
      toast.danger(err?.message || '操作失败')
    } finally {
      setBusyAction(null)
    }
  }

  const handleScanPorts = async () => {
    setBusyAction('scan')
    try {
      setConflicts((await scanPorts()).conflicts)
    } catch (err: any) {
      toast.danger(err?.message || '端口检查失败')
    } finally {
      setBusyAction(null)
    }
  }

  const handleKillPorts = async () => {
    if (!recoverable?.startedAt) return
    setBusyAction('kill')
    try {
      await killPorts(recoverable.pid, recoverable.startedAt)
      setConflicts(null)
      toast.success(`已回收内核 PID ${recoverable.pid}`)
    } catch (err: any) {
      toast.danger(err?.message || '端口清理失败')
    } finally {
      setBusyAction(null)
    }
  }

  const daemonTone: Tone = serverRunning ? 'success' : serverStarting ? 'accent' : hasConflict ? 'warning' : 'default'
  const daemonLabel = serverRunning
    ? serverAttached
      ? `运行中 · 已接管后台 (PID ${pid ?? '—'})`
      : `运行中 (PID ${pid ?? '—'})`
    : serverStarting
      ? '正在初始化启动…'
      : hasConflict
        ? '检测到端口被占用'
        : '守护进程未运行'

  return (
    <div className="space-y-4">
      {/* 桌面服务端守护主控卡 */}
      <Card className="p-5 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="text-base font-semibold tracking-tight text-foreground">
                本地服务端运行时
              </h2>
              <Chip size="sm" variant="soft" color={daemonTone}>
                <StatusDot tone={daemonTone} pulse={serverRunning || serverStarting} />
                <Chip.Label className="ms-1.5">{daemonLabel}</Chip.Label>
              </Chip>
              {serverDir && (
                <Chip size="sm" variant="soft" color="default" className="hidden sm:inline-flex max-w-[360px]">
                  <Chip.Label className="truncate font-mono text-[11px]">{serverDir}</Chip.Label>
                </Chip>
              )}
            </div>
            <p className="text-xs text-muted">
              {serverRunning
                ? serverAttached
                  ? '托管模式：已接入既有独立后台守护进程 · 全链路监听就绪'
                  : '托管模式：Win32 作业对象严格宿主托管 · 关闭窗口策略可在「设置」中调整'
                : '守护状态：待命 · 点击下方按钮一键核验握手证书并拉起 V5 Python 服务端'}
            </p>
          </div>

          {/* 操作按钮组 */}
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant={serverRunning ? 'danger' : 'primary'}
              className="gap-1.5 font-medium"
              isDisabled={isBusy}
              onPress={() => void handleToggleServer()}
            >
              {serverRunning ? (
                <>
                  <Square className="size-3.5 fill-current" />
                  {busyAction === 'toggle' ? '正在停止…' : '终止服务'}
                </>
              ) : (
                <>
                  <Play className="size-3.5 fill-current" />
                  {serverStarting || busyAction === 'toggle' ? '正在启动…' : '初始化并启动'}
                </>
              )}
            </Button>

            <span title="查看实际启动端口的占用进程">
              <Button
                size="sm"
                variant="secondary"
                className="gap-1.5"
                isDisabled={isBusy}
                onPress={() => void handleScanPorts()}
              >
                <Trash2 className="size-3.5 text-danger" />
                {busyAction === 'scan' ? '检查中…' : '端口占用'}
              </Button>
            </span>

            {onOpenCapture && (
              <Button size="sm" variant="secondary" className="gap-1.5" onPress={onOpenCapture}>
                <Radio className={cn('size-3.5', hostState.capture?.running && 'text-accent animate-pulse')} />
                {hostState.capture?.running ? '官服采集中' : '官服抓包'}
              </Button>
            )}

            {onOpenTerminal && (
              <Button size="sm" variant="secondary" className="gap-1.5" onPress={onOpenTerminal}>
                <Terminal className="size-3.5" />
                运行日志
              </Button>
            )}

            <span title="在系统默认浏览器中打开 Web 控制面板">
              <Button
                size="sm"
                variant="ghost"
                className="gap-1.5"
                onPress={() => void openExternalBrowser()}
              >
                <ExternalLink className="size-3.5" />
                浏览器打开
              </Button>
            </span>
          </div>
        </div>

        {/* 5 端口 + CDN 实时拓扑矩阵 */}
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
          {portList.map((info) => {
            const meta = portBadgeMeta(info)
            return (
              <div
                key={info.label}
                className="flex flex-col justify-between gap-1.5 rounded-xl border border-separator/70 bg-surface-secondary/45 px-3.5 py-2.5 transition-colors hover:bg-surface-secondary/75"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-[11px] font-medium text-muted">{info.label}</span>
                  <StatusDot tone={meta.tone} pulse={info.state === 'listening'} />
                </div>
                <div className="text-xs font-semibold tabular-nums text-foreground">
                  {meta.text}
                </div>
              </div>
            )
          })}

          <div className="flex flex-col justify-between gap-1.5 rounded-xl border border-separator/70 bg-surface-secondary/45 px-3.5 py-2.5 transition-colors hover:bg-surface-secondary/75">
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-[11px] font-medium text-muted">CDN 缓存</span>
              <StatusDot tone={ports.cdnReady ? 'success' : 'default'} pulse={serverRunning && ports.cdnReady} />
            </div>
            <div className="text-xs font-semibold text-foreground">
              {serverRunning ? '缓存就绪' : ports.cdnReady ? '目录已挂载' : '待命'}
            </div>
          </div>
        </div>
      </Card>
      <Modal.Root isOpen={conflicts !== null} onOpenChange={(open) => { if (!open) setConflicts(null) }}>
        <Modal.Backdrop className="fixed inset-0 z-[90] flex items-center justify-center bg-black/60 p-4">
          <Modal.Container className="w-full max-w-md">
            <Modal.Dialog className="rounded-2xl border border-separator bg-surface p-5 shadow-2xl">
              <Modal.Header className="pb-3">
                <Modal.Heading className="text-sm font-semibold">启动端口占用</Modal.Heading>
              </Modal.Header>
              <Modal.Body className="max-h-[50vh] overflow-y-auto">
                {conflicts?.length ? (
                  <ul className="divide-y divide-separator text-xs">
                    {conflicts.map((process) => (
                      <li key={process.pid} className="space-y-1 py-2">
                        <div className="flex flex-wrap items-center justify-between gap-1">
                          <span className="font-medium">{process.processName} · PID {process.pid}</span>
                          <span className="text-muted">{process.recoverable ? '可回收' : '仅查看'}</span>
                        </div>
                        <div className="break-words text-muted">
                          {process.bindings.map(({ protocol, address, port }) =>
                            `${protocol} ${address.includes(':') ? `[${address}]` : address}:${port}`,
                          ).join('、')}
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-muted">当前启动端口没有占用。</p>
                )}
              </Modal.Body>
              <Modal.Footer className="flex justify-end gap-2 pt-4">
                <Button size="sm" variant="secondary" onPress={() => setConflicts(null)}>关闭</Button>
                {recoverable?.startedAt && !serverRunning && (
                  <Button size="sm" variant="danger" isDisabled={isBusy} onPress={() => void handleKillPorts()}>
                    {busyAction === 'kill' ? '正在回收…' : `回收 PID ${recoverable.pid}`}
                  </Button>
                )}
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>
    </div>
  )
}
