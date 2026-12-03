import { useEffect, useRef, useState } from 'react'
import {
  Bot,
  Edit3,
  SlidersHorizontal,
  Trash2,
  Trophy,
  X,
} from 'lucide-react'
import {
  Button,
  Input,
  Label,
  Modal,
  Tabs,
  TextField,
} from '@heroui/react'
import { PageHeader } from '../components/kit'
import { confirmAction } from '../components/ConfirmDialog'
import { useServer } from '../lib/serverContext'
import { toast } from '../lib/toast'
import {
  clearAIChatHistory,
  compactAIChatContext,
  fetchAIChatActivity,
  fetchAIChatCalendar,
  fetchAIChatCharacters,
  fetchAIChatConfig,
  fetchAIChatContext,
  fetchAIChatHistory,
  fetchAIChatLeaderboards,
  fetchAIChatStickers,
  fetchApiModels,
  fetchApiProfiles,
  getSelectedSave,
  markAIChatActivityRead,
  refreshAIChatLeaderboards,
  sendAIChatMessage,
  testAIChatPlainReply,
  sendAIChatSticker,
  testAIChatConnection,
  triggerAIChatGreeting,
  updateAIChatGreetingSettings,
  updateAIChatPersona,
  updateApiProfiles,
  type AIChatActivityCharacter,
  type AIChatActivityData,
  type AIChatConfigData,
  type AIChatContextData,
  type AIChatLastUsage,
  type ApiProfile,
  type ApiProfiles,
  type CalendarData,
  type CharacterItem,
  type ChatHistoryMessage,
  type ChatStickerItem,
  type LeaderboardItem,
  type LeaderboardsData,
} from '../lib/api'
import {
  MAX_CONTEXT_WINDOW_TOKENS,
  MIN_CONTEXT_WINDOW_TOKENS,
  OFFLINE_CALENDAR,
  OFFLINE_CHARACTERS,
  OFFLINE_CONFIG,
  PROVIDER_PRESETS,
  getDefaultModelPool,
  loadStoredModelPool,
  mergeModelsIntoPool,
  saveStoredModelPool,
  type ModelPoolMap,
  type ProviderPreset,
} from './aichat/constants'
import AIChatWorkspace from './aichat/AIChatWorkspace'
import AIChatConfigPanel from './aichat/AIChatConfigPanel'
import AIChatLeaderboardsPanel from './aichat/AIChatLeaderboardsPanel'

export { ProviderLogo, BRAND_GEMINI_DATA_URI } from '../components/ProviderLogo'

type AIChatTabKey = 'chat' | 'config' | 'leaderboards'

export default function AIChatPanel() {
  const { activeUid, selectedSave } = useServer()

  const [activeTab, setActiveTab] = useState<AIChatTabKey>(() => {
    if (typeof window !== 'undefined') {
      const search = window.location.search
      const hash = window.location.hash
      const tabParam = new URLSearchParams(search).get('tab')
      if (
        new URLSearchParams(search).get('openConfig') === '1' ||
        tabParam === 'config' ||
        hash.includes('openConfig=1') ||
        hash.includes('tab=config')
      ) {
        return 'config'
      }
      if (tabParam === 'leaderboards' || hash.includes('tab=leaderboards')) {
        return 'leaderboards'
      }
    }
    return 'chat'
  })

  // 基础业务状态
  const [characters, setCharacters] = useState<CharacterItem[]>(OFFLINE_CHARACTERS)
  const [selectedChar, setSelectedChar] = useState<CharacterItem>(OFFLINE_CHARACTERS[0])
  const [calendar, setCalendar] = useState<CalendarData>(OFFLINE_CALENDAR)
  const [modelConfig, setModelConfig] = useState<AIChatConfigData>(OFFLINE_CONFIG)
  const [messages, setMessages] = useState<ChatHistoryMessage[]>([])
  const [stickers, setStickers] = useState<ChatStickerItem[]>([])
  const [stickersLoading, setStickersLoading] = useState(false)
  const [stickersError, setStickersError] = useState('')
  const [inputText, setInputText] = useState('')
  const [isSending, setIsSending] = useState(false)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [isTriggeringGreeting, setIsTriggeringGreeting] = useState(false)
  const [contextSnapshot, setContextSnapshot] = useState<AIChatContextData | null>(null)
  const [contextLoading, setContextLoading] = useState(false)
  const [contextError, setContextError] = useState('')
  const [activityByChar, setActivityByChar] = useState<Record<number, AIChatActivityCharacter>>({})
  const markedProactiveRef = useRef<Record<string, number>>({})
  const [lastActualUsage, setLastActualUsage] = useState<AIChatLastUsage | null>(null)
  const [isCompacting, setIsCompacting] = useState(false)

  // 人设调优 & 清空历史弹窗
  const [isPersonaModalOpen, setIsPersonaModalOpen] = useState(() => {
    if (typeof window !== 'undefined') {
      return (
        new URLSearchParams(window.location.search).get('openPersona') === '1' ||
        window.location.hash.includes('openPersona=1')
      )
    }
    return false
  })
  const [isClearModalOpen, setIsClearModalOpen] = useState(false)
  const [isClearing, setIsClearing] = useState(false)

  // 连通性与快速试聊状态
  const [isTestingConn, setIsTestingConn] = useState(false)
  const [connResult, setConnResult] = useState<{
    success?: boolean
    latency_ms?: number
    msg?: string
    error?: string | null
    provider?: string
    model?: string
  } | null>(null)
  const [testChatInput, setTestChatInput] = useState('')
  const [isTestChatSending, setIsTestChatSending] = useState(false)
  const [testChatError, setTestChatError] = useState('')
  const [testChatReply, setTestChatReply] = useState<{
    reply: string
    model: string
    latency_ms?: number
    thinking_enabled?: boolean | null
  } | null>(null)

  // API 档案与参数状态
  const [apiProfiles, setApiProfiles] = useState<ApiProfiles>({
    storage: 'database',
    active_id: '',
    profiles: [],
    routes: {},
  })
  const [selectedApi, setSelectedApi] = useState('')
  const [apiName, setApiName] = useState('默认API')
  const [apiBusy, setApiBusy] = useState(false)
  const [apiLoadError, setApiLoadError] = useState('')
  const [editProvider, setEditProvider] = useState(OFFLINE_CONFIG.provider)
  const [editType, setEditType] = useState(OFFLINE_CONFIG.type || 'gemini')
  const [editModel, setEditModel] = useState(OFFLINE_CONFIG.model)
  const [editBaseUrl, setEditBaseUrl] = useState(OFFLINE_CONFIG.base_url)
  const [editApiKey, setEditApiKey] = useState('')
  const [showApiKey, setShowApiKey] = useState(false)
  const [editTimeout, setEditTimeout] = useState(String(OFFLINE_CONFIG.timeout_seconds))
  const [editMaxTokens, setEditMaxTokens] = useState(String(OFFLINE_CONFIG.max_tokens))
  const [editTemp, setEditTemp] = useState(OFFLINE_CONFIG.temperature)
  const [editContextWindow, setEditContextWindow] = useState(String(OFFLINE_CONFIG.context_window_tokens))
  const [editSystemPrefix, setEditSystemPrefix] = useState(OFFLINE_CONFIG.system_prefix || '')
  const [editSupportsVision, setEditSupportsVision] = useState(Boolean(OFFLINE_CONFIG.supports_vision))
  const [editThinkingEnabled, setEditThinkingEnabled] = useState<boolean | null>(
    OFFLINE_CONFIG.thinking_enabled ?? null,
  )
  const [chatThinkingEnabled, setChatThinkingEnabled] = useState<boolean | null>(
    OFFLINE_CONFIG.thinking_enabled ?? null,
  )
  const [testChatThinkingEnabled, setTestChatThinkingEnabled] = useState<boolean | null>(
    OFFLINE_CONFIG.thinking_enabled ?? null,
  )
  const [visionReconfirmRequired, setVisionReconfirmRequired] = useState(false)
  const [modelPool, setModelPool] = useState<ModelPoolMap>(loadStoredModelPool)
  const [isSyncingModels, setIsSyncingModels] = useState(false)

  useEffect(() => {
    saveStoredModelPool(modelPool)
  }, [modelPool])

  const addModelToPool = (provider: string, model: string) => {
    const clean = model.trim()
    if (!clean) return
    setModelPool((prev) => mergeModelsIntoPool(prev, provider, [clean]))
  }

  const removeModelFromPool = (provider: string, model: string) => {
    const key = provider || 'custom'
    setModelPool((prev) => ({
      ...prev,
      [key]: (prev[key] || []).filter((m) => m !== model),
    }))
  }

  const resetModelPool = (provider: string) => {
    const defaults = getDefaultModelPool()
    const key = provider || 'custom'
    setModelPool((prev) => ({
      ...prev,
      [key]: [...(defaults[key] || [])],
    }))
    showToast('已恢复该厂商默认模型池')
  }

  // 公开模型榜单状态
  const [leaderboardsData, setLeaderboardsData] = useState<LeaderboardsData | null>(null)
  const [activeLeaderboardSourceId, setActiveLeaderboardSourceId] = useState<string>(() => {
    try {
      const searchStr = window.location.hash.includes('?') ? window.location.hash.split('?')[1] : window.location.search
      const params = new URLSearchParams(searchStr)
      return params.get('source') || 'eqbench_creative'
    } catch {
      return 'eqbench_creative'
    }
  })
  const [isRefreshingLeaderboard, setIsRefreshingLeaderboard] = useState(false)
  const [leaderboardErrors, setLeaderboardErrors] = useState<string[]>([])

  useEffect(() => {
    const sources = leaderboardsData?.sources || []
    if (sources.length && !sources.some((s) => s.id === activeLeaderboardSourceId)) {
      setActiveLeaderboardSourceId(sources[0].id)
    }
  }, [leaderboardsData, activeLeaderboardSourceId])

  // 人设编辑表单
  const [editingChar, setEditingChar] = useState<CharacterItem | null>(null)
  const [editCharName, setEditCharName] = useState(() => OFFLINE_CHARACTERS[0].char_name || '')
  const [editSign, setEditSign] = useState(() => OFFLINE_CHARACTERS[0].sign || '')
  const [editLocation, setEditLocation] = useState(() => OFFLINE_CHARACTERS[0].ip_location || '')
  const [editGreetingMsg, setEditGreetingMsg] = useState(() => OFFLINE_CHARACTERS[0].greeting_msg || '')
  const [editSystemPrompt, setEditSystemPrompt] = useState(() => OFFLINE_CHARACTERS[0].system_prompt || '')

  const chatScrollRef = useRef<HTMLDivElement>(null)

  const showToast = (text: string, type: 'success' | 'warning' = 'success') => {
    if (type === 'warning') toast.warning(text)
    else toast.success(text)
  }

  const activeTargetRef = useRef<{ uid: number; save: string; charId: number }>({
    uid: activeUid,
    save: selectedSave || getSelectedSave(),
    charId: selectedChar.char_id,
  })
  activeTargetRef.current = {
    uid: activeUid,
    save: selectedSave || getSelectedSave(),
    charId: selectedChar.char_id,
  }

  const normalizeUsage = (raw: unknown): AIChatLastUsage | null => {
    if (!raw || typeof raw !== 'object') return null
    const u = raw as Record<string, unknown>
    const hasNum = (v: unknown) => typeof v === 'number' && Number.isFinite(v)
    if (!hasNum(u.input_tokens) && !hasNum(u.output_tokens) && !hasNum(u.reasoning_tokens)) {
      return null
    }
    return {
      ...(hasNum(u.input_tokens) ? { input_tokens: u.input_tokens as number } : {}),
      ...(hasNum(u.output_tokens) ? { output_tokens: u.output_tokens as number } : {}),
      ...(hasNum(u.reasoning_tokens) ? { reasoning_tokens: u.reasoning_tokens as number } : {}),
    }
  }

  const isSameTarget = (uid: number, save: string, charId: number) =>
    activeTargetRef.current.uid === uid &&
    activeTargetRef.current.save === save &&
    activeTargetRef.current.charId === charId

  const loadContextSnapshot = async (
    charId: number,
    uid: number = activeUid,
    save: string = selectedSave || getSelectedSave(),
  ) => {
    setContextLoading(true)
    try {
      const res = await fetchAIChatContext(charId, uid)
      if (!isSameTarget(uid, save, charId)) return
      if (res.code === 0 && res.data) {
        setContextSnapshot(res.data)
        setContextError('')
      } else {
        setContextError(res.msg || '暂未获取到上下文用量')
      }
    } catch (error: any) {
      if (!isSameTarget(uid, save, charId)) return
      setContextError(error?.message || '上下文用量接口暂不可用')
    } finally {
      if (isSameTarget(uid, save, charId)) {
        setContextLoading(false)
      }
    }
  }

  useEffect(() => {
    if (chatScrollRef.current) {
      chatScrollRef.current.scrollTop = chatScrollRef.current.scrollHeight
    }
  }, [messages, isSending])

  const applyActivityData = (data: AIChatActivityData, uid: number, save: string) => {
    if (activeTargetRef.current.uid !== uid || activeTargetRef.current.save !== save) return
    const nextMap: Record<number, AIChatActivityCharacter> = {}
    for (const row of data.characters || []) {
      if (row && typeof row.char_id === 'number') {
        nextMap[row.char_id] = row
      }
    }
    setActivityByChar(nextMap)
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('aichat-activity-updated', {
          detail: { proactive_unread: data.proactive_unread ?? 0, uid, save },
        }),
      )
    }
  }

  const markProactiveRead = async (
    charId: number,
    throughMsgId: number,
    uid: number = activeUid,
    save: string = selectedSave || getSelectedSave(),
  ) => {
    if (!throughMsgId || throughMsgId <= 0) return
    const key = `${uid}:${save}:${charId}`
    if ((markedProactiveRef.current[key] || 0) >= throughMsgId) return
    markedProactiveRef.current[key] = throughMsgId
    try {
      const res = await markAIChatActivityRead(charId, throughMsgId, uid)
      if (res.code === 0 && res.data) {
        applyActivityData(res.data, uid, save)
      }
    } catch {
      delete markedProactiveRef.current[key]
    }
  }

  const loadHistory = async (
    charId: number,
    uid: number = activeUid,
    save: string = selectedSave || getSelectedSave(),
  ) => {
    try {
      const res = await fetchAIChatHistory(charId, 50, uid)
      if (!isSameTarget(uid, save, charId)) return
      const list = res?.data?.messages || (res as any)?.data?.history
      if (res.code === 0 && Array.isArray(list)) {
        setMessages(list)
        let maxProactiveId = 0
        for (const m of list) {
          if (typeof m.proactive_message_id === 'number' && m.proactive_message_id > maxProactiveId) {
            maxProactiveId = m.proactive_message_id
          }
        }
        if (maxProactiveId > 0 && activeTab === 'chat') {
          void markProactiveRead(charId, maxProactiveId, uid, save)
        }
      }
    } catch (error: any) {
      if (!isSameTarget(uid, save, charId)) return
      setMessages([])
      showToast(error?.message || '读取服务端会话历史失败', 'warning')
    }
  }

  const loadActivity = async (
    uid: number = activeUid,
    save: string = selectedSave || getSelectedSave(),
    syncCurrentChat: boolean = false,
  ) => {
    try {
      const res = await fetchAIChatActivity(uid)
      if (activeTargetRef.current.uid !== uid || activeTargetRef.current.save !== save) return
      if (res.code === 0 && res.data) {
        applyActivityData(res.data, uid, save)
        if (syncCurrentChat && activeTab === 'chat') {
          const curCharId = activeTargetRef.current.charId
          const curAct = (res.data.characters || []).find((c) => c.char_id === curCharId)
          if (curAct && curAct.proactive_unread > 0 && curAct.latest_proactive_msg_id > 0) {
            void loadHistory(curCharId, uid, save)
            void loadContextSnapshot(curCharId, uid, save)
          }
        }
      }
    } catch {
      // 旧内核尚未切换时静默降级
    }
  }

  const loadStickers = async () => {
    setStickersLoading(true)
    setStickersError('')
    try {
      const res = await fetchAIChatStickers(activeUid)
      const rawList = res?.data?.stickers ?? (res as any)?.stickers
      if (Array.isArray(rawList)) {
        setStickers(rawList)
      } else {
        setStickers([])
      }
    } catch (error: any) {
      setStickersError(error?.message || '原生表情目录暂未就绪')
    } finally {
      setStickersLoading(false)
    }
  }

  const loadAllData = async () => {
    const reqUid = activeUid
    const reqSave = selectedSave || getSelectedSave()
    let targetCharId = selectedChar.char_id
    setIsRefreshing(true)
    try {
      void fetchAIChatLeaderboards().then((lbRes) => {
        if (lbRes.code === 0 && lbRes.data) setLeaderboardsData(lbRes.data)
      })
      void loadStickers()

      const [charRes, calRes, cfgRes] = await Promise.allSettled([
        fetchAIChatCharacters(reqUid),
        fetchAIChatCalendar(reqUid),
        fetchAIChatConfig(),
      ])

      if (charRes.status === 'fulfilled' && charRes.value.code === 0 && charRes.value.data?.characters) {
        setCharacters(charRes.value.data.characters)
        const current =
          charRes.value.data.characters.find((c) => c.char_id === selectedChar.char_id) ||
          charRes.value.data.characters[0]
        if (current) {
          targetCharId = current.char_id
          setSelectedChar(current)
          activeTargetRef.current = { uid: reqUid, save: reqSave, charId: targetCharId }
        }
      }

      if (calRes.status === 'fulfilled' && calRes.value.code === 0 && calRes.value.data) {
        setCalendar(calRes.value.data)
      }

      if (cfgRes.status === 'fulfilled' && cfgRes.value.code === 0 && cfgRes.value.data) {
        const d = cfgRes.value.data
        setModelConfig(d)
        let targetProvider = d.provider || 'gemini'
        let providerOverridden = false
        if (typeof window !== 'undefined') {
          const params = new URLSearchParams(window.location.search)
          const hash = window.location.hash
          for (const p of ['openai', 'claude', 'anthropic', 'deepseek', 'gemini', 'ollama', 'custom']) {
            if (params.get('provider') === p || hash.includes(`provider=${p}`)) {
              targetProvider = p === 'claude' ? 'anthropic' : p
              providerOverridden = targetProvider !== d.provider
              break
            }
          }
        }
        setEditProvider(targetProvider)
        const targetPreset = PROVIDER_PRESETS.find((p) => p.id === targetProvider)
        if (providerOverridden && targetPreset) {
          setEditType(targetPreset.type)
          setEditModel(targetPreset.defaultModel)
          setEditBaseUrl(targetPreset.defaultBaseUrl)
          setEditSupportsVision(false)
          setVisionReconfirmRequired(true)
        } else {
          setEditType(d.type || targetPreset?.type || 'openai')
          setEditModel(d.model || targetPreset?.defaultModel || 'gemini-3.8-flash')
          setEditBaseUrl(d.base_url || targetPreset?.defaultBaseUrl || '')
          setEditSupportsVision(d.supports_vision === true)
          setVisionReconfirmRequired(false)
        }
        setEditTimeout(String(d.timeout_seconds || 30))
        setEditMaxTokens(String(d.max_tokens || 1024))
        setEditTemp(d.temperature ?? OFFLINE_CONFIG.temperature)
        setEditContextWindow(String(d.context_window_tokens ?? OFFLINE_CONFIG.context_window_tokens))
        setEditSystemPrefix(d.system_prefix || '')
      }

      const apis = await fetchApiProfiles()
      if (apis.code !== 0 || !apis.data || !Array.isArray(apis.data.profiles)) {
        throw new Error(apis.msg || '读取存档 API 配置失败')
      }
      setApiLoadError('')
      setApiProfiles(apis.data)
      setSelectedApi(apis.data.active_id)
      const activeProfile = apis.data.profiles.find((p) => p.id === apis.data.active_id)
      setApiName(activeProfile?.name || '默认API')
      if (activeProfile) {
        setEditType((prevType) => activeProfile.type || prevType)
        setEditSupportsVision(activeProfile.supports_vision === true)
        const activeThinking =
          (!activeProfile.type || activeProfile.type === 'openai') &&
          typeof activeProfile.thinking_enabled === 'boolean'
            ? activeProfile.thinking_enabled
            : null
        setEditThinkingEnabled(activeThinking)
        setTestChatThinkingEnabled(activeThinking)
        setVisionReconfirmRequired(false)
      }
      syncChatThinkingFromProfiles(targetCharId, apis.data)
      setEditApiKey('')
      setModelPool((prev) => {
        let next = prev
        for (const p of apis.data.profiles) {
          if (p.model) {
            next = mergeModelsIntoPool(next, p.provider, [p.model])
          }
        }
        return next
      })

      void loadHistory(targetCharId, reqUid, reqSave)
      void loadContextSnapshot(targetCharId, reqUid, reqSave)
      void loadActivity(reqUid, reqSave, false)
    } catch (error: any) {
      setApiLoadError(error?.message || '无法读取当前存档的 API 配置，请刷新重试')
    } finally {
      setIsRefreshing(false)
    }
  }

  useEffect(() => {
    setLastActualUsage(null)
    setContextSnapshot(null)
    setContextError('')
    setActivityByChar({})
    markedProactiveRef.current = {}
    void loadAllData()
  }, [activeUid, selectedSave])

  useEffect(() => {
    if (!activeUid) return
    const reqUid = activeUid
    const reqSave = selectedSave || getSelectedSave()
    const timer = window.setInterval(() => {
      void loadActivity(reqUid, reqSave, activeTab === 'chat')
    }, 8000)
    return () => window.clearInterval(timer)
  }, [activeUid, selectedSave, activeTab])

  const resolveCharProfile = (charId: number, store: ApiProfiles = apiProfiles) => {
    const boundId = store.routes?.[String(charId)] || store.active_id
    return (
      store.profiles.find((p) => p.id === boundId) ||
      store.profiles.find((p) => p.id === store.active_id)
    )
  }

  const syncChatThinkingFromProfiles = (charId: number, store: ApiProfiles = apiProfiles) => {
    const prof = resolveCharProfile(charId, store)
    const supported = !prof?.type || prof.type === 'openai'
    setChatThinkingEnabled(supported && typeof prof?.thinking_enabled === 'boolean' ? prof.thinking_enabled : null)
  }

  const chatResolvedProfile = resolveCharProfile(selectedChar.char_id, apiProfiles)
  const chatThinkingSupported = !chatResolvedProfile?.type || chatResolvedProfile.type === 'openai'

  const handleToggleChatThinking = () => {
    if (!chatThinkingSupported) return
    const defaultVal =
      typeof chatResolvedProfile?.thinking_enabled === 'boolean' ? chatResolvedProfile.thinking_enabled : null
    setChatThinkingEnabled((prev) => {
      if (defaultVal === null) {
        if (prev === null) return true
        if (prev === true) return false
        return null
      }
      return prev === true ? false : true
    })
  }

  const handleSelectChar = (char: CharacterItem) => {
    const reqUid = activeUid
    const reqSave = selectedSave || getSelectedSave()
    activeTargetRef.current = { uid: reqUid, save: reqSave, charId: char.char_id }
    setSelectedChar(char)
    setContextSnapshot(null)
    setContextError('')
    setLastActualUsage(null)
    syncChatThinkingFromProfiles(char.char_id, apiProfiles)
    void loadHistory(char.char_id, reqUid, reqSave)
    void loadContextSnapshot(char.char_id, reqUid, reqSave)
    const charAct = activityByChar[char.char_id]
    if (charAct && charAct.proactive_unread > 0 && charAct.latest_proactive_msg_id > 0) {
      void markProactiveRead(char.char_id, charAct.latest_proactive_msg_id, reqUid, reqSave)
    }
  }

  const handleCompactContext = async () => {
    if (!selectedChar || isCompacting || isSending) return
    const reqUid = activeUid
    const reqSave = selectedSave || getSelectedSave()
    const reqCharId = selectedChar.char_id
    setIsCompacting(true)
    try {
      const res = await compactAIChatContext(reqCharId, reqUid)
      if (!isSameTarget(reqUid, reqSave, reqCharId)) return
      if (res.code === 0 && res.data) {
        setContextSnapshot(res.data)
        setContextError('')
        showToast(`已压缩「${selectedChar.char_name}」的上下文记忆`)
        await loadContextSnapshot(reqCharId, reqUid, reqSave)
      } else {
        showToast(res.msg || '上下文压缩失败', 'warning')
      }
    } catch (error: any) {
      if (isSameTarget(reqUid, reqSave, reqCharId)) {
        showToast(error?.message || '上下文压缩请求失败', 'warning')
      }
    } finally {
      setIsCompacting(false)
    }
  }

  const handleSend = async (customContent?: string) => {
    const textToSend = (customContent ?? inputText).trim()
    if (!textToSend || isSending || isCompacting) return

    if (textToSend === '/compact') {
      if (!customContent) setInputText('')
      void handleCompactContext()
      return
    }

    const reqUid = activeUid
    const reqSave = selectedSave || getSelectedSave()
    const reqCharId = selectedChar.char_id
    const tempId = Date.now()
    const tempUserMsg: ChatHistoryMessage = {
      id: tempId,
      char_id: reqCharId,
      role: 'user',
      content: textToSend,
      send_status: 'sending',
      timestamp: Math.floor(Date.now() / 1000),
    }

    setMessages((prev) => [...prev, tempUserMsg])
    if (!customContent) setInputText('')
    setIsSending(true)

    try {
      const thinkingToSend =
        chatThinkingSupported && typeof chatThinkingEnabled === 'boolean' ? chatThinkingEnabled : undefined
      const res = await sendAIChatMessage(reqCharId, textToSend, reqUid, thinkingToSend)
      if (res.code === 0 && res.data) {
        if (isSameTarget(reqUid, reqSave, reqCharId)) {
          setMessages((prev) =>
            prev
              .map((m) => (m.id === tempId ? { ...m, send_status: 'sent' as const } : m))
              .concat({
                id: tempId + 1,
                char_id: reqCharId,
                role: 'assistant',
                content: res.data.reply || res.data.content || '',
                message_type: res.data.message_type,
                sticker_id: res.data.sticker_id,
                thinking_enabled: typeof res.data.thinking_enabled === 'boolean' ? res.data.thinking_enabled : null,
                timestamp: Math.floor(Date.now() / 1000),
                model: res.data.model || modelConfig.model,
                latency_ms: res.data.latency_ms,
                is_fallback: Boolean(res.data.is_fallback),
                ...(Array.isArray(res.data.mail_records) ? { mail_records: res.data.mail_records } : {}),
                ...(Array.isArray(res.data.tool_trace) ? { tool_trace: res.data.tool_trace } : {}),
              }),
          )
          setLastActualUsage(normalizeUsage(res.data.usage))
          void loadContextSnapshot(reqCharId, reqUid, reqSave)
          void loadActivity(reqUid, reqSave, false)
        }
        if (res.data.is_fallback && res.data.fallback_reason) {
          showToast(`模型本轮未返回回复：${res.data.fallback_reason}`, 'warning')
        }
      } else {
        setMessages((prev) => prev.map((m) => (m.id === tempId ? { ...m, send_status: 'failed' as const } : m)))
        showToast(res.msg || '大模型回复生成失败，请检查端点配置', 'warning')
      }
    } catch (error: any) {
      setMessages((prev) => prev.map((m) => (m.id === tempId ? { ...m, send_status: 'failed' as const } : m)))
      showToast(error?.message || '网络连接超时，大模型未响应', 'warning')
    } finally {
      setIsSending(false)
    }
  }

  const handleSendSticker = async (sticker: ChatStickerItem) => {
    if (!selectedChar || isSending || isCompacting) return
    const reqUid = activeUid
    const reqSave = selectedSave || getSelectedSave()
    const reqCharId = selectedChar.char_id
    const tempId = Date.now()
    const tempStickerMsg: ChatHistoryMessage = {
      id: tempId,
      char_id: reqCharId,
      role: 'user',
      message_type: 2,
      sticker_id: sticker.id,
      sticker_name: sticker.name,
      sticker_icon_url: sticker.icon_url,
      content: `[表情: ${sticker.name}]`,
      send_status: 'sending',
      timestamp: Math.floor(Date.now() / 1000),
    }

    setMessages((prev) => [...prev, tempStickerMsg])
    setIsSending(true)

    try {
      const thinkingToSend =
        chatThinkingSupported && typeof chatThinkingEnabled === 'boolean' ? chatThinkingEnabled : undefined
      const res = await sendAIChatSticker(reqCharId, sticker.id, reqUid, thinkingToSend)
      if (res.code === 0 && res.data) {
        if (isSameTarget(reqUid, reqSave, reqCharId)) {
          setMessages((prev) =>
            prev
              .map((m) => (m.id === tempId ? { ...m, send_status: 'sent' as const } : m))
              .concat({
                id: tempId + 1,
                char_id: reqCharId,
                role: 'assistant',
                content: res.data.reply || res.data.content || '',
                message_type: res.data.message_type,
                sticker_id: res.data.sticker_id,
                input_mode: res.data.input_mode === 'vision' ? 'vision' : 'text',
                vision_fallback: Boolean(res.data.vision_fallback),
                thinking_enabled: typeof res.data.thinking_enabled === 'boolean' ? res.data.thinking_enabled : null,
                timestamp: Math.floor(Date.now() / 1000),
                model: res.data.model || modelConfig.model,
                latency_ms: res.data.latency_ms,
                is_fallback: Boolean(res.data.is_fallback),
                ...(Array.isArray(res.data.mail_records) ? { mail_records: res.data.mail_records } : {}),
                ...(Array.isArray(res.data.tool_trace) ? { tool_trace: res.data.tool_trace } : {}),
              }),
          )
          setLastActualUsage(normalizeUsage(res.data.usage))
          void loadContextSnapshot(reqCharId, reqUid, reqSave)
          void loadActivity(reqUid, reqSave, false)
        }
        if (res.data.vision_fallback) {
          showToast(`表情「${sticker.name}」视觉发图未成功，已改用文字输入`, 'warning')
        } else if (res.data.input_mode === 'vision') {
          showToast(`已通过视觉通道发送表情「${sticker.name}」`)
        } else {
          showToast(`已发送表情「${sticker.name}」`)
        }
      } else {
        setMessages((prev) => prev.map((m) => (m.id === tempId ? { ...m, send_status: 'failed' as const } : m)))
        showToast(res.msg || `表情「${sticker.name}」发送失败`, 'warning')
      }
    } catch (error: any) {
      setMessages((prev) => prev.map((m) => (m.id === tempId ? { ...m, send_status: 'failed' as const } : m)))
      showToast(error?.message || `发送表情「${sticker.name}」失败`, 'warning')
    } finally {
      setIsSending(false)
    }
  }

  const handleProceedClearSecondConfirm = () => {
    if (!selectedChar || isClearing) return
    const targetChar = selectedChar
    setIsClearModalOpen(false)
    void confirmAction({
      title: '最终确认：永久清空对话记忆',
      message: (
        <>
          即将彻底删除与「<strong>{targetChar.char_name}</strong>」的全部服务端聊天记录、上下文压缩摘要与对话缓存。
        </>
      ),
      detail: '此操作不可恢复，不会退回或撤回已发送的游戏邮件。请再次确认是否执行清空？',
      confirmText: '确认永久清空',
      tone: 'danger',
      onConfirm: () => handleConfirmClear(),
    })
  }

  const handleConfirmClear = async () => {
    setIsClearing(true)
    try {
      const res = await clearAIChatHistory(selectedChar.char_id, activeUid)
      if (res.code === 0) {
        setMessages([])
        setLastActualUsage(null)
        setContextSnapshot(null)
        setIsClearModalOpen(false)
        showToast(`已成功清空与「${selectedChar.char_name}」的服务端会话记忆`)
        void loadAllData()
      } else {
        showToast(res.msg || '清空历史失败', 'warning')
      }
    } catch (error: any) {
      showToast(error?.message || '清空历史失败', 'warning')
    } finally {
      setIsClearing(false)
    }
  }

  const handleUpdateGreeting = async (charId: number, mode: 'all' | 'holiday' | 'birthday' | 'none') => {
    try {
      const res = await updateAIChatGreetingSettings(charId, mode, activeUid)
      if (res.code === 0) {
        setCharacters((prev) => prev.map((c) => (c.char_id === charId ? { ...c, greeting_mode: mode } : c)))
        if (selectedChar.char_id === charId) {
          setSelectedChar((prev) => ({ ...prev, greeting_mode: mode }))
        }
        showToast('问候触发策略已更新')
      }
    } catch (error: any) {
      showToast(error?.message || '更新问候策略失败', 'warning')
    }
  }

  const handleOpenPersona = (char: CharacterItem) => {
    setEditingChar(char)
    setEditCharName(char.char_name)
    setEditSign(char.sign || '')
    setEditLocation(char.ip_location || char.location || '')
    setEditGreetingMsg(char.greeting_msg || '')
    setEditSystemPrompt(char.system_prompt || '')
    setIsPersonaModalOpen(true)
  }

  const handleSavePersona = async () => {
    if (!editingChar) return
    try {
      const res = await updateAIChatPersona({
        char_id: editingChar.char_id,
        char_name: editCharName,
        sign: editSign,
        ip_location: editLocation,
        greeting_msg: editGreetingMsg,
        system_prompt: editSystemPrompt,
      })
      if (res.code === 0) {
        setCharacters((prev) =>
          prev.map((c) =>
            c.char_id === editingChar.char_id
              ? {
                  ...c,
                  char_name: editCharName,
                  name: editCharName,
                  sign: editSign,
                  ip_location: editLocation,
                  location: editLocation,
                  greeting_msg: editGreetingMsg,
                  system_prompt: editSystemPrompt,
                }
              : c,
          ),
        )
        if (selectedChar.char_id === editingChar.char_id) {
          setSelectedChar((prev) => ({
            ...prev,
            char_name: editCharName,
            name: editCharName,
            sign: editSign,
            ip_location: editLocation,
            location: editLocation,
            greeting_msg: editGreetingMsg,
            system_prompt: editSystemPrompt,
          }))
        }
        setIsPersonaModalOpen(false)
        showToast(`修正者「${editCharName}」人设已更新`)
      }
    } catch (error: any) {
      showToast(error?.message || '保存修正者人设失败', 'warning')
    }
  }

  const handleTriggerGreetingAction = async () => {
    setIsTriggeringGreeting(true)
    try {
      const res = await triggerAIChatGreeting(activeUid)
      if (res.code === 0 && res.data) {
        showToast(
          `全服问候派发成功：生成 ${res.data.generated_mails_count} 封专属节日/生日信件并送达收件箱`,
          'success',
        )
      } else {
        showToast(res.msg || '问候触发未产生新邮件（今日可能已下发或无符合条件角色）', 'warning')
      }
    } catch (error: any) {
      showToast(error?.message || '触发节日问候调度异常', 'warning')
    } finally {
      setIsTriggeringGreeting(false)
    }
  }

  const resetVisionOnConfigShift = () => {
    setEditSupportsVision(false)
    setEditThinkingEnabled(null)
    setVisionReconfirmRequired(true)
  }

  const handleTypeChange = (nextType: string) => {
    if (nextType !== editType) {
      resetVisionOnConfigShift()
    }
    if (nextType !== 'openai') {
      setEditThinkingEnabled(null)
    }
    setEditType(nextType)
  }

  const handleModelChange = (nextModel: string) => {
    if (nextModel !== editModel) {
      resetVisionOnConfigShift()
    }
    setEditModel(nextModel)
  }

  const handleBaseUrlChange = (nextBaseUrl: string) => {
    if (nextBaseUrl !== editBaseUrl) {
      resetVisionOnConfigShift()
    }
    setEditBaseUrl(nextBaseUrl)
  }

  const handleToggleSupportsVision = (next: boolean) => {
    setEditSupportsVision(next)
    setVisionReconfirmRequired(false)
  }

  const handleSelectPreset = (preset: ProviderPreset) => {
    const nextUrl = preset.defaultBaseUrl || editBaseUrl
    const nextModel = preset.defaultModel || editModel
    if (
      preset.id !== editProvider ||
      preset.type !== editType ||
      nextUrl !== editBaseUrl ||
      nextModel !== editModel
    ) {
      resetVisionOnConfigShift()
    }
    if (preset.id !== editProvider) setEditApiKey('')
    setEditProvider(preset.id)
    setEditType(preset.type)
    if (preset.defaultBaseUrl) setEditBaseUrl(preset.defaultBaseUrl)
    if (preset.defaultModel) setEditModel(preset.defaultModel)
  }

  const handleSyncModels = async () => {
    const saved = apiProfiles.profiles.find((profile) => profile.id === selectedApi)
    if (!saved || saved.provider !== editProvider || saved.base_url !== editBaseUrl || editApiKey.trim()) {
      showToast('请先保存当前 API 配置，再同步模型', 'warning')
      return
    }
    const sourceSave = getSelectedSave()
    setIsSyncingModels(true)
    try {
      const { data } = await fetchApiModels(saved.id)
      if (getSelectedSave() !== sourceSave) return
      if (!data.models.length) {
        toast.info('该 API 暂未返回可用模型')
        return
      }
      setModelPool((previous) => mergeModelsIntoPool(previous, data.provider, data.models))
      showToast(`已同步 ${data.models.length} 个模型到模型池`, 'success')
    } catch (error) {
      if (getSelectedSave() === sourceSave) {
        showToast(error instanceof Error ? error.message : '读取模型清单失败', 'warning')
      }
    } finally {
      setIsSyncingModels(false)
    }
  }

  const handleTestConnAction = async () => {
    const saved = apiProfiles.profiles.find((p) => p.id === selectedApi)
    if (
      !saved ||
      saved.provider !== editProvider ||
      (saved.type && saved.type !== editType) ||
      saved.model !== editModel ||
      saved.base_url !== editBaseUrl ||
      editApiKey.trim()
    ) {
      showToast('请先保存当前 API 配置，再发起连通测试', 'warning')
      return
    }
    setIsTestingConn(true)
    setConnResult(null)
    try {
      const res = await testAIChatConnection(editProvider, selectedApi || undefined)
      if (res.code === 0 && res.data) {
        setConnResult({
          success: res.data.success,
          latency_ms: res.data.latency_ms,
          msg: res.data.reply ? `端点握手成功 · Echo: "${res.data.reply}"` : '连接探测成功 (HTTP 200 OK)',
          error: res.data.error,
          model: res.data.model,
          provider: res.data.provider,
        })
        if (res.data.success) {
          showToast(`端点探测成功，响应耗时 ${res.data.latency_ms} ms`)
        } else {
          showToast(`端点诊断未通过: ${res.data.error || '无法连通'}`, 'warning')
        }
      } else {
        setConnResult({ success: false, msg: res.msg || '连通性测试未响应' })
        showToast(res.msg || '连通性测试未响应', 'warning')
      }
    } catch (error: any) {
      setConnResult({ success: false, msg: error?.message || '网络请求失败' })
      showToast('网络请求异常，无法完成诊断', 'warning')
    } finally {
      setIsTestingConn(false)
    }
  }

  const handleTestChatSend = async () => {
    const q = testChatInput.trim()
    if (isTestChatSending || !selectedApi || !q) return
    setTestChatError('')
    setTestChatReply(null)
    setIsTestChatSending(true)
    try {
      const savedProfile = apiProfiles.profiles.find((p) => p.id === selectedApi)
      const savedType = savedProfile?.type || editType
      const supported = !savedType || savedType === 'openai'
      const thinkingToSend =
        supported && typeof testChatThinkingEnabled === 'boolean' ? testChatThinkingEnabled : undefined
      const res = await testAIChatPlainReply(selectedApi, q, thinkingToSend)
      if (res.code === 0 && res.data) {
        setTestChatReply({
          reply: res.data.reply,
          model: res.data.model,
          latency_ms: res.data.latency_ms,
          thinking_enabled:
            typeof res.data.thinking_enabled === 'boolean' ? res.data.thinking_enabled : thinkingToSend ?? null,
        })
      }
    } catch (error: any) {
      setTestChatError(error?.status === 504 ? '等待内核回复超时，请检查运行日志。' : (error?.message || '试聊请求失败'))
    } finally {
      setIsTestChatSending(false)
    }
  }

  const handleSaveModelAction = async () => {
    if (apiBusy) return
    const timeout = Number(editTimeout.trim())
    if (!/^\d+$/.test(editTimeout.trim()) || !Number.isSafeInteger(timeout) || timeout < 1) {
      showToast('模型等待时间须为正整数秒', 'warning')
      return
    }
    const contextWindow = Number(editContextWindow)
    if (!Number.isSafeInteger(contextWindow) ||
        contextWindow < MIN_CONTEXT_WINDOW_TOKENS || contextWindow > MAX_CONTEXT_WINDOW_TOKENS) {
      showToast('上下文窗口须为 2,048 至 2,000,000 Token 的整数', 'warning')
      return
    }
    setApiBusy(true)
    try {
      const effectiveType = editType || PROVIDER_PRESETS.find((p) => p.id === editProvider)?.type || 'openai'
      const payload: Record<string, unknown> = {
        action: 'save',
        name: apiName,
        ...(selectedApi ? { id: selectedApi } : {}),
        provider: editProvider,
        type: effectiveType,
        model: editModel,
        base_url: editBaseUrl,
        supports_vision: editSupportsVision,
        thinking_enabled: effectiveType === 'openai' ? editThinkingEnabled : null,
        timeout_seconds: timeout,
        max_tokens: parseInt(editMaxTokens, 10) || 1024,
        temperature: editTemp,
        context_window_tokens: contextWindow,
        system_prefix: editSystemPrefix,
      }
      if (editApiKey.trim()) {
        payload.api_key = editApiKey.trim()
      }
      const res = await updateApiProfiles(payload)
      if (res.code !== 0 || !res.data || !Array.isArray(res.data.profiles)) {
        throw new Error(res.msg || 'API 配置保存失败')
      }
      setApiLoadError('')
      setApiProfiles(res.data)
      const saved = res.data.profiles.find((p) => p.id === selectedApi) || res.data.profiles[res.data.profiles.length - 1]
      if (saved) {
        setSelectedApi(saved.id)
        setEditType(saved.type || editType)
        setEditSupportsVision(saved.supports_vision === true)
        const savedThinking =
          (!saved.type || saved.type === 'openai') && typeof saved.thinking_enabled === 'boolean'
            ? saved.thinking_enabled
            : null
        setEditThinkingEnabled(savedThinking)
        setTestChatThinkingEnabled(savedThinking)
      }
      setVisionReconfirmRequired(false)
      const current = res.data.profiles.find((p) => p.id === res.data.active_id)
      if (current) setModelConfig(current)
      syncChatThinkingFromProfiles(selectedChar.char_id, res.data)
      addModelToPool(editProvider, editModel)
      setEditApiKey('')
      showToast('API 配置已保存到当前存档')
    } catch (error: any) {
      showToast(error?.message || '大模型参数保存失败', 'warning')
    } finally {
      setApiBusy(false)
    }
  }

  const chooseApi = (profile?: ApiProfile) => {
    const nextProvider = profile?.provider || 'deepseek'
    const fallbackType = PROVIDER_PRESETS.find((p) => p.id === nextProvider)?.type || 'openai'
    const nextType = profile?.type || fallbackType
    const nextThinking =
      nextType === 'openai' && typeof profile?.thinking_enabled === 'boolean' ? profile.thinking_enabled : null
    setConnResult(null)
    setTestChatReply(null)
    setTestChatError('')
    setSelectedApi(profile?.id || '')
    setApiName(profile?.name || '新API')
    setEditApiKey('')
    setEditProvider(nextProvider)
    setEditType(nextType)
    setEditModel(profile?.model || 'deepseek-flash')
    setEditBaseUrl(profile?.base_url || 'https://api.deepseek.com/v1')
    setEditSupportsVision(profile?.supports_vision === true)
    setEditThinkingEnabled(nextThinking)
    setTestChatThinkingEnabled(nextThinking)
    setVisionReconfirmRequired(false)
    setEditTimeout(String(profile?.timeout_seconds ?? 30))
    setEditMaxTokens(String(profile?.max_tokens ?? 1000))
    setEditTemp(profile?.temperature ?? OFFLINE_CONFIG.temperature)
    setEditContextWindow(String(profile?.context_window_tokens ?? OFFLINE_CONFIG.context_window_tokens))
    setEditSystemPrefix(profile?.system_prefix ?? modelConfig.system_prefix ?? '')
  }

  const apiAction = async (payload: Record<string, unknown>) => {
    if (apiBusy) return
    setApiBusy(true)
    try {
      const res = await updateApiProfiles(payload)
      if (res.code !== 0 || !res.data || !Array.isArray(res.data.profiles)) {
        throw new Error(res.msg || 'API 设置未保存')
      }
      setApiLoadError('')
      setApiProfiles(res.data)
      if (payload.clear_key) setEditApiKey('')
      const current = res.data.profiles.find((p) => p.id === res.data.active_id)
      if (current) setModelConfig(current)
      if (payload.action === 'remove' || payload.action === 'activate') chooseApi(current)
      syncChatThinkingFromProfiles(selectedChar.char_id, res.data)
      showToast(payload.action === 'activate' ? '默认 API 已切换并立即生效' : '当前存档 API 设置已更新')
    } catch (e: any) {
      showToast(e.message, 'warning')
    } finally {
      setApiBusy(false)
    }
  }

  const handleRefreshLeaderboards = async () => {
    setIsRefreshingLeaderboard(true)
    try {
      const res = await refreshAIChatLeaderboards()
      if (res.code === 0 && res.data?.data) {
        setLeaderboardsData(res.data.data)
        setLeaderboardErrors(res.data.errors || [])
        if (!res.data.success) {
          showToast('本次未获取到新数据，保留原有缓存', 'warning')
        } else if (res.data.errors?.length) {
          showToast(`已更新 ${res.data.updated_sources} 个来源，部分来源未完成`, 'warning')
        } else {
          showToast(`已更新 ${res.data.updated_sources} 个来源`, 'success')
        }
      } else {
        setLeaderboardErrors([res.msg || '排行榜刷新失败'])
        showToast(res.msg || '排行榜刷新失败', 'warning')
      }
    } catch {
      setLeaderboardErrors(['请求失败，当前展示内容保持不变'])
      showToast('请求失败，当前展示内容保持不变', 'warning')
    } finally {
      setIsRefreshingLeaderboard(false)
    }
  }

  const handleApplyLeaderboardModel = (item: LeaderboardItem) => {
    let prov = item.provider || 'custom'
    if (!['ollama', 'openai', 'anthropic', 'gemini', 'deepseek'].includes(prov)) {
      prov = 'custom'
    }
    const targetPreset = PROVIDER_PRESETS.find((p) => p.id === prov)
    const nextType = targetPreset?.type || 'openai'
    const nextBaseUrl = targetPreset?.defaultBaseUrl || editBaseUrl
    const targetModel = item.model.toLowerCase() === 'ox-alpha' ? 'glm-5.3-flash' : item.model
    if (
      prov !== editProvider ||
      nextType !== editType ||
      nextBaseUrl !== editBaseUrl ||
      targetModel !== editModel
    ) {
      resetVisionOnConfigShift()
    }
    setEditProvider(prov)
    setEditType(nextType)
    if (targetPreset?.defaultBaseUrl) {
      setEditBaseUrl(targetPreset.defaultBaseUrl)
    }
    addModelToPool(prov, targetModel)
    setEditModel(targetModel)
    setActiveTab('config')
    showToast(`已填入 [${item.model}] 并收录至模型池，请确认是否支持图片输入后保存`, 'success')
  }

  const handleSwitchEffectiveModel = async (profile: ApiProfile, nextModel: string) => {
    if (apiBusy || !nextModel.trim() || nextModel === profile.model) return
    setModelPool((prev) => mergeModelsIntoPool(prev, profile.provider, [nextModel, profile.model]))
    await apiAction({
      action: 'save',
      id: profile.id,
      provider: profile.provider,
      model: nextModel,
      supports_vision: false,
      thinking_enabled: null,
    })
    if (profile.id === selectedApi) {
      setEditModel(nextModel)
      setEditSupportsVision(false)
      setEditThinkingEnabled(null)
      setTestChatThinkingEnabled(null)
      setVisionReconfirmRequired(true)
    }
    showToast(`已将「${profile.name}」的模型切换为 ${nextModel}（图片输入与思考开关已重置）`)
  }

  const activeGreetingCount = (characters || []).filter((c) => c && c.greeting_mode !== 'none').length
  const isQuotaWarning = activeGreetingCount > 3

  return (
    <div className="space-y-5">
      <PageHeader
        title="AI 修正者聊天"
        description="基于离线深空万年历、并发问候调度与人设 Prompt，支持云端及 Ollama/LM Studio 等本地大模型。"
      />

      {/* 三工作区 Tabs */}
      <Tabs
        selectedKey={activeTab}
        onSelectionChange={(key) => setActiveTab(String(key) as AIChatTabKey)}
        className="w-full"
      >
        <Tabs.ListContainer className="w-full">
          <Tabs.List aria-label="AI 修正者聊天工作区" className="w-full flex-wrap sm:flex-nowrap">
            <Tabs.Tab id="chat" className="flex-1 justify-center gap-2 py-2">
              <Tabs.Indicator />
              <Bot className="size-4" />
              <span>对话中心</span>
            </Tabs.Tab>
            <Tabs.Tab id="config" className="flex-1 justify-center gap-2 py-2">
              <Tabs.Indicator />
              <SlidersHorizontal className="size-4" />
              <span>模型与 API 配置</span>
            </Tabs.Tab>
            <Tabs.Tab id="leaderboards" className="flex-1 justify-center gap-2 py-2">
              <Tabs.Indicator />
              <Trophy className="size-4" />
              <span>模型评测榜单</span>
            </Tabs.Tab>
          </Tabs.List>
        </Tabs.ListContainer>

        <Tabs.Panel id="chat" className="pt-5">
          <AIChatWorkspace
            characters={characters}
            selectedChar={selectedChar}
            calendar={calendar}
            modelConfig={modelConfig}
            apiProfiles={apiProfiles}
            modelPool={modelPool}
            apiBusy={apiBusy}
            messages={messages}
            stickers={stickers}
            stickersLoading={stickersLoading}
            stickersError={stickersError}
            inputText={inputText}
            setInputText={setInputText}
            isSending={isSending}
            isRefreshing={isRefreshing}
            isTriggeringGreeting={isTriggeringGreeting}
            activeGreetingCount={activeGreetingCount}
            isQuotaWarning={isQuotaWarning}
            chatScrollRef={chatScrollRef}
            chatThinkingEnabled={chatThinkingEnabled}
            chatThinkingSupported={chatThinkingSupported}
            onToggleChatThinking={handleToggleChatThinking}
            contextSnapshot={contextSnapshot}
            contextLoading={contextLoading}
            contextError={contextError}
            lastActualUsage={lastActualUsage}
            isCompacting={isCompacting}
            activityByChar={activityByChar}
            recentEvents={contextSnapshot?.recent_events || []}
            onRefreshContext={() => void loadContextSnapshot(selectedChar.char_id)}
            onCompactContext={() => void handleCompactContext()}
            onSelectChar={handleSelectChar}
            onSend={handleSend}
            onSendSticker={handleSendSticker}
            onReloadStickers={loadStickers}
            onUpdateGreeting={handleUpdateGreeting}
            onActivateApiProfile={(id) => void apiAction({ action: 'activate', id })}
            onSelectEffectiveModel={(profile, model) => void handleSwitchEffectiveModel(profile, model)}
            onOpenPersona={handleOpenPersona}
            onOpenClear={() => setIsClearModalOpen(true)}
            onTriggerGreeting={handleTriggerGreetingAction}
            onRefresh={loadAllData}
          />
        </Tabs.Panel>

        <Tabs.Panel id="config" className="pt-5">
          <AIChatConfigPanel
            characters={characters}
            apiProfiles={apiProfiles}
            selectedApi={selectedApi}
            apiName={apiName}
            setApiName={setApiName}
            apiBusy={apiBusy}
            apiLoadError={apiLoadError}
            isRefreshing={isRefreshing}
            editProvider={editProvider}
            editType={editType}
            setEditType={handleTypeChange}
            editModel={editModel}
            setEditModel={handleModelChange}
            editBaseUrl={editBaseUrl}
            setEditBaseUrl={handleBaseUrlChange}
            editSupportsVision={editSupportsVision}
            onToggleSupportsVision={handleToggleSupportsVision}
            editThinkingEnabled={editThinkingEnabled}
            onChangeThinkingEnabled={setEditThinkingEnabled}
            visionReconfirmRequired={visionReconfirmRequired}
            editApiKey={editApiKey}
            setEditApiKey={setEditApiKey}
            showApiKey={showApiKey}
            setShowApiKey={setShowApiKey}
            editTimeout={editTimeout}
            setEditTimeout={setEditTimeout}
            editMaxTokens={editMaxTokens}
            setEditMaxTokens={setEditMaxTokens}
            editTemp={editTemp}
            setEditTemp={setEditTemp}
            editContextWindow={editContextWindow}
            setEditContextWindow={setEditContextWindow}
            editSystemPrefix={editSystemPrefix}
            setEditSystemPrefix={setEditSystemPrefix}
            connResult={connResult}
            isTestingConn={isTestingConn}
            testChatInput={testChatInput}
            setTestChatInput={setTestChatInput}
            isTestChatSending={isTestChatSending}
            testChatThinkingEnabled={testChatThinkingEnabled}
            onChangeTestChatThinkingEnabled={setTestChatThinkingEnabled}
            testChatReply={testChatReply}
            testChatError={testChatError}
            onChooseApi={chooseApi}
            onApiAction={apiAction}
            onSaveModel={handleSaveModelAction}
            onSelectPreset={handleSelectPreset}
            onTestConn={handleTestConnAction}
            onTestChatSend={handleTestChatSend}
            modelPool={modelPool[editProvider] || []}
            isSyncingModels={isSyncingModels}
            onSyncModels={handleSyncModels}
            onAddModelToPool={(provider, model) => {
              addModelToPool(provider, model)
              showToast(`已将 ${model} 加入模型池`)
            }}
            onRemoveModelFromPool={removeModelFromPool}
            onResetModelPool={resetModelPool}
          />
        </Tabs.Panel>

        <Tabs.Panel id="leaderboards" className="pt-5">
          <AIChatLeaderboardsPanel
            leaderboardsData={leaderboardsData}
            activeSourceId={activeLeaderboardSourceId}
            setActiveSourceId={setActiveLeaderboardSourceId}
            isRefreshing={isRefreshingLeaderboard}
            errors={leaderboardErrors}
            editModel={editModel}
            onRefresh={handleRefreshLeaderboards}
            onApplyModel={handleApplyLeaderboardModel}
          />
        </Tabs.Panel>
      </Tabs>

      {/* 弹窗：人设与 Prompt 调优 */}
      <Modal.Root isOpen={isPersonaModalOpen} onOpenChange={setIsPersonaModalOpen}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-lg max-h-[85vh] flex flex-col pointer-events-none">
            <Modal.Dialog className="relative w-full pointer-events-auto bg-surface border border-separator rounded-2xl shadow-2xl p-6 flex flex-col max-h-[85vh] overflow-hidden">
              <Modal.Header className="flex items-center justify-between pb-3.5 border-b border-separator shrink-0">
                <div className="flex items-center gap-2.5">
                  <div className="grid size-8 place-items-center rounded-xl bg-accent-soft text-accent">
                    <Edit3 className="size-4" />
                  </div>
                  <Modal.Heading className="text-sm font-semibold text-foreground">
                    修正者「{editCharName}」人设与 Prompt 调优
                  </Modal.Heading>
                </div>
                <Button
                  isIconOnly
                  size="sm"
                  variant="ghost"
                  aria-label="关闭"
                  onPress={() => setIsPersonaModalOpen(false)}
                >
                  <X className="size-4" />
                </Button>
              </Modal.Header>

              <Modal.Body className="py-4 space-y-4 flex-1 overflow-y-auto cp-scroll">
                <TextField fullWidth value={editCharName} onChange={setEditCharName}>
                  <Label className="text-xs font-medium text-foreground">修正者称号与姓名</Label>
                  <Input placeholder="如：早樱·大国主" className="text-xs" />
                </TextField>

                <div className="grid grid-cols-2 gap-3">
                  <TextField fullWidth value={editLocation} onChange={setEditLocation}>
                    <Label className="text-xs font-medium text-foreground">所属原质区</Label>
                    <Input placeholder="如：笹波 / 欧林匹斯" className="text-xs" />
                  </TextField>
                  <TextField fullWidth value={editSign} onChange={setEditSign}>
                    <Label className="text-xs font-medium text-foreground">个性签名</Label>
                    <Input placeholder="个性签名…" className="text-xs" />
                  </TextField>
                </div>

                <TextField fullWidth value={editGreetingMsg} onChange={setEditGreetingMsg}>
                  <Label className="text-xs font-medium text-foreground">默认问候语</Label>
                  <Input placeholder="首次聊天或清空会话后的默认第一句问候…" className="text-xs" />
                </TextField>

                <div className="space-y-1">
                  <Label className="text-xs font-medium text-foreground">核心人设 System Prompt</Label>
                  <textarea
                    rows={5}
                    value={editSystemPrompt}
                    onChange={(e) => setEditSystemPrompt(e.target.value)}
                    placeholder="描述修正者的外貌、性格特征、说话口吻及态度…"
                    className="w-full rounded-xl border border-separator bg-background p-3 text-xs leading-relaxed text-foreground outline-none focus:border-accent"
                  />
                </div>
              </Modal.Body>

              <Modal.Footer className="flex justify-end gap-2 border-t border-separator pt-3.5 shrink-0">
                <Button size="sm" variant="ghost" onPress={() => setIsPersonaModalOpen(false)}>
                  取消
                </Button>
                <Button size="sm" variant="primary" onPress={handleSavePersona}>
                  保存人设
                </Button>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>

      {/* 弹窗：清空会话记忆确认 */}
      <Modal.Root isOpen={isClearModalOpen} onOpenChange={setIsClearModalOpen}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-md flex flex-col pointer-events-none">
            <Modal.Dialog className="relative w-full pointer-events-auto bg-surface border border-separator rounded-2xl shadow-2xl p-6 flex flex-col overflow-hidden">
              <Modal.Header className="flex items-center justify-between pb-3.5 border-b border-separator shrink-0">
                <div className="flex items-center gap-2.5">
                  <div className="grid size-8 place-items-center rounded-xl bg-danger-soft text-danger">
                    <Trash2 className="size-4" />
                  </div>
                  <Modal.Heading className="text-sm font-semibold text-foreground">
                    清空会话记忆确认
                  </Modal.Heading>
                </div>
                <Button
                  isIconOnly
                  size="sm"
                  variant="ghost"
                  aria-label="关闭"
                  onPress={() => setIsClearModalOpen(false)}
                >
                  <X className="size-4" />
                </Button>
              </Modal.Header>

              <Modal.Body className="py-4 space-y-3">
                <p className="text-xs text-foreground leading-relaxed">
                  确定要清空与「<strong>{selectedChar?.char_name}</strong>」的历史对话记忆吗？（第 1/2 步确认）
                </p>
                <div className="rounded-xl border border-warning/30 bg-warning-soft/75 p-3 text-[11px] text-warning-soft-foreground space-y-1">
                  <p className="font-semibold text-warning">注意事项</p>
                  <p className="leading-relaxed text-muted">
                    此操作会清除服务端对话历史与压缩摘要并重置上下文窗口；为防误触，点击下方按钮后还需进行一次最终确认。
                  </p>
                </div>
              </Modal.Body>

              <Modal.Footer className="flex items-center justify-end gap-2 border-t border-separator pt-3.5 shrink-0">
                <Button size="sm" variant="ghost" onPress={() => setIsClearModalOpen(false)} isDisabled={isClearing}>
                  取消
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  data-testid="clear-memory-step1-confirm"
                  onPress={handleProceedClearSecondConfirm}
                  isDisabled={isClearing}
                >
                  继续清空…
                </Button>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>
    </div>
  )
}
