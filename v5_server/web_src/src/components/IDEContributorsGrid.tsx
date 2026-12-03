import { useEffect, useMemo, useState } from 'react'
import {
  Button,
  Card,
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
  Binary,
  Bug,
  Cpu,
  Activity,
  Boxes,
  Box,
  Network,
  Code2,
  FileCode,
  Search,
  Workflow,
  Terminal,
  Sparkles,
  Laptop,
  FolderGit2,
  Wrench,
  Bot,
  Plus,
  Pencil,
  Trash2,
  RotateCcw,
  X,
} from 'lucide-react'
import { confirmAction } from './ConfirmDialog'
import { toast } from '../lib/toast'

export type ToolCategory = 'reverse' | 'engine' | 'agent'

export interface ToolContributorItem {
  id: string
  name: string
  category: ToolCategory
  categoryLabel: string
  role: string
  iconKey?: string
}

const STORAGE_KEY = 'ag_dev_ide_tools_v1'

const CATEGORY_META: Record<
  ToolCategory,
  {
    label: string
    defaultSubLabel: string
    tagColor: string
    iconColor: string
  }
> = {
  reverse: {
    label: '逆向与调试',
    defaultSubLabel: '逆向与调试',
    tagColor: 'text-emerald-600 dark:text-emerald-400 bg-emerald-500/10 border-emerald-500/25',
    iconColor: 'text-emerald-500',
  },
  engine: {
    label: '应用与引擎',
    defaultSubLabel: '应用与引擎',
    tagColor: 'text-sky-600 dark:text-sky-400 bg-sky-500/10 border-sky-500/25',
    iconColor: 'text-sky-500',
  },
  agent: {
    label: '智能体工作台',
    defaultSubLabel: '智能体工作台',
    tagColor: 'text-violet-600 dark:text-violet-400 bg-violet-500/10 border-violet-500/25',
    iconColor: 'text-violet-500',
  },
}

const ICON_MAP: Record<string, typeof Terminal> = {
  binary: Binary,
  bug: Bug,
  cpu: Cpu,
  activity: Activity,
  boxes: Boxes,
  box: Box,
  network: Network,
  code2: Code2,
  filecode: FileCode,
  search: Search,
  workflow: Workflow,
  terminal: Terminal,
  sparkles: Sparkles,
  laptop: Laptop,
  foldergit2: FolderGit2,
  wrench: Wrench,
  bot: Bot,
}

function resolveToolIcon(iconKey?: string, category?: ToolCategory) {
  if (iconKey && ICON_MAP[iconKey]) return ICON_MAP[iconKey]
  if (category === 'reverse') return Binary
  if (category === 'engine') return Code2
  return Bot
}

const DEFAULT_TOOLS: ToolContributorItem[] = [
  {
    id: 't-1',
    name: 'IDA 9 PRO',
    category: 'reverse',
    categoryLabel: '逆向分析',
    role: '反汇编逆向工程、静态二进制分析与函数逻辑结构还原。',
    iconKey: 'binary',
  },
  {
    id: 't-2',
    name: 'X64 DBG',
    category: 'reverse',
    categoryLabel: '动态调试',
    role: 'x64 汇编指令动态单步跟踪、内存断点拦截与寄存器状态检视。',
    iconKey: 'bug',
  },
  {
    id: 't-3',
    name: 'WinDBG',
    category: 'reverse',
    categoryLabel: '系统调试',
    role: 'Windows 内存转储分析、崩溃 Dump 探查与内核级异常捕获。',
    iconKey: 'cpu',
  },
  {
    id: 't-4',
    name: 'Windows 内存诊断工具',
    category: 'reverse',
    categoryLabel: '系统诊断',
    role: '物理内存完整性压测、排除硬件随机比特翻转与异常稳定性排查。',
    iconKey: 'activity',
  },
  {
    id: 't-5',
    name: 'AssetStudio',
    category: 'engine',
    categoryLabel: '资源解构',
    role: 'Unity 资产资源解包、Sprite 图集与 TextAsset 资源结构导出。',
    iconKey: 'boxes',
  },
  {
    id: 't-6',
    name: 'Unity Engine',
    category: 'engine',
    categoryLabel: '游戏引擎',
    role: '客户端底层运行时行为对照、渲染管线与资源生命周期检视。',
    iconKey: 'box',
  },
  {
    id: 't-7',
    name: 'WireShark',
    category: 'reverse',
    categoryLabel: '网络嗅探',
    role: '全协议数据封包实时抓取、TCP/UDP 流分析与握手特征剖析。',
    iconKey: 'network',
  },
  {
    id: 't-8',
    name: 'Visual Studio',
    category: 'engine',
    categoryLabel: '原生开发',
    role: 'WinUI 3 启动管理中枢工程构建、C# 原生编译与依赖总成。',
    iconKey: 'code2',
  },
  {
    id: 't-9',
    name: 'Visual Studio Code',
    category: 'engine',
    categoryLabel: '全栈开发',
    role: 'Web 管理控制面板、Python 服务端核心及全套运维脚本主工作台。',
    iconKey: 'filecode',
  },
  {
    id: 't-10',
    name: 'HxD HEX Editor',
    category: 'reverse',
    categoryLabel: '十六进制分析',
    role: '二进制数据十六进制检视、协议魔数比对与原始字节补丁修改。',
    iconKey: 'search',
  },
  {
    id: 't-11',
    name: 'Claude Code Switch',
    category: 'agent',
    categoryLabel: 'Agent 调度',
    role: '多智能体工作流上下文无缝调度、多模型提示词切换与流水线编排。',
    iconKey: 'workflow',
  },
  {
    id: 't-12',
    name: 'Claude Code',
    category: 'agent',
    categoryLabel: '终端智能体',
    role: 'Anthropic 官方终端智能体开发环境，长时序架构推演与代码重构。',
    iconKey: 'terminal',
  },
  {
    id: 't-13',
    name: 'Codex',
    category: 'agent',
    categoryLabel: '代码推理',
    role: '代码生成与上下文推理环境，辅助类型系统与业务逻辑实现。',
    iconKey: 'sparkles',
  },
  {
    id: 't-14',
    name: 'Zcode',
    category: 'agent',
    categoryLabel: '编码辅助',
    role: '高阶智能编码辅助工作台，工程级规范审查与结构化代码补全。',
    iconKey: 'laptop',
  },
  {
    id: 't-15',
    name: 'DeepSeek harness',
    category: 'agent',
    categoryLabel: '推理基架',
    role: 'DeepSeek 原型推导与测试基架，批量协议号验证与自动化测试。',
    iconKey: 'cpu',
  },
  {
    id: 't-16',
    name: 'Reasonix',
    category: 'agent',
    categoryLabel: '逻辑推演',
    role: '长链复杂逻辑推演与架构算法演练场，排查深层状态机时序冲突。',
    iconKey: 'workflow',
  },
  {
    id: 't-17',
    name: 'Gemini CLI',
    category: 'agent',
    categoryLabel: '终端自动化',
    role: 'Google 官方终端自动化工作流工具，自动化脚本协作与多模态分析。',
    iconKey: 'terminal',
  },
  {
    id: 't-18',
    name: 'Antigravity',
    category: 'agent',
    categoryLabel: '自主工程中枢',
    role: 'Google DeepMind 智能体结对编程平台，全自主工程实现与总线管理。',
    iconKey: 'bot',
  },
  {
    id: 't-19',
    name: 'OpenCode',
    category: 'agent',
    categoryLabel: '智能编码',
    role: '开源智能编码工作流中枢，跨文件全局检索与语义上下文增强。',
    iconKey: 'foldergit2',
  },
  {
    id: 't-20',
    name: 'CodeBuddy',
    category: 'agent',
    categoryLabel: '结对辅助',
    role: '智能结对编程辅助中枢，实时协同代码校验与架构健壮性巡检。',
    iconKey: 'wrench',
  },
]

function loadStoredTools(): ToolContributorItem[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULT_TOOLS
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed) || parsed.length === 0) return DEFAULT_TOOLS
    const valid = parsed.filter(
      (x) => x && typeof x.id === 'string' && typeof x.name === 'string' && typeof x.category === 'string',
    )
    return valid.length > 0 ? valid : DEFAULT_TOOLS
  } catch {
    return DEFAULT_TOOLS
  }
}

type FilterType = 'all' | ToolCategory

export default function IDEContributorsGrid() {
  const [tools, setTools] = useState<ToolContributorItem[]>(loadStoredTools)
  const [filter, setFilter] = useState<FilterType>('all')

  const [modalOpen, setModalOpen] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [formName, setFormName] = useState('')
  const [formCategory, setFormCategory] = useState<ToolCategory>('agent')
  const [formCategoryLabel, setFormCategoryLabel] = useState('')
  const [formRole, setFormRole] = useState('')
  const [confirmingDelete, setConfirmingDelete] = useState(false)

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(tools))
    } catch {
      // 忽略存储限制
    }
  }, [tools])

  const counts = useMemo(() => {
    return {
      reverse: tools.filter((t) => t.category === 'reverse').length,
      engine: tools.filter((t) => t.category === 'engine').length,
      agent: tools.filter((t) => t.category === 'agent').length,
    }
  }, [tools])

  const filteredTools = useMemo(() => {
    if (filter === 'all') return tools
    return tools.filter((tool) => tool.category === filter)
  }, [tools, filter])

  const openAddModal = () => {
    setEditingId(null)
    setFormName('')
    setFormCategory('agent')
    setFormCategoryLabel('')
    setFormRole('')
    setConfirmingDelete(false)
    setModalOpen(true)
  }

  const openEditModal = (tool: ToolContributorItem) => {
    setEditingId(tool.id)
    setFormName(tool.name)
    setFormCategory(tool.category)
    setFormCategoryLabel(tool.categoryLabel)
    setFormRole(tool.role)
    setConfirmingDelete(false)
    setModalOpen(true)
  }

  const handleSaveModal = () => {
    const name = formName.trim()
    const role = formRole.trim()
    if (!name) return
    const label = formCategoryLabel.trim() || CATEGORY_META[formCategory].defaultSubLabel

    if (editingId) {
      setTools((prev) =>
        prev.map((item) =>
          item.id === editingId
            ? {
                ...item,
                name,
                category: formCategory,
                categoryLabel: label,
                role: role || '参与工程开发与环境构建。',
              }
            : item,
        ),
      )
      toast.success(`已更新工具「${name}」信息`)
    } else {
      const created: ToolContributorItem = {
        id: `t-custom-${Date.now()}`,
        name,
        category: formCategory,
        categoryLabel: label,
        role: role || '参与工程开发与环境构建。',
      }
      setTools((prev) => [...prev, created])
      toast.success(`已添加工具「${name}」`)
    }
    setModalOpen(false)
  }

  const handleDelete = () => {
    if (!editingId || tools.length <= 1) return
    const removedName = formName.trim() || '该工具'
    setTools((prev) => prev.filter((item) => item.id !== editingId))
    setConfirmingDelete(false)
    setModalOpen(false)
    toast.success(`已删除工具「${removedName}」`)
  }

  const handleResetDefaults = async () => {
    const confirmed = await confirmAction({
      title: '重置工具链名录确认',
      message: '确定要将参与构建的 IDE 与工具链清单恢复为默认清单吗？',
      detail: '所有自定义新增、修改和删除的工具条目都会被重置。',
      confirmText: '确认恢复默认',
      tone: 'warning',
    })
    if (!confirmed) return
    localStorage.removeItem(STORAGE_KEY)
    setTools(DEFAULT_TOOLS)
    setFilter('all')
    toast.info('已恢复默认工具链名录')
  }

  return (
    <Card className="p-6 border border-separator/60 bg-surface shadow-sm space-y-5">
      {/* 顶部标题栏与操作按钮 */}
      <div className="flex flex-col gap-4 border-b border-separator pb-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <Wrench className="size-5 text-accent" />
            <h3 className="text-base font-bold text-foreground tracking-tight">
              参与构建的 IDE 与工程工具链 (IDEs & Engineering Toolchains)
            </h3>
            <Chip size="sm" variant="soft" color="accent">
              <Chip.Label className="font-mono text-xs">{tools.length} Tools</Chip.Label>
            </Chip>
          </div>
          <p className="text-xs text-muted mt-1 leading-relaxed">
            从底层协议逆向、汇编断点调试、引擎解包、WinUI 构建到多智能体结对开发的核心工具集（支持自定义增删改）。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          <Button size="sm" variant="primary" className="h-8 gap-1.5 text-xs" onPress={openAddModal}>
            <Plus className="size-3.5" />
            添加工具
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

      {/* HeroUI 分段胶囊筛选器 */}
      <div className="flex flex-wrap items-center gap-1.5">
        <Button
          size="sm"
          variant={filter === 'all' ? 'secondary' : 'ghost'}
          className="h-7 px-2.5 text-xs"
          onPress={() => setFilter('all')}
        >
          全部 ({tools.length})
        </Button>
        <Button
          size="sm"
          variant={filter === 'reverse' ? 'secondary' : 'ghost'}
          className="h-7 px-2.5 text-xs"
          onPress={() => setFilter('reverse')}
        >
          逆向与调试 ({counts.reverse})
        </Button>
        <Button
          size="sm"
          variant={filter === 'engine' ? 'secondary' : 'ghost'}
          className="h-7 px-2.5 text-xs"
          onPress={() => setFilter('engine')}
        >
          应用与引擎 ({counts.engine})
        </Button>
        <Button
          size="sm"
          variant={filter === 'agent' ? 'secondary' : 'ghost'}
          className="h-7 px-2.5 text-xs"
          onPress={() => setFilter('agent')}
        >
          智能体工作台 ({counts.agent})
        </Button>
      </div>

      {/* 干净的工具卡片网格（无冗余脚标） */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {filteredTools.map((tool) => {
          const IconComponent = resolveToolIcon(tool.iconKey, tool.category)
          const meta = CATEGORY_META[tool.category] || CATEGORY_META.agent

          return (
            <div
              key={tool.id}
              className="group relative flex flex-col gap-2.5 rounded-2xl border border-separator/60 bg-surface-secondary/25 p-4 transition-all duration-200 hover:border-accent/45 hover:bg-surface-secondary/60 hover:shadow-xs"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="flex items-center gap-2.5 min-w-0">
                  <div className="size-9 shrink-0 rounded-xl flex items-center justify-center bg-surface border border-separator/60 shadow-xs transition-transform group-hover:scale-105">
                    <IconComponent className={cn('size-4', meta.iconColor)} />
                  </div>
                  <div className="min-w-0">
                    <div className="truncate text-sm font-semibold text-foreground group-hover:text-accent transition-colors">
                      {tool.name}
                    </div>
                    <span
                      className={cn(
                        'mt-1 inline-block rounded-md border px-1.5 py-0.5 text-[10px] font-medium leading-none',
                        meta.tagColor,
                      )}
                    >
                      {tool.categoryLabel}
                    </span>
                  </div>
                </div>

                <Button
                  size="sm"
                  variant="ghost"
                  isIconOnly
                  aria-label="编辑工具"
                  className="size-7 min-w-7 opacity-70 group-hover:opacity-100 shrink-0"
                  onPress={() => openEditModal(tool)}
                >
                  <Pencil className="size-3.5" />
                </Button>
              </div>

              <p className="text-xs text-muted leading-relaxed line-clamp-2">{tool.role}</p>
            </div>
          )
        })}
      </div>

      {/* 添加 / 编辑工具弹窗 */}
      <Modal.Root isOpen={modalOpen} onOpenChange={setModalOpen}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-md pointer-events-none">
            <Modal.Dialog className="w-full pointer-events-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl space-y-4">
              <Modal.Header className="flex items-center justify-between border-b border-separator pb-3">
                <Modal.Heading className="text-base font-semibold">
                  {editingId ? '编辑工程工具' : '添加工程工具'}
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
                <TextField value={formName} onChange={setFormName}>
                  <Label>名字</Label>
                  <Input placeholder="例如：Cursor / Wireshark / Fiddler" />
                </TextField>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <Select
                    selectedKey={formCategory}
                    onSelectionChange={(key) => {
                      if (key !== null) setFormCategory(String(key) as ToolCategory)
                    }}
                  >
                    <Label>类型</Label>
                    <Select.Trigger>
                      <Select.Value />
                      <Select.Indicator />
                    </Select.Trigger>
                    <Select.Popover>
                      <ListBox>
                        <ListBox.Item id="reverse">逆向与调试</ListBox.Item>
                        <ListBox.Item id="engine">应用与引擎</ListBox.Item>
                        <ListBox.Item id="agent">智能体工作台</ListBox.Item>
                      </ListBox>
                    </Select.Popover>
                  </Select>

                  <TextField value={formCategoryLabel} onChange={setFormCategoryLabel}>
                    <Label>细分子标签（可选）</Label>
                    <Input placeholder={CATEGORY_META[formCategory].defaultSubLabel} />
                  </TextField>
                </div>

                <TextField value={formRole} onChange={setFormRole}>
                  <Label>功能</Label>
                  <Input placeholder="简述该工具在开发或逆向中的作用" />
                </TextField>
              </Modal.Body>

              <Modal.Footer className="flex flex-wrap items-center justify-between gap-2 border-t border-separator pt-3">
                <div>
                  {editingId && tools.length > 1 && (
                    confirmingDelete ? (
                      <div className="flex items-center gap-1.5 rounded-lg border border-danger/35 bg-danger-soft/60 px-2.5 py-1">
                        <span className="text-xs font-medium text-danger">确认删除此工具？</span>
                        <Button size="sm" variant="danger" className="h-6 px-2 text-xs" onPress={handleDelete}>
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
                        删除工具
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
                    isDisabled={!formName.trim()}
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
