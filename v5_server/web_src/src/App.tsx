import { useState, useEffect, useMemo, useRef, type ComponentType } from 'react'
import type { LucideIcon } from 'lucide-react'
import {
  Award,
  Bot,
  Boxes,
  Database,
  Hexagon,
  Info,
  LayoutDashboard,
  Lock,
  ShieldCheck,
  Mail,
  Monitor,
  Moon,
  Play,
  Radio,
  RefreshCw,
  Settings,
  ShoppingBag,
  Sliders,
  Sparkles,
  Square,
  Sun,
  Swords,
  Terminal,
  Trophy,
  Users,
  Wrench,
} from 'lucide-react'
import { Avatar, Button, Card, Chip, Input, Label, ListBox, SearchField, Select, Separator, Tabs, TextField } from '@heroui/react'
import { IconBadge, StatusDot } from './components/kit'
import { ThemeProvider, useTheme } from './lib/theme'
import { SkinProvider, useSkin } from './lib/skin'
import { SkinBackdrop } from './components/SkinBackdrop'
import { DesktopHostProvider, useDesktopHost } from './lib/desktopHost'
import AccountsPanel from './panels/Accounts'
import AgreementPanel from './panels/Agreement'
import AIChatPanel from './panels/AIChat'
import BattlePassPanel from './panels/BattlePass'
import GachaPanel from './panels/Gacha'
import HeroesPanel from './panels/Heroes'
import HostTerminalPanel from './panels/HostTerminal'
import InventoryPanel from './panels/Inventory'
import LoginCapturePanel from './panels/LoginCapture'
import MailPanel from './panels/Mail'
import OverviewPanel from './panels/Overview'
import SettingsPanel from './panels/Settings'
import ShopPanel from './panels/Shop'
import SavesPanel from './panels/Saves'
import ResourcesPanel from './panels/Resources'
import LaunchSettings from './panels/LaunchSettings'
import { ErrorBoundary } from './components/ErrorBoundary'
import AdminLockScreen from './components/AdminLockScreen'
import { ConfirmDialogHost } from './components/ConfirmDialog'
import { ToastViewport } from './lib/toast'

import { ServerProvider, useServer } from './lib/serverContext'
import { fetchAIChatActivity, getStoredApiBase, setStoredApiBase } from './lib/api'

type NavItem = {
  id: string
  label: string
  icon: LucideIcon
  Panel: ComponentType
  /** 该项是新分组的起点，渲染一条分隔线 */
  groupStart?: boolean
  badge?: string
  /** 仅桌面宿主模式显示 */
  desktopOnly?: boolean
  /** 服务离线时仍可独立操作 */
  worksOffline?: boolean
}

const NAV: NavItem[] = [
  { id: 'overview', label: '状态总览', icon: LayoutDashboard, Panel: OverviewPanel, worksOffline: true },
  { id: 'terminal', label: '运行日志', icon: Terminal, Panel: HostTerminalPanel, desktopOnly: true, worksOffline: true },
  { id: 'resources', label: '资源分发', icon: Boxes, Panel: ResourcesPanel },
  { id: 'launch', label: '启动配置', icon: Settings, Panel: LaunchSettings },
  { id: 'accounts', label: '账号数据', icon: Users, Panel: AccountsPanel },
  { id: 'saves', label: '存档管理', icon: Database, Panel: SavesPanel },
  { id: 'capture', label: '官服转档', icon: Radio, Panel: LoginCapturePanel, desktopOnly: true, worksOffline: true },
  { id: 'heroes', label: '角色状态', icon: Swords, Panel: HeroesPanel },
  { id: 'inventory', label: '资源背包', icon: Boxes, Panel: InventoryPanel },
  { id: 'mail', label: '邮件系统', icon: Mail, Panel: MailPanel },
  { id: 'gacha', label: '卡池管理', icon: Sliders, Panel: GachaPanel },
  { id: 'shop', label: '商店系统', icon: ShoppingBag, Panel: ShopPanel },
  { id: 'battlepass', label: '战令信息', icon: Award, Panel: BattlePassPanel },
  { id: 'aichat', label: 'AI修正者聊天', icon: Bot, Panel: AIChatPanel },
  { id: 'settings', label: '设置', icon: Settings, Panel: SettingsPanel, groupStart: true, worksOffline: true },
  { id: 'agreement', label: '关于', icon: Info, Panel: AgreementPanel, worksOffline: true },
]

function readMailDraftCount(): number {
  if (typeof window === 'undefined') return 0
  try {
    const raw = window.localStorage.getItem('gm_mail_draft_attachments')
    if (!raw) return 0
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? parsed.length : 0
  } catch {
    return 0
  }
}

interface TopBarProps {
  onSelectTab?: (key: string) => void
}

function TopBar({ onSelectTab }: TopBarProps) {
  const { mode, resolved, setMode } = useTheme()
  const { isDesktopHost, hostState, startServer, stopServer } = useDesktopHost()
  const [quickBusy, setQuickBusy] = useState(false)
  const {
    activeUid,
    setActiveUid,
    resVersionInfo,
    resVersionLoading,
    switchVersion,
    consoleName,
    operatorName,
    saves, selectedSave, selectSave, saveCatalogLoading, saveCatalogError,
    authEnabled, logoutAdmin,
  } = useServer()
  const [searchQuery, setSearchQuery] = useState('')
  const [isSearchOpen, setIsSearchOpen] = useState(false)
  const searchContainerRef = useRef<HTMLDivElement>(null)

  // 全局搜索索引库
  const searchIndex = useMemo(() => {
    return [
      {
        id: 'overview',
        title: '状态总览',
        desc: '服务运行状态、网络链路、在线人数、系统指标与控制台实时输出流',
        category: '导航',
        tabId: 'overview',
        keywords: ['总览', '状态', '概览', '链路', '端口', '日志', '指标', '签到', 'overview'],
        icon: LayoutDashboard,
      },
      ...(isDesktopHost
        ? [
            {
              id: 'terminal',
              title: '运行日志',
              desc: '桌面宿主捕获的 Python stdout/stderr 实时控制台终端流',
              category: '桌面宿主',
              tabId: 'terminal',
              keywords: ['运行日志', '终端', 'stdout', 'stderr', '报错', 'logs', 'terminal'],
              icon: Terminal,
            },
          ]
        : []),
      {
        id: 'resources', title: '资源分发', desc: 'PC、Android、iPhone清单分发、安装包兼容副本与资源更新',
        category: '导航', tabId: 'resources', keywords: ['资源分发', 'iOS', 'iPhone', '清单', '307', '308', '331', '版本', '更新'], icon: Boxes,
      },
      {
        id: 'launch', title: '启动配置', desc: '管理监听端口、启动存档、CDN 和内核重启',
        category: '导航', tabId: 'launch', keywords: ['启动参数', '端口', 'DNS', 'CDN', '重启', '日志'], icon: Settings,
      },
      {
        id: 'accounts',
        title: '账号数据',
        desc: '账号档案、等级体力、修改昵称与签名、更换头像、贴纸画卷、快捷拓展坞',
        category: '导航',
        tabId: 'accounts',
        keywords: ['账号', '用户', '头像', '昵称', '签名', '体力', '贴纸', '画卷', 'admin', 'account'],
        icon: Users,
      },
      {
        id: 'heroes',
        title: '角色状态',
        desc: '全修正者图鉴、品阶神格、专属钥从同调、心链羁绊誓约',
        category: '导航',
        tabId: 'heroes',
        keywords: ['角色', '修正者', '神格', '钥从', '专属', '誓约', '心链', 'hero', 'heroes'],
        icon: Swords,
      },
      {
        id: 'inventory',
        title: '资源背包',
        desc: '资产全图鉴监控、货币素材、刻印分类、快捷添加至邮件草稿箱',
        category: '导航',
        tabId: 'inventory',
        keywords: ['背包', '道具', '资源', '刻印', '素材', '移转之辉', '草稿', 'inventory', 'item'],
        icon: Boxes,
      },
      {
        id: 'mail',
        title: '邮件系统',
        desc: 'GM 邮件拟制、物品附件多选投递、正文参数校验、投递历史审计',
        category: '导航',
        tabId: 'mail',
        keywords: ['邮件', '发邮件', '附件', 'GM', '投递', '审计', 'mail'],
        icon: Mail,
      },
      {
        id: 'gacha',
        title: '卡池管理',
        desc: '90抽必中、70抽扩充、自选钥从、大保底防歪锁定、保底抽数微调与预设方案',
        category: '导航',
        tabId: 'gacha',
        keywords: ['卡池', '抽卡', '探测', '保底', '防歪', '70抽', '90抽', '自选', 'gacha', 'draw'],
        icon: Sliders,
      },
      {
        id: 'shop',
        title: '商店系统',
        desc: '115 个官方交易区货架检视、每日/每周/每月周期商品配额重置与限购管控',
        category: '导航',
        tabId: 'shop',
        keywords: ['商店', '商城', '货架', '采购', '重置商品', '限购', '直购', 'shop', 'goods'],
        icon: ShoppingBag,
      },
      {
        id: 'battlepass',
        title: '战令信息',
        desc: '检视与重设大月卡战令档位、月卡权益、首充双倍、新手福利与累充记录',
        category: '导航',
        tabId: 'battlepass',
        keywords: ['战令', '大月卡', '首充', '充值', '双倍', '累充', '新手福利', '月卡', 'recharge', 'battlepass'],
        icon: Award,
      },
      {
        id: 'aichat',
        title: 'AI修正者聊天',
        desc: 'AI 修正者智能体对话、原装人设调谐、多模型装配、节日与生日邮件自动派发',
        category: '导航',
        tabId: 'aichat',
        keywords: ['ai', '聊天', '对话', '人设', '问候', '修正者聊天', '大模型', 'aichat', 'chat'],
        icon: Bot,
      },
      {
        id: 'settings',
        title: '设置',
        desc: '宿主环境、界面皮肤与本地壁纸工作室、白昼/暗夜模式、基础偏好与选择性数据库备份',
        category: '导航',
        tabId: 'settings',
        keywords: ['设置', '皮肤', '主题', '壁纸', '毛玻璃', '圆角', '强调色', '宿主', '环境', '证书', 'hosts', '配置', '备份', 'settings', 'skin', 'theme'],
        icon: Settings,
      },
      {
        id: 'agreement',
        title: '关于',
        desc: '故障排障 FAQ、权限原理、数据隐私、个人声明、关于组件与模型/IDE 功勋册',
        category: '导航',
        tabId: 'agreement',
        keywords: ['关于', '客服', '权限', '协议', '隐私', '安全', 'faq', '排障', '功勋册', 'agreement', 'about'],
        icon: Info,
      },
      {
        id: 'action-battlepass',
        title: '战令与充值状态管理',
        desc: '检视与重设大月卡战令档位、首充双倍、新手福利与累充记录',
        category: '快捷操作',
        tabId: 'battlepass',
        keywords: ['战令', '大月卡', '首充', '充值', '双倍', '累充', '新手福利', 'recharge', 'battlepass'],
        icon: Sparkles,
      },
      {
        id: 'action-hot-reload',
        title: '服务配置热重载',
        desc: '免重启即时热更公告配置、卡池调度方案与商店周期商品配置',
        category: '快捷操作',
        tabId: 'settings',
        keywords: ['热更', '热重载', '重载配置', 'reload', 'hot_reload'],
        icon: RefreshCw,
      },
      {
        id: 'action-backup',
        title: '选择性数据库备份',
        desc: '勾选需要备份的数据库并选定目标目录（自动创建 backup 子文件夹）',
        category: '快捷操作',
        tabId: 'settings',
        keywords: ['备份', '数据库备份', 'backup', 'db', '快照'],
        icon: Database,
      },
      {
        id: 'action-hall-of-fame',
        title: '项目构建功勋册',
        desc: '检视参与项目研发的 25 款顶尖大模型出力指数与实战任务记录',
        category: '功勋谱',
        tabId: 'agreement',
        keywords: ['功勋册', '模型榜', '大模型', '排名', 'Gemini', 'DeepSeek', 'Claude', 'hall of fame'],
        icon: Trophy,
      },
      {
        id: 'action-ide-tools',
        title: '参与构建的 IDE 与工程工具链',
        desc: '检视 IDA Pro、WinDBG、AssetStudio、Unity 及 20 款工程工具环境',
        category: '功勋谱',
        tabId: 'agreement',
        keywords: ['ide', '工具', 'ida', 'windbg', 'x64dbg', 'assetstudio', 'antigravity', 'vscode'],
        icon: Wrench,
      },
    ]
  }, [isDesktopHost])

  // 动态搜索过滤逻辑
  const searchResults = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    if (!q) return []

    // 1. 如果是纯数字，插入优先项：切换目标受控 UID
    const dynamicItems = []
    if (/^\d{3,8}$/.test(q)) {
      const targetUid = parseInt(q, 10)
      dynamicItems.push({
        id: `uid-${targetUid}`,
        title: `切换受控目标 UID 至 ${targetUid}`,
        desc: `将控制面板当前操作人环境切换为玩家 UID: ${targetUid}`,
        category: '账号操作',
        action: () => {
          if (setActiveUid) setActiveUid(targetUid)
          if (onSelectTab) onSelectTab('accounts')
        },
        icon: Users,
      })
    }

    // 2. 匹配索引库
    const matched = searchIndex.filter((item) => {
      return (
        item.title.toLowerCase().includes(q) ||
        item.desc.toLowerCase().includes(q) ||
        item.keywords.some((k) => k.toLowerCase().includes(q))
      )
    })

    return [...dynamicItems, ...matched]
  }, [searchQuery, searchIndex, setActiveUid, onSelectTab])

  // 点击外侧自动关闭搜索下拉框
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (searchContainerRef.current && !searchContainerRef.current.contains(e.target as Node)) {
        setIsSearchOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  const handleSelectResult = (item: (typeof searchResults)[0]) => {
    if ('action' in item && typeof item.action === 'function') {
      item.action()
    } else if ('tabId' in item && item.tabId && onSelectTab) {
      onSelectTab(item.tabId)
    }
    setSearchQuery('')
    setIsSearchOpen(false)
  }

  return (
    <header className="sticky top-0 z-40 border-b border-separator bg-surface/82 backdrop-blur-xl transition-colors">
      <div className="mx-auto flex h-14 w-full max-w-[1600px] items-center gap-2 px-3 sm:gap-3 sm:px-6 overflow-hidden">
        <div className="flex min-w-0 shrink-0 items-center gap-2 sm:gap-2.5">
          <span className="grid size-8 shrink-0 place-items-center rounded-2xl bg-foreground text-background">
            <Hexagon className="size-4" strokeWidth={2.5} />
          </span>
          <span className="hidden max-w-36 truncate text-sm font-semibold tracking-tight sm:inline">{consoleName}</span>
        </div>

        <Chip size="sm" variant="soft" color="accent" className="hidden md:inline-flex shrink-0">
          <Chip.Label>当前 UID: {activeUid}</Chip.Label>
        </Chip>

        <Select aria-label="当前管理存档" className="min-w-0 flex-1 max-w-[190px] sm:max-w-none sm:flex-none sm:w-56 md:w-64 xl:w-80" selectedKey={selectedSave || null}
          isDisabled={saveCatalogLoading || saves.length === 0}
          placeholder={saveCatalogLoading ? '读取存档…' : saveCatalogError ? '存档加载失败' : '暂无存档'}
          onSelectionChange={key => { if (key !== null) selectSave(String(key)) }}>
          <Select.Trigger className="h-8 text-xs"><Select.Value className="truncate" /><Select.Indicator /></Select.Trigger>
          <Select.Popover className="min-w-80 max-w-[min(90vw,36rem)]"><ListBox>{saves.map(save => <ListBox.Item key={save.filename} id={save.filename}
            textValue={`${save.name} · Lv.${save.level} · ${save.nick}`}>
              <div className="min-w-0"><div className="whitespace-normal break-words">{save.name}</div>
                <div className="text-xs text-muted">Lv.{save.level} · {save.nick} · UID {save.uid}</div></div>
            </ListBox.Item>)}</ListBox></Select.Popover>
        </Select>

        <Chip
          size="sm"
          variant="soft"
          color={resVersionInfo?.current_version !== '229' ? 'accent' : 'default'}
          className="hidden lg:inline-flex shrink-0 cursor-pointer select-none transition-all hover:opacity-85"
          title={`缺少渠道信息时的默认业务版本；游戏连接按渠道原生BASE独立判定 (Build ${resVersionInfo?.current_version || '229'})`}
          onClick={() => {
            const list = resVersionInfo?.supported_versions || ['229', '311', '321']
            const idx = list.indexOf(resVersionInfo?.current_version || '229')
            const next = list[(idx + 1) % list.length]
            switchVersion(next)
          }}
        >
          <Chip.Label>
            默认业务: Build {resVersionInfo?.current_version || '229'}
            {resVersionLoading ? ' 切换中...' : ''}
          </Chip.Label>
        </Chip>

        <div className="ms-auto flex shrink-0 items-center gap-1 sm:gap-2">
          {/* 全局搜索功能中枢 (已接通跨面板快速导航与指令检索) */}
          <div ref={searchContainerRef} className="relative hidden w-[260px] xl:block">
            <SearchField
              aria-label="全局搜索"
              fullWidth
              value={searchQuery}
              onChange={(val) => {
                setSearchQuery(val)
                setIsSearchOpen(Boolean(val.trim()))
              }}
            >
              <SearchField.Group>
                <SearchField.SearchIcon />
                <SearchField.Input
                  placeholder="搜索面板 / 战令 / UID..."
                  onFocus={() => {
                    if (searchQuery.trim()) setIsSearchOpen(true)
                  }}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && searchResults.length > 0) {
                      handleSelectResult(searchResults[0])
                    } else if (e.key === 'Escape') {
                      setIsSearchOpen(false)
                    }
                  }}
                />
                <SearchField.ClearButton onPress={() => setSearchQuery('')} />
              </SearchField.Group>
            </SearchField>

            {/* 搜索结果下拉面板 */}
            {isSearchOpen && searchResults.length > 0 && (
              <div className="absolute top-full left-0 right-0 mt-1.5 z-50 rounded-xl border border-separator/80 bg-surface shadow-xl p-1.5 space-y-1 max-h-[360px] overflow-y-auto cp-scroll">
                <div className="px-2 py-1 text-[10px] font-semibold text-muted tracking-wider uppercase flex items-center justify-between">
                  <span>匹配到 {searchResults.length} 项结果</span>
                  <span className="font-mono text-[9px]">按 Enter 直达首项</span>
                </div>
                {searchResults.map((item) => {
                  const IconComp = item.icon
                  return (
                    <div
                      key={item.id}
                      onClick={() => handleSelectResult(item)}
                      className="group flex items-start gap-2.5 p-2 rounded-lg hover:bg-surface-secondary cursor-pointer transition-colors"
                    >
                      <div className="size-7 rounded-md bg-surface-secondary group-hover:bg-accent/15 flex items-center justify-center shrink-0 border border-separator/50 group-hover:border-accent/30 transition-colors">
                        <IconComp className="size-3.5 text-muted group-hover:text-accent transition-colors" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-1.5">
                          <span className="text-xs font-semibold text-foreground group-hover:text-accent transition-colors truncate">
                            {item.title}
                          </span>
                          <span className="text-[10px] px-1.5 py-0.2 rounded bg-surface-secondary border border-separator/40 text-muted shrink-0 font-medium">
                            {item.category}
                          </span>
                        </div>
                        <p className="text-[11px] text-muted line-clamp-1 mt-0.5 leading-tight">
                          {item.desc}
                        </p>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>

          {/* 桌面宿主快捷启停按钮 */}
          {isDesktopHost && hostState && (
            <Button
              size="sm"
              variant={hostState.serverRunning ? 'secondary' : 'primary'}
              className="h-8 gap-1.5 text-xs font-medium"
              isDisabled={quickBusy || hostState.serverStarting}
              onPress={async () => {
                setQuickBusy(true)
                try {
                  if (hostState.serverRunning) await stopServer()
                  else await startServer()
                } finally {
                  setQuickBusy(false)
                }
              }}
            >
              <StatusDot
                tone={hostState.serverRunning ? 'success' : hostState.serverStarting ? 'accent' : 'default'}
                pulse={hostState.serverRunning || hostState.serverStarting}
              />
              {hostState.serverRunning ? (
                <>
                  <Square className="size-3 fill-current text-danger" />
                  <span className="hidden sm:inline">停止服务</span>
                </>
              ) : (
                <>
                  <Play className="size-3 fill-current" />
                  <span className="hidden sm:inline">
                    {hostState.serverStarting || quickBusy ? '启动中…' : '启动服务'}
                  </span>
                </>
              )}
            </Button>
          )}

          {/* 白天 / 暗夜 / 跟随系统 三态主题切换 */}
          <div
            title={
              mode === 'system'
                ? `外观：跟随系统（当前${resolved === 'dark' ? '暗夜' : '白昼'}）· 点击切换`
                : mode === 'light'
                  ? '外观：白昼浅色 · 点击切换'
                  : '外观：暗夜深色 · 点击切换'
            }
          >
            <Button
              aria-label={
                mode === 'system'
                  ? `外观：跟随系统（当前${resolved === 'dark' ? '暗夜' : '白昼'}），点击切为白昼`
                  : mode === 'light'
                    ? '外观：白昼浅色，点击切为暗夜深色'
                    : '外观：暗夜深色，点击切为跟随系统'
              }
              isIconOnly
              size="sm"
              variant="ghost"
              onPress={() => setMode(mode === 'system' ? 'light' : mode === 'light' ? 'dark' : 'system')}
            >
              {mode === 'system' ? (
                <Monitor className="size-4 text-accent" />
              ) : mode === 'dark' ? (
                <Moon className="size-4" />
              ) : (
                <Sun className="size-4" />
              )}
            </Button>
          </div>

          {/* 会话安全锁定 / 退出登录 */}
          {authEnabled && (
            <div title="锁定控制台 (退出当前管理会话)">
              <Button
                aria-label="锁定控制台"
                isIconOnly
                size="sm"
                variant="ghost"
                onPress={() => void logoutAdmin()}
              >
                <Lock className="size-4 text-muted hover:text-foreground transition-colors" />
              </Button>
            </div>
          )}

          <Separator orientation="vertical" className="mx-1 h-5" />

          {/* 管理员头像展示区（免点击省事设计，受系统设置操作员标识控制） */}
          <div className="flex items-center gap-2.5 select-none" title={`操作人：${operatorName}`}>
            <Avatar size="sm" color="accent">
              <Avatar.Fallback>{operatorName ? operatorName.slice(0, 1).toUpperCase() : '管'}</Avatar.Fallback>
            </Avatar>
            <div className="hidden leading-tight sm:block">
              <div className="text-[13px] font-medium">{operatorName === 'admin' ? '系统管理员' : operatorName}</div>
              <div className="font-mono text-[11px] text-muted">{operatorName}</div>
            </div>
          </div>
        </div>
      </div>
    </header>
  )
}

function Sidebar() {
  const { isOnline, status, managedSave, resVersionInfo, saveCatalogLoading, activeUid, selectedSave } = useServer()
  const { isDesktopHost, hostState } = useDesktopHost()
  const [mailDraftCount, setMailDraftCount] = useState(readMailDraftCount)
  const [aiProactiveUnread, setAiProactiveUnread] = useState(0)

  useEffect(() => {
    const refresh = () => setMailDraftCount(readMailDraftCount())
    window.addEventListener('mail-draft-updated', refresh)
    window.addEventListener('mail-badge-updated', refresh)
    window.addEventListener('storage', refresh)
    window.addEventListener('focus', refresh)
    return () => {
      window.removeEventListener('mail-draft-updated', refresh)
      window.removeEventListener('mail-badge-updated', refresh)
      window.removeEventListener('storage', refresh)
      window.removeEventListener('focus', refresh)
    }
  }, [])

  useEffect(() => {
    setAiProactiveUnread(0)
    if (!isOnline || (isDesktopHost && !hostState?.serverRunning) || !activeUid) {
      return
    }
    let cancelled = false
    const reqUid = activeUid
    const reqSave = selectedSave

    const refreshActivity = async () => {
      try {
        const res = await fetchAIChatActivity(reqUid)
        if (cancelled) return
        if (res.code === 0 && res.data && typeof res.data.proactive_unread === 'number') {
          setAiProactiveUnread(Math.max(0, res.data.proactive_unread))
        }
      } catch {
        // 离线或尚未切换内核时不干扰全局导航
      }
    }

    const onActivityUpdated = (e: Event) => {
      const detail = (e as CustomEvent<{ proactive_unread?: number; uid?: number; save?: string }>).detail
      if (detail && typeof detail.proactive_unread === 'number') {
        if ((detail.uid === undefined || detail.uid === reqUid) && (detail.save === undefined || detail.save === reqSave)) {
          setAiProactiveUnread(Math.max(0, detail.proactive_unread))
          return
        }
      }
      void refreshActivity()
    }

    void refreshActivity()
    const timer = window.setInterval(() => {
      void refreshActivity()
    }, 10000)
    const onFocus = () => void refreshActivity()
    window.addEventListener('aichat-activity-updated', onActivityUpdated)
    window.addEventListener('focus', onFocus)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      window.removeEventListener('aichat-activity-updated', onActivityUpdated)
      window.removeEventListener('focus', onFocus)
    }
  }, [isOnline, isDesktopHost, hostState?.serverRunning, activeUid, selectedSave])

  const visibleNav = useMemo(
    () => NAV.filter((item) => !item.desktopOnly || isDesktopHost),
    [isDesktopHost],
  )
  const daemonRunning = isDesktopHost ? Boolean(hostState?.serverRunning) : isOnline
  const workspaceName = managedSave?.name || (saveCatalogLoading ? '读取存档…' : daemonRunning ? '尚未选择存档' : '本地桌面宿主')

  return (
    <aside className="sticky top-[4.5rem] flex w-[60px] shrink-0 flex-col gap-3 md:w-[232px]">
      <div data-skin-surface="true" className="flex items-center gap-2.5 rounded-2xl bg-surface p-2.5 shadow-surface md:p-3">
        <IconBadge icon={Hexagon} tone={daemonRunning ? 'accent' : 'default'} size="sm" />
        <div className="hidden min-w-0 flex-1 md:block">
          <div className="truncate text-[13px] font-semibold" title={workspaceName}>
            {workspaceName}
          </div>
          <div className="truncate font-mono text-[11px] text-muted">
            {resVersionInfo?.current_version
              ? `Build ${resVersionInfo.current_version} · 存档工作区`
              : hostState?.config.clientBuild
                ? `Build ${hostState.config.clientBuild} · 客户端已识别`
                : '存档工作区'}
          </div>
        </div>
      </div>

      <Tabs.ListContainer className="w-full">
        <Tabs.List aria-label="控制面板导航" className="w-full gap-0.5 p-1.5">
          {visibleNav.map((item) => {
            const dynamicBadge =
              item.id === 'capture' && hostState?.capture?.running
                ? '采集中'
                : item.id === 'mail' && mailDraftCount > 0
                  ? String(mailDraftCount)
                  : item.id === 'aichat' && aiProactiveUnread > 0
                    ? String(aiProactiveUnread)
                    : item.badge
            return (
              <Tabs.Tab
                key={item.id}
                id={item.id}
                className="h-9 w-full min-w-0 justify-center gap-2.5 px-2 text-start md:justify-start md:px-3"
              >
                {item.groupStart && <Tabs.Separator />}
                <Tabs.Indicator />
                <item.icon className="size-4 shrink-0" strokeWidth={2} />
                <span className="hidden min-w-0 flex-1 truncate md:block">{item.label}</span>
                {dynamicBadge && (
                  <span
                    data-testid={item.id === 'aichat' ? 'nav-aichat-badge' : undefined}
                    className="hidden shrink-0 rounded-full bg-danger px-1.5 py-px text-[10px] leading-4 font-medium tabular-nums text-danger-foreground md:block"
                  >
                    {dynamicBadge}
                  </span>
                )}
              </Tabs.Tab>
            )
          })}
        </Tabs.List>
      </Tabs.ListContainer>

      <div data-skin-surface="true" className="hidden rounded-2xl bg-surface p-3.5 shadow-surface md:block">
        <div className="flex items-center gap-2">
          <StatusDot tone={daemonRunning ? 'success' : 'warning'} pulse={daemonRunning} />
          <span className="text-xs font-medium">
            {daemonRunning ? (isOnline ? '服务运行中' : '进程启动中…') : isDesktopHost ? '守护进程待命' : '未连接服务'}
          </span>
        </div>
        <dl className="mt-2.5 space-y-1.5">
          <div className="flex items-center justify-between gap-2">
            <dt className="text-xs text-muted">版本</dt>
            <dd className="font-mono text-xs tabular-nums">{isOnline ? (status?.version ?? '未登记') : '—'}</dd>
          </div>
          <div className="flex items-center justify-between gap-2">
            <dt className="text-xs text-muted">在线玩家</dt>
            <dd className="text-xs tabular-nums">{isOnline ? (status?.online_users ?? '—') : 0}</dd>
          </div>
          <div className="flex items-center justify-between gap-2">
            <dt className="text-xs text-muted">运行时长</dt>
            <dd className="text-xs tabular-nums">
              {isOnline
                ? status?.uptime_formatted ||
                  (status?.uptime?.local_seconds !== undefined
                    ? `${Math.floor(status.uptime.local_seconds / 3600)}h ${Math.floor((status.uptime.local_seconds % 3600) / 60)}m`
                    : '0h 0m')
                : '—'}
            </dd>
          </div>
        </dl>
      </div>
    </aside>
  )
}

function Console() {
  const { skin, wallpaperUrl } = useSkin()
  const { isDesktopHost, hostState, startServer } = useDesktopHost()
  const hasVisibleBackdrop =
    skin.backdropType !== 'none' && (skin.backdropType !== 'wallpaper' || Boolean(wallpaperUrl))
  const {
    selectedSave,
    saves,
    saveCatalogLoading,
    saveCatalogError,
    saveCatalogLoaded,
    refreshSaves,
    authEnabled,
    isAuthenticated,
    authLoading,
  } = useServer()

  const [startingFromStandby, setStartingFromStandby] = useState(false)

  const [connectionBase, setConnectionBase] = useState(getStoredApiBase)
  const isStandaloneAgreement =
    typeof window !== 'undefined' &&
    window.location.pathname.toLowerCase().includes('agreement.html')

  // 面板 id 同步到 URL hash，便于把某个页签的链接直接发给别人
  const [tab, setTab] = useState(() => {
    const raw = window.location.hash.replace('#', '')
    const id = raw.split('?')[0].split('&')[0]
    return NAV.some((item) => item.id === id) ? id : 'overview'
  })

  const selectTab = (key: string) => {
    setTab(key)
    window.history.replaceState(null, '', `#${key}`)
  }

  useEffect(() => {
    const onHashChange = () => {
      const raw = window.location.hash.replace('#', '')
      const id = raw.split('?')[0].split('&')[0]
      if (NAV.some((item) => item.id === id)) {
        setTab(id)
      }
    }
    const onNavEvent = (e: Event) => {
      const customEvent = e as CustomEvent<string>
      if (customEvent.detail && NAV.some((item) => item.id === customEvent.detail)) {
        selectTab(customEvent.detail)
      }
    }
    window.addEventListener('hashchange', onHashChange)
    window.addEventListener('nav-to-tab', onNavEvent)
    return () => {
      window.removeEventListener('hashchange', onHashChange)
      window.removeEventListener('nav-to-tab', onNavEvent)
    }
  }, [])

  if (authLoading) {
    return (
      <div className="min-h-screen bg-background text-foreground flex flex-col items-center justify-center p-4">
        <div className="flex items-center gap-3 rounded-2xl bg-surface p-4 shadow-sm border border-separator text-sm text-muted animate-pulse">
          <ShieldCheck className="size-5 text-accent animate-spin" />
          <span>正在检查控制台安全会话…</span>
        </div>
      </div>
    )
  }

  if (authEnabled && !isAuthenticated) {
    return (
      <div className="relative min-h-screen bg-background text-foreground">
        <SkinBackdrop />
        <div className="relative z-10">
          <AdminLockScreen />
        </div>
      </div>
    )
  }

  if (isStandaloneAgreement) {
    return (
      <div className="relative min-h-screen bg-background text-foreground flex flex-col items-center px-4 py-8 sm:px-6">
        <SkinBackdrop />
        <div className="relative z-10 w-full max-w-[960px]">
          <ErrorBoundary fallbackTitle="关于面板异常">
            <AgreementPanel standalone />
          </ErrorBoundary>
        </div>
      </div>
    )
  }

  return (
    <div className={`relative min-h-screen text-foreground ${hasVisibleBackdrop ? 'bg-background/35' : 'bg-background'}`}>
      <SkinBackdrop />
      <div className="relative z-10">
      <TopBar onSelectTab={selectTab} />

      <div className="mx-auto w-full max-w-[1600px] px-4 pt-6 pb-16 sm:px-6">
        <Tabs
          className="items-start gap-0"
          orientation="vertical"
          selectedKey={tab}
          onSelectionChange={(key) => selectTab(String(key))}
        >
          <Sidebar />

          <div key={selectedSave} className="min-w-0 flex-1 ps-4 sm:ps-6 lg:ps-8">
            {(!isDesktopHost || hostState?.serverRunning) && saveCatalogLoading && !saveCatalogLoaded && (
              <p role="status" className="mb-4 text-sm text-muted">正在读取存档列表…</p>
            )}
            {(!isDesktopHost || hostState?.serverRunning) && saveCatalogError && <Card className="mb-5 space-y-4 p-5">
              <div role="alert"><h2 className="font-semibold">无法读取存档列表</h2><p className="mt-1 text-sm text-muted">{saveCatalogError}</p></div>
              <div className="flex flex-wrap items-end gap-3">
                {!isDesktopHost && <TextField className="min-w-56 flex-1" value={connectionBase} onChange={setConnectionBase}>
                  <Label>服务地址</Label><Input placeholder="留空使用当前网页所在服务" />
                </TextField>}
                <Button isDisabled={saveCatalogLoading} onPress={() => {
                  if (!isDesktopHost && connectionBase !== getStoredApiBase()) setStoredApiBase(connectionBase)
                  else void refreshSaves().catch(() => undefined)
                }}>{saveCatalogLoading ? '读取中…' : '重新连接'}</Button>
              </div>
            </Card>}
            {saveCatalogLoaded && !saves.length && !saveCatalogError && tab !== 'saves' && (!isDesktopHost || hostState?.serverRunning) && <Card className="space-y-3 p-5">
              <h2 className="font-semibold">尚无可管理的存档</h2><p className="text-sm text-muted">可以在存档管理页配置并生成第一个存档。</p>
              <Button onPress={() => selectTab('saves')}>生成新存档</Button>
            </Card>}
            {NAV.filter((item) => {
              if (item.desktopOnly && !isDesktopHost) return false
              if (item.worksOffline) return true
              if (isDesktopHost && !hostState?.serverRunning) return item.id === tab
              return saveCatalogLoaded && (saves.some(save => save.filename === selectedSave) || item.id === 'saves')
            }).map(({ id, Panel, label, worksOffline }) => {
              const showStandby = isDesktopHost && !hostState?.serverRunning && !worksOffline
              return (
                <Tabs.Panel key={id} id={id} className="ms-0 w-full p-0">
                  {showStandby ? (
                    <Card className="p-8 flex flex-col items-center justify-center text-center space-y-4 max-w-xl mx-auto mt-8">
                      <IconBadge icon={Hexagon} tone="accent" />
                      <div className="space-y-1.5">
                        <h2 className="text-base font-semibold text-foreground">
                          「{label}」需要连接本地服务端
                        </h2>
                        <p className="text-xs leading-5 text-muted">
                          当前本地 Python 服务端尚未启动。启动后将自动接入数据库并加载此功能面板。
                        </p>
                      </div>
                      <div className="flex flex-wrap items-center justify-center gap-2 pt-1">
                        <Button
                          size="sm"
                          variant="primary"
                          className="gap-1.5"
                          isDisabled={startingFromStandby || Boolean(hostState?.serverStarting)}
                          onPress={async () => {
                            setStartingFromStandby(true)
                            try {
                              await startServer()
                            } finally {
                              setStartingFromStandby(false)
                            }
                          }}
                        >
                          <Play className="size-3.5 fill-current" />
                          {startingFromStandby || hostState?.serverStarting ? '正在启动服务端…' : '立即初始化并启动服务端'}
                        </Button>
                        <Button size="sm" variant="secondary" onPress={() => selectTab('settings')}>
                          前往设置
                        </Button>
                        <Button size="sm" variant="ghost" onPress={() => selectTab('terminal')}>
                          查看运行日志
                        </Button>
                      </div>
                    </Card>
                  ) : (
                    <ErrorBoundary fallbackTitle={`${label}面板组件异常`}>
                      <Panel />
                    </ErrorBoundary>
                  )}
                </Tabs.Panel>
              )
            })}
          </div>
        </Tabs>
      </div>
      </div>
    </div>
  )
}

export default function App() {
  return (
    <ThemeProvider>
      <SkinProvider>
        <DesktopHostProvider>
          <ServerProvider>
            <Console />
            <ConfirmDialogHost />
            <ToastViewport />
          </ServerProvider>
        </DesktopHostProvider>
      </SkinProvider>
    </ThemeProvider>
  )
}
