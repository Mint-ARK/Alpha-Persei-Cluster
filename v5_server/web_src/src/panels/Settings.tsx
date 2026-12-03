import { useState, useEffect, useCallback } from 'react'
import {
  Database,
  RotateCw,
  Undo2,
  Save,
  Zap,
  Lock,
  KeyRound,
  FolderOutput,
  RefreshCw,
  Sun,
  Moon,
  Monitor,
} from 'lucide-react'
import {
  Button,
  Card,
  Checkbox,
  Chip,
  Description,
  Input,
  Label,
  Separator,
  TextField,
  cn,
} from '@heroui/react'
import {
  DataList,
  DataRow,
  FieldGrid,
  PageHeader,
  Section,
} from '../components/kit'
import { confirmAction } from '../components/ConfirmDialog'
import { DesktopHostSettingsSection } from './HostEnvironment'
import { SkinStudioSection } from './SkinStudioCard'
import { useServer } from '../lib/serverContext'
import { useDesktopHost } from '../lib/desktopHost'
import { useTheme, type ThemeMode } from '../lib/theme'
import { toast } from '../lib/toast'
import {
  backupDatabase,
  hotReloadServer,
  getStoredApiBase,
  setStoredApiBase,
  changeAdminPassword,
} from '../lib/api'

interface SelectableDbEntry {
  filename: string
  sizeBytes: number
  lastWriteTime: string
}

interface BackupResultSummary {
  backupDir: string
  files: { filename: string; destName: string; sizeBytes: number }[]
}

function formatFileSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${bytes} B`
}

export default function SettingsPanel() {
  const {
    status,
    isOnline,
    resVersionInfo,
    consoleName,
    setConsoleName,
    operatorName,
    setOperatorName,
    managedSave,
    authEnabled,
  } = useServer()
  const { isDesktopHost, hostState, callHost } = useDesktopHost()
  const { mode: themeMode, setMode: setThemeMode, resolved: resolvedTheme, systemResolved } = useTheme()

  const [name, setName] = useState(consoleName)
  const [operator, setOperator] = useState(operatorName)
  const [apiBase, setApiBase] = useState(getStoredApiBase)

  useEffect(() => {
    setName(consoleName)
  }, [consoleName])

  useEffect(() => {
    setOperator(operatorName)
  }, [operatorName])

  const showToast = (tone: 'success' | 'warning' | 'danger' | 'info', text: string) => {
    toast.show(text, tone)
  }

  const handleSaveSettings = () => {
    const address = isDesktopHost ? '' : apiBase.trim().replace(/\/+$/, '')
    if (address) {
      try {
        const url = new URL(address)
        if (!['http:', 'https:'].includes(url.protocol)) throw new Error('invalid protocol')
      } catch {
        showToast('danger', '请填写完整的http/https服务地址，或留空使用当前主机')
        return
      }
    }
    setConsoleName(name.trim() || 'V5 控制面板')
    setOperatorName(operator.trim() || 'admin')
    showToast('success', '偏好设置已成功保存并实时更新顶栏与侧边栏')
    if (!isDesktopHost && address !== getStoredApiBase()) setStoredApiBase(address)
  }

  const handleResetSettings = async () => {
    const confirmed = await confirmAction({
      title: '恢复默认面板偏好确认',
      message: '确定要将控制台名称与操作员标识恢复为初始默认值吗？',
      confirmText: '确认恢复默认',
      tone: 'warning',
    })
    if (!confirmed) return
    const defName = 'V5 控制面板'
    const defOp = 'admin'
    setName(defName)
    setOperator(defOp)
    setApiBase(getStoredApiBase())
    setConsoleName(defName)
    setOperatorName(defOp)
    setThemeMode('system')
    showToast('info', '偏好设置与界面主题已恢复为初始默认值（跟随系统）')
  }

  // 管理密码修改
  const [curPwd, setCurPwd] = useState('')
  const [newPwd, setNewPwd] = useState('')
  const [confirmPwd, setConfirmPwd] = useState('')
  const [pwdBusy, setPwdBusy] = useState(false)

  const handleChangePassword = async () => {
    if (!curPwd || !newPwd || !confirmPwd) {
      showToast('warning', '请填写完整密码信息')
      return
    }
    if (newPwd.length < 12) {
      showToast('warning', '新密码长度至少需要 12 位（防爆破安全铁律）')
      return
    }
    if (newPwd !== confirmPwd) {
      showToast('warning', '两次输入的新密码不一致')
      return
    }
    setPwdBusy(true)
    try {
      const res = await changeAdminPassword(curPwd, newPwd)
      if (res.ok) {
        showToast('success', '密码修改成功！所有现有会话已注销，请使用新密码重新登录。')
        setCurPwd('')
        setNewPwd('')
        setConfirmPwd('')
        setTimeout(() => {
          window.location.reload()
        }, 1200)
      } else {
        if (res.error === 'invalid_password') {
          showToast('danger', '当前管理密码不正确')
        } else if (res.retryAfter) {
          showToast('warning', `操作过于频繁，请等待 ${res.retryAfter} 秒后再试`)
        } else {
          showToast('danger', res.error || '密码修改失败')
        }
      }
    } catch (err: any) {
      showToast('danger', err.message || '网络请求异常')
    } finally {
      setPwdBusy(false)
    }
  }

  // 数据库选择性备份与服务运维
  const [dbList, setDbList] = useState<SelectableDbEntry[]>([])
  const [dbListLoading, setDbListLoading] = useState(false)
  const [selectedDbs, setSelectedDbs] = useState<string[]>([])
  const [backupLoading, setBackupLoading] = useState(false)
  const [backupResult, setBackupResult] = useState<BackupResultSummary | null>(null)
  const [hotReloadLoading, setHotReloadLoading] = useState(false)
  const [lastWebBackupInfo, setLastWebBackupInfo] = useState<string | null>(null)

  const loadDatabases = useCallback(async () => {
    if (!isDesktopHost) return
    setDbListLoading(true)
    try {
      const res = await callHost<{ serverDir: string; databases: SelectableDbEntry[] }>('db.list')
      const rows = Array.isArray(res?.databases) ? res.databases : []
      setDbList(rows)
      setSelectedDbs((prev) => {
        const available = new Set(rows.map((r) => r.filename))
        const retained = prev.filter((f) => available.has(f))
        if (retained.length > 0) return retained
        const preferred = managedSave?.filename && available.has(managedSave.filename)
          ? [managedSave.filename]
          : available.has('account.db')
            ? ['account.db']
            : rows.length > 0
              ? [rows[0].filename]
              : []
        return preferred
      })
    } catch (err: any) {
      showToast('danger', err?.message || '读取数据库列表失败')
    } finally {
      setDbListLoading(false)
    }
  }, [isDesktopHost, callHost, managedSave?.filename])

  useEffect(() => {
    if (isDesktopHost && hostState?.initialized) {
      void loadDatabases()
    }
  }, [isDesktopHost, hostState?.initialized, hostState?.serverDir, loadDatabases])

  const handleDesktopBackup = async () => {
    if (selectedDbs.length === 0) {
      showToast('warning', '请至少勾选一个需要备份的数据库')
      return
    }
    setBackupLoading(true)
    try {
      const res = await callHost<{
        cancelled?: boolean
        backupDir?: string
        files?: { filename: string; destName: string; sizeBytes: number }[]
      }>('db.backup', { filenames: selectedDbs })
      if (res?.cancelled) {
        showToast('info', '已取消选择备份目录')
        return
      }
      if (res?.backupDir && Array.isArray(res.files)) {
        setBackupResult({ backupDir: res.backupDir, files: res.files })
        showToast('success', `已备份 ${res.files.length} 个数据库至 backup 子目录`)
      }
    } catch (err: any) {
      showToast('danger', err?.message || '备份数据库失败')
    } finally {
      setBackupLoading(false)
    }
  }

  const handleWebFallbackBackup = async () => {
    setBackupLoading(true)
    try {
      const res = await backupDatabase()
      if (res && res.code === 0 && res.data) {
        setLastWebBackupInfo(res.data.backup_filename)
        showToast('success', `数据库快照备份成功: ${res.data.backup_filename}`)
      } else {
        showToast('danger', res?.msg || '备份数据库快照失败')
      }
    } catch (e: any) {
      showToast('danger', e?.message || '备份网络请求异常')
    } finally {
      setBackupLoading(false)
    }
  }

  const handleHotReload = async () => {
    setHotReloadLoading(true)
    try {
      const res = await hotReloadServer()
      if (res && res.code === 0) {
        const mods = res.data?.reloaded_modules?.join(', ') || '核心服务'
        showToast('success', `服务配置热重载完成: [${mods}]`)
      } else {
        showToast('danger', res?.msg || '热重载服务配置失败')
      }
    } catch (e: any) {
      showToast('danger', e?.message || '热重载网络请求异常')
    } finally {
      setHotReloadLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="设置"
        description="统一管理桌面启动壳本机环境、控制面板基础偏好与数据库选择性备份。"
        actions={
          <>
            <Button size="sm" variant="secondary" className="gap-1.5" onPress={() => void handleResetSettings()}>
              <Undo2 className="size-3.5" />
              恢复默认偏好
            </Button>
            <Button size="sm" className="gap-1.5" onPress={handleSaveSettings}>
              <Save className="size-3.5" />
              保存面板偏好
            </Button>
          </>
        }
      />

      {/* 1. 启动壳本机环境与系统设置（仅桌面宿主可见） */}
      {isDesktopHost && <DesktopHostSettingsSection />}

      {/* 1.5 外观与皮肤工作室（主题皮肤预设、强调色/圆角/描边、自定义壁纸与毛玻璃） */}
      <SkinStudioSection />

      {/* 2. 基础设置与存档工作区 + 数据库备份与服务运维 */}
      <div className="grid gap-4 lg:grid-cols-5">
        {/* 左侧：基础设置与存档工作区 (占 2 列) */}
        <Section title="基础设置与存档工作区" description="控制台标识、操作员与当前管理存档" className="lg:col-span-2">
          <Card className="h-full p-5">
            <Card.Content className="space-y-4">
              <FieldGrid cols={1}>
                <TextField fullWidth value={name} onChange={setName}>
                  <Label>控制台名称</Label>
                  <Input placeholder="控制台名称（同步显示于顶栏左上角）" />
                </TextField>

                <TextField fullWidth value={operator} onChange={setOperator}>
                  <Label>操作人标识</Label>
                  <Input className="font-mono" placeholder="admin（同步显示于顶栏右上角）" />
                </TextField>

                <TextField fullWidth isReadOnly value={managedSave?.name || '尚未选择存档'}>
                  <Label>当前管理存档</Label>
                  <Input />
                  <Description className="break-words">
                    {managedSave
                      ? `${managedSave.nick} · Lv.${managedSave.level} · UID ${managedSave.uid}`
                      : '请在顶栏选择存档'}
                  </Description>
                </TextField>
              </FieldGrid>

              <div className="space-y-2.5 rounded-xl border border-separator/80 bg-default/25 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-foreground">界面外观与启动动画主题</span>
                  <Chip size="sm" variant="soft" color={resolvedTheme === 'dark' ? 'accent' : 'default'}>
                    <Chip.Label>
                      {themeMode === 'system'
                        ? `跟随系统（当前${systemResolved === 'dark' ? '暗夜' : '白昼'}）`
                        : resolvedTheme === 'dark'
                          ? '暗夜深色'
                          : '白昼浅色'}
                    </Chip.Label>
                  </Chip>
                </div>

                <div className="grid grid-cols-3 gap-1.5 rounded-xl bg-surface-secondary/70 p-1">
                  {([
                    { id: 'light', label: '白昼', icon: Sun },
                    { id: 'dark', label: '暗夜', icon: Moon },
                    { id: 'system', label: '跟随系统', icon: Monitor },
                  ] as const satisfies readonly { id: ThemeMode; label: string; icon: typeof Sun }[]).map((opt) => {
                    const active = themeMode === opt.id
                    const Icon = opt.icon
                    return (
                      <Button
                        key={opt.id}
                        size="sm"
                        variant={active ? 'primary' : 'ghost'}
                        className="h-8 gap-1.5 text-xs"
                        onPress={() => {
                          setThemeMode(opt.id)
                          toast.info(
                            opt.id === 'system'
                              ? `已设为跟随系统主题（当前：${systemResolved === 'dark' ? '暗夜深色' : '白昼浅色'}）`
                              : opt.id === 'dark'
                                ? '已切换至暗夜深色风格'
                                : '已切换至白昼浅色风格',
                          )
                        }}
                      >
                        <Icon className="size-3.5" />
                        <span>{opt.label}</span>
                      </Button>
                    )
                  })}
                </div>

                <p className="text-[11px] leading-relaxed text-muted">
                  切换后实时应用并自动记忆；启动动画也会同步匹配白昼/暗夜视觉基调，避免强光反差刺眼。
                </p>
              </div>

              <div className="space-y-3 rounded-xl border border-separator/80 bg-default/25 p-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5 text-xs font-semibold">
                    <Database className="size-3.5 text-accent" />
                    <span>存档管理</span>
                  </div>
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-6 gap-1 px-2 text-[11px]"
                    onPress={() => window.dispatchEvent(new CustomEvent('nav-to-tab', { detail: 'saves' }))}
                  >
                    打开存档管理
                  </Button>
                </div>

                <div className="text-[11px] leading-relaxed text-muted">
                  顶栏选择需要管理的存档；新建存档和生成参数请进入存档管理页。游戏内也通过选区列表选择对应存档。
                </div>
              </div>

              {!isDesktopHost && <TextField fullWidth value={apiBase} onChange={setApiBase}>
                <Label>控制面板服务端地址</Label>
                <Input className="font-mono" placeholder="留空默认同源相对路径 (自动跟随当前访问主机)" />
                <Description>用于面板连接游戏服务端，保存设置后应用；留空跟随当前页面地址。AI模型接口与密钥请到“AI修正者”配置。</Description>
              </TextField>}

              {authEnabled && (
                <div className="space-y-3 rounded-xl border border-separator/80 bg-default/25 p-3.5">
                  <div className="flex items-center gap-1.5 text-xs font-semibold">
                    <Lock className="size-3.5 text-accent" />
                    <span>公网安全与管理口令 (PBKDF2-SHA256)</span>
                  </div>
                  <div className="text-[11px] leading-relaxed text-muted">
                    修改控制台管理密码将原子替换服务器凭据并立即注销全部已有会话。新密码至少 12 个字符。
                  </div>

                  <div className="space-y-2">
                    <TextField fullWidth value={curPwd} onChange={setCurPwd} isDisabled={pwdBusy}>
                      <Label className="text-xs">当前密码</Label>
                      <Input type="password" placeholder="请输入当前管理密码" />
                    </TextField>

                    <div className="grid grid-cols-2 gap-2">
                      <TextField fullWidth value={newPwd} onChange={setNewPwd} isDisabled={pwdBusy}>
                        <Label className="text-xs">新密码 (≥12位)</Label>
                        <Input type="password" placeholder="新密码" />
                      </TextField>
                      <TextField fullWidth value={confirmPwd} onChange={setConfirmPwd} isDisabled={pwdBusy}>
                        <Label className="text-xs">确认新密码</Label>
                        <Input type="password" placeholder="确认新密码" />
                      </TextField>
                    </div>

                    <Button
                      size="sm"
                      variant="secondary"
                      className="mt-1 w-full gap-1.5"
                      isDisabled={pwdBusy || !curPwd || !newPwd || !confirmPwd}
                      onPress={handleChangePassword}
                    >
                      <KeyRound className="size-3.5" />
                      {pwdBusy ? '正在更新密码…' : '更新管理密码'}
                    </Button>
                  </div>
                </div>
              )}
            </Card.Content>
          </Card>
        </Section>

        {/* 右侧：数据库选择性备份与服务运维 (占 3 列) */}
        <Section
          title="数据库备份与服务运维"
          description="勾选需要备份的数据库并选定目标目录（自动创建 backup 子文件夹），以及服务热重载"
          className="lg:col-span-3"
        >
          <Card className="flex h-full flex-col justify-between gap-5 p-5">
            <div className="space-y-4">
              {isDesktopHost ? (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Database className="size-4 text-accent" />
                      <span className="text-sm font-semibold text-foreground">选择需要备份的数据库</span>
                      <Chip size="sm" variant="soft" color="accent">
                        <Chip.Label>已选 {selectedDbs.length} / {dbList.length}</Chip.Label>
                      </Chip>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-7 px-2 text-xs"
                        isDisabled={dbListLoading || dbList.length === 0}
                        onPress={() => setSelectedDbs(dbList.map((d) => d.filename))}
                      >
                        全选
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-7 px-2 text-xs"
                        isDisabled={dbListLoading || selectedDbs.length === 0}
                        onPress={() => setSelectedDbs([])}
                      >
                        清空
                      </Button>
                      <Button
                        size="sm"
                        variant="secondary"
                        className="h-7 gap-1 px-2.5 text-xs"
                        isDisabled={dbListLoading}
                        onPress={() => void loadDatabases()}
                      >
                        <RefreshCw className={cn('size-3', dbListLoading && 'animate-spin')} />
                        刷新列表
                      </Button>
                    </div>
                  </div>

                  <div className="max-h-[260px] space-y-2 overflow-y-auto rounded-xl border border-separator/70 bg-surface-secondary/35 p-3 cp-scroll">
                    {dbList.length === 0 ? (
                      <div className="py-8 text-center text-xs text-muted">
                        {dbListLoading ? '正在扫描服务端数据库文件…' : '未在服务端目录检测到可备份的数据库文件'}
                      </div>
                    ) : (
                      dbList.map((db) => {
                        const checked = selectedDbs.includes(db.filename)
                        const isMounted = managedSave?.filename === db.filename
                        return (
                          <div
                            key={db.filename}
                            className={cn(
                              'flex items-center justify-between gap-3 rounded-xl border px-3 py-2 transition-colors',
                              checked
                                ? 'border-accent/40 bg-accent-soft/30'
                                : 'border-separator/60 bg-surface/70 hover:bg-surface',
                            )}
                          >
                            <Checkbox
                              isSelected={checked}
                              isDisabled={backupLoading}
                              onChange={(isSel) => {
                                setSelectedDbs((prev) =>
                                  isSel
                                    ? prev.includes(db.filename)
                                      ? prev
                                      : [...prev, db.filename]
                                    : prev.filter((item) => item !== db.filename),
                                )
                              }}
                            >
                              <Checkbox.Content>
                                <Checkbox.Control>
                                  <Checkbox.Indicator />
                                </Checkbox.Control>
                                <Label className="font-mono text-xs font-medium text-foreground cursor-pointer">
                                  {db.filename}
                                </Label>
                              </Checkbox.Content>
                            </Checkbox>

                            <div className="flex shrink-0 items-center gap-2 text-[11px] text-muted">
                              {isMounted && (
                                <Chip size="sm" variant="soft" color="success">
                                  <Chip.Label>当前存档</Chip.Label>
                                </Chip>
                              )}
                              <span className="font-mono tabular-nums">{formatFileSize(db.sizeBytes)}</span>
                              <span className="hidden font-mono sm:inline">{db.lastWriteTime}</span>
                            </div>
                          </div>
                        )
                      })
                    )}
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <p className="text-xs text-muted">
                      选定目标文件夹后，会自动在其下创建 <code className="font-mono text-foreground">backup</code> 子文件夹保存带时间戳快照。
                    </p>
                    <Button
                      size="sm"
                      variant="primary"
                      className="gap-1.5"
                      isDisabled={backupLoading || selectedDbs.length === 0}
                      onPress={() => void handleDesktopBackup()}
                    >
                      {backupLoading ? (
                        <RotateCw className="size-3.5 animate-spin" />
                      ) : (
                        <FolderOutput className="size-3.5" />
                      )}
                      {backupLoading ? '正在备份…' : '选择目录并备份所选数据库'}
                    </Button>
                  </div>

                  {backupResult && (
                    <div className="space-y-1.5 rounded-xl border border-success/30 bg-success-soft/50 p-3 text-xs text-success-soft-foreground">
                      <div className="font-semibold">
                        已完成备份（共 {backupResult.files.length} 个文件）：
                      </div>
                      <div className="font-mono text-[11px] break-all">
                        目录：{backupResult.backupDir}
                      </div>
                      <div className="flex flex-wrap gap-1.5 pt-0.5">
                        {backupResult.files.map((f) => (
                          <span
                            key={f.destName}
                            className="rounded-md bg-surface/80 px-2 py-0.5 font-mono text-[11px] text-foreground"
                          >
                            {f.destName}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              ) : (
                <div className="space-y-3">
                  <div className="text-xs text-muted">
                    当前运行在普通浏览器模式，点击下方按钮可在服务端默认 <code className="font-mono">db_backup/</code> 目录生成当前活动库快照。
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      size="sm"
                      variant="secondary"
                      className="gap-1.5"
                      isDisabled={backupLoading || !isOnline}
                      onPress={handleWebFallbackBackup}
                    >
                      {backupLoading ? <RotateCw className="size-4 animate-spin" /> : <Database className="size-4" />}
                      备份当前数据库
                    </Button>
                    {lastWebBackupInfo && (
                      <span className="font-mono text-xs text-success">最近快照：{lastWebBackupInfo}</span>
                    )}
                  </div>
                </div>
              )}

              <Separator className="opacity-50" />

              {/* 服务摘要与热重载 */}
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-foreground">运行摘要与配置热载</span>
                  <Button
                    size="sm"
                    variant="secondary"
                    className="gap-1.5"
                    isDisabled={hotReloadLoading || !isOnline}
                    onPress={handleHotReload}
                  >
                    {hotReloadLoading ? <RotateCw className="size-3.5 animate-spin" /> : <Zap className="size-3.5" />}
                    服务配置热重载
                  </Button>
                </div>

                <DataList>
                  <DataRow label="运行模式" value="单机服务 / 多存档管理" />
                  <DataRow label="服务端版本" value={<span className="font-mono text-xs">{status?.version || '未连接'}</span>} />
                  <DataRow label="游戏服务端口" value={<span className="font-mono text-xs">{status?.network?.game_port || status?.game_port || '—'}</span>} />
                  <DataRow
                    label="当前数据源"
                    value={
                      <span className="inline-block max-w-60 break-all text-right font-mono text-xs font-semibold text-success">
                        {managedSave?.filename || '—'}
                      </span>
                    }
                  />
                  <DataRow
                    label="资源分发版本"
                    value={
                      <span className="font-mono text-xs font-semibold text-accent">
                        {resVersionInfo ? `${resVersionInfo.version_name} (Build ${resVersionInfo.current_version})` : '未读取'}
                      </span>
                    }
                  />
                </DataList>
              </div>
            </div>
          </Card>
        </Section>
      </div>
    </div>
  )
}
