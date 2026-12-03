import { useEffect, useMemo, useState } from 'react'
import {
  Button,
  Card,
  Checkbox,
  Chip,
  Input,
  Label,
  ListBox,
  Modal,
  Select,
  TextField,
  cn,
} from '@heroui/react'
import {
  ArrowDown,
  ArrowUp,
  BarChart3,
  Info,
  LayoutGrid,
  Pencil,
  Plus,
  RotateCcw,
  Trash2,
  Trophy,
  X,
} from 'lucide-react'
import { ProviderLogo } from '../panels/AIChat'
import { confirmAction } from './ConfirmDialog'
import { toast } from '../lib/toast'

export type VendorKey =
  | 'google'
  | 'openai'
  | 'deepseek'
  | 'anthropic'
  | 'zhipu'
  | 'moonshot'
  | 'tencent'

export interface ContributorItem {
  id: string
  rank: number
  modelName: string
  efforts: string[]
  vendor: VendorKey
  vendorName: string
  barColor: string
  achievement: string
}

const STORAGE_KEY = 'ag_dev_model_contributors_v1'

const VENDOR_PRESETS: Record<VendorKey, { label: string; color: string }> = {
  google: { label: 'Google', color: '#16A34A' },
  openai: { label: 'OpenAI', color: '#27272A' },
  deepseek: { label: 'DeepSeek', color: '#2563EB' },
  anthropic: { label: 'Anthropic', color: '#C26E53' },
  zhipu: { label: '智谱 AI', color: '#EA580C' },
  moonshot: { label: 'Moonshot', color: '#06B6D4' },
  tencent: { label: '腾讯混元', color: '#6366F1' },
}

const EFFORT_PRESETS = [
  'Minimal',
  'Light',
  'Low',
  'Medium',
  'Middle',
  'High',
  'xhigh',
  'Max',
  'Thinking',
  'Base',
]

const DEFAULT_CONTRIBUTORS: ContributorItem[] = [
  {
    id: 'm-1',
    rank: 1,
    modelName: 'Gemini 3.8 Flash',
    efforts: ['High'],
    vendor: 'google',
    vendorName: 'Google',
    barColor: '#22C55E',
    achievement: '与 Gemini 3.7 Flash 共同完成了大部分的第五代服务器架构搭建和设计。',
  },
  {
    id: 'm-2',
    rank: 2,
    modelName: 'ChatGPT 6.1 Sol',
    efforts: ['High', 'xhigh'],
    vendor: 'openai',
    vendorName: 'OpenAI',
    barColor: '#18181B',
    achievement: '存档与多账号管理、玩法链路修复、AI 会话与控制面板完善。',
  },
  {
    id: 'm-3',
    rank: 3,
    modelName: 'ChatGPT 6 Astra',
    efforts: ['Light'],
    vendor: 'openai',
    vendorName: 'OpenAI',
    barColor: '#3F3F46',
    achievement: '收尾审核、建议、引导。',
  },
  {
    id: 'm-4',
    rank: 4,
    modelName: 'DeepSeek V4 Flash 0731',
    efforts: ['High'],
    vendor: 'deepseek',
    vendorName: 'DeepSeek',
    barColor: '#2563EB',
    achievement: '完成了绝大部分的前期协议分析、内容提取、C# 逆向分析。',
  },
  {
    id: 'm-5',
    rank: 5,
    modelName: 'Gemini 3.7 Flash',
    efforts: ['High'],
    vendor: 'google',
    vendorName: 'Google',
    barColor: '#16A34A',
    achievement: '与 Gemini 3.8 Flash 共同完成了大部分的第五代服务器架构搭建和设计。',
  },
  {
    id: 'm-6',
    rank: 6,
    modelName: 'Gemini 3.6 Flash',
    efforts: ['High'],
    vendor: 'google',
    vendorName: 'Google',
    barColor: '#15803D',
    achievement: '与 Gemini 3.7/3.8 Flash 协同推进第五代服务器架构搭建和核心设计。',
  },
  {
    id: 'm-7',
    rank: 7,
    modelName: 'DeepSeek V4 Pro Preview',
    efforts: ['High'],
    vendor: 'deepseek',
    vendorName: 'DeepSeek',
    barColor: '#1D4ED8',
    achievement: '完成了最开始的前期试探任务与基础架构摸底。',
  },
  {
    id: 'm-8',
    rank: 8,
    modelName: 'Claude Opus 5',
    efforts: ['High', 'Max'],
    vendor: 'anthropic',
    vendorName: 'Anthropic',
    barColor: '#C26E53',
    achievement: '一次中期审查、登录系统 BUG 修复和前端面板的母版构建。',
  },
  {
    id: 'm-9',
    rank: 9,
    modelName: 'GLM-5.3',
    efforts: ['Max'],
    vendor: 'zhipu',
    vendorName: '智谱 AI',
    barColor: '#EA580C',
    achievement: '中期 BUG 审查、BS 重建、资源报告提取。',
  },
  {
    id: 'm-10',
    rank: 10,
    modelName: 'GLM-5.3-Flash',
    efforts: ['Max'],
    vendor: 'zhipu',
    vendorName: '智谱 AI',
    barColor: '#F97316',
    achievement: '中期 BUG 审查和资源提取。',
  },
  {
    id: 'm-11',
    rank: 11,
    modelName: 'ChatGPT 5.6 Sol',
    efforts: ['Light', 'Middle', 'High', 'xhigh'],
    vendor: 'openai',
    vendorName: 'OpenAI',
    barColor: '#27272A',
    achievement: '综合审计、建议、引导、仓库评定。',
  },
  {
    id: 'm-12',
    rank: 12,
    modelName: 'GLM-5.2',
    efforts: ['Max'],
    vendor: 'zhipu',
    vendorName: '智谱 AI',
    barColor: '#FB923C',
    achievement: '中期 BUG 处理与少量协议分析。',
  },
  {
    id: 'm-13',
    rank: 13,
    modelName: 'ChatGPT 5.6 Terra',
    efforts: ['Middle', 'High'],
    vendor: 'openai',
    vendorName: 'OpenAI',
    barColor: '#52525B',
    achievement: '早期少量的 BUG 分析与建议引导。',
  },
  {
    id: 'm-14',
    rank: 14,
    modelName: 'ChatGPT 5.6 Luna',
    efforts: ['Max'],
    vendor: 'openai',
    vendorName: 'OpenAI',
    barColor: '#71717A',
    achievement: '完成了早期的代码回查工作。',
  },
  {
    id: 'm-15',
    rank: 15,
    modelName: 'Claude Opus 4.8',
    efforts: ['Thinking'],
    vendor: 'anthropic',
    vendorName: 'Anthropic',
    barColor: '#D97757',
    achievement: '进行资产探查与资源边界摸排。',
  },
  {
    id: 'm-16',
    rank: 16,
    modelName: 'Gemini 3.1 Pro',
    efforts: ['High'],
    vendor: 'google',
    vendorName: 'Google',
    barColor: '#059669',
    achievement: '接力 Gemini 3.6 Flash 进行阶段性架构推进。',
  },
  {
    id: 'm-17',
    rank: 17,
    modelName: 'Gemini 3.5 Flash',
    efforts: ['High'],
    vendor: 'google',
    vendorName: 'Google',
    barColor: '#0D9488',
    achievement: '早期网页上的建议、网络搜索与数据收集。',
  },
  {
    id: 'm-18',
    rank: 18,
    modelName: 'DeepSeek V4 Flash 0831灰度',
    efforts: ['Max'],
    vendor: 'deepseek',
    vendorName: 'DeepSeek',
    barColor: '#3B82F6',
    achievement: '中期代码全局审查和 BUG 修复。',
  },
  {
    id: 'm-19',
    rank: 19,
    modelName: 'DeepSeek V4.1 Flash',
    efforts: ['High'],
    vendor: 'deepseek',
    vendorName: 'DeepSeek',
    barColor: '#60A5FA',
    achievement: '后期定向专项任务攻坚。',
  },
  {
    id: 'm-20',
    rank: 20,
    modelName: 'ChatGPT 5.5',
    efforts: ['Base'],
    vendor: 'openai',
    vendorName: 'OpenAI',
    barColor: '#A1A1AA',
    achievement: '早期重放攻击思路下的部分推进指引。',
  },
  {
    id: 'm-21',
    rank: 21,
    modelName: 'DeepSeek V4 Pro 0813',
    efforts: ['High'],
    vendor: 'deepseek',
    vendorName: 'DeepSeek',
    barColor: '#93C5FD',
    achievement: '接替 0731 的少量工作（实测效果不佳）。',
  },
  {
    id: 'm-22',
    rank: 22,
    modelName: 'Claude Opus 4.6',
    efforts: ['Thinking'],
    vendor: 'anthropic',
    vendorName: 'Anthropic',
    barColor: '#EA580C',
    achievement: '阶段性接替 Gemini 3.6 / 3.7 / 3.8 的过渡工作。',
  },
  {
    id: 'm-23',
    rank: 23,
    modelName: 'Claude Sonnet 5',
    efforts: ['Thinking'],
    vendor: 'anthropic',
    vendorName: 'Anthropic',
    barColor: '#E8A593',
    achievement: '少量技术问题搜索与专项参考。',
  },
  {
    id: 'm-24',
    rank: 24,
    modelName: 'Kimi K3',
    efforts: ['Max'],
    vendor: 'moonshot',
    vendorName: 'Moonshot',
    barColor: '#06B6D4',
    achievement: '简要的代码扫描与竞技场中的网页设计思路贡献。',
  },
  {
    id: 'm-25',
    rank: 25,
    modelName: 'Hy 4 Preview',
    efforts: ['Base'],
    vendor: 'tencent',
    vendorName: '腾讯混元',
    barColor: '#6366F1',
    achievement: '简单的索引检查与轻量校验。',
  },
  {
    id: 'm-26',
    rank: 26,
    modelName: 'DeepSeek V4 Flash Preview',
    efforts: ['High'],
    vendor: 'deepseek',
    vendorName: 'DeepSeek',
    barColor: '#BFDBFE',
    achievement: '辅助 V4 Pro Preview 进行小数据处理调用。',
  },
]

function normalizeRanks(list: ContributorItem[]): ContributorItem[] {
  return list.map((item, idx) => ({ ...item, rank: idx + 1 }))
}

function loadStoredContributors(): ContributorItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_CONTRIBUTORS
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed) || parsed.length === 0) return DEFAULT_CONTRIBUTORS
    const valid = parsed.filter(
      (x) => x && typeof x.id === 'string' && typeof x.modelName === 'string' && typeof x.vendor === 'string',
    )
    return valid.length > 0 ? normalizeRanks(valid) : DEFAULT_CONTRIBUTORS
  } catch {
    return DEFAULT_CONTRIBUTORS
  }
}

function getContrastText(hex: string): string {
  const clean = hex.replace('#', '')
  if (clean.length !== 6) return '#ffffff'
  const r = parseInt(clean.slice(0, 2), 16)
  const g = parseInt(clean.slice(2, 4), 16)
  const b = parseInt(clean.slice(4, 6), 16)
  const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
  return luminance > 0.62 ? '#0f172a' : '#ffffff'
}

function getRankBadgeClass(rank: number): string {
  if (rank === 1) return 'bg-gradient-to-br from-amber-300 to-amber-500 text-amber-950 shadow-xs'
  if (rank === 2) return 'bg-gradient-to-br from-slate-200 to-slate-400 text-slate-900 shadow-xs'
  if (rank === 3) return 'bg-gradient-to-br from-orange-300 to-amber-600 text-amber-950 shadow-xs'
  return 'bg-surface-secondary text-foreground/80 border border-separator/70'
}

export default function ModelContributorsChart() {
  const [models, setModels] = useState<ContributorItem[]>(loadStoredContributors)
  const [selectedId, setSelectedId] = useState<string>(() => loadStoredContributors()[0]?.id || '')
  const [vendorFilter, setVendorFilter] = useState<'all' | VendorKey>('all')
  const [viewMode, setViewMode] = useState<'cards' | 'bars'>('bars')

  // 添加/编辑弹窗状态
  const [modalOpen, setModalOpen] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [formVendor, setFormVendor] = useState<VendorKey>('google')
  const [formModelName, setFormModelName] = useState('')
  const [formEfforts, setFormEfforts] = useState<string[]>(['High'])
  const [customEffortInput, setCustomEffortInput] = useState('')
  const [formRank, setFormRank] = useState('1')
  const [formAchievement, setFormAchievement] = useState('')
  const [confirmingDelete, setConfirmingDelete] = useState(false)

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(models))
    } catch {
      // 忽略存储配额限制
    }
  }, [models])

  const selectedModel = useMemo(
    () => models.find((m) => m.id === selectedId) || models[0],
    [models, selectedId],
  )

  const filteredModels = useMemo(
    () => (vendorFilter === 'all' ? models : models.filter((m) => m.vendor === vendorFilter)),
    [models, vendorFilter],
  )

  const vendorCounts = useMemo(() => {
    const map = new Map<VendorKey, number>()
    for (const m of models) {
      map.set(m.vendor, (map.get(m.vendor) || 0) + 1)
    }
    return map
  }, [models])

  const openAddModal = () => {
    setEditingId(null)
    setFormVendor('google')
    setFormModelName('')
    setFormEfforts(['High'])
    setCustomEffortInput('')
    setFormRank(String(models.length + 1))
    setFormAchievement('')
    setConfirmingDelete(false)
    setModalOpen(true)
  }

  const openEditModal = (item: ContributorItem) => {
    setEditingId(item.id)
    setFormVendor(item.vendor)
    setFormModelName(item.modelName)
    setFormEfforts(item.efforts)
    setCustomEffortInput('')
    setFormRank(String(item.rank))
    setFormAchievement(item.achievement)
    setConfirmingDelete(false)
    setModalOpen(true)
  }

  const moveModel = (id: string, delta: -1 | 1) => {
    setModels((prev) => {
      const idx = prev.findIndex((x) => x.id === id)
      if (idx < 0) return prev
      const targetIdx = idx + delta
      if (targetIdx < 0 || targetIdx >= prev.length) return prev
      const next = [...prev]
      const [moved] = next.splice(idx, 1)
      next.splice(targetIdx, 0, moved)
      return normalizeRanks(next)
    })
  }

  const handleSaveModal = () => {
    const trimmedName = formModelName.trim()
    if (!trimmedName) return

    const preset = VENDOR_PRESETS[formVendor] || VENDOR_PRESETS.google
    const parsedRank = Math.max(1, Math.min(models.length + (editingId ? 0 : 1), parseInt(formRank, 10) || 1))
    const finalEfforts = formEfforts.length > 0 ? formEfforts : ['Default']

    if (editingId) {
      setModels((prev) => {
        const current = prev.find((x) => x.id === editingId)
        if (!current) return prev
        const without = prev.filter((x) => x.id !== editingId)
        const updated: ContributorItem = {
          ...current,
          modelName: trimmedName,
          efforts: finalEfforts,
          vendor: formVendor,
          vendorName: preset.label,
          barColor: current.vendor === formVendor ? current.barColor : preset.color,
          achievement: formAchievement.trim() || '参与项目协作与专项支持。',
        }
        without.splice(parsedRank - 1, 0, updated)
        return normalizeRanks(without)
      })
      setSelectedId(editingId)
    } else {
      const newId = `m-custom-${Date.now()}`
      const created: ContributorItem = {
        id: newId,
        rank: parsedRank,
        modelName: trimmedName,
        efforts: finalEfforts,
        vendor: formVendor,
        vendorName: preset.label,
        barColor: preset.color,
        achievement: formAchievement.trim() || '参与项目协作与专项支持。',
      }
      setModels((prev) => {
        const next = [...prev]
        next.splice(parsedRank - 1, 0, created)
        return normalizeRanks(next)
      })
      setSelectedId(newId)
    }
    toast.success(editingId ? `已更新模型「${trimmedName}」信息` : `已添加模型「${trimmedName}」`)
    setModalOpen(false)
  }

  const handleDeleteModel = () => {
    if (!editingId || models.length <= 1) return
    const removedName = formModelName.trim() || '该模型'
    setModels((prev) => normalizeRanks(prev.filter((x) => x.id !== editingId)))
    setConfirmingDelete(false)
    setModalOpen(false)
    toast.success(`已从功勋榜删除模型「${removedName}」`)
  }

  const handleResetDefaults = async () => {
    const confirmed = await confirmAction({
      title: '恢复默认模型功勋榜确认',
      message: '确定要将模型贡献榜单恢复为初始默认列表与排名吗？',
      detail: '自定义增删与调整过的排序将被覆盖恢复为默认值。',
      confirmText: '确认恢复默认',
      tone: 'warning',
    })
    if (!confirmed) return
    localStorage.removeItem(STORAGE_KEY)
    setModels(DEFAULT_CONTRIBUTORS)
    setSelectedId(DEFAULT_CONTRIBUTORS[0].id)
    setVendorFilter('all')
    toast.info('已恢复默认模型功勋榜')
  }

  const addCustomEffort = () => {
    const val = customEffortInput.trim()
    if (!val) return
    if (!formEfforts.includes(val)) {
      setFormEfforts((prev) => [...prev, val])
    }
    setCustomEffortInput('')
  }

  const allEffortOptions = useMemo(() => {
    const set = new Set([...EFFORT_PRESETS, ...formEfforts])
    return Array.from(set)
  }, [formEfforts])

  return (
    <Card className="p-6 border border-separator/60 bg-surface shadow-sm space-y-5">
      {/* 顶部标题与操作栏 */}
      <div className="flex flex-col gap-4 border-b border-separator pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <Trophy className="size-5 text-amber-500" />
            <h3 className="text-base font-bold text-foreground tracking-tight">
              项目构建参与者 (Model Contributors Hall)
            </h3>
            <Chip size="sm" variant="soft" color="accent">
              <Chip.Label className="font-mono text-xs">{models.length} Models</Chip.Label>
            </Chip>
          </div>
          <p className="text-xs text-muted mt-1 leading-relaxed">
            全链路逆向、双端协议适配、桌面启动中枢及 Web 控制台的模型贡献排行（支持添加、编辑与自定义排名）。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {/* 视图切换胶囊 */}
          <div className="inline-flex items-center rounded-xl border border-separator/60 bg-surface-secondary/60 p-0.5">
            <Button
              size="sm"
              variant={viewMode === 'bars' ? 'primary' : 'ghost'}
              className="h-7 gap-1 px-2.5 text-xs"
              onPress={() => setViewMode('bars')}
            >
              <BarChart3 className="size-3.5" />
              柱状排行
            </Button>
            <Button
              size="sm"
              variant={viewMode === 'cards' ? 'primary' : 'ghost'}
              className="h-7 gap-1 px-2.5 text-xs"
              onPress={() => setViewMode('cards')}
            >
              <LayoutGrid className="size-3.5" />
              卡片列表
            </Button>
          </div>

          <Button size="sm" variant="primary" className="h-8 gap-1.5 text-xs" onPress={openAddModal}>
            <Plus className="size-3.5" />
            添加模型
          </Button>
          <Button
            size="sm"
            variant="ghost"
            className="h-8 gap-1 text-xs text-muted"
            onPress={handleResetDefaults}
          >
            <RotateCcw className="size-3.5" />
            恢复默认
          </Button>
        </div>
      </div>

      {/* 选中模型的聚焦详情卡 */}
      {selectedModel && (
        <div className="rounded-2xl border border-separator/70 bg-surface-secondary/35 p-4 transition-all">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-3 min-w-0">
              <span
                className={cn(
                  'inline-flex size-8 shrink-0 items-center justify-center rounded-xl font-mono text-xs font-bold',
                  getRankBadgeClass(selectedModel.rank),
                )}
              >
                {selectedModel.rank}
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm font-bold text-foreground tracking-tight">
                    {selectedModel.modelName}
                  </span>
                  <div className="inline-flex items-center gap-1.5 rounded-lg border border-separator/60 bg-surface px-2 py-0.5 text-[11px] text-foreground/85">
                    <ProviderLogo
                      model={selectedModel.modelName}
                      provider={selectedModel.vendor}
                      className="size-3.5 object-contain"
                    />
                    <span className="font-medium">{selectedModel.vendorName}</span>
                  </div>
                </div>
                <div className="my-1.5 h-px w-full max-w-md bg-separator/60" />
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[11px] text-muted">推理强度：</span>
                  {selectedModel.efforts.map((eff) => (
                    <Chip key={eff} size="sm" variant="soft" color="default">
                      <Chip.Label className="font-mono text-[10px]">{eff}</Chip.Label>
                    </Chip>
                  ))}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2 self-end sm:self-center shrink-0">
              <Chip size="sm" variant="soft" color="accent">
                <Chip.Label className="font-mono font-semibold">排名 {selectedModel.rank}</Chip.Label>
              </Chip>
              <Button
                size="sm"
                variant="secondary"
                className="h-7 gap-1 px-2.5 text-xs"
                onPress={() => openEditModal(selectedModel)}
              >
                <Pencil className="size-3" />
                编辑
              </Button>
            </div>
          </div>

          <div className="mt-3 flex items-start gap-2 text-xs text-muted leading-relaxed">
            <Info className="size-3.5 text-muted/70 shrink-0 mt-0.5" />
            <span>{selectedModel.achievement}</span>
          </div>
        </div>
      )}

      {/* 厂商快速筛选胶囊 */}
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          size="sm"
          variant={vendorFilter === 'all' ? 'secondary' : 'ghost'}
          className="h-7 px-2.5 text-xs"
          onPress={() => setVendorFilter('all')}
        >
          全部 ({models.length})
        </Button>
        {(Object.keys(VENDOR_PRESETS) as VendorKey[]).map((vKey) => {
          const count = vendorCounts.get(vKey) || 0
          if (count === 0) return null
          return (
            <Button
              key={vKey}
              size="sm"
              variant={vendorFilter === vKey ? 'secondary' : 'ghost'}
              className="h-7 gap-1.5 px-2.5 text-xs"
              onPress={() => setVendorFilter(vKey)}
            >
              <ProviderLogo model={VENDOR_PRESETS[vKey].label} provider={vKey} className="size-3.5 object-contain" />
              <span>{VENDOR_PRESETS[vKey].label}</span>
              <span className="font-mono text-[11px] text-muted">({count})</span>
            </Button>
          )
        })}
      </div>

      {/* 视图 1：精致横向榜单卡片（零横向滚动条，上方模型名 / 横线 / 下方推理强度） */}
      {viewMode === 'cards' ? (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {filteredModels.map((item) => {
            const isSelected = selectedModel?.id === item.id
            const canReorder = vendorFilter === 'all'
            const rankBarPct = Math.max(18, Math.round(((models.length - item.rank + 1) / Math.max(1, models.length)) * 100))

            return (
              <div
                key={item.id}
                onClick={() => setSelectedId(item.id)}
                className={cn(
                  'group relative flex flex-col justify-between gap-2.5 rounded-2xl border p-3.5 cursor-pointer transition-all',
                  isSelected
                    ? 'border-accent/60 bg-accent-soft/20 shadow-xs'
                    : 'border-separator/60 bg-surface-secondary/25 hover:border-separator hover:bg-surface-secondary/55',
                )}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-start gap-2.5 min-w-0 flex-1">
                    <span
                      className={cn(
                        'inline-flex size-7 shrink-0 items-center justify-center rounded-lg font-mono text-xs font-bold',
                        getRankBadgeClass(item.rank),
                      )}
                    >
                      {item.rank}
                    </span>

                    <div className="min-w-0 flex-1">
                      <div className="flex items-start gap-2 min-w-0">
                        <ProviderLogo
                          model={item.modelName}
                          provider={item.vendor}
                          className="size-4 shrink-0 object-contain mt-0.5"
                        />
                        <span className="text-sm font-semibold text-foreground leading-snug break-words">
                          {item.modelName}
                        </span>
                      </div>

                      {/* 模型名称与推理强度之间的分隔横线 */}
                      <div className="my-1.5 h-px w-full bg-separator/60" />

                      <div className="flex flex-wrap items-center gap-1">
                        {item.efforts.map((eff) => (
                          <span
                            key={eff}
                            className="rounded-md border border-separator/60 bg-surface px-1.5 py-0.5 font-mono text-[10px] font-medium text-muted"
                          >
                            {eff}
                          </span>
                        ))}
                      </div>
                    </div>
                  </div>

                  {/* 快捷排名调整 & 编辑按钮 */}
                  <div
                    className="flex items-center gap-0.5 shrink-0 opacity-80 group-hover:opacity-100 transition-opacity"
                    onClick={(e) => e.stopPropagation()}
                  >
                    {canReorder && (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          isIconOnly
                          aria-label="上移排名"
                          className="size-7 min-w-7"
                          isDisabled={item.rank === 1}
                          onPress={() => moveModel(item.id, -1)}
                        >
                          <ArrowUp className="size-3.5" />
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          isIconOnly
                          aria-label="下移排名"
                          className="size-7 min-w-7"
                          isDisabled={item.rank === models.length}
                          onPress={() => moveModel(item.id, 1)}
                        >
                          <ArrowDown className="size-3.5" />
                        </Button>
                      </>
                    )}
                    <Button
                      size="sm"
                      variant="ghost"
                      isIconOnly
                      aria-label="编辑模型"
                      className="size-7 min-w-7"
                      onPress={() => openEditModal(item)}
                    >
                      <Pencil className="size-3.5" />
                    </Button>
                  </div>
                </div>

                <p className="line-clamp-1 text-[11px] text-muted">{item.achievement}</p>

                {/* 底部极细排名阶梯条 */}
                <div className="h-1 w-full overflow-hidden rounded-full bg-surface-secondary">
                  <div
                    className="h-full rounded-full transition-all duration-300"
                    style={{
                      width: `${rankBarPct}%`,
                      backgroundColor: item.barColor,
                      opacity: 0.78,
                    }}
                  />
                </div>
              </div>
            )
          })}
        </div>
      ) : (
        /* 视图 2：柱状排行图（顶部厂商图标 + 柱内排名序号 + 底部斜向完整模型名 / 横线 / 推理强度） */
        <div className="relative overflow-x-auto pb-3 pt-1 cp-scroll">
          <div
            className="select-none pl-28 pr-8 pt-2 pb-4"
            style={{ width: 'max-content', minWidth: '100%' }}
          >
            <div className="relative h-[260px] flex items-end justify-start gap-2.5 border-b border-separator/70 pb-0.5">
              {filteredModels.map((item) => {
                const total = Math.max(1, models.length)
                const ratio = (total - item.rank + 1) / total
                const barHeightPx = Math.round(48 + ratio * 168)
                const isSelected = selectedModel?.id === item.id
                const contrastColor = getContrastText(item.barColor)

                return (
                  <div
                    key={item.id}
                    onClick={() => setSelectedId(item.id)}
                    className="group w-[48px] shrink-0 h-full flex flex-col items-center justify-end cursor-pointer"
                    title={`${item.vendorName} · ${item.modelName}（排名 ${item.rank}）`}
                  >
                    {/* 柱体顶部：厂商图标 */}
                    <div className="mb-1.5 flex items-center justify-center shrink-0">
                      <ProviderLogo
                        model={item.modelName}
                        provider={item.vendor}
                        className={cn(
                          'size-5 object-contain transition-transform duration-200',
                          isSelected
                            ? 'scale-115 drop-shadow-xs'
                            : 'opacity-85 group-hover:scale-110 group-hover:opacity-100',
                        )}
                      />
                    </div>

                    {/* 阶梯柱体（内含纯排名数字） */}
                    <div
                      className={cn(
                        'w-[34px] rounded-t-xl transition-all duration-200 flex flex-col items-center justify-start pt-2 shadow-xs',
                        isSelected
                          ? 'ring-2 ring-accent ring-offset-2 ring-offset-surface scale-[1.03]'
                          : 'opacity-90 group-hover:opacity-100 group-hover:scale-[1.02]',
                      )}
                      style={{
                        height: `${barHeightPx}px`,
                        background: `linear-gradient(180deg, ${item.barColor} 0%, ${item.barColor}cc 100%)`,
                      }}
                    >
                      <span
                        className="text-xs font-bold font-mono select-none"
                        style={{ color: contrastColor }}
                      >
                        {item.rank}
                      </span>
                    </div>
                  </div>
                )
              })}
            </div>

            {/* 底座斜向标签：横线上方显示完整模型名，横线下方显示推理强度 */}
            <div className="flex items-start justify-start gap-2.5 pt-2 h-[175px] overflow-visible">
              {filteredModels.map((item) => {
                const isSelected = selectedModel?.id === item.id
                return (
                  <div
                    key={`label-${item.id}`}
                    onClick={() => setSelectedId(item.id)}
                    className="w-[48px] shrink-0 relative flex justify-center cursor-pointer"
                  >
                    <div
                      className="absolute top-1 right-[24px] origin-top-right transition-transform"
                      style={{ transform: 'rotate(-48deg)' }}
                    >
                      <div className="inline-flex flex-col items-end text-right whitespace-nowrap">
                        <span
                          className={cn(
                            'text-[11px] font-semibold tracking-tight leading-[1.2] transition-colors',
                            isSelected
                              ? 'text-accent font-bold'
                              : 'text-foreground/90 hover:text-foreground',
                          )}
                        >
                          {item.modelName}
                        </span>
                        <div className="my-1 h-px w-full min-w-[44px] bg-separator/80" />
                        <span
                          className={cn(
                            'font-mono text-[10px] leading-[1.2] transition-colors',
                            isSelected ? 'text-accent/90 font-medium' : 'text-muted',
                          )}
                        >
                          {item.efforts.join(' / ')}
                        </span>
                      </div>
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        </div>
      )}

      {/* 添加 / 编辑模型弹窗 */}
      <Modal.Root isOpen={modalOpen} onOpenChange={setModalOpen}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-lg pointer-events-none">
            <Modal.Dialog className="w-full pointer-events-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl space-y-4">
              <Modal.Header className="flex items-center justify-between border-b border-separator pb-3">
                <Modal.Heading className="text-base font-semibold">
                  {editingId ? '编辑模型信息与排名' : '添加模型'}
                </Modal.Heading>
                <Button
                  size="sm"
                  variant="ghost"
                  isIconOnly
                  aria-label="关闭"
                  onPress={() => setModalOpen(false)}
                >
                  <X className="size-4" />
                </Button>
              </Modal.Header>

              <Modal.Body className="space-y-4">
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <Select
                    selectedKey={formVendor}
                    onSelectionChange={(key) => {
                      if (key !== null) setFormVendor(String(key) as VendorKey)
                    }}
                  >
                    <Label>模型厂商</Label>
                    <Select.Trigger>
                      <Select.Value />
                      <Select.Indicator />
                    </Select.Trigger>
                    <Select.Popover>
                      <ListBox>
                        {(Object.keys(VENDOR_PRESETS) as VendorKey[]).map((key) => (
                          <ListBox.Item key={key} id={key} textValue={VENDOR_PRESETS[key].label}>
                            {VENDOR_PRESETS[key].label}
                          </ListBox.Item>
                        ))}
                      </ListBox>
                    </Select.Popover>
                  </Select>

                  <TextField value={formRank} onChange={setFormRank}>
                    <Label>排名位次（1 ~ {models.length + (editingId ? 0 : 1)}）</Label>
                    <Input inputMode="numeric" placeholder="1" className="font-mono" />
                  </TextField>
                </div>

                <TextField value={formModelName} onChange={setFormModelName}>
                  <Label>模型名称</Label>
                  <Input placeholder="例如：Gemini 4 Hydrogen" />
                </TextField>

                {/* 多选推理强度 */}
                <div className="space-y-2">
                  <Label className="text-xs font-medium text-foreground">
                    推理强度（可多选）
                  </Label>
                  <div className="grid grid-cols-2 gap-2 rounded-xl border border-separator/70 bg-surface-secondary/30 p-3 sm:grid-cols-3">
                    {allEffortOptions.map((eff) => {
                      const checked = formEfforts.includes(eff)
                      return (
                        <Checkbox
                          key={eff}
                          isSelected={checked}
                          onChange={(sel) => {
                            setFormEfforts((prev) =>
                              sel ? (prev.includes(eff) ? prev : [...prev, eff]) : prev.filter((x) => x !== eff),
                            )
                          }}
                        >
                          <Checkbox.Content>
                            <Checkbox.Control>
                              <Checkbox.Indicator />
                            </Checkbox.Control>
                            <Label className="font-mono text-xs cursor-pointer">{eff}</Label>
                          </Checkbox.Content>
                        </Checkbox>
                      )
                    })}
                  </div>
                  <div className="flex items-center gap-2">
                    <TextField
                      className="flex-1"
                      value={customEffortInput}
                      onChange={setCustomEffortInput}
                    >
                      <Input
                        placeholder="新增自定义推理强度（如 Ultra）"
                        className="text-xs"
                        onKeyDown={(e) => {
                          if (e.key === 'Enter') {
                            e.preventDefault()
                            addCustomEffort()
                          }
                        }}
                      />
                    </TextField>
                    <Button size="sm" variant="secondary" onPress={addCustomEffort}>
                      追加
                    </Button>
                  </div>
                </div>

                <TextField value={formAchievement} onChange={setFormAchievement}>
                  <Label>贡献说明（可选）</Label>
                  <Input placeholder="简述该模型参与的工作内容" />
                </TextField>
              </Modal.Body>

              <Modal.Footer className="flex flex-wrap items-center justify-between gap-2 border-t border-separator pt-3">
                <div>
                  {editingId && models.length > 1 && (
                    confirmingDelete ? (
                      <div className="flex items-center gap-1.5 rounded-lg border border-danger/35 bg-danger-soft/60 px-2.5 py-1">
                        <span className="text-xs font-medium text-danger">确认删除此模型？</span>
                        <Button size="sm" variant="danger" className="h-6 px-2 text-xs" onPress={handleDeleteModel}>
                          确认
                        </Button>
                        <Button size="sm" variant="ghost" className="h-6 px-2 text-xs" onPress={() => setConfirmingDelete(false)}>
                          取消
                        </Button>
                      </div>
                    ) : (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="gap-1 text-danger"
                        onPress={() => setConfirmingDelete(true)}
                      >
                        <Trash2 className="size-3.5" />
                        删除模型
                      </Button>
                    )
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <Button size="sm" variant="secondary" onPress={() => setModalOpen(false)}>
                    取消
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    isDisabled={!formModelName.trim()}
                    onPress={handleSaveModal}
                  >
                    保存
                  </Button>
                </div>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>
    </Card>
  )
}
