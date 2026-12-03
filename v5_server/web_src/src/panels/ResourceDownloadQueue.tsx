import { useEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, Pause, Play, Plus, RefreshCw, Search, SlidersHorizontal, Trash2, X } from 'lucide-react'
import { Button, Card, Checkbox, Chip, Label, ListBox, Modal, NumberField, ProgressBar, Select, cn } from '@heroui/react'
import { Section } from '../components/kit'
import { confirmAction } from '../components/ConfirmDialog'
import {
  enqueueDownload,
  fetchDownloadCatalogue,
  fetchDownloadQueue,
  fetchDownloadReport,
  operateDownload,
  setDownloadQueueSettings,
  type DownloadKind,
  type DownloadQueueData,
  type DownloadScope,
  type DownloadTask,
  type EnqueuedDownload,
  type ResourceDistributionData,
  type ResourcePlatform,
  type SavedDownloadManifest,
  type VoiceLanguage,
  type VoiceManifestStatus,
} from '../lib/api'
import { toast } from '../lib/toast'
import { formatLooseManifestName, formatManifestLabel, formatOriginBadge, platformNames } from './ResourcePlatformCard'
import ResourceDownloadControls from './ResourceDownloadControls'
import OfficialResourceProbe from './OfficialResourceProbe'

const terminal = new Set(['completed', 'warnings', 'failed', 'cancelled'])
const states: Record<string, string> = {
  queued: '排队等待分析',
  waiting_passive: '等待客户端下载结束',
  indexing: '正在比对本地文件',
  ready: '已算好体积 · 待你确认开始',
  downloading: '正在下载',
  paused: '已暂停',
  cancelled: '已取消',
  completed: '已完成',
  warnings: '已完成 · 部分引用未找到',
  failed: '下载存在失败项',
}
const scopes: Record<DownloadScope, string> = { required: '必须核心', extended: '扩展资源', all: '完整全部' }
const voiceNames: Record<VoiceLanguage, string> = { zh: '中文语音', ja: '日语语音' }
const voiceStatusLabels: Record<VoiceManifestStatus, string> = {
  ready: '索引就绪',
  missing: '入队时补齐',
  invalid: '索引损坏',
  unlisted: '清单未包含',
}
const voiceKinds = ['zh', 'ja'] as const
const readyVoice = { zh: 'ready', ja: 'ready' } as const
type DownloadMode = 'assets-with-voice' | 'assets' | 'voice'

const size = (value = 0) =>
  value >= 1024 ** 3
    ? `${(value / 1024 ** 3).toFixed(2)} GiB`
    : value >= 1024 ** 2
      ? `${(value / 1024 ** 2).toFixed(1)} MiB`
      : `${(value / 1024).toFixed(1)} KiB`

export interface DownloadPrefillRequest {
  platform: ResourcePlatform
  sourceKey?: string
  nonce: number
}

export default function ResourceDownloadQueue({
  online,
  distribution,
  queuedManifest,
  prefillRequest,
  onCatalogueChanged,
}: {
  online: boolean
  distribution: ResourceDistributionData | null
  queuedManifest?: EnqueuedDownload | null
  prefillRequest?: DownloadPrefillRequest | null
  onCatalogueChanged: () => void
}) {
  const [queue, setQueue] = useState<DownloadQueueData | null>(null)
  const [files, setFiles] = useState<SavedDownloadManifest[]>([])
  const [platform, setPlatform] = useState<ResourcePlatform>('pc')
  const [selected, setSelected] = useState('')
  const [mode, setMode] = useState<DownloadMode>('assets-with-voice')
  const [voiceLanguages, setVoiceLanguages] = useState<VoiceLanguage[]>(['zh'])
  const [scope, setScope] = useState<DownloadScope>('all')
  const [parallel, setParallel] = useState(1)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [catalogueError, setCatalogueError] = useState('')
  const [manifestResult, setManifestResult] = useState<DownloadTask | null>(null)
  const [history, setHistory] = useState(false)
  const [settingsOpen, setSettingsOpen] = useState(false)

  const pending = useRef(false)
  const queueRequest = useRef(0)
  const catalogueRequest = useRef(0)
  const previousManifestStates = useRef<Map<string, string> | null>(null)
  const previousVoicePending = useRef<Set<string>>(new Set())
  const preferred = useRef('')
  const sourceChosen = useRef(false)
  const section = useRef<HTMLDivElement>(null)

  const kind: DownloadKind = mode === 'voice' ? 'voice' : 'assets'
  const needsVoice = mode === 'voice' || mode === 'assets-with-voice'

  const load = async () => {
    if (!online || pending.current) return
    pending.current = true
    const id = queueRequest.current
    try {
      const result = await fetchDownloadQueue()
      if (result.code !== 0) throw new Error(result.msg)
      if (id === queueRequest.current) {
        setQueue(result.data)
        setError('')
      }
    } catch (e: any) {
      if (id === queueRequest.current) setError(e.message || '读取下载队列失败')
    } finally {
      pending.current = false
    }
  }

  const catalogue = async () => {
    const id = ++catalogueRequest.current
    try {
      const result = await fetchDownloadCatalogue()
      if (result.code !== 0) throw new Error(result.msg)
      if (id === catalogueRequest.current) {
        setFiles(result.data.files)
        setCatalogueError('')
      }
    } catch (e: any) {
      if (id === catalogueRequest.current) setCatalogueError(e.message || '读取本地清单列表失败')
    }
  }

  useEffect(() => {
    if (!online) return
    void load()
    void catalogue()
    const timer = setInterval(() => void load(), 1500)
    return () => clearInterval(timer)
  }, [online])

  useEffect(() => {
    if (!online || !queue) return
    const manifests = queue.tasks.filter((task) => task.kind === 'manifest')
    const previous = previousManifestStates.current
    previousManifestStates.current = new Map(manifests.map((task) => [task.id, task.state]))
    const pendingVoice = previousVoicePending.current
    previousVoicePending.current = new Set(queue.tasks.filter((task) => task.source.pending_voice).map((task) => task.id))
    if (queue.tasks.some((task) => pendingVoice.has(task.id) && !task.source.pending_voice)) void catalogue()
    if (!previous) return
    const finished = manifests.filter(
      (task) => (task.state === 'completed' || task.state === 'failed') && previous.get(task.id) !== task.state,
    )
    const latest = finished[finished.length - 1]
    if (latest) setManifestResult(latest)
    if (finished.length) {
      void catalogue()
      onCatalogueChanged()
    }
  }, [online, queue])

  useEffect(() => {
    if (queue) setParallel(queue.parallel_tasks)
  }, [queue?.parallel_tasks])

  const profiles = distribution?.profiles.filter((p) => p.platform === platform && p.ready && !p.removed) || []
  const registeredFilenames = new Set(
    (distribution?.profiles || [])
      .filter((p) => p.platform === platform && (p.ready || p.removed))
      .map((p) => p.assethash),
  )
  const options = [
    ...profiles.map((p) => ({
      key: `p:${p.id}`,
      label: formatManifestLabel(p.label, true),
      badge: formatOriginBadge(p.origin),
      voiceStatus: readyVoice,
    })),
    ...files
      .filter((f) => f.platform === platform && !registeredFilenames.has(f.filename))
      .map((f) => ({
        key: `f:${f.filename}`,
        label: formatLooseManifestName(f.filename),
        badge: '未归档文件',
        voiceStatus: f.voice_status,
      })),
  ]

  const voiceStatus = options.find((option) => option.key === selected)?.voiceStatus
  const voiceBlocked = (lang: VoiceLanguage) => voiceStatus?.[lang] === 'invalid' || voiceStatus?.[lang] === 'unlisted'
  const selectedVoices = voiceLanguages.filter((lang) => !voiceBlocked(lang))
  const needsVoicePreparation =
    needsVoice &&
    selected.startsWith('f:') &&
    selectedVoices.some((lang) => voiceStatus?.[lang] === 'missing' || !voiceStatus)

  useEffect(() => {
    if (preferred.current && options.some((o) => o.key === preferred.current)) {
      setSelected(preferred.current)
      preferred.current = ''
      sourceChosen.current = true
      return
    }
    const effective = distribution?.platforms[platform].effective_id
    if (!sourceChosen.current && effective && options.some((o) => o.key === `p:${effective}`)) {
      setSelected(`p:${effective}`)
      sourceChosen.current = true
      return
    }
    if (!options.some((o) => o.key === selected)) setSelected(options[0]?.key || '')
  }, [platform, distribution, files])

  useEffect(() => {
    if (!prefillRequest) return
    sourceChosen.current = true
    if (prefillRequest.sourceKey) {
      preferred.current = prefillRequest.sourceKey
      setSelected(prefillRequest.sourceKey)
    }
    setPlatform(prefillRequest.platform)
    void catalogue()
  }, [prefillRequest?.nonce])

  const updateQueue = (data: DownloadQueueData) => {
    queueRequest.current++
    setQueue(data)
  }

  const acceptQueuedManifest = (queued: EnqueuedDownload) => {
    queueRequest.current++
    setQueue((current) => {
      if (!current) return queued.queue
      if (current.tasks.some((task) => task.id === queued.task_id)) return current
      const added = queued.queue.tasks.find((task) => task.id === queued.task_id)
      return added ? { ...current, tasks: [...current.tasks, added] } : current
    })
    setHistory(false)
    setManifestResult(null)
    setError('')
    section.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  useEffect(() => {
    if (queuedManifest) acceptQueuedManifest(queuedManifest)
  }, [queuedManifest])

  const perform = async (action: string, id?: string, taskLabel?: string) => {
    if (action === 'remove') {
      const confirmed = await confirmAction({
        title: '移除任务记录确认',
        message: (
          <>
            确定要从历史记录中移除任务「<strong>{taskLabel || id?.slice(0, 8)}</strong>」吗？
          </>
        ),
        detail: '只会清理队列记录条目，已经下载到本地缓存目录的游戏资源文件不会被删除。',
        confirmText: '确认移除',
        tone: 'warning',
      })
      if (!confirmed) return
    }
    setBusy(true)
    setError('')
    try {
      const result = await operateDownload(action, id)
      if (result.code !== 0) throw new Error(result.msg)
      updateQueue(result.data)
      if (action === 'remove') toast.success('已移除任务记录')
      else if (action === 'start') toast.success('下载任务已开始执行')
      else if (action === 'resume') toast.success('下载任务已继续')
      else if (action === 'pause') toast.info('下载任务已暂停')
      else if (action === 'cancel') toast.info('下载任务已取消')
      else if (action === 'pause_all') toast.info('全局下载队列已暂停')
      else if (action === 'resume_all') toast.success('全局下载队列已恢复继续')
    } catch (e: any) {
      const msg = e.message || '操作失败'
      setError(msg)
      toast.danger(msg)
    } finally {
      setBusy(false)
    }
  }

  const add = async () => {
    if (!online || busy || !selected || (needsVoice && !selectedVoices.length)) return
    setBusy(true)
    setError('')
    try {
      const result = await enqueueDownload({
        platform,
        kind,
        scope,
        download: false,
        voice_languages: needsVoice ? selectedVoices : [],
        ...(needsVoice && selected.startsWith('f:') ? { prepare_manifest: true } : {}),
        ...(selected.startsWith('p:') ? { profile_id: selected.slice(2) } : { filename: selected.slice(2) }),
      })
      if (result.code !== 0) throw new Error(result.msg)
      updateQueue(result.data.queue)
      setHistory(false)
      toast.success(
        needsVoicePreparation
          ? '已加入分析队列：待自动补齐语音索引并比对缺失文件'
          : '已加入分析队列：正在比对本地库存，算好大小后等你确认下载',
      )
    } catch (e: any) {
      const errMsg = e.message || '加入队列失败'
      setError(errMsg)
      toast.danger(errMsg)
    } finally {
      setBusy(false)
    }
  }

  const applyParallel = async () => {
    setBusy(true)
    setError('')
    try {
      const result = await setDownloadQueueSettings(parallel)
      if (result.code !== 0) throw new Error(result.msg)
      updateQueue(result.data)
      toast.success('并行任务数已保存，当前批次结束后自动应用')
    } catch (e: any) {
      const errMsg = e.message || '设置并行任务数失败'
      setError(errMsg)
      toast.danger(errMsg)
    } finally {
      setBusy(false)
    }
  }

  const useManifest = (task: DownloadTask) => {
    const matchedProfile = distribution?.profiles.find(
      (p) => p.platform === task.platform && p.ready && !p.removed && p.assethash === task.source.filename,
    )
    const targetKey = matchedProfile ? `p:${matchedProfile.id}` : `f:${task.source.filename}`
    preferred.current = targetKey
    const languages = task.for_distribution ? [...voiceKinds] : task.voice_languages || []
    setPlatform(task.platform)
    setMode(languages.length ? 'assets-with-voice' : 'assets')
    setSelected(targetKey)
    setVoiceLanguages(languages.length ? languages : ['zh'])
    void catalogue()
    onCatalogueChanged()
    toast.success('已在上方选好这份刚拉取的官方清单，点击右侧加入下载队列即可')
    section.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }

  const report = async (id: string) => {
    setError('')
    try {
      const result = await fetchDownloadReport(id)
      if (result.code !== 0) throw new Error(result.msg)
      const url = URL.createObjectURL(new Blob([JSON.stringify(result.data, null, 2)], { type: 'application/json' }))
      const anchor = document.createElement('a')
      anchor.href = url
      anchor.download = `资源下载报告_${id.slice(0, 8)}.json`
      anchor.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      toast.success('下载详情报告已导出')
    } catch (e: any) {
      const msg = e.message || '导出报告失败'
      setError(msg)
      toast.danger(msg)
    }
  }

  const canToggleQueue = !!queue?.tasks.some((task) =>
    queue.paused
      ? task.state === 'paused' || task.state === 'queued'
      : ['queued', 'waiting_passive', 'indexing', 'downloading'].includes(task.state),
  )

  return (
    <div ref={section} className="scroll-mt-20 space-y-6" id="active-downloads">
      <Section
        title="新建下载任务"
        description="所有平台资源共用本地缓存目录；切换游戏存档不会打断进行中的下载。"
        actions={
          <OfficialResourceProbe variant="trigger" platform={platform} online={online} onQueued={acceptQueuedManifest} />
        }
      >
        <Card className="space-y-4 p-5 border border-separator/60">
          <div className="grid gap-4 md:grid-cols-3">
            <Select
              aria-label="选择平台"
              selectedKey={platform}
              isDisabled={busy}
              onSelectionChange={(key) => {
                if (key && key !== platform) {
                  sourceChosen.current = false
                  preferred.current = ''
                  setSelected('')
                  setPlatform(key as ResourcePlatform)
                  void catalogue()
                }
              }}
            >
              <Label>平台渠道</Label>
              <Select.Trigger>
                <Select.Value />
                <Select.Indicator />
              </Select.Trigger>
              <Select.Popover>
                <ListBox>
                  {(['pc', 'android', 'ios'] as const).map((p) => (
                    <ListBox.Item id={p} key={p} textValue={platformNames[p]}>
                      {platformNames[p]}
                    </ListBox.Item>
                  ))}
                </ListBox>
              </Select.Popover>
            </Select>

            <Select
              aria-label="目标版本清单"
              selectedKey={selected || null}
              isDisabled={busy || !options.length}
              onSelectionChange={(key) => {
                if (key) {
                  sourceChosen.current = true
                  preferred.current = ''
                  setSelected(String(key))
                }
              }}
            >
              <Label>目标版本清单（想下哪个版本）</Label>
              <Select.Trigger>
                <Select.Value />
                <Select.Indicator />
              </Select.Trigger>
              <Select.Popover>
                <ListBox>
                  {options.map((o) => (
                    <ListBox.Item id={o.key} key={o.key} textValue={`${o.badge} · ${o.label}`}>
                      <div className="flex items-center justify-between gap-2 min-w-0">
                        <span className="truncate">{o.label}</span>
                        <span className="shrink-0 text-[10px] font-medium text-muted">{o.badge}</span>
                      </div>
                    </ListBox.Item>
                  ))}
                </ListBox>
              </Select.Popover>
            </Select>

            <Select
              aria-label="下载内容"
              selectedKey={mode}
              isDisabled={busy}
              onSelectionChange={(key) => {
                if (key) setMode(key as DownloadMode)
              }}
            >
              <Label>需要下载的内容</Label>
              <Select.Trigger>
                <Select.Value />
                <Select.Indicator />
              </Select.Trigger>
              <Select.Popover>
                <ListBox>
                  <ListBox.Item id="assets-with-voice">游戏资产 + 语音包</ListBox.Item>
                  <ListBox.Item id="assets">仅游戏资产（不含语音）</ListBox.Item>
                  <ListBox.Item id="voice">仅语音包</ListBox.Item>
                </ListBox>
              </Select.Popover>
            </Select>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-4">
            {kind !== 'voice' && (
              <div className="space-y-1.5">
                <Label>资源范围</Label>
                <div className="flex flex-wrap gap-2">
                  {(['required', 'extended', 'all'] as const).map((s) => (
                    <Button
                      key={s}
                      size="sm"
                      variant={scope === s ? 'primary' : 'secondary'}
                      isDisabled={busy}
                      aria-pressed={scope === s}
                      onPress={() => setScope(s)}
                    >
                      {scopes[s]}
                    </Button>
                  ))}
                </div>
              </div>
            )}

            {needsVoice && (
              <fieldset className="space-y-1.5">
                <legend className="text-sm font-medium">语音语种</legend>
                <div className="flex flex-wrap gap-5">
                  {(['zh', 'ja'] as const).map((lang) => {
                    const status = voiceStatus?.[lang]
                    return (
                      <Checkbox
                        key={lang}
                        isSelected={voiceLanguages.includes(lang)}
                        isDisabled={busy || voiceBlocked(lang)}
                        onChange={(checked) =>
                          setVoiceLanguages((current) =>
                            checked ? [...current, lang] : current.filter((value) => value !== lang),
                          )
                        }
                      >
                        <Checkbox.Content>
                          <Checkbox.Control>
                            <Checkbox.Indicator />
                          </Checkbox.Control>
                          <Label className="cursor-pointer">
                            {voiceNames[lang]}
                            {status && (
                              <span className="ms-1.5 text-[11px] text-muted">
                                ({voiceStatusLabels[status]})
                              </span>
                            )}
                          </Label>
                        </Checkbox.Content>
                      </Checkbox>
                    )
                  })}
                </div>
              </fieldset>
            )}
          </div>

          {catalogueError && (
            <p role="alert" className="text-xs text-danger">
              本地清单读取失败：{catalogueError}
            </p>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-separator/70 pt-3.5">
            <span className="text-xs text-muted">
              入队后会先扫描本地已缓存文件，算出真实需要下载的大小，再等待你点击「开始下载」，不会直接偷跑流量。
            </span>
            <Button
              variant="primary"
              className="gap-1.5"
              isDisabled={!online || busy || !selected || (needsVoice && !selectedVoices.length)}
              onPress={add}
            >
              <Search className="size-4" />
              分析缺失并加入队列
            </Button>
          </div>
        </Card>
      </Section>

      <Section
        title="下载队列与进度"
        description="队列会自动合并相同文件缓存；已准备就绪的任务点击「开始下载」即全速拉取。"
        actions={
          <Button size="sm" variant="secondary" className="gap-1.5" onPress={() => setSettingsOpen(true)}>
            <SlidersHorizontal className="size-3.5" />
            并发与限速 · {queue?.file_concurrency || 32} 路
          </Button>
        }
      >
        <Card className="space-y-4 p-5 border border-separator/60">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <p className="text-xs text-muted">当前总下载速度</p>
              <p className="text-2xl font-semibold tabular-nums">{size(queue?.total_speed_bps)} /s</p>
              <p className="mt-1 text-xs text-muted">
                活动任务 {queue?.active_task_ids.length || 0} 条 · 下载通道 {queue?.active_files || 0} / {queue?.file_concurrency || 32} 路
              </p>
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <NumberField
                className="w-36"
                aria-label="同时处理任务数"
                minValue={1}
                maxValue={8}
                value={parallel}
                onChange={(value) => {
                  if (Number.isFinite(value)) setParallel(value)
                }}
                isDisabled={busy}
              >
                <Label>并行任务数</Label>
                <NumberField.Group>
                  <NumberField.DecrementButton />
                  <NumberField.Input />
                  <NumberField.IncrementButton />
                </NumberField.Group>
              </NumberField>
              <Button variant="secondary" isDisabled={!online || busy || parallel === queue?.parallel_tasks} onPress={applyParallel}>
                应用
              </Button>
              <Button
                variant="secondary"
                isDisabled={!online || busy || !canToggleQueue}
                onPress={() => perform(queue?.paused ? 'resume_all' : 'pause_all')}
              >
                {queue?.paused ? <Play className="size-4" /> : <Pause className="size-4" />}
                {queue?.paused ? '全部继续' : '全部暂停'}
              </Button>
              <Button
                isIconOnly
                aria-label="刷新下载队列"
                variant="ghost"
                onPress={() => {
                  void load()
                  void catalogue()
                }}
                isDisabled={!online}
              >
                <RefreshCw className="size-4" />
              </Button>
            </div>
          </div>

          {!!queue?.active_group_id && (
            <ProgressBar
              aria-label="当前执行组进度"
              value={
                queue.group_stats.total_bytes
                  ? Math.min(100, (100 * ((queue.group_stats.cached_bytes || 0) + (queue.group_stats.done_bytes || 0))) / queue.group_stats.total_bytes)
                  : 0
              }
            >
              <Label>当前批次总进度（已自动跳过本地重复文件）</Label>
              <ProgressBar.Output />
              <ProgressBar.Track>
                <ProgressBar.Fill />
              </ProgressBar.Track>
            </ProgressBar>
          )}

          {queue?.gate.passive_pending && (
            <p role="status" className="text-sm text-warning">
              游戏客户端正在主动从本机回源拉取资源，当前主动下载任务暂缓片刻以优先保障游戏流畅。
            </p>
          )}
          {queue?.paused && (
            <p role="status" className="text-sm text-muted">
              全局下载队列已暂停，点击「全部继续」恢复调度。
            </p>
          )}
          {(error || queue?.warning) && (
            <p role="alert" className="text-sm text-danger">
              {error || queue?.warning}
            </p>
          )}

          {manifestResult && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-accent/35 bg-accent-soft/20 p-3 text-sm">
              <p
                role={manifestResult.state === 'failed' ? 'alert' : 'status'}
                className={`min-w-0 flex-1 break-all ${manifestResult.state === 'failed' ? 'text-danger' : 'text-foreground'}`}
              >
                {platformNames[manifestResult.platform]} · {manifestResult.message}（{manifestResult.source.filename}）
              </p>
              {manifestResult.state === 'completed' && (
                <Button size="sm" variant="primary" isDisabled={!online || busy} onPress={() => useManifest(manifestResult)}>
                  用这份清单下载游戏资源
                </Button>
              )}
              <Button isIconOnly size="sm" variant="ghost" aria-label="关闭清单任务提示" onPress={() => setManifestResult(null)}>
                <X className="size-4" />
              </Button>
            </div>
          )}

          <div className="flex justify-between items-center border-t border-separator pt-4">
            <p className="text-sm font-medium">{history ? '历史任务记录' : '当前队列任务'}</p>
            <Button size="sm" variant="ghost" onPress={() => setHistory((v) => !v)}>
              {history ? '返回活动队列' : '查看已完成 / 失败记录'}
            </Button>
          </div>

          {(queue?.tasks || [])
            .filter((t) => terminal.has(t.state) === history)
            .map((task) => {
              const isReadyConfirm = task.state === 'ready'
              return (
                <div
                  key={task.id}
                  className={cn(
                    'space-y-3 border-t border-separator pt-4',
                    isReadyConfirm && 'rounded-xl border border-accent/40 bg-accent-soft/15 p-3.5',
                  )}
                >
                  <div className="flex flex-wrap justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <p className="break-all text-sm font-semibold">{task.label}</p>
                      <p className="mt-1 text-xs text-muted">
                        {platformNames[task.platform]} ·{' '}
                        {task.kind === 'manifest' ? '拉取官方清单' : `${task.kind === 'voice' ? '仅语音包' : '游戏资产'} · ${scopes[task.scope]}`}
                        {task.voice_languages?.length
                          ? ` · ${task.voice_languages.map((lang) => voiceNames[lang]).join('、')}`
                          : ''}
                      </p>
                    </div>
                    <Chip
                      size="sm"
                      variant="soft"
                      color={
                        task.state === 'failed'
                          ? 'danger'
                          : task.state === 'warnings'
                            ? 'warning'
                            : isReadyConfirm
                              ? 'accent'
                              : task.state === 'completed'
                                ? 'success'
                                : 'default'
                      }
                    >
                      {states[task.state] || task.state}
                    </Chip>
                  </div>

                  <ProgressBar aria-label={`${task.label}下载进度`} value={task.progress_percent}>
                    <div className="flex justify-between text-xs text-muted">
                      <span>{task.progress_percent.toFixed(1)}%</span>
                      <ProgressBar.Output />
                    </div>
                    <ProgressBar.Track>
                      <ProgressBar.Fill />
                    </ProgressBar.Track>
                  </ProgressBar>

                  <div className="flex flex-wrap justify-between gap-2 text-xs text-muted">
                    <span>
                      已完成 {(task.stats.cached_files || 0) + (task.stats.done_files || 0)} / {task.stats.total_files ?? '分析中'}
                      {' · '}本地命中 {task.stats.cached_files || 0} 个
                      {' · '}待下载 {size(task.stats.needed_bytes)}
                    </span>
                    <span>
                      {size(task.speed_bps)} /s · 本次累计接收 {size(task.wire_bytes)}
                    </span>
                  </div>

                  <p className="text-xs text-muted">
                    {queue?.paused && task.state === 'queued' ? '队列暂停中，恢复后自动继续' : task.message}
                  </p>

                  {task.stats.output_dir && (
                    <p className="break-all text-xs text-muted">
                      保存位置：{task.stats.output_dir} · 磁盘剩余 {size(task.stats.free_bytes)}
                    </p>
                  )}
                  {!!task.stats.unresolved_count && (
                    <p className="text-xs text-warning">
                      有 {task.stats.unresolved_count} 个资源引用缺少下载说明，详情可点「导出报告」查看。
                    </p>
                  )}
                  {!!task.stats.failed_files && (
                    <p className="text-xs text-danger">
                      {task.stats.failed_files} 个文件下载失败：{task.stats.failures?.[0]?.error}
                    </p>
                  )}

                  <div className="flex flex-wrap justify-end gap-2">
                    <Button size="sm" variant="ghost" onPress={() => report(task.id)}>
                      导出报告
                    </Button>
                    {task.state === 'queued' && (
                      <>
                        <Button isIconOnly size="sm" variant="ghost" aria-label="任务上移" isDisabled={busy} onPress={() => perform('up', task.id)}>
                          <ArrowUp className="size-4" />
                        </Button>
                        <Button isIconOnly size="sm" variant="ghost" aria-label="任务下移" isDisabled={busy} onPress={() => perform('down', task.id)}>
                          <ArrowDown className="size-4" />
                        </Button>
                      </>
                    )}
                    {['ready', 'paused'].includes(task.state) && (
                      <Button
                        size="sm"
                        variant="primary"
                        className="gap-1.5"
                        isDisabled={busy}
                        onPress={() => perform(task.state === 'ready' ? 'start' : 'resume', task.id)}
                      >
                        <Play className="size-3.5" />
                        {task.state === 'ready' ? '确认开始下载' : '继续下载'}
                      </Button>
                    )}
                    {!terminal.has(task.state) && !['ready', 'paused'].includes(task.state) && (
                      <Button size="sm" variant="secondary" className="gap-1.5" isDisabled={busy} onPress={() => perform('pause', task.id)}>
                        <Pause className="size-3.5" />
                        暂停
                      </Button>
                    )}
                    {!terminal.has(task.state) && (
                      <Button size="sm" variant="danger-soft" className="gap-1.5" isDisabled={busy} onPress={() => perform('cancel', task.id)}>
                        <X className="size-3.5" />
                        取消任务
                      </Button>
                    )}
                    {task.state === 'failed' && (
                      <Button size="sm" variant="secondary" isDisabled={busy} onPress={() => perform('retry', task.id)}>
                        重试失败文件
                      </Button>
                    )}
                    {task.kind === 'manifest' && task.state === 'completed' && (
                      <Button size="sm" variant="primary" className="gap-1.5" onPress={() => useManifest(task)}>
                        <Plus className="size-3.5" />
                        用这份清单下资源
                      </Button>
                    )}
                    {terminal.has(task.state) && (
                      <Button
                        size="sm"
                        variant="ghost"
                        isDisabled={busy}
                        onPress={() => void perform('remove', task.id, task.label)}
                      >
                        <Trash2 className="size-3.5" />
                        移除记录
                      </Button>
                    )}
                  </div>
                </div>
              )
            })}

          {!queue?.tasks.some((t) => terminal.has(t.state) === history) && (
            <p className="py-5 text-center text-sm text-muted">
              {history ? '暂无已完成或失败的任务记录' : '当前下载队列为空'}
            </p>
          )}
        </Card>
      </Section>

      {/* 并发与限速弹窗 */}
      <Modal.Root isOpen={settingsOpen} onOpenChange={setSettingsOpen}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-xl pointer-events-none">
            <Modal.Dialog className="w-full pointer-events-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl space-y-4">
              <Modal.Header className="flex items-center justify-between border-b border-separator pb-3">
                <Modal.Heading className="text-base font-semibold">下载并发与限速设置</Modal.Heading>
                <Button isIconOnly size="sm" variant="ghost" aria-label="关闭下载设置" onPress={() => setSettingsOpen(false)}>
                  <X className="size-4" />
                </Button>
              </Modal.Header>
              <Modal.Body className="py-2">
                <ResourceDownloadControls online={online} progress={null} embedded />
              </Modal.Body>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>
    </div>
  )
}
