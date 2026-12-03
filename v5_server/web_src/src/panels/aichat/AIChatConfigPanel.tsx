import { useState } from 'react'
import {
  Activity,
  AlertTriangle,
  Brain,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Cpu,
  Eye,
  EyeOff,
  HardDrive,
  Image as ImageIcon,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Send,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Star,
  Trash2,
  Users,
  X,
} from 'lucide-react'
import {
  Button,
  Card,
  Chip,
  Description,
  Input,
  Label,
  ListBox,
  Modal,
  SearchField,
  Select,
  Slider,
  TextField,
  cn,
} from '@heroui/react'
import type { ApiProfile, ApiProfiles, CharacterItem } from '../../lib/api'
import { confirmAction } from '../../components/ConfirmDialog'
import { PlainSwitch } from '../../components/kit'
import { ProviderLogo } from '../../components/ProviderLogo'
import {
  API_PROTOCOL_OPTIONS,
  LOCAL_ENDPOINT_PRESETS,
  MAX_CONTEXT_WINDOW_TOKENS,
  MIN_CONTEXT_WINDOW_TOKENS,
  OFFLINE_CONFIG,
  PROVIDER_PRESETS,
  type ProviderPreset,
} from './constants'

interface ConnResult {
  success?: boolean
  latency_ms?: number
  msg?: string
  error?: string | null
  provider?: string
  model?: string
}

interface AIChatConfigPanelProps {
  characters: CharacterItem[]
  apiProfiles: ApiProfiles
  selectedApi: string
  apiName: string
  setApiName: (v: string) => void
  apiBusy: boolean
  apiLoadError: string
  isRefreshing: boolean
  editProvider: string
  editType: string
  setEditType: (v: string) => void
  editModel: string
  setEditModel: (v: string) => void
  editBaseUrl: string
  setEditBaseUrl: (v: string) => void
  editSupportsVision: boolean
  onToggleSupportsVision: (v: boolean) => void
  editThinkingEnabled: boolean | null
  onChangeThinkingEnabled: (v: boolean | null) => void
  visionReconfirmRequired: boolean
  editApiKey: string
  setEditApiKey: (v: string) => void
  showApiKey: boolean
  setShowApiKey: (v: boolean) => void
  editTimeout: string
  setEditTimeout: (v: string) => void
  editMaxTokens: string
  setEditMaxTokens: (v: string) => void
  editTemp: number
  setEditTemp: (v: number) => void
  editContextWindow: string
  setEditContextWindow: (v: string) => void
  editSystemPrefix: string
  setEditSystemPrefix: (v: string) => void
  connResult: ConnResult | null
  isTestingConn: boolean
  testChatInput: string
  setTestChatInput: (v: string) => void
  isTestChatSending: boolean
  testChatThinkingEnabled: boolean | null
  onChangeTestChatThinkingEnabled: (v: boolean | null) => void
  testChatReply: { reply: string; model: string; latency_ms?: number; thinking_enabled?: boolean | null } | null
  testChatError: string
  onChooseApi: (profile?: ApiProfile) => void
  onApiAction: (payload: Record<string, unknown>) => void
  onSaveModel: () => void
  onSelectPreset: (preset: ProviderPreset) => void
  onTestConn: () => void
  onTestChatSend: () => void
  modelPool: string[]
  isSyncingModels: boolean
  onSyncModels: () => void
  onAddModelToPool: (provider: string, model: string) => void
  onRemoveModelFromPool: (provider: string, model: string) => void
  onResetModelPool: (provider: string) => void
}

function formatContextCompact(raw: string): string {
  const n = Number(raw)
  if (!Number.isFinite(n) || n <= 0) return '16K'
  if (n >= 1000) return `${Math.round(n / 1024)}K`
  return String(n)
}

export default function AIChatConfigPanel({
  characters,
  apiProfiles,
  selectedApi,
  apiName,
  setApiName,
  apiBusy,
  apiLoadError,
  isRefreshing,
  editProvider,
  editType,
  setEditType,
  editModel,
  setEditModel,
  editBaseUrl,
  setEditBaseUrl,
  editSupportsVision,
  onToggleSupportsVision,
  editThinkingEnabled,
  onChangeThinkingEnabled,
  visionReconfirmRequired,
  editApiKey,
  setEditApiKey,
  showApiKey,
  setShowApiKey,
  editTimeout,
  setEditTimeout,
  editMaxTokens,
  setEditMaxTokens,
  editTemp,
  setEditTemp,
  editContextWindow,
  setEditContextWindow,
  editSystemPrefix,
  setEditSystemPrefix,
  connResult,
  isTestingConn,
  testChatInput,
  setTestChatInput,
  isTestChatSending,
  testChatThinkingEnabled,
  onChangeTestChatThinkingEnabled,
  testChatReply,
  testChatError,
  onChooseApi,
  onApiAction,
  onSaveModel,
  onSelectPreset,
  onTestConn,
  onTestChatSend,
  modelPool,
  isSyncingModels,
  onSyncModels,
  onAddModelToPool,
  onRemoveModelFromPool,
  onResetModelPool,
}: AIChatConfigPanelProps) {
  const [modelSearch, setModelSearch] = useState('')
  const [newPoolModel, setNewPoolModel] = useState('')
  const [modelPoolOpen, setModelPoolOpen] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [roleRoutesOpen, setRoleRoutesOpen] = useState(false)
  const [testChatOpen, setTestChatOpen] = useState(false)
  const [roleSearch, setRoleSearch] = useState('')

  const activePreset =
    PROVIDER_PRESETS.find((p) => p.id === editProvider) || PROVIDER_PRESETS[PROVIDER_PRESETS.length - 1]
  const editingConfig = apiProfiles.profiles.find((p) => p.id === selectedApi)
  const activeApiConfig = apiProfiles.profiles.find((p) => p.id === apiProfiles.active_id)
  const customRouteCount = Object.keys(apiProfiles.routes || {}).length
  const isLocalProvider = editProvider === 'ollama'
  const isEditingActiveDefault = Boolean(selectedApi && selectedApi === apiProfiles.active_id)

  const editingSavedType =
    editingConfig?.type ||
    PROVIDER_PRESETS.find((p) => p.id === editingConfig?.provider)?.type ||
    'openai'
  const editingSavedThinking =
    editingSavedType === 'openai' && typeof editingConfig?.thinking_enabled === 'boolean'
      ? editingConfig.thinking_enabled
      : null

  const isDirty =
    !editingConfig ||
    apiName !== (editingConfig.name || '') ||
    editProvider !== (editingConfig.provider || '') ||
    editType !== editingSavedType ||
    editModel !== (editingConfig.model || '') ||
    editBaseUrl !== (editingConfig.base_url || '') ||
    editSupportsVision !== (editingConfig.supports_vision === true) ||
    editThinkingEnabled !== editingSavedThinking ||
    Boolean(editApiKey.trim()) ||
    editTimeout !== String(editingConfig.timeout_seconds ?? 30) ||
    editMaxTokens !== String(editingConfig.max_tokens ?? 1000) ||
    editTemp !== (editingConfig.temperature ?? OFFLINE_CONFIG.temperature) ||
    editContextWindow !== String(editingConfig.context_window_tokens ?? 16384) ||
    (editingConfig.system_prefix !== undefined && editSystemPrefix !== editingConfig.system_prefix)

  const filteredRoleChars = characters.filter((c) => {
    const q = roleSearch.trim().toLowerCase()
    if (!q) return true
    return (
      (c.char_name || '').toLowerCase().includes(q) ||
      (c.ip_location || '').toLowerCase().includes(q)
    )
  })

  const filteredCandidates = modelPool.filter((m) =>
    modelSearch.trim() ? m.toLowerCase().includes(modelSearch.trim().toLowerCase()) : true,
  )
  const quickModels = modelPool.slice(0, 6)
  const trimmedEditModel = editModel.trim()
  const canCaptureTypedModel = Boolean(trimmedEditModel) && !modelPool.includes(trimmedEditModel)
  const numericMaxTokens = Number(editMaxTokens) || 1024

  const handleAddCustomPoolModel = () => {
    const val = newPoolModel.trim()
    if (!val) return
    onAddModelToPool(editProvider, val)
    setEditModel(val)
    setNewPoolModel('')
  }

  return (
    <div id="llm-config-section" className="space-y-4 scroll-mt-20">
      {/* 顶控卡：单选档案（编辑谁一目了然） + 设为默认 + 保存 */}
      <Card className="border border-separator/70 bg-surface p-4 sm:p-5 shadow-none space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-separator/60 pb-3.5">
          <div className="flex items-center gap-3 min-w-0">
            <span className="grid size-10 shrink-0 place-items-center rounded-2xl bg-accent-soft text-accent">
              <Cpu className="size-5" />
            </span>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <h2 className="text-sm sm:text-base font-bold text-foreground">API 档案与运行引擎</h2>
                {isEditingActiveDefault ? (
                  <Chip size="sm" variant="soft" color="success">
                    <Chip.Label className="inline-flex items-center gap-1 text-[11px]">
                      <Star className="size-3 fill-current" />
                      当前默认
                    </Chip.Label>
                  </Chip>
                ) : (
                  activeApiConfig && (
                    <Chip size="sm" variant="soft" color="default">
                      <Chip.Label className="text-[11px]">默认：{activeApiConfig.name}</Chip.Label>
                    </Chip>
                  )
                )}
                {isDirty && (
                  <Chip size="sm" variant="soft" color="warning">
                    <Chip.Label className="text-[11px]">{editingConfig ? '有未保存更改' : '新建草稿'}</Chip.Label>
                  </Chip>
                )}
                {connResult && (
                  <Chip size="sm" variant="soft" color={connResult.success ? 'success' : 'danger'}>
                    <Chip.Label className="text-[11px]">
                      {connResult.success ? `就绪 ${connResult.latency_ms ?? 0}ms` : '连接异常'}
                    </Chip.Label>
                  </Chip>
                )}
              </div>
              <p className="mt-0.5 truncate text-xs text-muted">
                全局默认：<strong className="font-mono text-foreground">{activeApiConfig?.model || '尚未启用'}</strong>
                {' · '}
                <span className="font-mono">{activeApiConfig?.base_url || '未填写端点'}</span>
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            {editingConfig && !isEditingActiveDefault && (
              <Button
                size="sm"
                variant="secondary"
                className="h-9 gap-1.5 px-3 text-xs"
                isDisabled={apiBusy || !!apiLoadError}
                onPress={() => onApiAction({ action: 'activate', id: selectedApi })}
              >
                <Star className="size-3.5 text-accent" />
                设为默认
              </Button>
            )}
            <Button
              size="sm"
              variant="primary"
              className="h-9 gap-1.5 px-4 text-xs font-semibold"
              isDisabled={apiBusy || isRefreshing}
              onPress={onSaveModel}
            >
              <ShieldCheck className="size-4" />
              {apiBusy ? '保存中…' : '保存当前配置'}
            </Button>
          </div>
        </div>

        {/* 档案切换与常用管理动作 */}
        <div className="grid grid-cols-1 gap-3 md:grid-cols-12 items-end">
          <div className="md:col-span-5">
            <Select
              fullWidth
              selectedKey={selectedApi || 'new'}
              isDisabled={apiBusy}
              onSelectionChange={(key) => {
                if (key === 'new') onChooseApi()
                else onChooseApi(apiProfiles.profiles.find((p) => p.id === String(key)))
              }}
            >
              <Label className="text-xs font-semibold text-foreground">当前编辑档案</Label>
              <Select.Trigger className="h-9">
                <Select.Value />
                <Select.Indicator />
              </Select.Trigger>
              <Select.Popover>
                <ListBox>
                  {[
                    { id: 'new', title: '+ 新建配置档案', subtitle: '从预设创建一套新配置' },
                    ...apiProfiles.profiles.map((p) => ({
                      id: p.id,
                      title: `${p.name}${p.id === apiProfiles.active_id ? ' ★ 默认' : ''}`,
                      subtitle: `${p.provider} · ${p.model}${p.supports_vision ? ' · 识图' : ''}`,
                    })),
                  ].map((item) => (
                    <ListBox.Item key={item.id} id={item.id} textValue={item.title}>
                      <div className="min-w-0">
                        <div className="text-xs font-medium truncate">{item.title}</div>
                        <div className="text-[10px] text-muted truncate font-mono">{item.subtitle}</div>
                      </div>
                    </ListBox.Item>
                  ))}
                </ListBox>
              </Select.Popover>
            </Select>
          </div>

          <div className="md:col-span-4">
            <TextField fullWidth value={apiName} isDisabled={apiBusy} onChange={setApiName}>
              <Label className="text-xs font-semibold text-foreground">档案名称</Label>
              <Input maxLength={64} placeholder="如：本地 Qwen / Gemini 主力" className="h-9 text-xs" />
            </TextField>
          </div>

          <div className="md:col-span-3 flex flex-wrap items-center justify-start md:justify-end gap-1.5">
            <Button
              size="sm"
              variant="secondary"
              className="h-9 gap-1 px-2.5 text-xs"
              isDisabled={apiBusy}
              onPress={() => onChooseApi()}
            >
              <Plus className="size-3.5" />
              新建
            </Button>
            <Button
              size="sm"
              variant="secondary"
              className="h-9 gap-1.5 px-2.5 text-xs"
              onPress={() => setRoleRoutesOpen(true)}
            >
              <Users className="size-3.5 text-accent" />
              <span>角色路由</span>
              <Chip size="sm" variant="soft" color={customRouteCount > 0 ? 'accent' : 'default'}>
                <Chip.Label className="font-mono text-[10px]">{customRouteCount}</Chip.Label>
              </Chip>
            </Button>
            {editingConfig && (
              <>
                {!isLocalProvider && editingConfig.has_api_key && (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="h-9 px-2 text-xs text-muted"
                    isDisabled={apiBusy}
                    onPress={() => {
                      void confirmAction({
                        title: '清除 API 密钥确认',
                        message: (
                          <>
                            确定要清除配置「<strong>{editingConfig.name || selectedApi}</strong>」中保存的 API Key 吗？
                          </>
                        ),
                        detail: '清除后需要重新输入并保存密钥，才能继续调用该云端模型接口。',
                        confirmText: '确认清除密钥',
                        tone: 'warning',
                        onConfirm: () => onApiAction({ action: 'save', id: selectedApi, clear_key: true }),
                      })
                    }}
                  >
                    清 Key
                  </Button>
                )}
                <Button
                  isIconOnly
                  size="sm"
                  variant="ghost"
                  className="size-9 text-danger"
                  aria-label="删除当前配置"
                  isDisabled={apiBusy}
                  onPress={() => {
                    void confirmAction({
                      title: '删除 API 配置确认',
                      message: (
                        <>
                          确定要永久删除配置方案「<strong>{editingConfig.name || selectedApi}</strong>」吗？
                        </>
                      ),
                      detail: '该配置及其已绑定角色的独立路由都将失效或回退至默认方案，无法恢复。',
                      confirmText: '确认删除配置',
                      tone: 'danger',
                      onConfirm: () => onApiAction({ action: 'remove', id: selectedApi }),
                    })
                  }}
                >
                  <Trash2 className="size-4" />
                </Button>
              </>
            )}
          </div>
        </div>

        {apiLoadError && <p role="alert" className="text-xs text-danger">{apiLoadError}</p>}
      </Card>

      {/* 主体双栏（视觉平衡）：左 7 列连接与模型 + 右 5 列能力/验证/可折叠高级调优 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12 items-start">
        {/* 左 7 列：服务商、地址、密钥、模型 */}
        <Card className="lg:col-span-7 border border-separator/70 bg-surface p-5 shadow-none space-y-4">
          <div className="flex items-center justify-between gap-2 border-b border-separator/60 pb-3">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="grid size-8 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent">
                <SlidersHorizontal className="size-4" />
              </span>
              <div className="min-w-0">
                <h3 className="text-sm font-semibold text-foreground truncate">接入端点与模型</h3>
                <p className="text-[11px] text-muted truncate">{activePreset.hint}</p>
              </div>
            </div>
            <Chip size="sm" variant="soft" color="default" className="shrink-0">
              <Chip.Label className="text-[10px]">
                {editingConfig ? (editingConfig.has_api_key || isLocalProvider ? '凭证就绪' : '待填密钥') : '未保存'}
              </Chip.Label>
            </Chip>
          </div>

          {/* 紧凑服务商预设条 */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between">
              <Label className="text-xs font-semibold text-foreground">服务商预设</Label>
              <span className="text-[11px] text-muted">点击回填推荐协议与端点</span>
            </div>
            <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3">
              {PROVIDER_PRESETS.map((preset) => {
                const isSelected = editProvider === preset.id
                return (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => onSelectPreset(preset)}
                    className={cn(
                      'flex items-center justify-between gap-1.5 rounded-xl border px-2.5 py-2 text-left transition-all cursor-pointer',
                      isSelected
                        ? 'border-accent bg-accent-soft/45 text-accent shadow-2xs'
                        : 'border-separator/70 bg-surface-secondary/25 text-foreground hover:border-accent/40 hover:bg-surface-secondary/50',
                    )}
                  >
                    <span className="text-xs font-semibold truncate">{preset.name}</span>
                    <span
                      className={cn(
                        'shrink-0 rounded px-1 py-0.5 text-[9px] font-mono',
                        isSelected ? 'bg-accent text-accent-foreground font-bold' : 'bg-muted/15 text-muted',
                      )}
                    >
                      {preset.type}
                    </span>
                  </button>
                )
              })}
            </div>
          </div>

          {/* 本地端点快捷切换条 */}
          {isLocalProvider && (
            <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/5 px-3 py-2.5 space-y-2">
              <div className="flex items-center justify-between gap-2 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                <span className="inline-flex items-center gap-1.5">
                  <HardDrive className="size-3.5 shrink-0" />
                  本地直连模式（免 API Key）
                </span>
                <span className="font-mono text-[10px] font-normal text-muted">一键套用常见本机端口</span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {LOCAL_ENDPOINT_PRESETS.map((loc) => (
                  <Button
                    key={loc.id}
                    size="sm"
                    variant={editBaseUrl === loc.baseUrl ? 'primary' : 'secondary'}
                    className="h-7 px-2.5 text-[11px] font-mono"
                    onPress={() => {
                      setEditBaseUrl(loc.baseUrl)
                      if (!editModel.trim()) setEditModel(loc.sampleModel)
                    }}
                  >
                    {loc.label} ({loc.baseUrl.replace('http://', '').replace('/v1', '')})
                  </Button>
                ))}
              </div>
            </div>
          )}

          {/* 协议与 Base URL 并排 */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-12 items-start">
            <div className="sm:col-span-5">
              <Select
                fullWidth
                selectedKey={editType || 'openai'}
                isDisabled={apiBusy}
                onSelectionChange={(key) => {
                  if (key !== null) setEditType(String(key))
                }}
              >
                <Label className="text-xs font-semibold text-foreground">API 协议</Label>
                <Select.Trigger data-testid="protocol-select-trigger" className="h-9">
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    {API_PROTOCOL_OPTIONS.map((opt) => (
                      <ListBox.Item key={opt.id} id={opt.id} textValue={opt.label}>
                        <span className="text-xs font-mono">{opt.label}</span>
                      </ListBox.Item>
                    ))}
                  </ListBox>
                </Select.Popover>
              </Select>
            </div>

            <div className="sm:col-span-7">
              <TextField fullWidth value={editBaseUrl} onChange={setEditBaseUrl}>
                <Label className="text-xs font-semibold text-foreground">API 基础地址 (Base URL)</Label>
                <Input
                  placeholder={isLocalProvider ? 'http://localhost:11434/v1' : 'https://generativelanguage.googleapis.com/v1beta/openai/'}
                  className="h-9 font-mono text-xs"
                />
              </TextField>
            </div>
          </div>

          {/* API Key */}
          <TextField fullWidth value={editApiKey} onChange={setEditApiKey} isDisabled={isLocalProvider}>
            <div className="flex justify-between items-center mb-1">
              <Label className="text-xs font-semibold text-foreground">API 密钥 (API Key)</Label>
              <span className="text-[10px] font-mono text-muted">
                {isLocalProvider
                  ? '本地模式免鉴权'
                  : editingConfig?.has_api_key
                    ? '已安全保存（留空即保留原 Key）'
                    : '未保存密钥'}
              </span>
            </div>
            <div className="relative">
              <Input
                type={showApiKey ? 'text' : 'password'}
                placeholder={
                  isLocalProvider
                    ? '本地免鉴权（无需填写密钥）'
                    : editingConfig?.has_api_key
                      ? `留空保持现有密钥 (${editingConfig.api_key_masked})`
                      : '请输入当前配置的 API Key…'
                }
                className="h-9 font-mono text-xs pr-9"
              />
              {!isLocalProvider && (
                <Button
                  type="button"
                  isIconOnly
                  size="sm"
                  variant="ghost"
                  onPress={() => setShowApiKey(!showApiKey)}
                  className="absolute right-1 top-1 size-7 text-muted hover:text-foreground"
                  aria-label="显示或隐藏密钥"
                >
                  {showApiKey ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                </Button>
              )}
            </div>
          </TextField>

          {/* 模型选择：单一输入 + 常用快选 + 可折叠模型池 */}
          <div className="space-y-2.5 border-t border-separator/50 pt-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <Label className="text-xs font-semibold text-foreground">模型名称 (Model ID)</Label>
              <div className="flex flex-wrap items-center gap-1.5">
                {canCaptureTypedModel && (
                  <Button
                    size="sm"
                    variant="secondary"
                    className="h-6 gap-1 px-2 text-[11px]"
                    onPress={() => onAddModelToPool(editProvider, trimmedEditModel)}
                  >
                    <Plus className="size-3" />
                    收入模型池
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  className="h-6 gap-1 px-2 text-[11px] text-muted"
                  isDisabled={!editingConfig || apiBusy || isSyncingModels}
                  onPress={onSyncModels}
                >
                  <RefreshCw className={cn('size-3', isSyncingModels && 'animate-spin')} />
                  {isSyncingModels ? '同步中…' : '从 API 同步'}
                </Button>
                <Button
                  size="sm"
                  variant={modelPoolOpen ? 'secondary' : 'ghost'}
                  className="h-6 gap-1 px-2 text-[11px]"
                  onPress={() => setModelPoolOpen((v) => !v)}
                >
                  <span>模型池 ({modelPool.length})</span>
                  {modelPoolOpen ? <ChevronUp className="size-3" /> : <ChevronDown className="size-3" />}
                </Button>
              </div>
            </div>

            <TextField fullWidth value={editModel} onChange={setEditModel}>
              <Input
                placeholder="例如：gemini-3.8-flash / gpt-5.6 / gemma4:e4b"
                className="h-9 font-mono text-xs"
              />
            </TextField>

            {/* 默认收起大矩阵时，提供最多 6 个常用快选 Chip */}
            {!modelPoolOpen && quickModels.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[10px] text-muted mr-0.5">常用快选：</span>
                {quickModels.map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setEditModel(m)}
                    className={cn(
                      'inline-flex items-center gap-1 rounded-lg border px-2 py-0.5 text-[11px] font-mono transition-colors cursor-pointer',
                      editModel === m
                        ? 'border-accent bg-accent text-accent-foreground font-semibold'
                        : 'border-separator/70 bg-surface-secondary/30 text-foreground/80 hover:border-accent/45',
                    )}
                  >
                    <ProviderLogo provider={activePreset.id} model={m} className="size-3" />
                    <span>{m}</span>
                  </button>
                ))}
                {modelPool.length > quickModels.length && (
                  <button
                    type="button"
                    onClick={() => setModelPoolOpen(true)}
                    className="text-[11px] text-accent hover:underline px-1 cursor-pointer"
                  >
                    +{modelPool.length - quickModels.length} 更多…
                  </button>
                )}
              </div>
            )}

            {/* 展开后的完整模型池管理 */}
            {modelPoolOpen && (
              <div className="space-y-2 rounded-xl border border-separator/60 bg-surface-secondary/25 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="relative flex items-center">
                    <Search className="size-3 text-muted absolute left-2 pointer-events-none" />
                    <input
                      type="text"
                      value={modelSearch}
                      onChange={(e) => setModelSearch(e.target.value)}
                      placeholder="筛选型号…"
                      className="pl-6 pr-2 py-1 text-[11px] font-mono bg-surface border border-separator/70 rounded-lg text-foreground placeholder:text-muted/60 focus:outline-hidden focus:border-accent w-40"
                    />
                  </div>
                  {activePreset.candidateModels.length > 0 && (
                    <Button
                      size="sm"
                      variant="ghost"
                      className="h-6 gap-1 px-2 text-[11px] text-muted"
                      onPress={() => {
                        void confirmAction({
                          title: '恢复默认模型池确认',
                          message: (
                            <>
                              确定要重置「<strong>{activePreset.name}</strong>」的模型池为内置默认清单吗？
                            </>
                          ),
                          detail: '你手动添加到该厂商模型池中的自定义型号将被清空，并恢复为初始默认推荐列表。',
                          confirmText: '确认恢复默认',
                          tone: 'warning',
                          onConfirm: () => onResetModelPool(editProvider),
                        })
                      }}
                    >
                      <RotateCcw className="size-3" />
                      恢复默认
                    </Button>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-1.5 max-h-[140px] overflow-y-auto cp-scroll pr-1">
                  {filteredCandidates.map((m) => (
                    <div
                      key={m}
                      className={cn(
                        'inline-flex items-center rounded-lg border text-xs font-mono transition-all',
                        editModel === m
                          ? 'bg-accent text-accent-foreground border-accent font-semibold shadow-2xs'
                          : 'bg-surface border-separator/70 text-foreground/85 hover:border-accent/45',
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => setEditModel(m)}
                        className="inline-flex items-center gap-1.5 pl-2 pr-1 py-1 cursor-pointer"
                      >
                        <ProviderLogo provider={activePreset.id} model={m} className="size-3.5" />
                        <span>{m}</span>
                      </button>
                      <button
                        type="button"
                        aria-label={`从模型池移除 ${m}`}
                        onClick={(e) => {
                          e.stopPropagation()
                          onRemoveModelFromPool(editProvider, m)
                        }}
                        className={cn(
                          'px-1.5 py-1 rounded-r-lg cursor-pointer transition-opacity',
                          editModel === m
                            ? 'text-accent-foreground/80 hover:text-accent-foreground'
                            : 'text-muted/70 hover:text-danger',
                        )}
                      >
                        <X className="size-3" />
                      </button>
                    </div>
                  ))}
                  {filteredCandidates.length === 0 && (
                    <span className="py-2 text-[11px] text-muted">
                      {modelPool.length === 0 ? '当前厂商模型池为空，可在下方直接添加常用模型。' : '未匹配到该型号'}
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-2 border-t border-separator/50 pt-2">
                  <Input
                    value={newPoolModel}
                    onChange={(e) => setNewPoolModel(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        handleAddCustomPoolModel()
                      }
                    }}
                    placeholder="添加新模型 ID（如 qwen3.5-4b / deepseek-reasoner）"
                    className="flex-1 h-8 font-mono text-xs"
                  />
                  <Button
                    size="sm"
                    variant="secondary"
                    className="h-8 gap-1 px-2.5 text-xs shrink-0"
                    isDisabled={!newPoolModel.trim()}
                    onPress={handleAddCustomPoolModel}
                  >
                    <Plus className="size-3.5" />
                    添加
                  </Button>
                </div>
              </div>
            )}
          </div>
        </Card>

        {/* 右 5 列：能力开关 + 连通试聊 + 折叠高级参数 */}
        <div className="lg:col-span-5 space-y-4">
          {/* 1. 模型能力开关 */}
          <Card className="border border-separator/70 bg-surface p-4 sm:p-5 shadow-none space-y-3">
            <div className="flex items-center justify-between border-b border-separator/60 pb-2.5">
              <div className="flex items-center gap-2">
                <span className="grid size-7 place-items-center rounded-lg bg-accent-soft text-accent">
                  <Sparkles className="size-3.5" />
                </span>
                <h3 className="text-sm font-semibold text-foreground">模型能力开关</h3>
              </div>
              <span className="text-[11px] text-muted">按模型特性确认</span>
            </div>

            {/* 视觉能力开关 */}
            <div
              data-testid="supports-vision-row"
              className={cn(
                'rounded-xl border p-3 space-y-2 transition-colors',
                visionReconfirmRequired
                  ? 'border-warning/60 bg-warning-soft/30'
                  : editSupportsVision
                    ? 'border-accent/45 bg-accent-soft/20'
                    : 'border-separator/70 bg-surface-secondary/20',
              )}
            >
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2.5 min-w-0">
                  <span className="grid size-8 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent">
                    <ImageIcon className="size-4" />
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs font-semibold text-foreground">支持图片输入</span>
                      <Chip size="sm" variant="soft" color={editSupportsVision ? 'accent' : 'default'}>
                        <Chip.Label className="text-[10px]">
                          {editSupportsVision ? '已开启视觉' : '仅文字（默认）'}
                        </Chip.Label>
                      </Chip>
                    </div>
                    <p className="mt-0.5 text-[11px] text-muted leading-snug">
                      发表情时优先走多模态识图，失败自动转文字。
                    </p>
                  </div>
                </div>
                <PlainSwitch
                  label="支持图片输入"
                  isSelected={editSupportsVision}
                  isDisabled={apiBusy}
                  onChange={onToggleSupportsVision}
                />
              </div>

              {visionReconfirmRequired && (
                <div
                  data-testid="vision-reconfirm-notice"
                  role="status"
                  className="flex items-start gap-1.5 rounded-lg border border-warning/40 bg-warning-soft/50 px-2.5 py-1.5 text-[11px] text-warning-soft-foreground"
                >
                  <AlertTriangle className="size-3.5 shrink-0 mt-0.5 text-warning" />
                  <span>
                    已切换模型、厂商、协议或地址，已重置为关闭，请重新确认是否支持图片输入。
                  </span>
                </div>
              )}
            </div>

            {/* 默认思考开关 */}
            <div
              data-testid="config-thinking-row"
              className="rounded-xl border border-separator/70 bg-surface-secondary/20 p-3 space-y-2.5"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="grid size-8 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent">
                    <Brain className="size-4" />
                  </span>
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs font-semibold text-foreground">默认思考模式</span>
                      <Chip
                        size="sm"
                        variant="soft"
                        color={editThinkingEnabled === true ? 'accent' : 'default'}
                      >
                        <Chip.Label className="text-[10px]">
                          {editThinkingEnabled === true
                            ? '默认开启'
                            : editThinkingEnabled === false
                              ? '默认关闭'
                              : '沿用服务默认'}
                        </Chip.Label>
                      </Chip>
                    </div>
                    <p className="mt-0.5 text-[11px] text-muted leading-snug">
                      {editType === 'openai'
                        ? '适用支持 reasoning_effort 的端点，聊天时可单次切换。'
                        : '非 OpenAI 兼容协议仅支持「沿用服务默认」(null)。'}
                    </p>
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-3 gap-1 rounded-lg border border-separator/70 bg-surface p-0.5">
                {(
                  [
                    { key: 'default', value: null, label: '沿用默认' },
                    { key: 'on', value: true, label: '开启' },
                    { key: 'off', value: false, label: '关闭' },
                  ] as const
                ).map((opt) => {
                  const active = editThinkingEnabled === opt.value
                  const disabled = apiBusy || (opt.value !== null && editType !== 'openai')
                  return (
                    <Button
                      key={opt.key}
                      size="sm"
                      variant={active ? 'primary' : 'ghost'}
                      className="h-7 px-2 text-[11px]"
                      data-testid={`config-thinking-${opt.key}`}
                      isDisabled={disabled}
                      onPress={() => onChangeThinkingEnabled(opt.value)}
                    >
                      {opt.label}
                    </Button>
                  )
                })}
              </div>

              {editThinkingEnabled === true && numericMaxTokens < 2048 && (
                <p className="flex items-start gap-1.5 rounded-lg bg-warning-soft/45 px-2.5 py-1.5 text-[11px] text-warning-soft-foreground">
                  <AlertTriangle className="size-3.5 shrink-0 mt-0.5 text-warning" />
                  <span>
                    当前最大输出为 {numericMaxTokens} Token，开启思考可能被推理耗尽导致无正文，建议在下方调至 2048 以上。
                  </span>
                </p>
              )}
            </div>
          </Card>

          {/* 2. 连通诊断与试聊 */}
          <Card className="border border-separator/70 bg-surface p-4 sm:p-5 shadow-none space-y-3">
            <div className="flex items-center justify-between gap-2 border-b border-separator/60 pb-2.5">
              <div className="flex items-center gap-2">
                <span className="grid size-7 place-items-center rounded-lg bg-accent-soft text-accent">
                  <Activity className="size-3.5" />
                </span>
                <div>
                  <h3 className="text-sm font-semibold text-foreground">连通诊断与试聊</h3>
                </div>
              </div>
              <div className="flex items-center gap-1.5">
                <Button
                  size="sm"
                  variant="secondary"
                  className="h-8 text-xs gap-1"
                  onPress={onTestConn}
                  isDisabled={isTestingConn}
                >
                  <RefreshCw className={cn('size-3.5', isTestingConn && 'animate-spin')} />
                  {isTestingConn ? '探测中…' : '测试连通性'}
                </Button>
                <Button
                  size="sm"
                  variant="secondary"
                  className="h-8 text-xs gap-1"
                  onPress={() => setTestChatOpen(true)}
                  isDisabled={!selectedApi}
                >
                  <Send className="size-3.5" />
                  独立模型试聊
                </Button>
              </div>
            </div>

            {connResult ? (
              <div
                className={cn(
                  'p-3 rounded-xl border text-xs space-y-1',
                  connResult.success
                    ? 'border-success/40 bg-success-soft/60 text-success'
                    : 'border-danger/40 bg-danger-soft/60 text-danger',
                )}
              >
                <div className="flex items-center justify-between font-semibold">
                  <span className="flex items-center gap-1.5">
                    {connResult.success ? <CheckCircle2 className="size-4" /> : <AlertTriangle className="size-4" />}
                    {connResult.success ? '端点握手成功 (HTTP 200 OK)' : '连通探测失败'}
                  </span>
                  {connResult.latency_ms !== undefined && (
                    <span className="font-mono text-[11px]">{connResult.latency_ms}ms</span>
                  )}
                </div>
                <p className="text-[11px] opacity-90">{connResult.msg}</p>
                {connResult.error && (
                  <p className="text-[10px] font-mono break-all bg-danger/10 p-1.5 rounded-lg">{connResult.error}</p>
                )}
              </div>
            ) : (
              <p className="rounded-xl border border-dashed border-separator/70 bg-surface-secondary/20 py-2.5 px-3 text-center text-xs text-muted">
                {isDirty && editingConfig
                  ? '参数已修改，请先点击右上角「保存当前配置」再进行探测或试聊。'
                  : '点击「测试连通性」验证端点握手，或「独立模型试聊」检查单轮响应。'}
              </p>
            )}
          </Card>

          {/* 3. 高级推理与系统前缀（默认折叠，摘要可见） */}
          <Card className="border border-separator/70 bg-surface shadow-none overflow-hidden">
            <button
              type="button"
              onClick={() => setAdvancedOpen((v) => !v)}
              aria-expanded={advancedOpen}
              className="w-full flex items-center justify-between gap-2 px-4 sm:px-5 py-3.5 text-left hover:bg-surface-secondary/35 transition-colors cursor-pointer"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-semibold text-foreground">高级参数与系统前缀</span>
                  <Chip size="sm" variant="soft" color="default">
                    <Chip.Label className="font-mono text-[10px]">
                      T {editTemp.toFixed(2)} · {numericMaxTokens} tok · {formatContextCompact(editContextWindow)} · {editTimeout || '30'}s
                    </Chip.Label>
                  </Chip>
                </div>
                <p className="text-[11px] text-muted mt-0.5">
                  温度系数、最大输出、上下文容量、超时与全局系统前缀
                </p>
              </div>
              {advancedOpen ? (
                <ChevronUp className="size-4 shrink-0 text-muted" />
              ) : (
                <ChevronDown className="size-4 shrink-0 text-muted" />
              )}
            </button>

            {advancedOpen && (
              <div className="border-t border-separator/60 px-4 sm:px-5 py-4 space-y-4">
                <div className="space-y-1.5">
                  <div className="flex justify-between items-center text-xs">
                    <Label className="font-medium text-foreground">温度系数 (Temperature)</Label>
                    <Chip size="sm" variant="soft" color="accent">
                      <Chip.Label className="font-mono">{editTemp.toFixed(2)}</Chip.Label>
                    </Chip>
                  </div>
                  <Slider
                    aria-label="温度系数"
                    minValue={0}
                    maxValue={1.5}
                    step={0.05}
                    value={editTemp}
                    onChange={(v) => setEditTemp(typeof v === 'number' ? v : (v[0] ?? editTemp))}
                  >
                    <Slider.Track><Slider.Fill /><Slider.Thumb /></Slider.Track>
                  </Slider>
                  <div className="flex justify-between text-[10px] text-muted">
                    <span>0.1 严谨</span>
                    <span className="font-medium text-foreground">0.7 推荐平衡</span>
                    <span>1.5 发散</span>
                  </div>
                </div>

                <div className="space-y-1.5">
                  <div className="flex justify-between items-center text-xs">
                    <Label className="font-medium text-foreground">最大输出 Token</Label>
                    <Chip size="sm" variant="soft" color="default">
                      <Chip.Label className="font-mono">{numericMaxTokens}</Chip.Label>
                    </Chip>
                  </div>
                  <Slider
                    aria-label="最大输出 Token"
                    minValue={256}
                    maxValue={8192}
                    step={128}
                    value={Math.min(8192, Math.max(256, numericMaxTokens))}
                    onChange={(v) => setEditMaxTokens(String(typeof v === 'number' ? v : v[0]))}
                  >
                    <Slider.Track><Slider.Fill /><Slider.Thumb /></Slider.Track>
                  </Slider>
                  <div className="flex justify-between text-[10px] text-muted">
                    <span>256 短句</span>
                    <span>1024 标准</span>
                    <span>4096 推理</span>
                    <span>8192 长叙事</span>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <TextField
                    fullWidth
                    value={editContextWindow}
                    onChange={setEditContextWindow}
                  >
                    <Label htmlFor="ai-context-window" className="text-xs font-medium text-foreground">
                      上下文窗口（估算 Token）
                    </Label>
                    <Input
                      id="ai-context-window"
                      type="number"
                      min={MIN_CONTEXT_WINDOW_TOKENS}
                      max={MAX_CONTEXT_WINDOW_TOKENS}
                      step={1}
                      className="h-9 font-mono text-xs"
                    />
                    <Description className="text-[10px] text-muted">
                      最大 2,000,000 Token
                    </Description>
                  </TextField>

                  <TextField
                    fullWidth
                    value={editTimeout}
                    onChange={setEditTimeout}
                  >
                    <Label htmlFor="ai-model-timeout" className="text-xs font-medium text-foreground">
                      模型等待时间（秒）
                    </Label>
                    <Input
                      id="ai-model-timeout"
                      type="text"
                      inputMode="numeric"
                      className="h-9 font-mono text-xs"
                    />
                    <Description className="text-[10px] text-muted">
                      聊天与独立试聊超时上限
                    </Description>
                  </TextField>
                </div>

                <div className="space-y-1.5">
                  <Label className="text-xs font-medium text-foreground">全局系统前缀 (System Prefix)</Label>
                  <textarea
                    rows={3}
                    value={editSystemPrefix}
                    onChange={(e) => setEditSystemPrefix(e.target.value)}
                    placeholder="你正在与《深空之眼》的管理员进行游戏内私聊…"
                    className="w-full rounded-xl border border-separator/80 bg-background p-2.5 text-xs text-foreground font-mono focus:border-accent focus:outline-none transition-colors"
                  />
                </div>
              </div>
            )}
          </Card>
        </div>
      </div>

      {/* 弹窗：独立模型试聊 */}
      <Modal.Root isOpen={testChatOpen} onOpenChange={setTestChatOpen}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 p-4">
          <Modal.Container className="w-full max-w-xl">
            <Modal.Dialog className="max-h-[85vh] overflow-y-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl">
              <Modal.Header>
                <Modal.Heading className="text-base font-semibold">独立模型试聊</Modal.Heading>
                <p className="text-xs text-muted">
                  {apiProfiles.profiles.find((profile) => profile.id === selectedApi)?.model}
                  {' · 每次只向已保存的 API 发送一条用户消息。'}
                </p>
              </Modal.Header>
              <Modal.Body className="space-y-3 py-4">
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-separator/70 bg-surface-secondary/25 px-3 py-2">
                  <div className="flex items-center gap-1.5 text-xs">
                    <Brain className="size-3.5 text-accent" />
                    <span className="font-medium text-foreground">本次试聊思考开关</span>
                  </div>
                  <div className="inline-flex items-center gap-1">
                    {(
                      [
                        { key: 'default', value: null, label: '沿用档案' },
                        { key: 'on', value: true, label: '开启' },
                        { key: 'off', value: false, label: '关闭' },
                      ] as const
                    ).map((opt) => {
                      const savedType = apiProfiles.profiles.find((p) => p.id === selectedApi)?.type || editType
                      const supported = !savedType || savedType === 'openai'
                      const active = testChatThinkingEnabled === opt.value
                      return (
                        <Button
                          key={opt.key}
                          size="sm"
                          variant={active ? 'primary' : 'ghost'}
                          className="h-7 px-2 text-[11px]"
                          data-testid={`test-chat-thinking-${opt.key}`}
                          isDisabled={isTestChatSending || (opt.value !== null && !supported)}
                          onPress={() => onChangeTestChatThinkingEnabled(opt.value)}
                        >
                          {opt.label}
                        </Button>
                      )
                    })}
                  </div>
                </div>
                <label htmlFor="standalone-model-message" className="sr-only">测试消息</label>
                <textarea
                  id="standalone-model-message"
                  rows={3}
                  maxLength={4000}
                  placeholder="输入测试消息"
                  value={testChatInput}
                  disabled={isTestChatSending}
                  onChange={(event) => setTestChatInput(event.target.value)}
                  className="w-full resize-y rounded-xl border border-separator bg-background p-2.5 text-sm"
                />
                {testChatError && <p role="alert" className="break-words text-xs text-danger">{testChatError}</p>}
                {testChatReply && (
                  <div className="space-y-2 rounded-xl border border-separator bg-surface-secondary/40 p-3 text-sm">
                    <p className="text-xs text-muted">
                      {testChatReply.model} · {testChatReply.latency_ms ?? 0} ms
                      {typeof testChatReply.thinking_enabled === 'boolean'
                        ? ` · ${testChatReply.thinking_enabled ? '已开启思考' : '已关闭思考'}`
                        : ''}
                    </p>
                    <p className="whitespace-pre-wrap break-words">{testChatReply.reply}</p>
                  </div>
                )}
              </Modal.Body>
              <Modal.Footer className="flex justify-end gap-2">
                <Button size="sm" variant="ghost" onPress={() => setTestChatOpen(false)}>关闭</Button>
                <Button size="sm" variant="primary" onPress={onTestChatSend}
                  isDisabled={isTestChatSending || !selectedApi || !testChatInput.trim()}>
                  {isTestChatSending ? '等待模型回复…' : '发送'}
                </Button>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>

      {/* 弹窗：角色独立 API 绑定 */}
      <Modal.Root isOpen={roleRoutesOpen} onOpenChange={setRoleRoutesOpen}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-3xl max-h-[85vh] flex flex-col pointer-events-none">
            <Modal.Dialog className="w-full pointer-events-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl flex flex-col max-h-[85vh] overflow-hidden space-y-4">
              <Modal.Header className="flex items-center justify-between border-b border-separator pb-3 shrink-0">
                <div className="flex items-center gap-2.5">
                  <span className="grid size-8 place-items-center rounded-xl bg-accent-soft text-accent">
                    <Users className="size-4" />
                  </span>
                  <div>
                    <Modal.Heading className="text-base font-semibold">角色独立 API 绑定</Modal.Heading>
                    <p className="text-xs text-muted mt-0.5">
                      已单独绑定 {customRouteCount} 位修正者；其余默认跟随当前全局 API 方案。
                    </p>
                  </div>
                </div>
                <Button isIconOnly size="sm" variant="ghost" aria-label="关闭" onPress={() => setRoleRoutesOpen(false)}>
                  <X className="size-4" />
                </Button>
              </Modal.Header>

              <Modal.Body className="flex-1 min-h-0 flex flex-col gap-3 overflow-hidden py-1">
                {apiProfiles.profiles.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-separator/70 bg-surface-secondary/20 py-10 text-center text-xs text-muted">
                    当前存档尚未保存任何 API 档案。请先在配置页面填写并保存至少 1 个 API 配置，再为角色单独指定。
                  </div>
                ) : (
                  <>
                    <SearchField value={roleSearch} onChange={setRoleSearch} aria-label="搜索修正者" className="shrink-0">
                      <SearchField.Group className="h-9">
                        <SearchField.SearchIcon />
                        <SearchField.Input placeholder="按名字或原质区筛选修正者…" className="text-xs" />
                        <SearchField.ClearButton />
                      </SearchField.Group>
                    </SearchField>

                    <div className="flex-1 overflow-y-auto cp-scroll pr-1">
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                        {filteredRoleChars.map((c) => {
                          const currentKey = apiProfiles.routes[String(c.char_id)] || 'default'
                          return (
                            <div
                              key={c.char_id}
                              className={cn(
                                'rounded-xl border p-3 transition-colors',
                                currentKey !== 'default'
                                  ? 'border-accent/45 bg-accent-soft/20'
                                  : 'border-separator/60 bg-surface-secondary/25',
                              )}
                            >
                              <Select
                                fullWidth
                                isDisabled={apiBusy}
                                selectedKey={currentKey}
                                onSelectionChange={(key) =>
                                  onApiAction({
                                    action: 'route',
                                    char_id: c.char_id,
                                    ...(String(key) !== 'default' ? { id: String(key) } : {}),
                                  })
                                }
                              >
                                <Label className="text-xs font-semibold flex items-center justify-between">
                                  <span>{c.char_name}</span>
                                  <span className="font-mono text-[10px] font-normal text-muted">
                                    {c.ip_location || '同服'}
                                  </span>
                                </Label>
                                <Select.Trigger className="h-8 text-xs mt-1">
                                  <Select.Value />
                                  <Select.Indicator />
                                </Select.Trigger>
                                <Select.Popover>
                                  <ListBox>
                                    {[{ id: 'default', name: '跟随默认' }, ...apiProfiles.profiles].map((p) => (
                                      <ListBox.Item key={p.id} id={p.id} textValue={p.name}>
                                        {p.name}
                                      </ListBox.Item>
                                    ))}
                                  </ListBox>
                                </Select.Popover>
                              </Select>
                            </div>
                          )
                        })}
                      </div>
                      {filteredRoleChars.length === 0 && (
                        <p className="py-8 text-center text-xs text-muted">未匹配到符合条件的修正者</p>
                      )}
                    </div>
                  </>
                )}
              </Modal.Body>

              <Modal.Footer className="flex justify-end border-t border-separator pt-3 shrink-0">
                <Button size="sm" variant="secondary" onPress={() => setRoleRoutesOpen(false)}>
                  完成
                </Button>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>
    </div>
  )
}
