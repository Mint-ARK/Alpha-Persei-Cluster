import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { Button, Modal } from '@heroui/react'
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-react'
import { THEME_STORAGE_KEY, useTheme, type ThemeMode } from './theme'

export interface HostPortInfo {
  port: number
  label: string
  listening: boolean
  state: 'listening' | 'booting' | 'conflict' | 'free' | 'disabled'
}

export interface HostPortConflict {
  pid: number
  processName: string
  startedAt?: string | null
  recoverable: boolean
  bindings: { protocol: 'TCP' | 'UDP'; address: string; port: number }[]
}

export interface HostVersionOption {
  tag: string
  label: string
}

export interface HostCertState {
  ready: boolean
  rootTrusted: boolean
  inCurrentUser: boolean
  inLocalMachine: boolean
  chainValid: boolean
  requiresRootReplacement: boolean
  badge: string
  thumbprint: string
  rootNotAfter: string
  leafNotAfter: string
  issues: string[]
}

export interface HostHostsState {
  matchedCount: number
  totalCount: number
  status: 'all' | 'partial' | 'none' | 'missing' | 'error' | 'unknown'
  badge: string
  detail: string
  opResult: string
  domains: string[]
}

export type HostCapturePhase =
  | 'idle'
  | 'waiting_login'
  | 'waiting_backhome'
  | 'converting'
  | 'completed'
  | 'failed'
  | 'stopped'

export interface HostCaptureReportSummary {
  scope?: string
  frames?: number
  capture_timestamp?: number | null
  uid?: number
  output?: string
  backup?: string
  integrity?: string
  restored_rows?: Record<string, any>
  unmapped?: Record<string, any>
  unsupported_commands?: number[]
}

export interface HostCaptureState {
  supported?: boolean
  autoTcpSupported?: boolean
  autoTcp?: boolean
  isImport?: boolean
  captureAdapter?: string
  running: boolean
  pid?: number | null
  phase: HostCapturePhase
  withBackhome: boolean
  listenHost: string
  listenPort: number
  upstreamHost: string
  upstreamPort: number
  saveName?: string
  message?: string
  uid?: number | null
  outputPath?: string
  reportPath?: string
  capturePath?: string
  backhomeCapturePath?: string
  backupPath?: string
  reportSummary?: HostCaptureReportSummary | null
  logs?: string[]
}

export interface HostCaptureStartParams {
  autoTcp?: boolean
  upstreamHost: string
  upstreamPort: number
  listenHost: string
  listenPort: number
  withBackhome: boolean
  name?: string
  uid?: number | null
  importPath?: string
}

export interface HostStateSnapshot {
  initialized?: boolean
  serverRunning: boolean
  httpReady?: boolean
  serverAttached: boolean
  serverStarting: boolean
  pid: number | null
  serverDir: string
  pythonPath: string
  consoleBaseUri: string
  reportedConsoleUrl?: string
  activeLiveVersion: string
  busy: {
    redeployingCert: boolean
    preparingCert: boolean
    startingServer: boolean
  }
  ports: {
    gw8102: HostPortInfo
    game8105: HostPortInfo
    https443: HostPortInfo
    web80: HostPortInfo
    battle6105: HostPortInfo
    hasConflict?: boolean
    cdnReady: boolean
  }
  config: {
    clientPath: string
    clientBuild: string
    clientDetectionNote: string
    cdnDir: string
    cdnDriveNote: string
    resVersion: string
    closeAction: 'ask' | 'kill' | 'keep'
    alwaysPlaySplash: boolean
    hasCompletedInitialSplash: boolean
    themeMode?: ThemeMode
    dynamicVersions: HostVersionOption[]
  }
  cert: HostCertState
  hosts: HostHostsState
  capture?: HostCaptureState
  captureListenIps?: string[]
  logs?: string[] | null
}

interface HostNotice {
  tone: 'success' | 'warning' | 'danger' | 'info'
  title: string
  message: string
}

interface WebView2Host {
  postMessage: (message: string) => void
  addEventListener: (type: 'message', listener: (ev: MessageEvent) => void) => void
  removeEventListener: (type: 'message', listener: (ev: MessageEvent) => void) => void
}

function getWebView(): WebView2Host | null {
  if (typeof window === 'undefined') return null
  return ((window as any).chrome?.webview as WebView2Host | undefined) || null
}

interface DesktopHostContextValue {
  isDesktopHost: boolean
  hostState: HostStateSnapshot | null
  hostReady: boolean
  logs: string[]
  callHost: <T = any>(method: string, params?: Record<string, any>) => Promise<T>
  startServer: (overrides?: { clientPath?: string; resVersion?: string }) => Promise<{ started: boolean; reason?: string }>
  stopServer: () => Promise<void>
  scanPorts: () => Promise<{ conflicts: HostPortConflict[] }>
  killPorts: (pid: number, startedAt: string) => Promise<{ killed: number }>
  openExternalBrowser: () => Promise<void>
  clearLogs: () => Promise<void>
  copyLogs: () => Promise<void>
  refreshHostState: () => Promise<void>
  startCapture: (params: HostCaptureStartParams) => Promise<{ started: boolean; reason?: string; capture?: HostCaptureState }>
  stopCapture: () => Promise<{ stopped: boolean; capture?: HostCaptureState }>
  refreshCaptureStatus: () => Promise<HostCaptureState>
}

const DesktopHostContext = createContext<DesktopHostContextValue>({
  isDesktopHost: false,
  hostState: null,
  hostReady: false,
  logs: [],
  callHost: async () => {
    throw new Error('非桌面宿主环境')
  },
  startServer: async () => ({ started: false, reason: '非桌面宿主环境' }),
  stopServer: async () => {},
  scanPorts: async () => ({ conflicts: [] }),
  killPorts: async () => ({ killed: 0 }),
  openExternalBrowser: async () => {},
  clearLogs: async () => {},
  copyLogs: async () => {},
  refreshHostState: async () => {},
  startCapture: async () => ({ started: false, reason: '非桌面宿主环境' }),
  stopCapture: async () => ({ stopped: false }),
  refreshCaptureStatus: async () => {
    throw new Error('非桌面宿主环境')
  },
})

export function DesktopHostProvider({ children }: { children: ReactNode }) {
  const { mode, setMode, resolved } = useTheme()
  const webview = getWebView()
  const isDesktopHost = Boolean(webview)
  const adoptedHostThemeRef = useRef(false)

  const [hostState, setHostState] = useState<HostStateSnapshot | null>(null)
  const [hostReady, setHostReady] = useState(false)
  const [logs, setLogs] = useState<string[]>([])
  const [notice, setNotice] = useState<HostNotice | null>(null)

  const pendingRef = useRef(
    new Map<string, { resolve: (val: any) => void; reject: (err: Error) => void }>(),
  )
  const seqRef = useRef(0)

  const callHost = useCallback(<T = any,>(method: string, params?: Record<string, any>): Promise<T> => {
    const wv = getWebView()
    if (!wv) {
      return Promise.reject(new Error('当前不在桌面启动壳环境中'))
    }
    const id = `req-${++seqRef.current}-${Date.now()}`
    return new Promise<T>((resolve, reject) => {
      pendingRef.current.set(id, { resolve, reject })
      wv.postMessage(JSON.stringify({ id, method, params: params || {} }))
    })
  }, [])

  useEffect(() => {
    if (!webview) return

    const onMessage = (ev: MessageEvent) => {
      let msg: any = ev.data
      if (typeof msg === 'string') {
        try {
          msg = JSON.parse(msg)
        } catch {
          return
        }
      }
      if (!msg || typeof msg !== 'object') return

      // 1. RPC 响应
      if (typeof msg.id === 'string') {
        const pending = pendingRef.current.get(msg.id)
        if (pending) {
          pendingRef.current.delete(msg.id)
          if (msg.ok) pending.resolve(msg.data)
          else pending.reject(new Error(msg.error || '宿主调用失败'))
        }
        return
      }

      // 2. 宿主事件推送
      if (msg.event === 'state' && msg.data) {
        const next = msg.data as HostStateSnapshot
        if (next.consoleBaseUri) {
          ;(window as any).__LOCAL_SERVER_API_BASE__ = next.consoleBaseUri
        }
        setHostState(next)
        setHostReady(true)
      } else if (msg.event === 'capture_state' && msg.data) {
        const nextCapture = msg.data as HostCaptureState
        setHostState((prev) => (prev ? { ...prev, capture: nextCapture } : prev))
      } else if (msg.event === 'logs_append' && Array.isArray(msg.data?.lines)) {
        const incoming = msg.data.lines as string[]
        if (incoming.length > 0) {
          setLogs((prev) => {
            const merged = [...prev, ...incoming]
            return merged.length > 2500 ? merged.slice(-2500) : merged
          })
        }
      } else if (msg.event === 'logs_cleared') {
        setLogs([])
      } else if (msg.event === 'server_http_ready') {
        window.dispatchEvent(new Event('desktop-server-http-ready'))
      } else if (msg.event === 'notice' && msg.data) {
        setNotice(msg.data as HostNotice)
      }
    }

    webview.addEventListener('message', onMessage)

    callHost<HostStateSnapshot>('host.getState')
      .then((snapshot) => {
        if (snapshot.consoleBaseUri) {
          ;(window as any).__LOCAL_SERVER_API_BASE__ = snapshot.consoleBaseUri
        }
        setHostState(snapshot)
        if (Array.isArray(snapshot.logs)) {
          setLogs(snapshot.logs)
        }
        setHostReady(true)
      })
      .catch(() => {
        setHostReady(true)
      })

    return () => {
      webview.removeEventListener('message', onMessage)
      pendingRef.current.forEach(({ reject }) => reject(new Error('桥接已卸载')))
      pendingRef.current.clear()
    }
  }, [webview, callHost])

  // 首次同步宿主持久化主题配置（仅当本地尚无手动持久化记录时回填）
  useEffect(() => {
    if (!isDesktopHost || adoptedHostThemeRef.current) return
    const hostMode = hostState?.config?.themeMode
    if (!hostMode) return
    adoptedHostThemeRef.current = true
    try {
      const stored = window.localStorage.getItem(THEME_STORAGE_KEY)
      if (stored !== 'light' && stored !== 'dark' && stored !== 'system') {
        setMode(hostMode)
      }
    } catch {
      // ignore storage errors
    }
  }, [isDesktopHost, hostState?.config?.themeMode, setMode])

  // 将 HeroUI 当前浅/深色主题及模式（含跟随系统）同步到 WinUI 标题栏与配置
  useEffect(() => {
    if (!isDesktopHost) return
    void callHost('theme.sync', { mode, theme: resolved }).catch(() => undefined)
  }, [isDesktopHost, mode, resolved, callHost])

  const refreshHostState = useCallback(async () => {
    if (!isDesktopHost) return
    const snapshot = await callHost<HostStateSnapshot>('host.getState')
    if (snapshot.consoleBaseUri) {
      ;(window as any).__LOCAL_SERVER_API_BASE__ = snapshot.consoleBaseUri
    }
    setHostState(snapshot)
  }, [isDesktopHost, callHost])

  const startServer = useCallback(
    async (overrides?: { clientPath?: string; resVersion?: string }) => {
      const res = await callHost<{ started: boolean; reason?: string }>('server.start', overrides)
      if (!res.started && res.reason) {
        setNotice({
          tone: 'warning',
          title: '无法启动本地服务端',
          message: res.reason,
        })
      }
      return res
    },
    [callHost],
  )

  const stopServer = useCallback(async () => {
    await callHost('server.stop')
  }, [callHost])

  const scanPorts = useCallback(async () => {
    return callHost<{ conflicts: HostPortConflict[] }>('server.scanPorts')
  }, [callHost])

  const killPorts = useCallback(async (pid: number, startedAt: string) => {
    return callHost<{ killed: number }>('server.killPorts', { pid, startedAt })
  }, [callHost])

  const openExternalBrowser = useCallback(async () => {
    await callHost('server.openBrowser')
  }, [callHost])

  const clearLogs = useCallback(async () => {
    await callHost('logs.clear')
    setLogs([])
  }, [callHost])

  const copyLogs = useCallback(async () => {
    await callHost('logs.copy')
  }, [callHost])

  const startCapture = useCallback(
    async (params: HostCaptureStartParams) => {
      const res = await callHost<{ started: boolean; reason?: string; capture?: HostCaptureState }>(
        params.importPath ? 'capture.import' : 'capture.start',
        params.importPath ? { path: params.importPath, name: params.name, uid: params.uid } : params,
      )
      if (res.capture) {
        setHostState((prev) => (prev ? { ...prev, capture: res.capture } : prev))
      }
      return res
    },
    [callHost],
  )

  const stopCapture = useCallback(async () => {
    const res = await callHost<{ stopped: boolean; capture?: HostCaptureState }>('capture.stop')
    if (res.capture) {
      setHostState((prev) => (prev ? { ...prev, capture: res.capture } : prev))
    }
    return res
  }, [callHost])

  const refreshCaptureStatus = useCallback(async () => {
    const capture = await callHost<HostCaptureState>('capture.status')
    setHostState((prev) => (prev ? { ...prev, capture } : prev))
    return capture
  }, [callHost])

  const noticeIcon =
    notice?.tone === 'success' ? (
      <CheckCircle2 className="size-5 text-success shrink-0" />
    ) : notice?.tone === 'danger' ? (
      <XCircle className="size-5 text-danger shrink-0" />
    ) : notice?.tone === 'warning' ? (
      <AlertTriangle className="size-5 text-warning shrink-0" />
    ) : (
      <Info className="size-5 text-accent shrink-0" />
    )

  return (
    <DesktopHostContext.Provider
      value={{
        isDesktopHost,
        hostState,
        hostReady,
        logs,
        callHost,
        startServer,
        stopServer,
        scanPorts,
        killPorts,
        openExternalBrowser,
        clearLogs,
        copyLogs,
        refreshHostState,
        startCapture,
        stopCapture,
        refreshCaptureStatus,
      }}
    >
      {children}

      {/* 宿主重要通知弹窗（HeroUI Modal 统一呈现，替代系统原生弹窗） */}
      <Modal.Root isOpen={Boolean(notice)} onOpenChange={(open) => { if (!open) setNotice(null) }}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-md pointer-events-none">
            <Modal.Dialog className="w-full pointer-events-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl space-y-4">
              <Modal.Header className="flex items-start justify-between gap-3">
                <div className="flex items-center gap-2.5 min-w-0">
                  {noticeIcon}
                  <Modal.Heading className="text-base font-semibold truncate">
                    {notice?.title}
                  </Modal.Heading>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  isIconOnly
                  aria-label="关闭"
                  onPress={() => setNotice(null)}
                >
                  <X className="size-4" />
                </Button>
              </Modal.Header>
              <Modal.Body>
                <p className="text-sm leading-6 text-muted">{notice?.message}</p>
              </Modal.Body>
              <Modal.Footer className="flex justify-end">
                <Button size="sm" variant="primary" onPress={() => setNotice(null)}>
                  知道了
                </Button>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>
    </DesktopHostContext.Provider>
  )
}

export function useDesktopHost() {
  return useContext(DesktopHostContext)
}
