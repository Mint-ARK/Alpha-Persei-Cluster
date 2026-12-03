import { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Database,
  FileInput,
  FileJson,
  Home,
  Loader2,
  Play,
  Radio,
  RefreshCw,
  ShieldAlert,
  Square,
  Terminal,
  XCircle,
} from 'lucide-react'
import { Button, Card, Chip, Description, Input, Label, TextField, cn } from '@heroui/react'
import { DataList, DataRow, IconBadge, PageHeader, Section, StatusDot, type Tone } from '../components/kit'
import { useDesktopHost, type HostCapturePhase } from '../lib/desktopHost'
import { useServer } from '../lib/serverContext'
import { acceptUidInput, saveNameLength, SAVE_NAME_MAX_CHARS, UID_MAX_DIGITS } from '../lib/saveForm'
import { toast } from '../lib/toast'

const STORAGE_KEY = 'v5_login_capture_prefs_v1'

interface StoredCapturePrefs {
  autoTcp: boolean
  upstreamHost: string
  upstreamPort: string
  listenHost: string
  listenPort: string
  withBackhome: boolean
}

const DEFAULT_PREFS: StoredCapturePrefs = {
  autoTcp: true,
  upstreamHost: '47.117.254.115',
  upstreamPort: '8105',
  listenHost: '127.0.0.1',
  listenPort: '18105',
  withBackhome: false,
}

function loadPrefs(): StoredCapturePrefs {
  if (typeof window === 'undefined') return DEFAULT_PREFS
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_PREFS
    const parsed = JSON.parse(raw)
    return {
      autoTcp: parsed.autoTcp !== false,
      upstreamHost: typeof parsed.upstreamHost === 'string' && parsed.upstreamHost.trim() ? parsed.upstreamHost : DEFAULT_PREFS.upstreamHost,
      upstreamPort: typeof parsed.upstreamPort === 'string' && parsed.upstreamPort.trim() ? parsed.upstreamPort : DEFAULT_PREFS.upstreamPort,
      listenHost: typeof parsed.listenHost === 'string' && parsed.listenHost.trim() ? parsed.listenHost : DEFAULT_PREFS.listenHost,
      listenPort: typeof parsed.listenPort === 'string' && parsed.listenPort.trim() ? parsed.listenPort : DEFAULT_PREFS.listenPort,
      withBackhome: Boolean(parsed.withBackhome),
    }
  } catch {
    return DEFAULT_PREFS
  }
}

function isValidIpv4(value: string): boolean {
  const parts = value.trim().split('.')
  if (parts.length !== 4) return false
  const nums = parts.map((p) => (/^\d+$/.test(p) ? Number(p) : -1))
  if (nums.some((n) => n < 0 || n > 255)) return false
  if (nums.every((n) => n === 0)) return false
  if (nums[0] >= 224 && nums[0] <= 239) return false
  return true
}

function parsePort(value: string): number | null {
  if (!/^\d+$/.test(value.trim())) return null
  const num = Number(value.trim())
  return Number.isInteger(num) && num >= 1 && num <= 65535 ? num : null
}

function validateCaptureSaveName(raw: string): string {
  const trimmed = raw.trim()
  if (!trimmed) return ''
  const stem = trimmed.toLowerCase().endsWith('.db') ? trimmed.slice(0, -3) : trimmed
  if (!stem) return '存档名称无效'
  if (saveNameLength(trimmed) > SAVE_NAME_MAX_CHARS) return `存档名称最多 ${SAVE_NAME_MAX_CHARS} 个字符（不含 .db 后缀）`
  if (/[<>:"/\\|?*]/.test(trimmed) || trimmed.endsWith('.')) return '存档名称不能包含路径或系统保留符号'
  const lower = stem.toLowerCase()
  if (stem.startsWith('.') || stem.startsWith('_') || lower.startsWith('test_') || lower.includes('_bak_') || lower.includes('_backup_')) {
    return '不能以 . / _ / test_ 开头或包含 _bak_ / _backup_'
  }
  return ''
}

function phaseMeta(phase: HostCapturePhase): { label: string; tone: Tone } {
  switch (phase) {
    case 'waiting_login':
      return { label: '等待登录', tone: 'accent' }
    case 'waiting_backhome':
      return { label: '账号快照完成／请进自己的后宅', tone: 'warning' }
    case 'converting':
      return { label: '转档中', tone: 'accent' }
    case 'completed':
      return { label: '完成', tone: 'success' }
    case 'failed':
      return { label: '失败', tone: 'danger' }
    case 'stopped':
      return { label: '已停止', tone: 'default' }
    default:
      return { label: '待命', tone: 'default' }
  }
}

function CopyPathRow({
  label,
  value,
  badge,
  copiedKey,
  onCopy,
}: {
  label: string
  value: string
  badge?: string
  copiedKey: string | null
  onCopy: (key: string, val: string) => void
}) {
  if (!value) return null
  const isCopied = copiedKey === label
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-separator/80 bg-default/35 px-3.5 py-2.5">
      <div className="min-w-0 flex-1 space-y-0.5">
        <div className="flex items-center gap-2 text-xs font-medium text-muted">
          <span>{label}</span>
          {badge && (
            <Chip size="sm" variant="soft" color="accent">
              <Chip.Label>{badge}</Chip.Label>
            </Chip>
          )}
        </div>
        <div className="break-all font-mono text-xs text-foreground">{value}</div>
      </div>
      <Button size="sm" variant="secondary" className="shrink-0 gap-1.5" onPress={() => onCopy(label, value)}>
        {isCopied ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
        {isCopied ? '已复制' : '复制路径'}
      </Button>
    </div>
  )
}

export default function LoginCapturePanel() {
  const {
    isDesktopHost,
    hostState,
    callHost,
    startCapture,
    stopCapture,
    refreshCaptureStatus,
  } = useDesktopHost()
  const { isOnline, refreshSaves } = useServer()

  const initial = useMemo(loadPrefs, [])
  const [autoTcp, setAutoTcp] = useState(initial.autoTcp)
  const [upstreamHost, setUpstreamHost] = useState(initial.upstreamHost)
  const [upstreamPort, setUpstreamPort] = useState(initial.upstreamPort)
  const [listenHost, setListenHost] = useState(initial.listenHost)
  const [listenPort, setListenPort] = useState(initial.listenPort)
  const [withBackhome, setWithBackhome] = useState(initial.withBackhome)
  const [saveName, setSaveName] = useState('')
  const [uidDraft, setUidDraft] = useState('')
  const [mode, setMode] = useState<'capture' | 'import'>('capture')
  const [importPath, setImportPath] = useState('')
  const [busyAction, setBusyAction] = useState<'start' | 'stop' | 'refresh' | 'pick' | null>(null)
  const [copiedKey, setCopiedKey] = useState<string | null>(null)

  useEffect(() => {
    try {
      window.localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ autoTcp, upstreamHost, upstreamPort, listenHost, listenPort, withBackhome }),
      )
    } catch {
      // ignore storage errors
    }
  }, [autoTcp, upstreamHost, upstreamPort, listenHost, listenPort, withBackhome])

  if (!isDesktopHost) {
    return (
      <Card className="p-6">
        <p className="text-sm text-muted">官服登录抓包转档仅在 Local Server 桌面启动壳中可用。</p>
      </Card>
    )
  }

  const capture = hostState?.capture
  const bridgeSupported = Boolean(capture?.supported)
  const automatic = Boolean(capture?.autoTcpSupported) && autoTcp
  const isRunning = Boolean(capture?.running)
  const importMode = isRunning ? Boolean(capture?.isImport) : mode === 'import'
  const phase: HostCapturePhase = capture?.phase || 'idle'
  const meta = phaseMeta(phase)
  const candidateIps = hostState?.captureListenIps?.length ? hostState.captureListenIps : ['127.0.0.1']

  const parsedUpstreamPort = parsePort(upstreamPort)
  const parsedListenPort = parsePort(listenPort)
  const nameError = validateCaptureSaveName(saveName)
  const uidError = uidDraft && !acceptUidInput(uidDraft) ? `UID 须为 1–${UID_MAX_DIGITS} 位正整数，不能以 0 开头` : ''
  const relayError = !upstreamHost.trim() || /\s/.test(upstreamHost.trim())
    ? '请填写有效的官服上游地址（IP 或域名）'
    : parsedUpstreamPort === null
      ? '官服上游端口须为 1–65535 的整数'
      : !isValidIpv4(listenHost)
        ? '本机监听地址须为有效的非 0.0.0.0 IPv4 地址（如 127.0.0.1 或局域网 IP）'
        : parsedListenPort === null
          ? '本机监听端口须为 1–65535 的整数'
          : ''
  const importError = !importPath ? '请选择抓包文件' : !uidDraft.trim() ? '请填写本地 UID' : ''
  const formError = nameError || uidError || (importMode ? importError : automatic ? '' : relayError)

  const hostsHijacked = hostState?.hosts?.status === 'all' || hostState?.hosts?.status === 'partial'
  const serverRunning = Boolean(hostState?.serverRunning)

  const handleCopy = async (key: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      setCopiedKey(key)
      setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1600)
    } catch {
      toast.danger('复制到剪贴板失败')
    }
  }

  const handlePickCapture = async () => {
    setBusyAction('pick')
    try {
      const result = await callHost<{ path: string | null }>('capture.pickFile')
      if (result.path) setImportPath(result.path)
    } catch (err: any) {
      toast.danger(err?.message || '无法打开抓包文件选取器')
    } finally {
      setBusyAction(null)
    }
  }

  const handleStart = async () => {
    if (!bridgeSupported || isRunning || formError) return
    setBusyAction('start')
    try {
      const res = await startCapture({
        autoTcp: automatic,
        upstreamHost: automatic ? '' : upstreamHost.trim(),
        upstreamPort: automatic ? 0 : (parsedUpstreamPort ?? 0),
        listenHost: automatic ? '' : listenHost.trim(),
        listenPort: automatic ? 0 : (parsedListenPort ?? 0),
        withBackhome,
        name: saveName.trim() || undefined,
        uid: uidDraft.trim() ? Number(uidDraft.trim()) : null,
        importPath: importMode ? importPath : undefined,
      })
      if (!res.started) {
        toast.warning(res.reason || (importMode ? '无法开始导入' : '无法启动采集'))
      } else {
        if (importMode) toast.info('已提交文件导入')
        else toast.success(automatic ? '正在准备自动 TCP 采集' : `已开启官服抓包监听 ${listenHost.trim()}:${parsedListenPort}`)
      }
    } catch (err: any) {
      toast.danger(err?.message || (importMode ? '启动导入失败' : '启动抓包失败'))
    } finally {
      setBusyAction(null)
    }
  }

  const handleStop = async () => {
    if (!bridgeSupported || !isRunning) return
    setBusyAction('stop')
    try {
      const res = await stopCapture()
      if (res.stopped) toast.info('已停止当前任务')
    } catch (err: any) {
      toast.danger(err?.message || '停止任务失败')
    } finally {
      setBusyAction(null)
    }
  }

  const handleRefreshStatus = async () => {
    if (!bridgeSupported) return
    setBusyAction('refresh')
    try {
      await refreshCaptureStatus()
    } catch (err: any) {
      toast.danger(err?.message || '刷新采集状态失败')
    } finally {
      setBusyAction(null)
    }
  }

  const showingImportProgress = phase === 'idle' ? importMode : Boolean(capture?.isImport)
  const activeBackhomeFlow = isRunning ? Boolean(capture?.withBackhome) : withBackhome
  const steps = showingImportProgress
    ? [
        { key: 'converting', label: '导入中' },
        { key: 'done', label: phase === 'failed' ? '失败' : '完成' },
      ]
    : activeBackhomeFlow
    ? [
        { key: 'waiting_login', label: '等待登录' },
        { key: 'waiting_backhome', label: '账号快照完成／请进自己的后宅' },
        { key: 'converting', label: '转档中' },
        { key: 'done', label: phase === 'failed' ? '失败' : '完成' },
      ]
    : [
        { key: 'waiting_login', label: '等待登录' },
        { key: 'converting', label: '转档中' },
        { key: 'done', label: phase === 'failed' ? '失败' : '完成' },
      ]

  const activeIndex = steps.findIndex((step) => step.key === (
    phase === 'completed' || phase === 'failed' ? 'done' : phase
  ))

  const summary = capture?.reportSummary
  const restoredEntries = summary?.restored_rows ? Object.entries(summary.restored_rows) : []
  const unmappedEntries = summary?.unmapped
    ? Object.entries(summary.unmapped).filter(([, v]) => {
        if (Array.isArray(v)) return v.length > 0
        if (v && typeof v === 'object') return Object.keys(v).length > 0
        return Boolean(v)
      })
    : []

  return (
    <div className="space-y-6">
      <PageHeader
        title="官服转档"
        description="实时抓包或导入已有抓包，生成可在 V5 区服列表选择的新存档。"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Chip size="sm" variant="soft" color={meta.tone}>
              <StatusDot tone={meta.tone} pulse={phase === 'waiting_login' || phase === 'waiting_backhome' || phase === 'converting'} />
              <Chip.Label className="ms-1.5">{meta.label}</Chip.Label>
            </Chip>
            <Button
              size="sm"
              variant="secondary"
              className="gap-1.5"
              isDisabled={!bridgeSupported || busyAction !== null}
              onPress={handleRefreshStatus}
            >
              <RefreshCw className={cn('size-3.5', busyAction === 'refresh' && 'animate-spin')} />
              刷新状态
            </Button>
          </div>
        }
      />

      <div className="flex flex-wrap gap-2" role="group" aria-label="转档方式">
        <Button
          variant={importMode ? 'secondary' : 'primary'}
          aria-pressed={!importMode}
          isDisabled={isRunning || busyAction !== null}
          onPress={() => setMode('capture')}
        >
          <Radio className="size-4" /> 实时抓包
        </Button>
        <Button
          variant={importMode ? 'primary' : 'secondary'}
          aria-pressed={importMode}
          isDisabled={isRunning || busyAction !== null}
          onPress={() => setMode('import')}
        >
          <FileInput className="size-4" /> 导入已有抓包
        </Button>
      </div>

      {!bridgeSupported && (
        <Card className="border border-warning/50 bg-warning-soft/30 p-4">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" />
            <div className="space-y-1 text-xs">
              <div className="font-semibold text-foreground">等待桌面宿主桥接命令接入</div>
              <p className="text-muted">
                当前宿主状态未上报 <code className="font-mono">capture.supported = true</code>（对应 <code className="font-mono">capture.start / capture.status / capture.stop</code>），已按预留协议禁用执行按钮。
              </p>
            </div>
          </div>
        </Card>
      )}

      {!importMode && (hostsHijacked || serverRunning) && (
        <Card className="border border-warning/45 bg-surface p-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex min-w-0 flex-1 items-start gap-3">
              <ShieldAlert className="mt-0.5 size-4 shrink-0 text-warning" />
              <div className="space-y-1 text-xs leading-5">
                <div className="font-semibold text-foreground">抓包前环境自检提醒</div>
                {hostsHijacked && (
                  <p className="text-muted">
                    检测到本机 HOSTS 仍有 {hostState?.hosts.matchedCount}/{hostState?.hosts.totalCount} 条官方域名指向 <code className="font-mono">127.0.0.1</code>。若使用本机 PC 官服客户端抓包，请先暂时移除 HOSTS 重定向再启动客户端；手机局域网抓包不受本机 HOSTS 影响。
                  </p>
                )}
                {serverRunning && (
                  <p className="text-muted">
                    V5 本地服务端当前正在运行；连接真实官服抓包时通常需先停止本地服务端，避免客户端误连本地。
                  </p>
                )}
              </div>
            </div>
            {hostsHijacked && (
              <Button
                size="sm"
                variant="secondary"
                onPress={() => window.dispatchEvent(new CustomEvent('nav-to-tab', { detail: 'settings' }))}
              >
                前往设置管理 HOSTS
              </Button>
            )}
          </div>
        </Card>
      )}

      <Section
        title={importMode ? '导入选项' : '采集选项'}
        description={importMode
          ? '登录和后宅合并抓包均可导入。报告保存在 v5_server/logs/captures/。'
          : '新存档保存在 v5_server/，原始抓包和转档报告保存在 v5_server/logs/captures/。'}
      >
        <Card className="space-y-5 p-5">
          {importMode && (
            <div className="space-y-2">
              <Button
                variant="secondary"
                isDisabled={!bridgeSupported || isRunning || busyAction !== null}
                onPress={handlePickCapture}
              >
                {busyAction === 'pick' ? <Loader2 className="size-4 animate-spin" /> : <FileInput className="size-4" />}
                {importPath ? '更换抓包文件' : '选择抓包文件'}
              </Button>
              <p className="break-all text-xs text-muted">{importPath || '支持 .bin 和 .backhome.bin'}</p>
            </div>
          )}
          {!importMode && capture?.autoTcpSupported && (
            <div className="space-y-2">
              <Label>TCP 连接方式</Label>
              <div className="flex flex-wrap gap-2">
                <Button variant={automatic ? 'primary' : 'secondary'} aria-pressed={automatic} isDisabled={isRunning || busyAction !== null} onPress={() => setAutoTcp(true)}>
                  自动 TCP（本机 PC）
                </Button>
                <Button variant={automatic ? 'secondary' : 'primary'} aria-pressed={!automatic} isDisabled={isRunning || busyAction !== null} onPress={() => setAutoTcp(false)}>
                  手动中转
                </Button>
              </div>
              {automatic && <p className="text-xs text-muted">使用 Windows 自带采集能力自动识别本机游戏连接，需要以管理员身份运行启动壳。</p>}
            </div>
          )}
          {!importMode && <div className="space-y-2">
            <Label>采集模式</Label>
            <div className="grid gap-3 md:grid-cols-2">
              <button
                type="button"
                disabled={isRunning || busyAction !== null}
                onClick={() => setWithBackhome(false)}
                className={cn(
                  'flex items-start gap-3 rounded-2xl border p-4 text-left transition',
                  !withBackhome
                    ? 'border-accent bg-accent-soft/35 ring-1 ring-accent'
                    : 'border-separator/80 bg-default/25 hover:bg-default/45',
                  (isRunning || busyAction !== null) && 'cursor-not-allowed opacity-60',
                )}
              >
                <IconBadge icon={Radio} tone={!withBackhome ? 'accent' : 'default'} size="sm" />
                <div className="min-w-0 space-y-1">
                  <div className="text-sm font-semibold text-foreground">仅抓登录（推荐快速转档）</div>
                  <p className="text-xs leading-5 text-muted">
                    客户端发出 <code className="font-mono">10200</code> 后开始录制，收到 <code className="font-mono">10201</code> 后立即自动保存并生成新档。
                  </p>
                </div>
              </button>

              <button
                type="button"
                disabled={isRunning || busyAction !== null}
                onClick={() => setWithBackhome(true)}
                className={cn(
                  'flex items-start gap-3 rounded-2xl border p-4 text-left transition',
                  withBackhome
                    ? 'border-accent bg-accent-soft/35 ring-1 ring-accent'
                    : 'border-separator/80 bg-default/25 hover:bg-default/45',
                  (isRunning || busyAction !== null) && 'cursor-not-allowed opacity-60',
                )}
              >
                <IconBadge icon={Home} tone={withBackhome ? 'accent' : 'default'} size="sm" />
                <div className="min-w-0 space-y-1">
                  <div className="text-sm font-semibold text-foreground">登录 + 同时抓后宅（--with-backhome）</div>
                  <p className="text-xs leading-5 text-muted">
                    收到 <code className="font-mono">10201</code> 保存账号快照后保持监听，等待进自己后宅收到 <code className="font-mono">58003</code> 再合并转档。
                  </p>
                </div>
              </button>
            </div>
          </div>}

          {!importMode && !automatic && (
            <div className="grid gap-4 md:grid-cols-2">
              <TextField
                fullWidth
                value={upstreamHost}
                isDisabled={isRunning || busyAction !== null}
                onChange={setUpstreamHost}
              >
                <Label>官服游戏 TCP 上游地址</Label>
                <Input placeholder="例如 47.117.254.115" autoComplete="off" spellCheck={false} />
                <Description>客户端选区后实际连接的官方游戏服 IP 或域名</Description>
              </TextField>

              <TextField
                fullWidth
                value={upstreamPort}
                isDisabled={isRunning || busyAction !== null}
                onChange={(val) => { if (/^\d*$/.test(val) && val.length <= 5) setUpstreamPort(val) }}
              >
                <Label>官服游戏 TCP 上游端口</Label>
                <Input inputMode="numeric" placeholder="8105" autoComplete="off" />
                <Description>通常为 8105（范围 1–65535）</Description>
              </TextField>

              <div className="space-y-2">
                <TextField
                  fullWidth
                  value={listenHost}
                  isDisabled={isRunning || busyAction !== null}
                  onChange={setListenHost}
                >
                  <Label>本机监听 IPv4</Label>
                  <Input placeholder="127.0.0.1" autoComplete="off" spellCheck={false} />
                  <Description>PC 本机抓包选 127.0.0.1；局域网手机连接请选择下方本机局域网 IP</Description>
                </TextField>
                {candidateIps.length > 1 && (
                  <div className="flex flex-wrap gap-1.5">
                    {candidateIps.map((ip) => (
                      <Button
                        key={ip}
                        size="sm"
                        variant={listenHost.trim() === ip ? 'primary' : 'secondary'}
                        isDisabled={isRunning || busyAction !== null}
                        onPress={() => setListenHost(ip)}
                      >
                        {ip}
                      </Button>
                    ))}
                  </div>
                )}
              </div>

              <TextField
                fullWidth
                value={listenPort}
                isDisabled={isRunning || busyAction !== null}
                onChange={(val) => { if (/^\d*$/.test(val) && val.length <= 5) setListenPort(val) }}
              >
                <Label>本机监听端口</Label>
                <Input inputMode="numeric" placeholder="18105" autoComplete="off" />
                <Description>默认 18105，需与 Mihomo / 代理分流目标端口一致</Description>
              </TextField>
            </div>
          )}

          <div className="grid gap-4 md:grid-cols-2">
            <TextField
              fullWidth
              value={saveName}
              isDisabled={isRunning || busyAction !== null}
              onChange={setSaveName}
            >
              <Label>新存档名称（可选）</Label>
              <Input maxLength={(SAVE_NAME_MAX_CHARS + 3) * 2} placeholder="留空自动命名：导入存档_YYYYMMDD_HHMMSS" />
              <Description>
                {saveNameLength(saveName)}/{SAVE_NAME_MAX_CHARS} 字符，自动补齐 .db 后缀
              </Description>
            </TextField>

            <TextField
              fullWidth
              value={uidDraft}
              isDisabled={isRunning || busyAction !== null}
              onChange={(val) => { if (acceptUidInput(val)) setUidDraft(val) }}
            >
              <Label>{importMode ? '本地 UID（必填）' : '指定本地 UID（可选）'}</Label>
              <Input
                inputMode="numeric"
                maxLength={UID_MAX_DIGITS}
                placeholder={importMode ? '输入新档使用的 UID' : '留空沿用官服账号 UID'}
                autoComplete="off"
              />
              <Description>{importMode
                ? '请填写 1–12 位正整数，已占用的 UID 会拒绝导入。'
                : '仅当需要固定本地 UID 时填写（1–12 位正整数）'}</Description>
            </TextField>
          </div>

          {(nameError || uidError || (!importMode && formError)) && (
            <p role="alert" className="text-xs font-medium text-danger">{formError}</p>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <div className="text-xs text-muted">
              {importMode ? null : automatic ? (
                capture?.autoTcp && capture.upstreamHost
                  ? <span>游戏连接 {capture.upstreamHost}:{capture.upstreamPort} · {capture.captureAdapter}</span>
                  : <span>开始后等待本机 PC 客户端重新登录</span>
              ) : (
                <span className="font-mono text-foreground">{listenHost.trim()}:{listenPort.trim()} → {upstreamHost.trim()}:{upstreamPort.trim()}</span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="primary"
                className="gap-1.5"
                isDisabled={!bridgeSupported || isRunning || busyAction !== null || Boolean(formError)}
                onPress={handleStart}
              >
                {busyAction === 'start' ? <Loader2 className="size-4 animate-spin" /> : <Play className="size-4" />}
                {importMode ? '开始导入' : '开始采集抓包'}
              </Button>
              <Button
                variant="danger-soft"
                className="gap-1.5"
                isDisabled={!bridgeSupported || !isRunning || busyAction !== null}
                onPress={handleStop}
              >
                {busyAction === 'stop' ? <Loader2 className="size-4 animate-spin" /> : <Square className="size-4" />}
                {importMode ? '停止导入' : '停止采集'}
              </Button>
            </div>
          </div>
        </Card>
      </Section>

      <Section title="转档进度与结果">
        <Card className="space-y-5 p-5">
          {/* 步骤条 */}
          <div className={cn('grid gap-2.5', showingImportProgress ? 'sm:grid-cols-2' : activeBackhomeFlow ? 'sm:grid-cols-4' : 'sm:grid-cols-3')}>
            {steps.map((step, idx) => {
              const isFailedStep = phase === 'failed' && idx === steps.length - 1
              const isCompletedStep = phase === 'completed' || (activeIndex > idx && phase !== 'idle' && phase !== 'stopped')
              const isActiveStep = activeIndex === idx && phase !== 'completed' && phase !== 'failed'
              const stepTone: Tone = isFailedStep
                ? 'danger'
                : isCompletedStep
                  ? 'success'
                  : isActiveStep
                    ? step.key === 'waiting_backhome'
                      ? 'warning'
                      : 'accent'
                    : 'default'
              return (
                <div
                  key={step.key}
                  className={cn(
                    'flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-xs',
                    isActiveStep || isCompletedStep || isFailedStep
                      ? 'border-separator bg-default/45 font-medium text-foreground'
                      : 'border-separator/60 bg-default/20 text-muted',
                  )}
                >
                  <StatusDot tone={stepTone} pulse={isActiveStep} />
                  <span className="truncate">{idx + 1}. {step.label}</span>
                </div>
              )
            })}
          </div>

          {/* 实时状态卡 */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-separator/80 bg-default/30 px-4 py-3">
            <div className="flex min-w-0 items-center gap-3">
              {phase === 'completed' ? (
                <CheckCircle2 className="size-5 shrink-0 text-success" />
              ) : phase === 'failed' ? (
                <XCircle className="size-5 shrink-0 text-danger" />
              ) : phase === 'waiting_backhome' ? (
                <Home className="size-5 shrink-0 text-warning" />
              ) : isRunning ? (
                <Loader2 className="size-5 shrink-0 animate-spin text-accent" />
              ) : (
                <Database className="size-5 shrink-0 text-muted" />
              )}
              <div className="min-w-0 space-y-0.5">
                <div className="text-sm font-semibold text-foreground">{meta.label}</div>
                <p className="break-all text-xs text-muted">
                  {capture?.message || '点击「开始采集抓包」后，引导客户端游戏 TCP 经过本机监听端点即可开始录制。'}
                </p>
              </div>
            </div>
            {capture?.pid && (
              <Chip size="sm" variant="soft" color="default">
                <Chip.Label className="font-mono">PID {capture.pid}</Chip.Label>
              </Chip>
            )}
          </div>

          {phase === 'waiting_login' && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-accent/40 bg-accent-soft/25 px-4 py-2.5 text-xs">
              {capture?.autoTcp ? (
                <span className="text-foreground">{capture.message || '等待自动 TCP 就绪。'}</span>
              ) : (
                <>
                <span className="text-foreground">
                  请将客户端的游戏 TCP 流量引向 <code className="font-mono font-semibold">{capture?.listenHost || listenHost}:{capture?.listenPort || listenPort}</code> 并正常登录官服。
                </span>
                <Button
                  size="sm"
                  variant="secondary"
                  onPress={() => handleCopy('监听端点', `${capture?.listenHost || listenHost}:${capture?.listenPort || listenPort}`)}
                >
                  {copiedKey === '监听端点' ? '已复制端点' : '复制监听地址'}
                </Button>
                </>
              )}
            </div>
          )}

          {phase === 'waiting_backhome' && (
            <div className="rounded-xl border border-warning/50 bg-warning-soft/35 px-4 py-3 text-xs leading-5 text-foreground">
              <strong className="font-semibold">账号登录快照已完成！</strong>
              请保持当前游戏连接不要断开，在游戏内直接进入<strong>自己的后宅（Dorm）</strong>触发 <code className="font-mono">58003</code> 后宅详情下发，系统收到后会自动合并转档。
            </div>
          )}

          {/* 产物路径 */}
          {(capture?.outputPath || capture?.reportPath || capture?.capturePath || capture?.backhomeCapturePath || capture?.backupPath) && (
            <div className="space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold text-foreground">生成文件与路径</span>
                {phase === 'completed' && isOnline && (
                  <Button
                    size="sm"
                    variant="secondary"
                    onPress={async () => {
                      await refreshSaves().catch(() => undefined)
                      window.dispatchEvent(new CustomEvent('nav-to-tab', { detail: 'saves' }))
                    }}
                  >
                    刷新并查看存档列表
                  </Button>
                )}
              </div>
              <CopyPathRow
                label="新存档路径 (.db)"
                value={capture?.outputPath || ''}
                badge={capture?.uid ? `UID ${capture.uid}` : undefined}
                copiedKey={copiedKey}
                onCopy={handleCopy}
              />
              <CopyPathRow
                label="转档报告路径 (.report.json)"
                value={capture?.reportPath || ''}
                copiedKey={copiedKey}
                onCopy={handleCopy}
              />
              <CopyPathRow
                label={showingImportProgress ? '导入的抓包文件' : '登录抓包原流 (.bin)'}
                value={capture?.capturePath || ''}
                copiedKey={copiedKey}
                onCopy={handleCopy}
              />
              <CopyPathRow
                label="后宅抓包原流 (.backhome.bin)"
                value={capture?.backhomeCapturePath || ''}
                copiedKey={copiedKey}
                onCopy={handleCopy}
              />
              <CopyPathRow
                label="写前保护备份 (.db)"
                value={capture?.backupPath || ''}
                copiedKey={copiedKey}
                onCopy={handleCopy}
              />
            </div>
          )}

          {/* 报告摘要 */}
          {summary && (
            <div className="space-y-3 rounded-xl border border-separator/80 bg-default/25 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
                  <FileJson className="size-4 text-accent" />
                  <span>转档报告摘要</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {typeof summary.frames === 'number' && (
                    <Chip size="sm" variant="soft" color="default"><Chip.Label>下行帧 {summary.frames}</Chip.Label></Chip>
                  )}
                  {summary.integrity && (
                    <Chip size="sm" variant="soft" color={summary.integrity === 'ok' ? 'success' : 'warning'}>
                      <Chip.Label>完整性 {summary.integrity}</Chip.Label>
                    </Chip>
                  )}
                </div>
              </div>
              {restoredEntries.length > 0 && (
                <DataList>
                  <div className="grid gap-x-6 gap-y-1 sm:grid-cols-2 lg:grid-cols-3">
                    {restoredEntries.map(([k, v]) => (
                      <DataRow
                        key={k}
                        label={k}
                        value={<span className="font-mono">{typeof v === 'object' ? JSON.stringify(v) : String(v)}</span>}
                      />
                    ))}
                  </div>
                </DataList>
              )}
              {unmappedEntries.length > 0 && (
                <div className="space-y-1 text-xs text-muted">
                  <div className="font-medium text-warning">未完全映射 / 暂留记录 ({unmappedEntries.length})：</div>
                  <div className="flex flex-wrap gap-1.5">
                    {unmappedEntries.map(([k, v]) => (
                      <Chip key={k} size="sm" variant="soft" color="warning">
                        <Chip.Label className="font-mono">
                          {k}: {Array.isArray(v) ? v.length : typeof v === 'object' ? Object.keys(v).length : String(v)}
                        </Chip.Label>
                      </Chip>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* 采集实时日志 */}
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-muted">
              <Terminal className="size-3.5" />
              <span>采集进程输出 ({capture?.logs?.length ?? 0} 行)</span>
            </div>
            <div className="max-h-48 overflow-y-auto rounded-xl border border-separator/80 bg-background/80 p-3 font-mono text-[11px] leading-5 text-muted">
              {capture?.logs?.length ? (
                capture.logs.map((line, i) => (
                  <div key={`${i}-${line.slice(0, 16)}`} className="break-all">
                    {line}
                  </div>
                ))
              ) : (
                <div>暂无输出</div>
              )}
            </div>
          </div>
        </Card>
      </Section>
    </div>
  )
}
