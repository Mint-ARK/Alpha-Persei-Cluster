import { useEffect, useState } from 'react'
import { Button, Card, Chip, Input, Label, ListBox, Select, Separator, TextField } from '@heroui/react'
import {
  FolderOpen,
  Globe,
  HardDrive,
  Play,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { IconBadge, PlainSwitch, Section, StatusDot } from '../components/kit'
import { confirmAction } from '../components/ConfirmDialog'
import { useDesktopHost } from '../lib/desktopHost'
import { toast } from '../lib/toast'

const CLOSE_OPTIONS = [
  ['ask', '每次关闭时弹出策略确认对话框（交互式确认）'],
  ['kill', '随宿主一同终止：销毁进程树并释放端口'],
  ['keep', '后台保留运行：解除托管并转为独立守护进程'],
] as const

export function DesktopHostSettingsSection() {
  const { isDesktopHost, hostState, callHost, refreshHostState } = useDesktopHost()

  const [clientPath, setClientPath] = useState('')
  const [cdnDir, setCdnDir] = useState('')
  const [resVersion, setResVersion] = useState('auto')
  const [closeAction, setCloseAction] = useState<'ask' | 'kill' | 'keep'>('ask')
  const [alwaysPlaySplash, setAlwaysPlaySplash] = useState(false)

  const [busyKey, setBusyKey] = useState<string | null>(null)
  const [syncedOnce, setSyncedOnce] = useState(false)

  useEffect(() => {
    if (!hostState || !hostState.initialized || syncedOnce) return
    setClientPath(hostState.config.clientPath || '')
    setCdnDir(hostState.config.cdnDir || '')
    setResVersion(hostState.config.resVersion || 'auto')
    setCloseAction(hostState.config.closeAction || 'ask')
    setAlwaysPlaySplash(Boolean(hostState.config.alwaysPlaySplash))
    setSyncedOnce(true)
  }, [hostState, syncedOnce])

  if (!isDesktopHost) {
    return (
      <Card className="p-6">
        <p className="text-sm text-muted">此面板仅在 Local Server 桌面启动程序中可用。</p>
      </Card>
    )
  }

  if (!hostState) {
    return (
      <Card className="p-6">
        <p className="text-sm text-muted">正在读取宿主运行环境配置…</p>
      </Card>
    )
  }

  const { cert, hosts, config, serverDir } = hostState
  const isBusy = busyKey !== null || hostState.busy.redeployingCert || hostState.busy.preparingCert

  const runAction = async (key: string, fn: () => Promise<void>, successMessage?: string) => {
    setBusyKey(key)
    try {
      await fn()
      if (successMessage) toast.success(successMessage)
    } catch (err: any) {
      toast.danger(err?.message || '操作失败')
    } finally {
      setBusyKey(null)
    }
  }

  const handleSave = () =>
    runAction(
      'save',
      async () => {
        await callHost('config.save', {
          clientPath,
          cdnDir,
          resVersion,
          closeAction,
          alwaysPlaySplash,
        })
        await refreshHostState()
      },
      '配置已合并持久化至 server_config.json；资源目录按 pc / android / ios 分类。',
    )

  const hostsTone =
    hosts.status === 'all'
      ? 'success'
      : hosts.status === 'partial'
        ? 'warning'
        : hosts.status === 'missing' || hosts.status === 'error'
          ? 'danger'
          : 'default'

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-separator/80 bg-surface px-5 py-3.5 shadow-surface">
        <div className="min-w-0">
          <div className="text-sm font-semibold text-foreground">桌面启动壳与本机环境配置</div>
          <div className="text-xs text-muted">
            管理本地路径、CDN 存储卷、HTTPS 握手根证书、HOSTS 域名解析与窗口生命周期策略
          </div>
        </div>
        <div className="flex items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            className="gap-1.5"
            isDisabled={isBusy}
            onPress={() => void runAction('refresh', refreshHostState)}
          >
            <RefreshCw className={`size-3.5 ${busyKey === 'refresh' ? 'animate-spin' : ''}`} />
            刷新检测
          </Button>
          <Button
            size="sm"
            variant="primary"
            className="gap-1.5"
            isDisabled={isBusy}
            onPress={() => void handleSave()}
          >
            <Save className="size-3.5" />
            {busyKey === 'save' ? '保存中…' : '保存宿主配置'}
          </Button>
        </div>
      </div>

      {/* 第一行：路径与协议基线（双栏） */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Section
          title="客户端与服务端路径"
          description="只读比对客户端 StreamingAssets 下的 AssetHash 校验清单，不改动游戏本体文件"
        >
          <Card className="h-full p-5 space-y-4">
            {/* 服务端工作区路径 */}
            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-foreground">Python 服务端工作区 (v5_server)</span>
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-7 gap-1 px-2 text-xs"
                  isDisabled={isBusy}
                  onPress={() =>
                    void runAction('browseServer', async () => {
                      await callHost('server.browseDir')
                    })
                  }
                >
                  <FolderOpen className="size-3.5" />
                  定位目录
                </Button>
              </div>
              <div className="rounded-xl border border-separator/70 bg-surface-secondary/50 px-3 py-2 font-mono text-xs text-foreground truncate" title={serverDir}>
                {serverDir || '未检测到服务端目录（包含 main.py）'}
              </div>
            </div>

            <Separator className="opacity-50" />

            {/* 客户端路径 */}
            <TextField value={clientPath} onChange={setClientPath}>
              <Label>客户端安装基准目录</Label>
              <Input placeholder="包含 AetherGazer.exe 的游戏目录" className="font-mono text-xs" />
            </TextField>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  variant="secondary"
                  className="gap-1.5"
                  isDisabled={isBusy}
                  onPress={() =>
                    void runAction('detectClient', async () => {
                      const res = await callHost<{ clientPath?: string }>('config.detectClient')
                      if (res.clientPath) setClientPath(res.clientPath)
                    })
                  }
                >
                  <Search className="size-3.5" />
                  自动探测
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  className="gap-1.5"
                  isDisabled={isBusy}
                  onPress={() =>
                    void runAction('browseClient', async () => {
                      const res = await callHost<{ selected?: boolean; clientPath?: string }>('config.browseClient')
                      if (res.selected && res.clientPath) setClientPath(res.clientPath)
                    })
                  }
                >
                  <FolderOpen className="size-3.5" />
                  浏览定位
                </Button>
              </div>

              {config.clientBuild && (
                <Chip size="sm" variant="soft" color="success">
                  <Chip.Label>Build {config.clientBuild}</Chip.Label>
                </Chip>
              )}
            </div>

            <p className="text-xs text-muted">{config.clientDetectionNote}</p>
          </Card>
        </Section>

        <Section
          title="静态缓存与资产协商策略"
          description="穿透拉取的官方静态资源包落盘目录与启动预设版本"
        >
          <Card className="h-full p-5 space-y-4">
            <TextField value={cdnDir} onChange={setCdnDir}>
              <Label>CDN 资源缓存存储根目录（建议预留 20GB+）</Label>
              <Input placeholder="留空则回退至服务端相对路径 cdn_cache/" className="font-mono text-xs" />
            </TextField>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="secondary"
                className="gap-1.5"
                isDisabled={isBusy}
                onPress={() =>
                  void runAction('recommendCdn', async () => {
                    const res = await callHost<{ cdnDir?: string }>('config.recommendCdn')
                    if (res.cdnDir) setCdnDir(res.cdnDir)
                  })
                }
              >
                <HardDrive className="size-3.5" />
                分析最大可用卷
              </Button>
              <Button
                size="sm"
                variant="secondary"
                className="gap-1.5"
                isDisabled={isBusy}
                onPress={() =>
                  void runAction('browseCdn', async () => {
                    const res = await callHost<{ selected?: boolean; cdnDir?: string }>('config.browseCdn')
                    if (res.selected && res.cdnDir) setCdnDir(res.cdnDir)
                  })
                }
              >
                <FolderOpen className="size-3.5" />
                浏览定位
              </Button>
            </div>
            <p className="text-xs text-muted">{config.cdnDriveNote}</p>

            <Separator className="opacity-50" />

            <Select
              selectedKey={resVersion || 'auto'}
              onSelectionChange={(key) => {
                if (key !== null) {
                  const next = String(key)
                  setResVersion(next)
                  void callHost('config.setDraft', { resVersion: next }).catch(() => undefined)
                }
              }}
            >
              <Label>资产清单协商策略（启动参数）</Label>
              <Select.Trigger>
                <Select.Value className="truncate" />
                <Select.Indicator />
              </Select.Trigger>
              <Select.Popover>
                <ListBox>
                  {config.dynamicVersions.map((opt) => (
                    <ListBox.Item key={opt.tag} id={opt.tag} textValue={opt.label}>
                      {opt.label}
                    </ListBox.Item>
                  ))}
                </ListBox>
              </Select.Popover>
            </Select>
          </Card>
        </Section>
      </div>

      {/* 第二行：CA 根证书 & HOSTS 域名解析（双栏） */}
      <div className="grid gap-4 lg:grid-cols-2">
        <Section
          title="本地自签名 CA 根证书"
          description="维护 443 SDK 直通鉴权证书与 Windows 信任链；更换根证书时 iOS 需重装描述文件"
        >
          <Card className="h-full p-5 flex flex-col justify-between gap-4">
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 min-w-0">
                  <IconBadge icon={cert.ready ? ShieldCheck : ShieldAlert} tone={cert.ready ? 'success' : 'warning'} size="sm" />
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-foreground">握手证书信任链状态</div>
                    <div className="text-xs text-muted font-mono truncate">
                      {cert.thumbprint ? `SHA1: ${cert.thumbprint}` : '未检测到根证书指纹'}
                    </div>
                  </div>
                </div>
                <Chip size="sm" variant="soft" color={cert.ready ? 'success' : 'warning'}>
                  <Chip.Label>{cert.ready ? '信任就绪' : '需要修复'}</Chip.Label>
                </Chip>
              </div>

              <div className="grid grid-cols-2 gap-2 text-xs">
                <div className="rounded-xl border border-separator/60 bg-surface-secondary/40 px-3 py-2 flex items-center justify-between">
                  <span className="text-muted">当前用户根库</span>
                  <StatusDot tone={cert.inCurrentUser ? 'success' : 'default'} />
                </div>
                <div className="rounded-xl border border-separator/60 bg-surface-secondary/40 px-3 py-2 flex items-center justify-between">
                  <span className="text-muted">本机计算机根库</span>
                  <StatusDot tone={cert.inLocalMachine ? 'success' : 'default'} />
                </div>
              </div>

              {(cert.rootNotAfter || cert.leafNotAfter) && (
                <div className="text-[11px] font-mono text-muted space-y-0.5">
                  {cert.rootNotAfter && <div>根证书有效期至：{cert.rootNotAfter}</div>}
                  {cert.leafNotAfter && <div>服务叶证书有效期至：{cert.leafNotAfter}</div>}
                </div>
              )}

              {cert.issues.length > 0 && (
                <div className="rounded-xl border border-warning/30 bg-warning-soft/60 p-3 text-xs text-warning-soft-foreground space-y-1">
                  {cert.issues.map((issue, idx) => (
                    <div key={idx}>• {issue}</div>
                  ))}
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button
                size="sm"
                variant="secondary"
                className="gap-1.5"
                isDisabled={isBusy}
                onPress={() => void runAction('certCheck', async () => { await callHost('cert.check') })}
              >
                <RefreshCw className={`size-3.5 ${busyKey === 'certCheck' ? 'animate-spin' : ''}`} />
                检查证书状态
              </Button>
              <Button
                size="sm"
                variant="primary"
                className="gap-1.5"
                isDisabled={isBusy}
                onPress={() => void runAction('certDeploy', async () => { await callHost('cert.redeploy') })}
              >
                <ShieldCheck className="size-3.5" />
                {busyKey === 'certDeploy' || hostState.busy.redeployingCert ? '部署中…' : '重新部署并安装根证书'}
              </Button>
            </div>
          </Card>
        </Section>

        <Section
          title="DNS 本地解析覆盖策略 (HOSTS)"
          description="将游戏客户端访问的目标域名覆写至 127.0.0.1（支持自动备份与刷新 DNS 缓存）"
        >
          <Card className="h-full p-5 flex flex-col justify-between gap-4">
            <div className="space-y-3">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 min-w-0">
                  <IconBadge icon={Globe} tone={hostsTone} size="sm" />
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-foreground">系统 HOSTS 映射状态</div>
                    <div className="text-xs text-muted truncate">{hosts.detail}</div>
                  </div>
                </div>
                <Chip size="sm" variant="soft" color={hostsTone}>
                  <Chip.Label>{hosts.badge}</Chip.Label>
                </Chip>
              </div>

              <div className="rounded-xl border border-separator/60 bg-surface-secondary/45 p-3">
                <div className="text-[11px] font-medium text-muted mb-2">
                  受控目标域名 ({hosts.domains.length} 项)
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {hosts.domains.map((domain) => (
                    <span
                      key={domain}
                      className="rounded-md border border-separator/70 bg-surface px-2 py-0.5 font-mono text-[11px] text-foreground/85"
                    >
                      {domain}
                    </span>
                  ))}
                </div>
              </div>

              {hosts.opResult && (
                <p className="text-xs text-muted">{hosts.opResult}</p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <Button
                size="sm"
                variant="secondary"
                className="gap-1.5"
                isDisabled={isBusy}
                onPress={() => void runAction('hostsCheck', async () => { await callHost('hosts.check') })}
              >
                <RefreshCw className={`size-3.5 ${busyKey === 'hostsCheck' ? 'animate-spin' : ''}`} />
                校验状态
              </Button>
              <Button
                size="sm"
                variant="primary"
                className="gap-1.5"
                isDisabled={isBusy}
                onPress={() => void runAction('hostsApply', async () => { await callHost('hosts.apply') }, '已写入 127.0.0.1 本机域名映射并刷新 DNS 缓存')}
              >
                <Globe className="size-3.5" />
                {busyKey === 'hostsApply' ? '提权写入中…' : '注入 127.0.0.1 规则'}
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="gap-1.5 text-danger"
                isDisabled={isBusy}
                onPress={() => {
                  void confirmAction({
                    title: '还原系统 HOSTS 确认',
                    message: '确定要清除本机 HOSTS 文件中写入的所有本地私服域名解析规则吗？',
                    detail: '该操作需要管理员权限并会立即刷新 DNS 缓存，还原期间游戏客户端将无法直连本地网关。',
                    confirmText: '确认还原默认',
                    tone: 'danger',
                    onConfirm: () =>
                      runAction('hostsRemove', async () => {
                        await callHost('hosts.remove')
                      }, '已从系统 HOSTS 移除本地映射并恢复默认解析'),
                  })
                }}
              >
                <Trash2 className="size-3.5" />
                还原默认
              </Button>
            </div>
          </Card>
        </Section>
      </div>

      {/* 第三行：宿主生命周期与品牌启动动效 */}
      <Section
        title="宿主生命周期与品牌呈现"
        description="配置点击桌面窗口关闭按钮时的进程处理动作，以及启动品牌动效偏好"
      >
        <Card className="p-5 grid gap-6 lg:grid-cols-2">
          <div className="space-y-3">
            <Select
              selectedKey={closeAction}
              onSelectionChange={(key) => {
                if (key !== null) {
                  const next = String(key) as 'ask' | 'kill' | 'keep'
                  setCloseAction(next)
                  void callHost('config.setCloseAction', { closeAction: next }).catch(() => undefined)
                }
              }}
            >
              <Label>关闭桌面窗口时的后台进程策略</Label>
              <Select.Trigger>
                <Select.Value className="truncate" />
                <Select.Indicator />
              </Select.Trigger>
              <Select.Popover>
                <ListBox>
                  {CLOSE_OPTIONS.map(([id, text]) => (
                    <ListBox.Item key={id} id={id} textValue={text}>
                      {text}
                    </ListBox.Item>
                  ))}
                </ListBox>
              </Select.Popover>
            </Select>
            <p className="text-xs text-muted">
              若选择「后台保留运行」，下次打开新桌面启动程序会自动感知并重新接管原 Python 守护进程。
            </p>
          </div>

          <div className="flex flex-col justify-between gap-4">
            <div className="flex items-center justify-between gap-4">
              <div className="flex items-center gap-2.5">
                <IconBadge icon={Sparkles} tone="accent" size="sm" />
                <div>
                  <div className="text-sm font-medium text-foreground">每次启动播放品牌书写动效</div>
                  <div className="text-xs text-muted">
                    默认仅首次启动播放，日常高频调试建议保持关闭
                  </div>
                </div>
              </div>
              <PlainSwitch
                label="每次启动播放品牌书写动效"
                isSelected={alwaysPlaySplash}
                onChange={(checked) => {
                  setAlwaysPlaySplash(checked)
                  void callHost('splash.setAlwaysPlay', { alwaysPlay: checked }).catch(() => undefined)
                }}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="secondary"
                className="gap-1.5"
                onPress={() => void callHost('splash.preview')}
              >
                <Play className="size-3.5" />
                立即预览启动动效
              </Button>
              <Button
                size="sm"
                variant="ghost"
                className="gap-1.5"
                onPress={() => {
                  setClientPath(hostState.config.clientPath || '')
                  setCdnDir(hostState.config.cdnDir || '')
                  setResVersion(hostState.config.resVersion || 'auto')
                  setCloseAction(hostState.config.closeAction || 'ask')
                  setAlwaysPlaySplash(Boolean(hostState.config.alwaysPlaySplash))
                  toast.info('已撤回未保存的表单修改')
                }}
              >
                <RotateCcw className="size-3.5" />
                还原表单修改
              </Button>
            </div>
          </div>
        </Card>
      </Section>
    </div>
  )
}
