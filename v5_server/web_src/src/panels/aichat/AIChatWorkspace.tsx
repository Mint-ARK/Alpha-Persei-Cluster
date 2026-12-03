import { useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react'
import {
  AlertTriangle,
  Bot,
  Brain,
  Calendar,
  ChevronDown,
  ChevronUp,
  Cpu,
  Edit3,
  ExternalLink,
  Gift,
  Loader2,
  Mail,
  MessageSquare,
  Minimize2,
  RefreshCw,
  Send,
  SlidersHorizontal,
  Smile,
  Sparkles,
  Trash2,
  Wrench,
  X,
} from 'lucide-react'
import {
  Button,
  Card,
  Chip,
  Input,
  ListBox,
  ScrollShadow,
  SearchField,
  Select,
  cn,
} from '@heroui/react'
import {
  resolveStickerIconUrl,
  type AIChatActivityCharacter,
  type AIChatConfigData,
  type AIChatContextData,
  type AIChatLastUsage,
  type AIChatMailRecord,
  type AIChatRecentEvent,
  type AIChatToolTraceItem,
  type ApiProfile,
  type ApiProfiles,
  type CalendarData,
  type CharacterItem,
  type ChatHistoryMessage,
  type ChatStickerItem,
} from '../../lib/api'
import {
  AdminAvatar,
  CharacterAvatar,
  formatSolarTermBadge,
  formatTraditionalLunarDate,
  type ModelPoolMap,
} from './constants'

const GREETING_LABELS: Record<'all' | 'holiday' | 'birthday' | 'none', string> = {
  all: '全部触发',
  holiday: '仅节假日',
  birthday: '仅生日',
  none: '静音',
}

function StickerGraphic({
  iconUrl,
  label,
  size = 'tile',
}: {
  iconUrl?: string
  label: string
  size?: 'tile' | 'bubble'
}) {
  const resolvedUrl = resolveStickerIconUrl(iconUrl)
  const [failedUrl, setFailedUrl] = useState<string>('')
  const isBroken = !resolvedUrl || failedUrl === resolvedUrl

  if (isBroken) {
    return (
      <div
        className={cn(
          'flex flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-separator/80 bg-surface-secondary/60 px-2 text-center text-muted',
          size === 'bubble' ? 'h-16 min-w-24 py-2' : 'size-14',
        )}
      >
        <Smile className={size === 'bubble' ? 'size-5 shrink-0 text-accent/80' : 'size-4 shrink-0 text-accent/80'} />
        {size === 'tile' ? (
          <span className="text-[10px] leading-tight font-medium text-foreground/85 line-clamp-2 break-words">
            {label}
          </span>
        ) : (
          <span className="text-[10px] text-muted">表情图暂缺</span>
        )}
      </div>
    )
  }

  return (
    <img
      src={resolvedUrl}
      alt={label}
      loading="lazy"
      onError={() => setFailedUrl(resolvedUrl)}
      className={cn(
        'object-contain select-none',
        size === 'bubble' ? 'size-20 rounded-xl' : 'size-14 rounded-lg',
      )}
    />
  )
}

function ChatMailRecordCard({ mail }: { mail: AIChatMailRecord }) {
  const [expanded, setExpanded] = useState(false)
  const attachments = Array.isArray(mail.attachments) ? mail.attachments : []
  const hasAttachments = attachments.length > 0
  const sentTime = mail.sent_at
    ? new Date(mail.sent_at * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : ''
  const isLongContent = (mail.content || '').length > 110

  return (
    <div
      data-testid="mail-record-card"
      className="mt-1.5 w-full max-w-md rounded-2xl border border-accent/35 bg-surface p-3.5 shadow-2xs space-y-2.5"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="grid size-7 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent">
            {hasAttachments ? <Gift className="size-3.5" /> : <Mail className="size-3.5" />}
          </span>
          <div className="min-w-0">
            <div className="truncate text-xs font-semibold text-foreground">{mail.title || '来自修正者的来信'}</div>
            <div className="flex items-center gap-1.5 text-[10px] text-muted font-mono">
              <span>{hasAttachments ? '随信补给 · 已投递邮箱' : '纯文字信件 · 已投递邮箱'}</span>
              {sentTime && (
                <>
                  <span>·</span>
                  <span>{sentTime}</span>
                </>
              )}
            </div>
          </div>
        </div>
        <Chip size="sm" variant="soft" color={hasAttachments ? 'success' : 'accent'} className="h-5 shrink-0 px-1.5 text-[10px]">
          <Chip.Label>#{mail.mail_id}</Chip.Label>
        </Chip>
      </div>

      {mail.content && (
        <div className="rounded-xl bg-surface-secondary/40 px-3 py-2 text-[11px] leading-relaxed text-foreground/90">
          <p className={cn('whitespace-pre-wrap select-text', !expanded && isLongContent && 'line-clamp-3')}>
            {mail.content}
          </p>
          {isLongContent && (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="mt-1 text-[10px] font-medium text-accent hover:underline cursor-pointer"
            >
              {expanded ? '收起正文' : '展开全部正文'}
            </button>
          )}
        </div>
      )}

      {hasAttachments && (
        <div className="flex flex-wrap gap-1.5">
          {attachments.map((att, idx) => {
            const cat = (att.category || '').toLowerCase()
            const isHeroOrSkin = cat === 'hero' || cat === 'skin' || cat === '角色' || cat === '换装'
            return (
              <div
                key={`${att.id}-${idx}`}
                className={cn(
                  'inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px]',
                  isHeroOrSkin
                    ? 'border-accent/50 bg-accent-soft/45 text-accent font-semibold'
                    : 'border-separator/70 bg-surface-secondary/45 text-foreground',
                )}
              >
                <span>{att.name || `道具 #${att.id}`}</span>
                <span className="font-mono text-[10px] opacity-85">×{att.number.toLocaleString()}</span>
                {att.player_specified && (
                  <span className="rounded bg-warning-soft px-1 text-[9px] font-medium text-warning-soft-foreground">
                    指定数量
                  </span>
                )}
              </div>
            )
          })}
        </div>
      )}

      <div className="flex items-center justify-end border-t border-separator/50 pt-2">
        <Button
          size="sm"
          variant="secondary"
          className="h-7 gap-1 px-2.5 text-[11px]"
          onPress={() => window.dispatchEvent(new CustomEvent('nav-to-tab', { detail: 'mail' }))}
        >
          <ExternalLink className="size-3" />
          前往邮件系统查看
        </Button>
      </div>
    </div>
  )
}

function ToolTraceBadge({ trace }: { trace: AIChatToolTraceItem[] }) {
  const [open, setOpen] = useState(false)
  if (!trace.length) return null
  const allOk = trace.every((item) => item.ok)
  return (
    <div className="relative inline-flex flex-col items-start">
      <button
        type="button"
        data-testid="tool-trace-badge"
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[9px] font-mono transition-colors cursor-pointer',
          allOk
            ? 'bg-accent-soft/50 text-accent hover:bg-accent-soft'
            : 'bg-warning-soft/60 text-warning-soft-foreground',
        )}
      >
        <Wrench className="size-2.5" />
        <span>工具 ×{trace.length}</span>
      </button>
      {open && (
        <div className="mt-1 flex flex-wrap gap-1 rounded-lg border border-separator/70 bg-surface px-2 py-1 text-[10px] font-mono">
          {trace.map((t, i) => (
            <span key={`${t.name}-${i}`} className={t.ok ? 'text-emerald-600 dark:text-emerald-400' : 'text-danger'}>
              {t.ok ? '✓' : '×'} {t.name}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}

interface AIChatWorkspaceProps {
  characters: CharacterItem[]
  selectedChar: CharacterItem
  calendar: CalendarData
  modelConfig: AIChatConfigData
  apiProfiles: ApiProfiles
  modelPool: ModelPoolMap
  apiBusy: boolean
  messages: ChatHistoryMessage[]
  stickers: ChatStickerItem[]
  stickersLoading: boolean
  stickersError: string
  inputText: string
  setInputText: (v: string) => void
  isSending: boolean
  isRefreshing: boolean
  isTriggeringGreeting: boolean
  activeGreetingCount: number
  isQuotaWarning: boolean
  chatScrollRef: RefObject<HTMLDivElement | null>
  chatThinkingEnabled: boolean | null
  chatThinkingSupported: boolean
  onToggleChatThinking: () => void
  contextSnapshot: AIChatContextData | null
  contextLoading: boolean
  contextError: string
  lastActualUsage: AIChatLastUsage | null
  isCompacting: boolean
  activityByChar: Record<number, AIChatActivityCharacter>
  recentEvents: AIChatRecentEvent[]
  onRefreshContext: () => void
  onCompactContext: () => void
  onSelectChar: (char: CharacterItem) => void
  onSend: (customContent?: string) => void
  onSendSticker: (sticker: ChatStickerItem) => void
  onReloadStickers: () => void
  onUpdateGreeting: (charId: number, mode: 'all' | 'holiday' | 'birthday' | 'none') => void
  onActivateApiProfile: (profileId: string) => void
  onSelectEffectiveModel: (profile: ApiProfile, model: string) => void
  onOpenPersona: (char: CharacterItem) => void
  onOpenClear: () => void
  onTriggerGreeting: () => void
  onRefresh: () => void
}

export default function AIChatWorkspace({
  characters,
  selectedChar,
  calendar,
  modelConfig,
  apiProfiles,
  modelPool,
  apiBusy,
  messages,
  stickers,
  stickersLoading,
  stickersError,
  inputText,
  setInputText,
  isSending,
  isRefreshing,
  isTriggeringGreeting,
  activeGreetingCount,
  isQuotaWarning,
  chatScrollRef,
  chatThinkingEnabled,
  chatThinkingSupported,
  onToggleChatThinking,
  contextSnapshot,
  contextLoading,
  contextError,
  lastActualUsage,
  isCompacting,
  activityByChar,
  recentEvents,
  onRefreshContext,
  onCompactContext,
  onSelectChar,
  onSend,
  onSendSticker,
  onReloadStickers,
  onUpdateGreeting,
  onActivateApiProfile,
  onSelectEffectiveModel,
  onOpenPersona,
  onOpenClear,
  onTriggerGreeting,
  onRefresh,
}: AIChatWorkspaceProps) {
  const [rosterSearch, setRosterSearch] = useState('')
  const [greetingFilter, setGreetingFilter] = useState<'all' | 'enabled' | 'muted'>('all')
  const [showBirthdays, setShowBirthdays] = useState(false)
  const [stickerPickerOpen, setStickerPickerOpen] = useState(false)
  const [stickerSearch, setStickerSearch] = useState('')
  const [contextPopoverOpen, setContextPopoverOpen] = useState(false)
  const [eventsPopoverOpen, setEventsPopoverOpen] = useState(false)
  const stickerAreaRef = useRef<HTMLDivElement>(null)
  const contextAreaRef = useRef<HTMLDivElement>(null)
  const eventsAreaRef = useRef<HTMLDivElement>(null)
  const chatInputRef = useRef<HTMLTextAreaElement>(null)

  useLayoutEffect(() => {
    const el = chatInputRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight, 144)}px`
  }, [inputText])

  const stickerById = useMemo(() => {
    const map = new Map<number, ChatStickerItem>()
    for (const s of stickers || []) {
      if (s && typeof s.id === 'number') map.set(s.id, s)
    }
    return map
  }, [stickers])

  const filteredStickers = useMemo(() => {
    const q = stickerSearch.trim().toLowerCase()
    if (!q) return stickers || []
    return (stickers || []).filter((s) =>
      (s.name || '').toLowerCase().includes(q) ||
      (s.hero_name || '').toLowerCase().includes(q) ||
      (s.emotion_tag || '').toLowerCase().includes(q) ||
      String(s.id).includes(q),
    )
  }, [stickers, stickerSearch])

  useEffect(() => {
    if (!stickerPickerOpen) return
    const handleOutside = (e: MouseEvent) => {
      if (stickerAreaRef.current && !stickerAreaRef.current.contains(e.target as Node)) {
        setStickerPickerOpen(false)
      }
    }
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setStickerPickerOpen(false)
    }
    document.addEventListener('mousedown', handleOutside)
    document.addEventListener('keydown', handleEsc)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
      document.removeEventListener('keydown', handleEsc)
    }
  }, [stickerPickerOpen])

  useEffect(() => {
    if (!contextPopoverOpen) return
    const handleOutside = (e: MouseEvent) => {
      if (contextAreaRef.current && !contextAreaRef.current.contains(e.target as Node)) {
        setContextPopoverOpen(false)
      }
    }
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setContextPopoverOpen(false)
    }
    document.addEventListener('mousedown', handleOutside)
    document.addEventListener('keydown', handleEsc)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
      document.removeEventListener('keydown', handleEsc)
    }
  }, [contextPopoverOpen])

  useEffect(() => {
    if (!eventsPopoverOpen) return
    const handleOutside = (e: MouseEvent) => {
      if (eventsAreaRef.current && !eventsAreaRef.current.contains(e.target as Node)) {
        setEventsPopoverOpen(false)
      }
    }
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setEventsPopoverOpen(false)
    }
    document.addEventListener('mousedown', handleOutside)
    document.addEventListener('keydown', handleEsc)
    return () => {
      document.removeEventListener('mousedown', handleOutside)
      document.removeEventListener('keydown', handleEsc)
    }
  }, [eventsPopoverOpen])

  const contextUsed = contextSnapshot?.used_tokens ?? 0
  const contextLimit = contextSnapshot?.context_window_tokens ?? 0
  const contextReserved = contextSnapshot?.reserved_output_tokens ?? 0
  const contextRatio = contextLimit > 0 ? Math.max(0, Math.min(1, contextUsed / contextLimit)) : 0
  const contextPercent = contextSnapshot && contextLimit > 0 ? Math.round(contextRatio * 100) : null
  const ringCircumference = 2 * Math.PI * 6
  const ringDashOffset = ringCircumference * (1 - contextRatio)
  const contextToneClass =
    contextPercent === null
      ? 'text-muted'
      : contextPercent >= 90
        ? 'text-danger'
        : contextPercent >= 70
          ? 'text-warning'
          : 'text-accent'

  const filteredCharacters = useMemo(() => {
    const q = rosterSearch.trim().toLowerCase()
    const list = (characters || []).filter((char) => {
      if (greetingFilter === 'enabled' && char.greeting_mode === 'none') return false
      if (greetingFilter === 'muted' && char.greeting_mode !== 'none') return false
      if (!q) return true
      return (
        (char.char_name || '').toLowerCase().includes(q) ||
        (char.ip_location || '').toLowerCase().includes(q) ||
        (char.sign || '').toLowerCase().includes(q)
      )
    })
    return list
      .map((char, index) => ({
        char,
        index,
        unread: activityByChar[char.char_id]?.proactive_unread || 0,
        lastTime: Math.max(char.last_time || 0, activityByChar[char.char_id]?.last_time || 0),
      }))
      .sort((a, b) => {
        if ((b.unread > 0) !== (a.unread > 0)) return b.unread > 0 ? 1 : -1
        if (b.lastTime !== a.lastTime) return b.lastTime - a.lastTime
        return a.index - b.index
      })
      .map((entry) => entry.char)
  }, [characters, rosterSearch, greetingFilter, activityByChar])

  const monthHeroes = calendar?.month_heroes || []
  const todayBirthdaysCount = monthHeroes.filter((h) => h.is_today).length
  const solarDateText = calendar?.today?.solar_date || calendar?.today?.date || '2026-09-15'
  const lunarText = formatTraditionalLunarDate(
    calendar?.today?.lunar_date || calendar?.today?.lunar_str || '八月初五',
    solarDateText,
  )
  const solarTermBadge = formatSolarTermBadge(solarDateText, calendar?.today?.solar_term)

  const boundProfileId = apiProfiles.routes?.[String(selectedChar?.char_id)] || ''
  const boundProfile = boundProfileId
    ? apiProfiles.profiles.find((p) => p.id === boundProfileId)
    : undefined
  const activeProfile = apiProfiles.profiles.find((p) => p.id === apiProfiles.active_id)
  const effectiveProfile = boundProfile || activeProfile
  const activeModelName = effectiveProfile?.model || modelConfig?.model || '未配置模型'

  const availableModels = useMemo(() => {
    const provider = effectiveProfile?.provider || modelConfig?.provider || ''
    const poolModels = modelPool[provider] || []
    const sameProviderSaved = apiProfiles.profiles
      .filter((p) => p.provider === provider && p.model)
      .map((p) => p.model)
    const merged = [effectiveProfile?.model, ...poolModels, ...sameProviderSaved, modelConfig?.model].filter(
      (m): m is string => Boolean(m && m.trim()),
    )
    return Array.from(new Set(merged))
  }, [effectiveProfile, modelPool, apiProfiles.profiles, modelConfig?.provider, modelConfig?.model])

  return (
    <div className="space-y-4">
      {/* 顶部精简状态与离线万年历条 */}
      <Card className="border border-separator/70 bg-surface p-3.5 shadow-none">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <span className="grid size-8 shrink-0 place-items-center rounded-xl bg-accent-soft text-accent">
              <Calendar className="size-4" />
            </span>
            <span className="text-xs font-semibold text-foreground">
              {solarDateText} · {lunarText}
            </span>
            <Chip size="sm" variant="soft" color="accent">
              <Chip.Label>{solarTermBadge}</Chip.Label>
            </Chip>
            {Array.isArray(calendar?.today?.holidays) && calendar.today.holidays.length > 0 && (
              <Chip size="sm" variant="soft" color="success">
                <Chip.Label>节日：{calendar.today.holidays.join('、')}</Chip.Label>
              </Chip>
            )}
            {calendar?.today?.is_player_birthday && (
              <Chip size="sm" variant="soft" color="danger">
                <Chip.Label>管理员生日特权</Chip.Label>
              </Chip>
            )}
            <Button
              size="sm"
              variant="ghost"
              className="h-7 gap-1 px-2 text-xs text-muted"
              onPress={() => setShowBirthdays((v) => !v)}
            >
              <span>
                {calendar?.current_month || 9}月寿星 ({calendar?.total_month_birthdays ?? monthHeroes.length})
              </span>
              {todayBirthdaysCount > 0 && (
                <span className="rounded-full bg-danger px-1.5 text-[10px] text-white">今日</span>
              )}
              {showBirthdays ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <Select
              aria-label="选择默认 API 方案"
              className="w-[180px]"
              selectedKey={apiProfiles.active_id || 'unconfigured'}
              isDisabled={apiBusy || apiProfiles.profiles.length === 0}
              onSelectionChange={(key) => {
                if (key === null) return
                const id = String(key)
                if (id !== 'unconfigured' && id !== apiProfiles.active_id) {
                  onActivateApiProfile(id)
                }
              }}
            >
              <Select.Trigger className="h-8 text-xs">
                <div className="flex items-center gap-1.5 min-w-0 flex-1">
                  <Cpu className="size-3.5 text-accent shrink-0" />
                  <Select.Value className="truncate" />
                </div>
                <Select.Indicator />
              </Select.Trigger>
              <Select.Popover>
                <ListBox>
                  {apiProfiles.profiles.length > 0 ? (
                    apiProfiles.profiles.map((p) => (
                      <ListBox.Item key={p.id} id={p.id} textValue={p.name}>
                        <div className="min-w-0">
                          <div className="text-xs font-medium truncate">{p.name}</div>
                          <div className="text-[10px] font-mono text-muted truncate">
                            {p.provider} · {p.model}
                          </div>
                        </div>
                      </ListBox.Item>
                    ))
                  ) : (
                    <ListBox.Item id="unconfigured" textValue="暂未配置 API">
                      暂未配置 API
                    </ListBox.Item>
                  )}
                </ListBox>
              </Select.Popover>
            </Select>

            <Button
              size="sm"
              variant="primary"
              className="h-8 gap-1.5 px-3 text-xs"
              onPress={onTriggerGreeting}
              isDisabled={isTriggeringGreeting}
            >
              <Mail className={`size-3.5 ${isTriggeringGreeting ? 'animate-spin' : ''}`} />
              派发问候邮件
            </Button>

            <Button
              isIconOnly
              size="sm"
              variant="ghost"
              aria-label="刷新数据"
              className="size-8"
              onPress={onRefresh}
              isDisabled={isRefreshing}
            >
              <RefreshCw className={`size-3.5 ${isRefreshing ? 'animate-spin' : ''}`} />
            </Button>
          </div>
        </div>

        {showBirthdays && (
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-separator/60 pt-2.5 text-xs">
            <span className="text-[11px] font-medium text-muted">本月生日修正者：</span>
            {monthHeroes.length === 0 ? (
              <span className="text-[11px] text-muted">本月暂无登记寿星</span>
            ) : (
              monthHeroes.map((hero) => (
                <span
                  key={hero.record_id}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[11px]',
                    hero.is_today
                      ? 'border-danger/40 bg-danger-soft text-danger font-semibold'
                      : 'border-separator bg-surface-secondary/40 text-foreground',
                  )}
                >
                  <span>{hero.hero_name}</span>
                  <span className="text-muted">({hero.birthday})</span>
                  {hero.is_today && <span className="rounded-full bg-danger px-1 text-[9px] text-white">今日</span>}
                </span>
              ))
            )}
          </div>
        )}
      </Card>

      {isQuotaWarning && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-warning/40 bg-warning-soft/75 px-3.5 py-2 text-xs text-warning-soft-foreground">
          <div className="flex items-center gap-2">
            <AlertTriangle className="size-4 shrink-0 text-warning" />
            <span>
              当前已有 <strong>{activeGreetingCount}</strong> 位修正者启用了自动节日/生日问候，底层已启用 3 线程并发隔离保护 Token 消耗。
            </span>
          </div>
          <Chip size="sm" variant="soft" color="warning">
            <Chip.Label>3 线程并发隔离池</Chip.Label>
          </Chip>
        </div>
      )}

      {/* 主体：左窄(4列 通讯录) + 右宽(8列 会话主窗) */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12 items-start">
        {/* 左侧 4 列：清爽通讯录 */}
        <Card className="lg:col-span-4 flex h-[660px] flex-col overflow-hidden rounded-2xl border border-separator/70 bg-surface shadow-none">
          <div className="border-b border-separator/60 p-3.5 space-y-2.5 shrink-0">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <Bot className="size-4 text-accent" />
                <h3 className="text-sm font-semibold text-foreground">修正者通讯录</h3>
              </div>
              <Chip size="sm" variant="soft" color="accent">
                <Chip.Label className="font-mono text-[11px]">{(characters || []).length} 位</Chip.Label>
              </Chip>
            </div>

            <SearchField value={rosterSearch} onChange={setRosterSearch} aria-label="搜索修正者" className="w-full">
              <SearchField.Group className="h-8">
                <SearchField.SearchIcon />
                <SearchField.Input placeholder="搜索名字、原质区或签名…" className="text-xs" />
                <SearchField.ClearButton />
              </SearchField.Group>
            </SearchField>

            <div className="flex items-center gap-1">
              {[
                { id: 'all', label: `全部 (${characters.length})` },
                { id: 'enabled', label: `活跃问候 (${activeGreetingCount})` },
                { id: 'muted', label: `静音 (${characters.length - activeGreetingCount})` },
              ].map((pill) => (
                <button
                  key={pill.id}
                  type="button"
                  onClick={() => setGreetingFilter(pill.id as 'all' | 'enabled' | 'muted')}
                  className={cn(
                    'flex-1 rounded-lg py-1 text-[11px] font-medium transition-colors cursor-pointer',
                    greetingFilter === pill.id
                      ? 'bg-accent text-accent-foreground shadow-2xs'
                      : 'bg-surface-secondary/60 text-muted hover:text-foreground',
                  )}
                >
                  {pill.label}
                </button>
              ))}
            </div>
          </div>

          <ScrollShadow className="flex-1 overflow-y-auto p-2.5 cp-scroll space-y-1.5">
            {filteredCharacters.map((char) => {
              const isSelected = selectedChar?.char_id === char.char_id
              const greetMode = char.greeting_mode || 'all'
              const unread = activityByChar[char.char_id]?.proactive_unread || 0
              return (
                <button
                  key={char.char_id}
                  type="button"
                  onClick={() => onSelectChar(char)}
                  className={cn(
                    'w-full text-left flex items-center gap-2.5 rounded-xl border p-2.5 transition-all cursor-pointer',
                    isSelected
                      ? 'border-accent/60 bg-accent-soft/45 shadow-2xs'
                      : unread > 0
                        ? 'border-danger/35 bg-danger-soft/20 hover:border-danger/60'
                        : 'border-transparent hover:border-separator/70 hover:bg-surface-secondary/50',
                  )}
                >
                  <div className="relative shrink-0">
                    <CharacterAvatar
                      src={char.avatar}
                      name={char.char_name}
                      size="md"
                      className="size-10 shrink-0"
                    />
                    {unread > 0 && (
                      <span
                        data-testid={`char-unread-${char.char_id}`}
                        className="absolute -top-1 -right-1 inline-flex min-w-4 h-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] font-bold text-white tabular-nums shadow-xs"
                      >
                        {unread}
                      </span>
                    )}
                  </div>
                  <div className="min-w-0 flex-1 space-y-0.5">
                    <div className="flex items-center justify-between gap-1.5">
                      <span className={cn('truncate text-xs font-semibold', isSelected ? 'text-accent' : 'text-foreground')}>
                        {char.char_name}
                      </span>
                      <span
                        className={cn(
                          'shrink-0 rounded-md px-1.5 py-0.5 text-[10px] font-medium',
                          unread > 0
                            ? 'bg-danger-soft text-danger font-semibold'
                            : greetMode === 'none'
                              ? 'bg-surface-secondary text-muted'
                              : 'bg-emerald-500/10 text-emerald-600 dark:text-emerald-400',
                        )}
                      >
                        {unread > 0 ? '主动来信' : GREETING_LABELS[greetMode] || greetMode}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5 text-[10px] text-muted font-mono">
                      <span>{char.ip_location || '同服'}</span>
                      <span>·</span>
                      <span>生日 {char.birthday || '未录'}</span>
                    </div>
                    <p className="truncate text-[11px] text-muted">
                      {char.last_message || char.sign || char.greeting_msg}
                    </p>
                  </div>
                </button>
              )
            })}
            {filteredCharacters.length === 0 && (
              <p className="py-12 text-center text-xs text-muted">未匹配到符合条件的修正者</p>
            )}
          </ScrollShadow>
        </Card>

        {/* 右侧 8 列：宽敞会话主窗 */}
        <Card className="lg:col-span-8 flex h-[660px] flex-col overflow-hidden rounded-2xl border border-separator/70 bg-surface shadow-none">
          {/* 会话顶栏：角色信息 + 模型选择 + 问候策略 + 人设调优 + 清空 */}
          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between border-b border-separator/60 bg-surface px-4 py-3 shrink-0">
            <div className="flex items-center gap-3 min-w-0 flex-1">
              <CharacterAvatar
                src={selectedChar.avatar}
                name={selectedChar.char_name}
                size="sm"
                className="size-10 shrink-0"
              />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2 min-w-0">
                  <span className="text-sm font-bold text-foreground truncate">{selectedChar?.char_name || '修正者'}</span>
                  <Chip size="sm" variant="soft" color="accent" className="shrink-0">
                    <Chip.Label className="text-[10px]">{selectedChar?.ip_location || '同服'}</Chip.Label>
                  </Chip>
                  {selectedChar?.birthday && (
                    <span className="font-mono text-[11px] text-muted shrink-0 hidden xl:inline">🎂 {selectedChar.birthday}</span>
                  )}
                </div>
                <p
                  className="text-[11px] text-muted truncate mt-0.5"
                  title={`${boundProfile ? `独立绑定：${boundProfile.name}` : `当前方案：${effectiveProfile?.name || '默认'}`} · ${activeModelName} · 记录 ${(messages || []).length} 条`}
                >
                  {boundProfile ? `独立绑定：${boundProfile.name}` : `${effectiveProfile?.name || '默认方案'}`} · 记录 {(messages || []).length} 条
                </p>
              </div>
            </div>

            <div className="flex flex-wrap sm:flex-nowrap items-center gap-1.5 shrink-0">
              <Select
                aria-label="选择当前 API 可用模型"
                className="w-[152px] xl:w-[172px]"
                selectedKey={activeModelName}
                isDisabled={apiBusy || !effectiveProfile || availableModels.length === 0}
                onSelectionChange={(key) => {
                  if (key === null || !effectiveProfile) return
                  const nextModel = String(key)
                  if (nextModel && nextModel !== effectiveProfile.model) {
                    onSelectEffectiveModel(effectiveProfile, nextModel)
                  }
                }}
              >
                <Select.Trigger className="h-8 text-xs font-mono">
                  <Select.Value className="truncate" />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    {availableModels.map((modelId) => (
                      <ListBox.Item key={modelId} id={modelId} textValue={modelId}>
                        <span className="font-mono text-xs">{modelId}</span>
                      </ListBox.Item>
                    ))}
                  </ListBox>
                </Select.Popover>
              </Select>

              <Select
                aria-label="当前修正者问候策略"
                className="w-[138px] xl:w-[146px]"
                selectedKey={selectedChar.greeting_mode}
                onSelectionChange={(key) => {
                  if (key !== null) {
                    onUpdateGreeting(
                      selectedChar.char_id,
                      String(key) as 'all' | 'holiday' | 'birthday' | 'none',
                    )
                  }
                }}
              >
                <Select.Trigger className="h-8 text-xs">
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    <ListBox.Item id="all" textValue="问候：节日+生日">问候：节日+生日</ListBox.Item>
                    <ListBox.Item id="holiday" textValue="问候：仅节假日">问候：仅节假日</ListBox.Item>
                    <ListBox.Item id="birthday" textValue="问候：仅角色生日">问候：仅角色生日</ListBox.Item>
                    <ListBox.Item id="none" textValue="问候：静音停用">问候：静音停用</ListBox.Item>
                  </ListBox>
                </Select.Popover>
              </Select>

              <div ref={eventsAreaRef} className="relative shrink-0">
                <Button
                  size="sm"
                  variant={eventsPopoverOpen ? 'primary' : 'secondary'}
                  className="h-8 gap-1 px-2.5 text-xs"
                  data-testid="recent-events-trigger"
                  aria-label="查看近期共同记忆"
                  onPress={() => {
                    const next = !eventsPopoverOpen
                    setEventsPopoverOpen(next)
                    if (next) onRefreshContext()
                  }}
                >
                  <Sparkles className="size-3.5 text-accent" />
                  <span>记忆</span>
                  <span className="font-mono text-[10px] opacity-80">{recentEvents.length}</span>
                </Button>

                {eventsPopoverOpen && (
                  <div
                    data-testid="recent-events-popover"
                    role="dialog"
                    aria-label="近期共同记忆"
                    style={{
                      backgroundColor: 'var(--skin-overlay-solid)',
                      ['--surface' as string]: 'var(--skin-overlay-solid)',
                      ['--surface-secondary' as string]: 'var(--skin-surface-sec-solid)',
                    }}
                    className="absolute right-0 top-full mt-2 z-50 w-[min(92vw,320px)] rounded-2xl border border-separator p-3.5 shadow-2xl space-y-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5">
                        <Sparkles className="size-3.5 text-accent" />
                        <span className="text-xs font-semibold text-foreground">近期共同记忆（EventBus）</span>
                      </div>
                      <div className="flex items-center gap-1">
                        <Button
                          isIconOnly
                          size="sm"
                          variant="ghost"
                          className="size-6"
                          aria-label="刷新共同记忆"
                          isDisabled={contextLoading}
                          onPress={onRefreshContext}
                        >
                          <RefreshCw className={cn('size-3', contextLoading && 'animate-spin')} />
                        </Button>
                        <Button
                          isIconOnly
                          size="sm"
                          variant="ghost"
                          className="size-6"
                          aria-label="关闭共同记忆"
                          onPress={() => setEventsPopoverOpen(false)}
                        >
                          <X className="size-3.5" />
                        </Button>
                      </div>
                    </div>

                    {recentEvents.length > 0 ? (
                      <div className="space-y-1.5 max-h-60 overflow-y-auto cp-scroll pr-0.5">
                        {recentEvents.map((ev, idx) => {
                          const tsLabel = ev.timestamp
                            ? new Date(ev.timestamp * 1000).toLocaleTimeString([], {
                                hour: '2-digit',
                                minute: '2-digit',
                              })
                            : ''
                          const details = ['hero_id', 'stage_id', 'skin_id', 'new_level', 'kind']
                            .filter((k) => ev[k] !== undefined && ev[k] !== null && ev[k] !== '')
                            .map((k) => `${k}=${String(ev[k])}`)
                            .join(' · ')
                          return (
                            <div
                              key={`${ev.type}-${ev.timestamp ?? idx}-${idx}`}
                              className="rounded-xl border border-separator/60 bg-surface-secondary/35 px-2.5 py-2 space-y-0.5"
                            >
                              <div className="flex items-center justify-between gap-2 text-[11px]">
                                <span className="font-semibold text-foreground truncate">{ev.name || ev.type}</span>
                                {tsLabel && <span className="font-mono text-[10px] text-muted shrink-0">{tsLabel}</span>}
                              </div>
                              <div className="font-mono text-[10px] text-muted truncate">
                                {ev.type}
                                {details ? ` · ${details}` : ''}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    ) : (
                      <div className="rounded-xl border border-dashed border-separator/80 bg-surface-secondary/25 px-3 py-3 text-[11px] text-muted leading-relaxed">
                        近 30 分钟暂无新的游戏内提交事件。去通关、抽卡、突破或送礼后，这里会实时同步给角色感知。
                      </div>
                    )}
                  </div>
                )}
              </div>

              <Button
                size="sm"
                variant="secondary"
                className="h-8 gap-1 px-2.5 text-xs"
                onPress={() => onOpenPersona(selectedChar)}
              >
                <Edit3 className="size-3.5" />
                人设
              </Button>

              <Button
                isIconOnly
                size="sm"
                variant="ghost"
                className="size-8 text-muted hover:text-danger hover:bg-danger-soft"
                onPress={onOpenClear}
                aria-label="清空当前历史对话记忆"
              >
                <Trash2 className="size-3.5" />
              </Button>
            </div>
          </div>

          {/* 消息流区域 */}
          <ScrollShadow ref={chatScrollRef} className="flex-1 space-y-5 overflow-y-auto bg-background/35 p-5 cp-scroll">
            {(!messages || messages.length === 0) ? (
              <div className="flex h-full min-h-[340px] flex-col items-center justify-center text-center p-6 text-muted">
                <div className="size-12 rounded-2xl bg-surface-secondary flex items-center justify-center text-muted mb-3">
                  <MessageSquare className="size-6" />
                </div>
                <p className="text-xs font-semibold text-foreground">暂无历史对话记忆</p>
                <p className="text-[11px] text-muted mt-1 max-w-[280px] leading-relaxed">
                  与「{selectedChar.char_name}」的对话记忆为空。点击下方快捷语或直接发送消息即可开始聊天。
                </p>
              </div>
            ) : (
              messages.map((msg) => {
                const isUser = msg.role === 'user'
                const msgDateStr = new Date(msg.timestamp * 1000).toLocaleTimeString([], {
                  hour: '2-digit',
                  minute: '2-digit',
                  second: '2-digit',
                })
                const isStickerMsg =
                  msg.message_type === 2 || (typeof msg.sticker_id === 'number' && msg.sticker_id > 0)
                const stickerMeta = typeof msg.sticker_id === 'number' ? stickerById.get(msg.sticker_id) : undefined
                const stickerLabel =
                  msg.sticker_name ||
                  stickerMeta?.name ||
                  (msg.content && !msg.content.startsWith('[表情:') ? msg.content : '') ||
                  (msg.sticker_id ? `表情 #${msg.sticker_id}` : '聊天表情')
                const stickerIconUrl = msg.sticker_icon_url || stickerMeta?.icon_url

                if (isUser) {
                  return (
                    <div key={msg.id} className="flex items-start justify-end gap-2.5 max-w-[85%] ml-auto">
                      <div className="flex flex-col items-end space-y-1">
                        <div className="flex items-center gap-1.5 px-1 text-[10px] text-muted">
                          <span className="font-medium text-foreground">管理员</span>
                          <span>·</span>
                          <span className="font-mono">{msgDateStr}</span>
                          {msg.send_status === 'sending' && (
                            <span className="inline-flex items-center gap-1 text-accent">
                              <Loader2 className="size-2.5 animate-spin" />
                              发送中
                            </span>
                          )}
                          {msg.send_status === 'failed' && (
                            <span className="rounded bg-danger-soft px-1 text-danger font-medium">
                              发送失败
                            </span>
                          )}
                        </div>
                        {isStickerMsg ? (
                          <div
                            data-testid="player-sticker-bubble"
                            data-sticker-id={msg.sticker_id}
                            className="flex flex-col items-center gap-1.5 rounded-2xl border border-accent/35 bg-accent-soft/35 p-2.5 text-foreground"
                          >
                            <StickerGraphic iconUrl={stickerIconUrl} label={stickerLabel} size="bubble" />
                            <span className="max-w-44 truncate text-[11px] font-medium text-foreground/85">
                              {stickerLabel}
                            </span>
                          </div>
                        ) : (
                          <div className="rounded-2xl bg-accent px-4 py-2.5 text-xs leading-relaxed text-accent-foreground">
                            <p className="whitespace-pre-wrap select-text">{msg.content}</p>
                          </div>
                        )}
                      </div>
                      <AdminAvatar size="sm" className="mt-0.5" />
                    </div>
                  )
                }

                return (
                  <div key={msg.id} className="flex items-start gap-2.5 max-w-[85%]">
                    <CharacterAvatar
                      src={selectedChar.avatar}
                      name={selectedChar.char_name}
                      size="sm"
                      className="mt-0.5"
                    />
                    <div className="flex flex-col items-start space-y-1">
                      <div className="flex flex-wrap items-center gap-1.5 px-1 text-[10px] text-muted">
                        <span className="font-semibold text-foreground">{selectedChar.char_name}</span>
                        <span className="rounded-md bg-muted/20 px-1 text-[9px] text-muted font-mono">
                          {selectedChar.ip_location}
                        </span>
                        <span>·</span>
                        <span className="font-mono">{msgDateStr}</span>
                        {msg.proactive_reason && (
                          <Chip
                            size="sm"
                            variant="soft"
                            color="accent"
                            className="h-4 px-1.5 text-[9px]"
                            data-testid="proactive-reason-badge"
                          >
                            <Chip.Label className="inline-flex items-center gap-0.5">
                              <Sparkles className="size-2.5" />
                              主动 · {msg.proactive_reason}
                            </Chip.Label>
                          </Chip>
                        )}
                      </div>
                      {isStickerMsg ? (
                        <div className="flex flex-col items-center gap-1.5 rounded-2xl border border-separator/70 bg-surface p-2.5 text-foreground">
                          <StickerGraphic iconUrl={stickerIconUrl} label={stickerLabel} size="bubble" />
                          <span className="max-w-44 truncate text-[11px] font-medium text-muted">
                            {stickerLabel}
                          </span>
                          {msg.content && !msg.content.startsWith('[表情:') && (
                            <p className="whitespace-pre-wrap px-1.5 text-xs leading-relaxed text-foreground select-text">
                              {msg.content}
                            </p>
                          )}
                        </div>
                      ) : (
                        <div className="rounded-2xl border border-separator/70 bg-surface px-4 py-3 text-xs leading-relaxed text-foreground">
                          <p className="whitespace-pre-wrap select-text">{msg.content}</p>
                        </div>
                      )}
                      {Array.isArray(msg.mail_records) &&
                        msg.mail_records.map((mail, mailIdx) => (
                          <ChatMailRecordCard key={`${msg.id}-mail-${mail.mail_id ?? mailIdx}`} mail={mail} />
                        ))}
                      <div className="flex flex-wrap items-center gap-2 px-1 text-[10px] text-muted font-mono">
                        <span>{msg.model || modelConfig.model}</span>
                        {msg.latency_ms !== undefined && (
                          <>
                            <span>·</span>
                            <span>{msg.latency_ms}ms</span>
                          </>
                        )}
                        {msg.vision_fallback ? (
                          <Chip
                            size="sm"
                            variant="soft"
                            color="warning"
                            className="h-4 px-1.5 text-[9px]"
                            data-testid="vision-fallback-badge"
                          >
                            <Chip.Label>图片失败转文字</Chip.Label>
                          </Chip>
                        ) : (
                          msg.input_mode === 'vision' && (
                            <Chip
                              size="sm"
                              variant="soft"
                              color="accent"
                              className="h-4 px-1.5 text-[9px]"
                              data-testid="vision-input-badge"
                            >
                              <Chip.Label>视觉识图</Chip.Label>
                            </Chip>
                          )
                        )}
                        {msg.is_fallback && (
                          <Chip size="sm" variant="soft" color="warning" className="h-4 px-1.5 text-[9px]">
                            <Chip.Label>规则引擎降级</Chip.Label>
                          </Chip>
                        )}
                        {typeof msg.thinking_enabled === 'boolean' && (
                          <Chip
                            size="sm"
                            variant="soft"
                            color="default"
                            className="h-4 px-1.5 text-[9px]"
                            data-testid="thinking-mode-badge"
                          >
                            <Chip.Label>{msg.thinking_enabled ? '思考已开启' : '思考已关闭'}</Chip.Label>
                          </Chip>
                        )}
                        {Array.isArray(msg.tool_trace) && msg.tool_trace.length > 0 && (
                          <ToolTraceBadge trace={msg.tool_trace} />
                        )}
                      </div>
                    </div>
                  </div>
                )
              })
            )}

            {isSending && (
              <div className="flex items-start gap-2.5 max-w-[85%]">
                <CharacterAvatar
                  src={selectedChar.avatar}
                  name={selectedChar.char_name}
                  size="sm"
                  className="mt-0.5 animate-pulse"
                />
                <div className="flex flex-col items-start space-y-1">
                  <span className="text-[10px] text-muted px-1">{selectedChar.char_name}</span>
                  <div className="flex items-center gap-2 rounded-2xl border border-separator/70 bg-surface px-4 py-2.5 text-xs text-muted">
                    <span className="inline-flex gap-1 items-center">
                      <span className="size-1.5 rounded-full bg-accent animate-bounce" />
                      <span className="size-1.5 rounded-full bg-accent animate-bounce [animation-delay:0.2s]" />
                      <span className="size-1.5 rounded-full bg-accent animate-bounce [animation-delay:0.4s]" />
                    </span>
                    <span className="text-xs">正在组织回复…</span>
                  </div>
                </div>
              </div>
            )}
          </ScrollShadow>

          {/* 快捷测试语 + 输入框 */}
          <div className="flex items-center gap-1.5 overflow-x-auto border-t border-separator/60 bg-surface px-4 py-2 text-[11px] cp-scroll shrink-0">
            <SlidersHorizontal className="size-3 text-muted shrink-0" />
            <span className="shrink-0 font-medium text-muted text-[10px]">快捷语：</span>
            {[
              { label: '写封纯文字小信', text: '给我写一封只有文字的日常小信吧~' },
              { label: '喜欢你这件衣服', text: '我挺喜欢你现在穿的这件衣服，可以寄给我吗？' },
              { label: '配一套突破材料', text: '我想帮你突破等级和点技能，能帮我配一套合适材料寄过来吗？' },
              { label: '来一发十连凭证', text: '我想去抽卡啦，给我寄一发十连用的探测凭证好不好？' },
            ].map((q) => (
              <Button
                key={q.label}
                size="sm"
                variant="secondary"
                className="h-7 px-2.5 text-[11px] shrink-0"
                onPress={() => onSend(q.text)}
              >
                {q.label}
              </Button>
            ))}
          </div>

          <div ref={stickerAreaRef} className="relative flex items-end gap-2 border-t border-separator bg-surface px-4 py-3 shrink-0">
            {stickerPickerOpen && (
              <div
                data-testid="sticker-picker-panel"
                style={{
                  backgroundColor: 'var(--skin-overlay-solid)',
                  ['--surface' as string]: 'var(--skin-overlay-solid)',
                  ['--surface-secondary' as string]: 'var(--skin-surface-sec-solid)',
                }}
                className="absolute bottom-full left-4 mb-2 z-50 w-[min(92vw,420px)] rounded-2xl border border-separator p-3 shadow-2xl space-y-2.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <Smile className="size-4 text-accent" />
                    <span className="text-xs font-semibold text-foreground">原生聊天表情</span>
                    <Chip size="sm" variant="soft" color="default" className="h-5 px-1.5 text-[10px] font-mono">
                      <Chip.Label>{filteredStickers.length} / {(stickers || []).length}</Chip.Label>
                    </Chip>
                  </div>
                  <div className="flex items-center gap-1">
                    <Button
                      isIconOnly
                      size="sm"
                      variant="ghost"
                      className="size-6"
                      aria-label="刷新表情目录"
                      isDisabled={stickersLoading}
                      onPress={onReloadStickers}
                    >
                      <RefreshCw className={`size-3 ${stickersLoading ? 'animate-spin' : ''}`} />
                    </Button>
                    <Button
                      isIconOnly
                      size="sm"
                      variant="ghost"
                      className="size-6"
                      aria-label="关闭表情面板"
                      onPress={() => setStickerPickerOpen(false)}
                    >
                      <X className="size-3.5" />
                    </Button>
                  </div>
                </div>

                <Input
                  aria-label="筛选原生表情"
                  placeholder="搜索表情名称 / 修正者…"
                  value={stickerSearch}
                  onChange={(e) => setStickerSearch(e.target.value)}
                  className="h-8 text-xs"
                />

                {stickersLoading && stickers.length === 0 ? (
                  <div className="flex items-center justify-center gap-2 py-10 text-xs text-muted">
                    <Loader2 className="size-4 animate-spin" />
                    <span>正在加载原生表情目录…</span>
                  </div>
                ) : stickersError && stickers.length === 0 ? (
                  <div className="flex flex-col items-center justify-center gap-2 py-8 text-center">
                    <p className="text-xs text-muted">{stickersError}</p>
                    <Button size="sm" variant="secondary" onPress={onReloadStickers}>
                      重新获取目录
                    </Button>
                  </div>
                ) : filteredStickers.length === 0 ? (
                  <div className="py-8 text-center text-xs text-muted">
                    {stickers.length === 0 ? '暂无可用的原生聊天表情' : '未匹配到符合关键词的表情'}
                  </div>
                ) : (
                  <div className="grid max-h-[240px] grid-cols-4 gap-1.5 overflow-y-auto pr-1 cp-scroll">
                    {filteredStickers.map((sticker) => (
                      <button
                        key={sticker.id}
                        type="button"
                        data-testid={`sticker-option-${sticker.id}`}
                        title={sticker.name}
                        disabled={isSending}
                        onClick={() => {
                          setStickerPickerOpen(false)
                          onSendSticker(sticker)
                        }}
                        className="flex flex-col items-center gap-1 rounded-xl border border-transparent bg-surface-secondary/35 p-1.5 text-center transition-colors hover:border-accent/50 hover:bg-accent-soft/35 disabled:opacity-50 cursor-pointer"
                      >
                        <StickerGraphic iconUrl={sticker.icon_url} label={sticker.name} size="tile" />
                        <span className="w-full truncate text-[10px] leading-tight text-foreground/85">
                          {sticker.name}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            <div title="发送原生聊天表情" className="shrink-0">
              <Button
                isIconOnly
                size="sm"
                variant={stickerPickerOpen ? 'primary' : 'secondary'}
                className="size-9"
                data-testid="sticker-picker-toggle"
                aria-label="选择原生表情"
                isDisabled={isSending || isCompacting}
                onPress={() => setStickerPickerOpen((v) => !v)}
              >
                <Smile className="size-4" />
              </Button>
            </div>

            <div ref={contextAreaRef} className="relative shrink-0">
              {contextPopoverOpen && (
                <div
                  data-testid="context-usage-popover"
                  role="dialog"
                  aria-label="上下文用量与压缩"
                  style={{
                    backgroundColor: 'var(--skin-overlay-solid)',
                    ['--surface' as string]: 'var(--skin-overlay-solid)',
                    ['--surface-secondary' as string]: 'var(--skin-surface-sec-solid)',
                  }}
                  className="absolute bottom-full left-0 mb-2 z-50 w-[min(92vw,340px)] rounded-2xl border border-separator p-3.5 shadow-2xl space-y-3"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="text-xs font-semibold text-foreground">上下文用量</span>
                      {contextSnapshot?.has_summary && (
                        <Chip size="sm" variant="soft" color="accent" className="h-5 px-1.5 text-[10px]">
                          <Chip.Label>已含摘要</Chip.Label>
                        </Chip>
                      )}
                      {contextSnapshot?.estimated && (
                        <Chip size="sm" variant="soft" color="default" className="h-5 px-1.5 text-[10px]">
                          <Chip.Label>估算</Chip.Label>
                        </Chip>
                      )}
                    </div>
                    <div className="flex items-center gap-1">
                      <Button
                        isIconOnly
                        size="sm"
                        variant="ghost"
                        className="size-6"
                        aria-label="刷新上下文用量"
                        data-testid="refresh-context-btn"
                        isDisabled={contextLoading || isCompacting}
                        onPress={onRefreshContext}
                      >
                        <RefreshCw className={cn('size-3', contextLoading && 'animate-spin')} />
                      </Button>
                      <Button
                        isIconOnly
                        size="sm"
                        variant="ghost"
                        className="size-6"
                        aria-label="关闭上下文面板"
                        onPress={() => setContextPopoverOpen(false)}
                      >
                        <X className="size-3.5" />
                      </Button>
                    </div>
                  </div>

                  {contextSnapshot ? (
                    <div className="space-y-2.5">
                      <div className="space-y-1">
                        <div className="flex items-baseline justify-between text-xs">
                          <span className="font-mono font-semibold text-foreground tabular-nums">
                            {contextUsed.toLocaleString()} / {contextLimit.toLocaleString()}
                          </span>
                          <span className={cn('font-mono text-[11px] font-semibold tabular-nums', contextToneClass)}>
                            {contextPercent !== null ? `${contextPercent}%` : '--'}
                          </span>
                        </div>
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-surface-secondary">
                          <div
                            className={cn(
                              'h-full rounded-full transition-all',
                              contextPercent !== null && contextPercent >= 90
                                ? 'bg-danger'
                                : contextPercent !== null && contextPercent >= 70
                                  ? 'bg-warning'
                                  : 'bg-accent',
                            )}
                            style={{ width: `${Math.round(contextRatio * 100)}%` }}
                          />
                        </div>
                      </div>

                      <div className="grid grid-cols-3 gap-1.5 rounded-xl border border-separator/60 bg-surface-secondary/35 p-2 text-[11px]">
                        <div>
                          <div className="text-[10px] text-muted">预计占用</div>
                          <div className="font-mono font-semibold text-foreground tabular-nums" data-testid="ctx-used-tokens">
                            {contextUsed.toLocaleString()}
                          </div>
                        </div>
                        <div>
                          <div className="text-[10px] text-muted">上下文上限</div>
                          <div className="font-mono font-semibold text-foreground tabular-nums" data-testid="ctx-limit-tokens">
                            {contextLimit.toLocaleString()}
                          </div>
                        </div>
                        <div>
                          <div className="text-[10px] text-muted">回复预留</div>
                          <div className="font-mono font-semibold text-foreground tabular-nums" data-testid="ctx-reserved-tokens">
                            {contextReserved.toLocaleString()}
                          </div>
                        </div>
                      </div>
                      <p className="text-[10px] text-muted leading-tight">
                        预计占用已包含回复预留
                        {contextSnapshot.updated_at
                          ? ` · 更新于 ${new Date(contextSnapshot.updated_at * 1000).toLocaleTimeString([], {
                              hour: '2-digit',
                              minute: '2-digit',
                              second: '2-digit',
                            })}`
                          : ''}
                      </p>
                    </div>
                  ) : (
                    <div className="rounded-xl border border-dashed border-separator/80 bg-surface-secondary/25 px-3 py-2.5 text-[11px] text-muted">
                      {contextLoading ? '正在计算当前角色上下文用量…' : contextError || '暂未获取到上下文用量快照'}
                    </div>
                  )}

                  <div
                    data-testid="ctx-last-usage"
                    className="rounded-xl border border-separator/60 bg-surface-secondary/25 px-2.5 py-2 space-y-1"
                  >
                    <div className="text-[10px] font-medium text-muted">上次实际用量（最近一轮模型返回）</div>
                    {lastActualUsage ? (
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[11px] text-foreground tabular-nums">
                        {typeof lastActualUsage.input_tokens === 'number' && (
                          <span>输入 {lastActualUsage.input_tokens.toLocaleString()}</span>
                        )}
                        {typeof lastActualUsage.output_tokens === 'number' && (
                          <span>输出 {lastActualUsage.output_tokens.toLocaleString()}</span>
                        )}
                        {typeof lastActualUsage.reasoning_tokens === 'number' && (
                          <span>思考 {lastActualUsage.reasoning_tokens.toLocaleString()}</span>
                        )}
                      </div>
                    ) : (
                      <div className="text-[11px] text-muted">暂无本轮模型返回计数</div>
                    )}
                  </div>

                  <div className="flex items-center justify-between gap-2 pt-0.5">
                    <span className="text-[10px] text-muted font-mono">输入 /compact 也可压缩</span>
                    <Button
                      size="sm"
                      variant="secondary"
                      className="h-7 gap-1.5 px-2.5 text-xs shrink-0"
                      data-testid="compact-context-btn"
                      isDisabled={isCompacting || isSending}
                      onPress={onCompactContext}
                    >
                      {isCompacting ? (
                        <Loader2 className="size-3 animate-spin" />
                      ) : (
                        <Minimize2 className="size-3" />
                      )}
                      <span>{isCompacting ? '压缩中…' : '立即压缩'}</span>
                    </Button>
                  </div>
                </div>
              )}

              <div
                title={
                  isCompacting
                    ? '正在压缩上下文…'
                    : contextSnapshot
                      ? `预计占用 ${contextUsed.toLocaleString()} / ${contextLimit.toLocaleString()}（含预留 ${contextReserved.toLocaleString()}）`
                      : '查看上下文用量与手动压缩'
                }
              >
                <Button
                  size="sm"
                  variant={contextPopoverOpen ? 'primary' : 'secondary'}
                  className="h-9 gap-1.5 px-2.5 text-xs font-mono shrink-0"
                  data-testid="context-usage-trigger"
                  aria-label="查看上下文用量与压缩"
                  onPress={() => {
                    const next = !contextPopoverOpen
                    setContextPopoverOpen(next)
                    if (next) onRefreshContext()
                  }}
                >
                {isCompacting ? (
                  <>
                    <Loader2 className="size-3.5 animate-spin" />
                    <span data-testid="context-compacting-indicator">压缩中</span>
                  </>
                ) : (
                  <>
                    <svg className="size-4 -rotate-90" viewBox="0 0 16 16" aria-hidden="true">
                      <circle
                        cx="8"
                        cy="8"
                        r="6"
                        fill="none"
                        stroke="currentColor"
                        strokeOpacity="0.2"
                        strokeWidth="2"
                      />
                      <circle
                        cx="8"
                        cy="8"
                        r="6"
                        fill="none"
                        stroke="currentColor"
                        strokeWidth="2"
                        strokeLinecap="round"
                        strokeDasharray={ringCircumference}
                        strokeDashoffset={ringDashOffset}
                      />
                    </svg>
                    <span className={cn('text-[11px] tabular-nums', !contextPopoverOpen && contextToneClass)}>
                      {contextPercent !== null ? `${contextPercent}%` : '--'}
                    </span>
                  </>
                )}
                </Button>
              </div>
            </div>

            <textarea
              ref={chatInputRef}
              rows={1}
              data-testid="chat-message-input"
              aria-label={`向 ${selectedChar.char_name} 发送消息`}
              placeholder={`与 ${selectedChar.char_name} 对话…（Enter 发送，Shift+Enter 换行，/compact 压缩）`}
              value={inputText}
              onChange={(e) => setInputText(e.target.value)}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing || e.keyCode === 229) return
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  onSend()
                }
              }}
              disabled={isSending}
              className="flex-1 min-h-9 max-h-36 resize-none overflow-y-auto cp-scroll rounded-xl border border-separator bg-background px-3 py-2 text-xs leading-5 text-foreground placeholder:text-muted/60 focus:border-accent focus:outline-none disabled:opacity-50 transition-colors"
            />
            <div
              title={
                !chatThinkingSupported
                  ? '当前角色所用 API 协议不支持按请求切换思考'
                  : chatThinkingEnabled === true
                    ? '思考模式：开启（点击切换为关闭，单次有效不改档案）'
                    : chatThinkingEnabled === false
                      ? '思考模式：关闭（点击切换，单次有效不改档案）'
                      : '思考模式：沿用档案/服务默认（点击开启思考，单次有效不改档案）'
              }
              className="shrink-0"
            >
              <Button
                isIconOnly
                size="sm"
                variant={chatThinkingEnabled === true ? 'primary' : chatThinkingEnabled === false ? 'secondary' : 'ghost'}
                className={cn('size-9', chatThinkingEnabled === false && 'opacity-70')}
                data-testid="chat-thinking-toggle"
                data-thinking-state={
                  !chatThinkingSupported
                    ? 'unsupported'
                    : chatThinkingEnabled === null
                      ? 'default'
                      : chatThinkingEnabled
                        ? 'on'
                        : 'off'
                }
                aria-label={
                  chatThinkingEnabled === true
                    ? '切换思考模式：当前开启'
                    : chatThinkingEnabled === false
                      ? '切换思考模式：当前关闭'
                      : '切换思考模式：当前沿用默认'
                }
                isDisabled={isSending || !chatThinkingSupported}
                onPress={onToggleChatThinking}
              >
                <Brain className="size-4" />
              </Button>
            </div>
            <Button
              size="sm"
              variant="primary"
              className="h-9 px-4 gap-1.5 shrink-0"
              onPress={() => onSend()}
              isDisabled={isSending || isCompacting || !inputText.trim()}
            >
              <Send className="size-3.5" />
              <span>发送</span>
            </Button>
          </div>
        </Card>
      </div>
    </div>
  )
}
