import { useEffect, useRef, useState } from 'react'
import { Check, CheckCircle2, Copy, Download, FilePlus2, RotateCcw, Save, SlidersHorizontal, Trash2, X } from 'lucide-react'
import { Button, Card, Chip, Input, Label, ListBox, Modal, Select, TextField } from '@heroui/react'
import { Section } from '../components/kit'
import { confirmAction } from '../components/ConfirmDialog'
import {
  deleteManifest,
  generateManifest,
  previewManifest,
  removeManifest,
  restoreManifest,
  saveResourceDistribution,
  type ChannelManifestSelection,
  type EnqueuedDownload,
  type ManifestGenerateInput,
  type ManifestPreview,
  type ManifestProfile,
  type ResourceDistributionData,
  type ResourcePlatform,
} from '../lib/api'
import { toast } from '../lib/toast'
import ResourcePlatformCard, { formatManifestLabel, formatOriginBadge, platformNames, platformChannels as channels } from './ResourcePlatformCard'
import OfficialResourceProbe from './OfficialResourceProbe'

const platforms = ['pc', 'android', 'ios'] as const
const fixedBuilds = ['229', '311', '321']
type Draft = Record<ResourcePlatform, ChannelManifestSelection>

const fromSaved = (data: ResourceDistributionData): Draft =>
  Object.fromEntries(
    platforms.map((p) => {
      const row = data.platforms[p]
      return [
        p,
        {
          selected_id: row.selected_id === 'auto' && !row.asset_auto_available ? row.effective_id : row.selected_id,
          fallback_id: row.fallback_id,
          app_version: row.app_version || (p === 'pc' ? '307' : '308'),
        },
      ]
    }),
  ) as Draft

const sameSelection = (a: ChannelManifestSelection, b: ChannelManifestSelection) =>
  a.selected_id === b.selected_id &&
  a.fallback_id === b.fallback_id &&
  (a.app_version || '') === (b.app_version || '')

const equal = (a: Draft, b: Draft) => platforms.every((p) => sameSelection(a[p], b[p]))

export default function ResourceManifestManager({
  data,
  activeSection,
  onSaved,
  onQuickDownload,
  onQueuedOfficial,
  disabled,
}: {
  data: ResourceDistributionData
  activeSection: 'channels' | 'manifests'
  onSaved: (data: ResourceDistributionData) => void
  onQuickDownload?: (platform: ResourcePlatform, profileId: string) => void
  onQueuedOfficial?: (result: EnqueuedDownload) => void
  disabled: boolean
}) {
  const [draft, setDraft] = useState<Draft>(() => fromSaved(data))
  const [custom, setCustom] = useState(false)
  const [busy, setBusy] = useState(false)
  const [filter, setFilter] = useState<ResourcePlatform>('pc')
  const [showRemoved, setShowRemoved] = useState(false)
  const [generator, setGenerator] = useState(false)
  const [generatorPlatform, setGeneratorPlatform] = useState<ResourcePlatform>('pc')
  const [generatorBase, setGeneratorBase] = useState('')
  const [removing, setRemoving] = useState<ManifestProfile | null>(null)
  const [copiedId, setCopiedId] = useState('')
  const previousData = useRef(data)
  const windowsAuto = data.platforms.pc.asset_auto_available

  useEffect(() => {
    const old = fromSaved(previousData.current)
    const saved = fromSaved(data)
    setDraft(
      (current) =>
        Object.fromEntries(
          platforms.map((p) => {
            const valid =
              current[p].selected_id === 'auto'
                ? data.platforms[p].asset_auto_available
                : data.profiles.some((r) => r.id === current[p].selected_id && r.ready)
            const clean = sameSelection(current[p], old[p])
            return [p, clean || !valid ? saved[p] : current[p]]
          }),
        ) as Draft,
    )
    previousData.current = data
  }, [data])

  const presets = (build: string): Draft => {
    if (build === 'auto') return { ...draft, pc: { ...draft.pc, selected_id: 'auto' } }
    return Object.fromEntries(
      platforms.map((p) => {
        const officials = data.profiles
          .filter((r) => r.platform === p && r.origin === 'native' && r.ready)
          .sort(
            (a, b) =>
              Number(b.resource_version) - Number(a.resource_version) || (b.registered_at || 0) - (a.registered_at || 0),
          )
        const fallback = data.platforms[p].latest_native_id || officials[0]?.id || data.platforms[p].fallback_id
        return [
          p,
          {
            selected_id: officials.find((r) => r.resource_version === build)?.id || fallback,
            fallback_id: fallback,
            app_version: draft[p].app_version,
          },
        ]
      }),
    ) as Draft
  }

  const presetKeys = windowsAuto ? ['auto', ...fixedBuilds] : fixedBuilds
  const preset = custom ? 'custom' : presetKeys.find((p) => equal(draft, presets(p))) || 'custom'
  const isDirty = !equal(draft, fromSaved(data))

  const apply = async () => {
    setBusy(true)
    try {
      const saved = fromSaved(data)
      const changes = Object.fromEntries(
        platforms.filter((p) => !sameSelection(draft[p], saved[p])).map((p) => [p, draft[p]]),
      )
      const result = await saveResourceDistribution(changes)
      onSaved(result.data)
      toast.success('三端渠道配置已应用，游戏下次检查版本时生效')
    } catch (e: any) {
      toast.danger(e.message || '应用配置失败')
    } finally {
      setBusy(false)
    }
  }

  const applySingleProfile = async (profile: ManifestProfile) => {
    setBusy(true)
    try {
      const row = data.platforms[profile.platform]
      const currentSel: ChannelManifestSelection = {
        selected_id: profile.id,
        fallback_id: row.fallback_id,
        app_version: row.app_version || (profile.platform === 'pc' ? '307' : '308'),
      }
      const result = await saveResourceDistribution({ [profile.platform]: currentSel })
      onSaved(result.data)
      toast.success(`已将 ${platformNames[profile.platform]} 切换为「${formatManifestLabel(profile.label)}」`)
    } catch (e: any) {
      toast.danger(e.message || '设为当前生效失败')
    } finally {
      setBusy(false)
    }
  }

  const remove = async () => {
    if (!removing) return
    setBusy(true)
    try {
      const result = await removeManifest(removing.id)
      onSaved(result.data)
      toast.success(result.data.operation_notice || '已移入回收站')
      setRemoving(null)
    } catch (e: any) {
      toast.danger(e.message || '移除失败')
    } finally {
      setBusy(false)
    }
  }

  const restore = async (id: string) => {
    setBusy(true)
    try {
      const result = await restoreManifest(id)
      onSaved(result.data)
      toast.success('已从回收站恢复，可以在列表中设为生效')
    } catch (e: any) {
      toast.danger(e.message || '恢复失败')
    } finally {
      setBusy(false)
    }
  }

  const purgeRecycled = (profile: ManifestProfile) => {
    void confirmAction({
      title: '彻底删除回收站清单确认',
      message: (
        <>
          确定要从回收站彻底删除自定义清单「<strong>{formatManifestLabel(profile.label)}</strong>」吗？
        </>
      ),
      detail: '记录将从清单库中移除，恢复快照也会一并送入系统回收站（官方清单和本地共享资源缓存不受影响）。',
      confirmText: '确认彻底删除',
      tone: 'danger',
      onConfirm: async () => {
        setBusy(true)
        try {
          const result = await deleteManifest({ id: profile.id })
          if (result.data && 'catalogue' in result.data) {
            onSaved(result.data.catalogue)
          }
          toast.success(`已彻底清除回收站中的「${formatManifestLabel(profile.label)}」`)
        } catch (e: any) {
          toast.danger(e.message || '删除清单失败')
        } finally {
          setBusy(false)
        }
      },
    })
  }

  const openGenerator = (platform: ResourcePlatform, base = '') => {
    setGeneratorPlatform(platform)
    setGeneratorBase(base)
    setGenerator(true)
  }

  const handleCopyHash = (id: string, hash: string) => {
    void navigator.clipboard.writeText(hash).then(() => {
      setCopiedId(id)
      toast.success('清单文件名已复制到剪贴板')
      setTimeout(() => setCopiedId((prev) => (prev === id ? '' : prev)), 1500)
    })
  }

  return (
    <>
      {activeSection === 'channels' && (
        <div className="space-y-5">
          {/* 顶部统配预设条 */}
          <Card className="p-4 sm:p-5 border border-separator/60">
            <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex items-start gap-3 min-w-0">
                <span className="grid size-10 shrink-0 place-items-center rounded-2xl bg-accent/10 text-accent">
                  <SlidersHorizontal className="size-5" />
                </span>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold text-foreground">快速统配方案</h3>
                    {isDirty && (
                      <Chip size="sm" variant="soft" color="warning">
                        <Chip.Label>有未保存调整</Chip.Label>
                      </Chip>
                    )}
                  </div>
                  <p className="mt-1 text-xs text-muted">
                    选一套预设统一对齐三端官方版本，或在下方卡片中按平台独立选择；调整后点击右侧「应用并生效」。
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-end gap-3 shrink-0">
                <Select
                  className="w-60"
                  aria-label="三端快速预设"
                  selectedKey={preset}
                  isDisabled={disabled || busy}
                  onSelectionChange={(key) => {
                    if (!key) return
                    if (key === 'custom') {
                      setCustom(true)
                      return
                    }
                    setDraft(presets(String(key)))
                    setCustom(false)
                  }}
                >
                  <Label>快速预设</Label>
                  <Select.Trigger>
                    <Select.Value />
                    <Select.Indicator />
                  </Select.Trigger>
                  <Select.Popover>
                    <ListBox>
                      {windowsAuto && (
                        <ListBox.Item id="auto" textValue="PC 自动匹配本地官方清单">
                          PC 自动匹配本地官方清单
                        </ListBox.Item>
                      )}
                      {fixedBuilds.map((v) => (
                        <ListBox.Item id={v} key={v} textValue={`官方 Build ${v}`}>
                          官方 Build {v}
                        </ListBox.Item>
                      ))}
                      <ListBox.Item id="custom" textValue="自定义组合">
                        自定义组合
                      </ListBox.Item>
                    </ListBox>
                  </Select.Popover>
                </Select>

                {isDirty && (
                  <Button
                    size="sm"
                    variant="ghost"
                    isDisabled={busy}
                    onPress={() => {
                      setDraft(fromSaved(data))
                      setCustom(false)
                    }}
                  >
                    撤销修改
                  </Button>
                )}

                <Button
                  variant="primary"
                  className="gap-1.5"
                  onPress={apply}
                  isDisabled={disabled || busy || !isDirty}
                >
                  <Save className="size-4" />
                  {busy ? '正在保存…' : '应用并生效'}
                </Button>
              </div>
            </div>
          </Card>

          {/* 三端渠道配置矩阵 */}
          <Section
            title="各平台下发设置"
            description="决定游戏客户端连接本地服务时拿到哪份资源清单，并可一键跳转到对应版本的下载或新建自定义兼容版。"
          >
            <div className="grid items-start gap-4 lg:grid-cols-3">
              {platforms.map((platform) => (
                <ResourcePlatformCard
                  key={platform}
                  platform={platform}
                  data={data}
                  value={draft[platform]}
                  disabled={disabled || busy}
                  onChange={(value) => {
                    setDraft((d) => ({ ...d, [platform]: value }))
                    setCustom(false)
                  }}
                  onQuickDownload={onQuickDownload}
                  onCreateCustom={(p, baseId) => openGenerator(p, baseId)}
                />
              ))}
            </div>
          </Section>
        </div>
      )}

      {activeSection === 'manifests' && (
        <div className="space-y-6">
          <OfficialResourceProbe
            variant="section"
            online={!disabled}
            platform={filter}
            onQueued={(queued) => onQueuedOfficial?.(queued)}
          />

          <Section
            title="本地清单库（官方与自定义）"
            description="「官方」清单为经过校验的原版资源目录；如果需要让不同版本号的游戏客户端也能加载本地现有资源，可以基于官方清单创建一个「自定义」兼容版本。"
          >
            <Card className="overflow-hidden p-4 sm:p-5 border border-separator/60">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-separator pb-4">
                <div className="inline-flex flex-wrap items-center rounded-xl border border-separator/60 bg-surface-secondary/55 p-0.5 gap-0.5">
                  {platforms.map((p) => {
                    const activeCount = data.profiles.filter((x) => x.platform === p && !x.removed).length
                    return (
                      <Button
                        key={p}
                        size="sm"
                        variant={filter === p ? 'primary' : 'ghost'}
                        className="h-7 gap-1.5 px-2.5 text-xs"
                        onPress={() => setFilter(p)}
                      >
                        <span>{platformNames[p]}</span>
                        <span className="font-mono text-[10px] opacity-80">({activeCount})</span>
                      </Button>
                    )
                  })}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    size="sm"
                    variant={showRemoved ? 'secondary' : 'ghost'}
                    className="h-8 text-xs gap-1.5"
                    onPress={() => setShowRemoved((v) => !v)}
                  >
                    <RotateCcw className="size-3.5" />
                    {showRemoved
                      ? '返回清单列表'
                      : `回收站 (${data.profiles.filter((p) => p.platform === filter && p.removed).length})`}
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    className="h-8 text-xs gap-1.5"
                    isDisabled={disabled || busy}
                    onPress={() => openGenerator(filter)}
                  >
                    <FilePlus2 className="size-3.5" />
                    新建自定义版本
                  </Button>
                </div>
              </div>

              <div className="divide-y divide-separator">
                {data.profiles
                  .filter((p) => p.platform === filter && Boolean(p.removed) === showRemoved)
                  .map((profile) => {
                    const isEffective = data.platforms[filter].effective_id === profile.id
                    return (
                      <div key={profile.id} className="flex flex-wrap items-center justify-between gap-3 py-3.5">
                        <div className="min-w-0 flex-1 basis-64 space-y-1.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-sm font-semibold text-foreground">{formatManifestLabel(profile.label, true)}</span>
                            <Chip size="sm" variant="soft" color={profile.origin === 'native' ? 'success' : 'accent'}>
                              {formatOriginBadge(profile.origin)}
                            </Chip>
                            {isEffective && (
                              <Chip size="sm" variant="soft" color="accent">
                                <CheckCircle2 className="size-3 mr-0.5" />
                                当前生效
                              </Chip>
                            )}
                            {!profile.ready && !profile.removed && (
                              <Chip size="sm" color="warning" variant="soft">
                                尚未下载就绪
                              </Chip>
                            )}
                          </div>

                          <div className="flex items-center gap-1.5 min-w-0">
                            <span className="truncate font-mono text-xs text-muted" title={profile.assethash}>
                              {profile.assethash}
                            </span>
                            <Button
                              isIconOnly
                              size="sm"
                              variant="ghost"
                              className="size-6 min-w-6 shrink-0 text-muted"
                              aria-label="复制清单文件名"
                              onPress={() => handleCopyHash(profile.id, profile.assethash)}
                            >
                              {copiedId === profile.id ? <Check className="size-3 text-success" /> : <Copy className="size-3" />}
                            </Button>
                          </div>

                          <p className="text-xs text-muted">
                            {profile.origin === 'derived'
                              ? `源自官方「${formatManifestLabel(profile.base_label, true)}」· 对客户端显示为 ${profile.app_version}/${profile.resource_version}`
                              : `官方只读套装（主清单 + 语音校验受保护）· ${profile.version_name || `Build ${profile.resource_version}`}`}
                          </p>
                          {profile.error && !profile.removed && <p className="text-xs text-danger">{profile.error}</p>}
                        </div>

                        <div className="flex flex-wrap items-center gap-2 shrink-0">
                          {profile.removed ? (
                            <>
                              <Button
                                size="sm"
                                variant="secondary"
                                isDisabled={disabled || busy}
                                onPress={() => restore(profile.id)}
                              >
                                <RotateCcw className="size-3.5" />
                                还原到列表
                              </Button>
                              <Button
                                size="sm"
                                variant="danger-soft"
                                isDisabled={disabled || busy}
                                onPress={() => purgeRecycled(profile)}
                              >
                                <Trash2 className="size-3.5" />
                                彻底删除
                              </Button>
                            </>
                          ) : (
                            <>
                              {profile.ready && !isEffective && (
                                <Button
                                  size="sm"
                                  variant="primary"
                                  isDisabled={disabled || busy}
                                  onPress={() => void applySingleProfile(profile)}
                                >
                                  设为当前生效
                                </Button>
                              )}
                              {profile.ready && onQuickDownload && (
                                <Button
                                  size="sm"
                                  variant="ghost"
                                  className="gap-1"
                                  isDisabled={disabled || busy}
                                  onPress={() => onQuickDownload(filter, profile.id)}
                                >
                                  <Download className="size-3.5" />
                                  下载资源
                                </Button>
                              )}
                              {profile.origin === 'native' ? (
                                <Button
                                  size="sm"
                                  variant="secondary"
                                  isDisabled={disabled || busy || !profile.ready}
                                  onPress={() => openGenerator(filter, profile.id)}
                                >
                                  基于此新建自定义
                                </Button>
                              ) : (
                                <Button
                                  size="sm"
                                  variant="danger-soft"
                                  isDisabled={disabled || busy}
                                  onPress={() => setRemoving(profile)}
                                >
                                  <Trash2 className="size-3.5" />
                                  移除
                                </Button>
                              )}
                            </>
                          )}
                        </div>
                      </div>
                    )
                  })}

                {!data.profiles.some((p) => p.platform === filter && Boolean(p.removed) === showRemoved) && (
                  <p className="py-10 text-center text-sm text-muted">
                    {showRemoved ? '回收站空空如也' : '该平台暂未检测到可用清单'}
                  </p>
                )}
              </div>
            </Card>
          </Section>
        </div>
      )}

      <ManifestGenerator
        open={generator}
        onOpenChange={setGenerator}
        data={data}
        platform={generatorPlatform}
        baseId={generatorBase}
        onGenerated={onSaved}
        disabled={disabled}
      />

      <Modal.Root isOpen={Boolean(removing)} onOpenChange={(open) => { if (!open && !busy) setRemoving(null) }}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-lg pointer-events-none">
            <Modal.Dialog className="w-full pointer-events-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl">
              <Modal.Header>
                <Modal.Heading>移除自定义版本确认</Modal.Heading>
              </Modal.Header>
              <Modal.Body className="space-y-3 py-4">
                <p className="font-medium text-foreground">{removing?.label}</p>
                <p className="text-sm text-muted leading-relaxed">
                  确定要把这条自定义版本移入回收站吗？若该版本正在使用中，系统会自动切回对应的「官方」备用清单；本地官方清单与已下载的资产文件均会安全保留，后续也可以从回收站随时还原。
                </p>
              </Modal.Body>
              <Modal.Footer className="flex justify-end gap-2">
                <Button variant="secondary" isDisabled={busy} onPress={() => setRemoving(null)}>
                  取消
                </Button>
                <Button variant="danger" isDisabled={busy} onPress={remove}>
                  {busy ? '处理中…' : '移入回收站'}
                </Button>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>
    </>
  )
}

function ManifestGenerator({
  open,
  onOpenChange,
  data,
  platform: initialPlatform,
  baseId,
  onGenerated,
  disabled,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  data: ResourceDistributionData
  platform: ResourcePlatform
  baseId: string
  onGenerated: (data: ResourceDistributionData) => void
  disabled: boolean
}) {
  const [platform, setPlatform] = useState<ResourcePlatform>(initialPlatform)
  const [base, setBase] = useState(baseId)
  const [app, setApp] = useState('307')
  const [build, setBuild] = useState('331')
  const [label, setLabel] = useState('')
  const [preview, setPreview] = useState<ManifestPreview | null>(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const serial = useRef(0)

  const bases = data.profiles.filter((p) => p.platform === platform && p.origin === 'native' && p.ready)

  useEffect(() => {
    if (!open) return
    setPlatform(initialPlatform)
    setBase(
      baseId ||
        data.profiles
          .filter((p) => p.platform === initialPlatform && p.origin === 'native' && p.ready)
          .sort((a, b) => Number(b.resource_version) - Number(a.resource_version))[0]?.id ||
        '',
    )
    setApp(initialPlatform === 'pc' ? '307' : '308')
    setError('')
    setLabel('')
  }, [open, initialPlatform, baseId])

  const input: ManifestGenerateInput = {
    platform,
    channel_id: channels[platform],
    base_id: base,
    target_app_version: app,
    target_resource_version: build,
    label,
  }

  useEffect(() => {
    const id = ++serial.current
    setPreview(null)
    setError('')
    if (!open || !base || !app || !build) {
      setLoading(false)
      return
    }
    setLoading(true)
    const timer = setTimeout(() => {
      void previewManifest({
        platform,
        channel_id: channels[platform],
        base_id: base,
        target_app_version: app,
        target_resource_version: build,
        label,
      })
        .then((result) => {
          if (serial.current === id) setPreview(result.data)
        })
        .catch((e) => {
          if (serial.current === id) setError(e.message || '计算预览失败')
        })
        .finally(() => {
          if (serial.current === id) setLoading(false)
        })
    }, 400)
    return () => {
      clearTimeout(timer)
      if (serial.current === id) serial.current++
    }
  }, [open, platform, base, app, build, label])

  const generate = async () => {
    if (!preview) return
    setBusy(true)
    setError('')
    try {
      const result = await generateManifest({ ...input, preview_token: preview.preview_token })
      onGenerated(result.data.catalogue)
      onOpenChange(false)
      toast.success(
        result.data.existed
          ? '相同的自定义版本已存在，可直接切换为当前生效'
          : '自定义版本已生成！可直接在列表或渠道卡中将其设为生效',
      )
    } catch (e: any) {
      const errMsg = e.message || '生成失败'
      setError(errMsg)
      toast.danger(errMsg)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal.Root isOpen={open} onOpenChange={(value) => { if (!busy) onOpenChange(value) }}>
      <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-xs p-4">
        <Modal.Container className="w-full max-w-2xl pointer-events-none">
          <Modal.Dialog className="max-h-[90vh] w-full overflow-y-auto pointer-events-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl">
            <Modal.Header className="flex flex-row items-center justify-between border-b border-separator pb-3">
              <div>
                <Modal.Heading className="text-base font-semibold">新建自定义兼容版本</Modal.Heading>
                <p className="mt-1 text-xs text-muted">
                  选择一份已核验的「官方」清单，按新版本号生成兼容映射（语音索引自动沿用该官方清单）。
                </p>
              </div>
              <Button isIconOnly variant="ghost" size="sm" aria-label="关闭弹窗" isDisabled={busy} onPress={() => onOpenChange(false)}>
                <X className="size-4" />
              </Button>
            </Modal.Header>

            <Modal.Body className="space-y-4 py-4">
              <Select
                aria-label="适用平台"
                selectedKey={platform}
                isDisabled={busy}
                onSelectionChange={(key) => {
                  if (!key) return
                  const p = key as ResourcePlatform
                  setPlatform(p)
                  setApp(p === 'pc' ? '307' : '308')
                  setBase(data.profiles.find((r) => r.platform === p && r.origin === 'native' && r.ready)?.id || '')
                }}
              >
                <Label>适用平台</Label>
                <Select.Trigger>
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    {platforms.map((p) => (
                      <ListBox.Item id={p} key={p} textValue={`${platformNames[p]}（渠道 ${channels[p]}）`}>
                        {platformNames[p]}（渠道 {channels[p]}）
                      </ListBox.Item>
                    ))}
                  </ListBox>
                </Select.Popover>
              </Select>

              <Select
                aria-label="参考的官方清单"
                selectedKey={base || null}
                isDisabled={busy}
                onSelectionChange={(key) => {
                  if (key) setBase(String(key))
                }}
              >
                <Label>参考的官方清单</Label>
                <Select.Trigger>
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    {bases.map((p) => (
                      <ListBox.Item id={p.id} key={p.id} textValue={formatManifestLabel(p.label)}>
                        {formatManifestLabel(p.label)}
                      </ListBox.Item>
                    ))}
                  </ListBox>
                </Select.Popover>
              </Select>

              <div className="grid grid-cols-2 gap-3">
                <TextField value={app} isDisabled={busy} onChange={(v) => setApp(v.replace(/[^0-9]/g, '').slice(0, 4))}>
                  <Label>目标客户端安装包版本</Label>
                  <Input inputMode="numeric" maxLength={4} />
                </TextField>
                <TextField value={build} isDisabled={busy} onChange={(v) => setBuild(v.replace(/[^0-9]/g, '').slice(0, 4))}>
                  <Label>目标资源版本号</Label>
                  <Input inputMode="numeric" maxLength={4} />
                </TextField>
              </div>

              <TextField value={label} isDisabled={busy} onChange={setLabel}>
                <Label>显示名称（选填）</Label>
                <Input maxLength={48} placeholder={`自定义兼容 ${app || '…'}/${build || '…'}`} />
              </TextField>

              <div className="space-y-2 rounded-xl bg-surface-secondary p-4 text-xs">
                <p className="font-medium text-foreground">{loading ? '正在计算文件名与校验码…' : '生成结果预览'}</p>
                {preview ? (
                  <>
                    <p className="break-all font-mono">{preview.assethash}</p>
                    <p className="break-all font-mono text-muted">MD5：{preview.md5}</p>
                    <p className="break-all text-muted">参考官方清单：{preview.base_assethash}</p>
                    <p className="text-muted">
                      语音沿用策略：{preview.voice_source} · 文件体积 {(preview.size / 1024).toFixed(1)} KiB
                    </p>
                  </>
                ) : (
                  !loading && <p className="text-muted">请选择一份官方清单并填写目标版本号</p>
                )}
              </div>

              {error && (
                <p role="alert" className="text-sm text-danger">
                  {error}
                </p>
              )}
            </Modal.Body>

            <Modal.Footer className="flex justify-end gap-2 border-t border-separator pt-3">
              <Button variant="secondary" isDisabled={busy} onPress={() => onOpenChange(false)}>
                取消
              </Button>
              <Button variant="primary" isDisabled={disabled || busy || loading || !preview} onPress={generate}>
                <FilePlus2 className="size-4" />
                {busy ? '正在生成…' : '生成并保存（暂不应用）'}
              </Button>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </Modal.Root>
  )
}
