import { Avatar } from '@heroui/react'
import { resolveAssetUrl, type AIChatConfigData, type CalendarData, type CharacterItem } from '../../lib/api'

export interface ProviderPreset {
  id: string
  name: string
  badge: string
  type: string
  defaultBaseUrl: string
  defaultModel: string
  candidateModels: string[]
  credentialHint: string
  hint: string
}

export const API_PROTOCOL_OPTIONS = [
  { id: 'openai', label: 'OpenAI 兼容 (chat/completions)' },
  { id: 'anthropic', label: 'Anthropic Claude (messages)' },
  { id: 'gemini', label: 'Gemini OpenAI / 原生兼容' },
  { id: 'gemini_native', label: 'Gemini 原生 (generateContent)' },
] as const

export const LOCAL_ENDPOINT_PRESETS = [
  { id: 'ollama', label: 'Ollama', baseUrl: 'http://localhost:11434/v1', sampleModel: 'qwen2.5:14b' },
  { id: 'lmstudio', label: 'LM Studio', baseUrl: 'http://localhost:1234/v1', sampleModel: 'local-model' },
  { id: 'vllm', label: 'vLLM', baseUrl: 'http://localhost:8000/v1', sampleModel: 'Qwen/Qwen2.5-14B-Instruct' },
  { id: 'llamacpp', label: 'llama.cpp', baseUrl: 'http://127.0.0.1:8080/v1', sampleModel: 'local-gguf' },
] as const

export const PROVIDER_PRESETS: ProviderPreset[] = [
  {
    id: 'gemini',
    name: 'Google Gemini',
    badge: '官方原生/极速',
    type: 'gemini',
    defaultBaseUrl: 'https://generativelanguage.googleapis.com/v1beta/openai/',
    defaultModel: 'gemini-3.8-flash',
    candidateModels: [
      'gemini-3.8-flash',
      'gemini-3.7-flash',
      'gemini-3.6-flash',
      'gemini-3.1-pro',
    ],
    credentialHint: '当前存档独立配置',
    hint: 'Google 原生端点，支持高并发免费额度与极速首字输出。',
  },
  {
    id: 'deepseek',
    name: 'DeepSeek',
    badge: '深度求索/高性价比',
    type: 'openai',
    defaultBaseUrl: 'https://api.deepseek.com/v1',
    defaultModel: 'deepseek-flash',
    candidateModels: [
      'deepseek-flash',
      'deepseek-v4-pro',
    ],
    credentialHint: '当前存档独立配置',
    hint: '国内直连，高性价比与强逻辑，文学角色拟真表现极佳。',
  },
  {
    id: 'ollama',
    name: '本地 Ollama / LMStudio',
    badge: '本地免 Key',
    type: 'openai',
    defaultBaseUrl: 'http://localhost:11434/v1',
    defaultModel: 'llama3.3:70b',
    candidateModels: [
      'deepseek-r1:32b',
      'qwen2.5:72b',
      'llama3.3:70b',
      'qwen2.5:14b',
      'llama3.1:8b',
    ],
    credentialHint: '本地免 API Key 鉴权',
    hint: '本地离线推理（支持 Ollama / LM Studio / vLLM / llama.cpp），免 API Key。',
  },
  {
    id: 'openai',
    name: 'OpenAI 官方',
    badge: '标准端点/前沿矩阵',
    type: 'openai',
    defaultBaseUrl: 'https://api.openai.com/v1',
    defaultModel: 'gpt-5.6',
    candidateModels: [
      'gpt-6-astra',
      'gpt-5.6',
      'gpt-5.6-sol',
      'gpt-5.6-terra',
      'gpt-5.6-luna',
      'gpt-5.5',
      'gpt-5.5-pro',
      'gpt-5.4',
      'gpt-5.4-pro',
      'gpt-5.4-mini',
      'gpt-5.4-nano',
      'gpt-5.3-codex',
      'gpt-5.2',
      'gpt-5.2-pro',
      'gpt-5.1',
      'gpt-5',
      'gpt-5-pro',
      'gpt-5-mini',
      'gpt-5-nano',
      'o3',
      'o3-pro',
      'gpt-4.1',
      'gpt-4.1-mini',
      'gpt-4o',
      'gpt-4o-mini',
    ],
    credentialHint: '当前存档独立配置',
    hint: 'OpenAI 官方国际 API 端点，前沿模型矩阵（GPT-6 / GPT-5.x / o3 / 4.x）。',
  },
  {
    id: 'anthropic',
    name: 'Anthropic Claude',
    badge: '高级拟真/情感叙事',
    type: 'anthropic',
    defaultBaseUrl: 'https://api.anthropic.com/v1',
    defaultModel: 'claude-sonnet-5',
    candidateModels: [
      'claude-fable-5',
      'claude-opus-5',
      'claude-opus-4-8',
      'claude-opus-4-7',
      'claude-opus-4-6',
      'claude-opus-4-5-20251101',
      'claude-sonnet-5',
      'claude-sonnet-4-6',
      'claude-sonnet-4-5-20250929',
      'claude-haiku-4-5-20251001',
    ],
    credentialHint: '当前存档独立配置',
    hint: 'Claude 官方 API 端点，细腻自然的角色情感拟真与文风塑造能力。',
  },
  {
    id: 'custom',
    name: '自定义 OpenAI 兼容 / OneAPI',
    badge: '聚合代理',
    type: 'openai',
    defaultBaseUrl: '',
    defaultModel: '',
    candidateModels: [],
    credentialHint: '当前存档独立配置',
    hint: '兼容第三方反代、聚合中转站（NewAPI / OneAPI）或自定义认证网关。',
  },
]

export const OFFLINE_CHARACTERS: CharacterItem[] = [
  {
    char_id: 90001001,
    id: 90001001,
    char_name: '悼亡之蝶·海拉',
    name: '悼亡之蝶·海拉',
    hero_id: 1194,
    avatar: 'extracted_assets/avatars/1194.png',
    level: 80,
    sign: '生与死的界线，由我来执掌。',
    ip_location: '欧林匹斯',
    location: '欧林匹斯',
    greeting_msg: '管理员，今天有什么要处理的事务吗？',
    system_prompt: '你是悼亡之蝶·海拉，外表沉静淡漠、内心珍视同伴与管理员的修正者。',
    is_active: true,
    message_count: 12,
    last_message: '若感到疲惫，不必勉强前行。',
    last_time: Math.floor(Date.now() / 1000) - 300,
    birthday: '10-24',
    greeting_mode: 'all',
  },
  {
    char_id: 90001002,
    id: 90001002,
    char_name: '朝约·薇儿丹蒂',
    name: '朝约·薇儿丹蒂',
    hero_id: 1084,
    avatar: 'extracted_assets/avatars/1084.png',
    level: 80,
    sign: '不管前路如何，我都会守护在您身旁！',
    ip_location: '隐科组',
    location: '隐科组',
    greeting_msg: '管理员！今天也要一起元气满满地出击哦！',
    system_prompt: '你是朝约·薇儿丹蒂，性格元气阳光、温柔勇敢、信任管理员。',
    is_active: true,
    message_count: 28,
    last_message: '放心交给我吧，今天的训练完全没问题！',
    last_time: Math.floor(Date.now() / 1000) - 1200,
    birthday: '05-04',
    greeting_mode: 'all',
  },
  {
    char_id: 90001003,
    id: 90001003,
    char_name: '早樱·大国主',
    name: '早樱·大国主',
    hero_id: 1066,
    avatar: 'extracted_assets/avatars/1066.png',
    level: 80,
    sign: '来占卜一下今天的运势吧？',
    ip_location: '笹波',
    location: '笹波',
    greeting_msg: '哼哼，今天的运势是大吉呢，管理员有什么想问的吗？',
    system_prompt: '你是早樱·大国主，外表可爱、性格聪慧狡黠的小发明家。',
    is_active: true,
    message_count: 8,
    last_message: '命运的指引往往就在不经意的细节中哦。',
    last_time: Math.floor(Date.now() / 1000) - 4500,
    birthday: '09-02',
    greeting_mode: 'holiday',
  },
  {
    char_id: 90001004,
    id: 90001004,
    char_name: '太一·庚辰',
    name: '太一·庚辰',
    hero_id: 1076,
    avatar: 'extracted_assets/avatars/1076.png',
    level: 80,
    sign: '清流所至，万象澄明。',
    ip_location: '虚恒',
    location: '虚恒',
    greeting_msg: '管理员，虚恒的山风尚好，愿清宁与你同在。',
    system_prompt: '你是太一·庚辰，虚恒守护者，沉稳优雅、神性淡然。',
    is_active: true,
    message_count: 15,
    last_message: '若有所思，不妨直言。',
    last_time: Math.floor(Date.now() / 1000) - 8600,
    birthday: '01-15',
    greeting_mode: 'birthday',
  },
  {
    char_id: 90001005,
    id: 90001005,
    char_name: '澄心·陵光',
    name: '澄心·陵光',
    hero_id: 1075,
    avatar: 'extracted_assets/avatars/1075.png',
    level: 80,
    sign: '医者仁心，保重身体乃第一要务。',
    ip_location: '虚恒',
    location: '虚恒',
    greeting_msg: '今日脉象平稳，不过切记不可熬夜过度。',
    system_prompt: '你是澄心·陵光，虚恒神医，医者仁心、注重养生。',
    is_active: true,
    message_count: 6,
    last_message: '按时饮用这盅参茶，对心神大有裨益。',
    last_time: Math.floor(Date.now() / 1000) - 18000,
    birthday: '07-23',
    greeting_mode: 'none',
  },
  {
    char_id: 90001006,
    id: 90001006,
    char_name: '雏心·奥西里斯',
    name: '雏心·奥西里斯',
    hero_id: 1011,
    avatar: 'extracted_assets/avatars/1011.png',
    level: 80,
    sign: '只要能帮上管理员的忙……',
    ip_location: '尼罗',
    location: '尼罗',
    greeting_msg: '那个……管理员，我、我今天也努力整理了资料！',
    system_prompt: '你是雏心·奥西里斯，内向柔弱、善良坚韧。',
    is_active: true,
    message_count: 10,
    last_message: '我会加倍努力的！',
    last_time: Math.floor(Date.now() / 1000) - 24000,
    birthday: '11-18',
    greeting_mode: 'birthday',
  },
]

export const OFFLINE_CALENDAR: CalendarData = {
  today: {
    solar_date: '2026-09-15',
    solar_term: '白露',
    lunar_date: '八月初五',
    holidays: ['中秋节前奏'],
    hero_birthdays: [],
    is_player_birthday: false,
    holiday_greeting_heroes: [90001002, 90001003],
  },
  current_month: 9,
  month_heroes: [
    { record_id: 1066, hero_name: '早樱·大国主', birthday: '09-02', day: 2, organization: '笹波', is_today: false },
    { record_id: 1013, hero_name: '冰渊·波塞冬', birthday: '09-19', day: 19, organization: '欧林匹斯', is_today: false },
    { record_id: 1014, hero_name: '潮音·波塞冬', birthday: '09-28', day: 28, organization: '欧林匹斯', is_today: false },
  ],
  total_month_birthdays: 3,
}

export const MIN_CONTEXT_WINDOW_TOKENS = 2048
export const MAX_CONTEXT_WINDOW_TOKENS = 2_000_000

export const OFFLINE_CONFIG: AIChatConfigData = {
  provider: 'gemini',
  type: 'gemini',
  model: 'gemini-3.8-flash',
  base_url: 'https://generativelanguage.googleapis.com/v1beta/openai/',
  api_key_masked: 'AQ.***Lug',
  has_api_key: true,
  fallback_model: 'gemini-1.5-flash',
  timeout_seconds: 30,
  max_tokens: 1024,
  temperature: 0.7,
  max_history_turns: 10,
  context_window_tokens: 16384,
  supports_vision: false,
  thinking_enabled: null,
  system_prefix:
    '你正在与《深空之眼》的管理员进行游戏内私聊。请保持游戏沉浸感，严禁输出任何代码块、markdown 标题或 AI 身份声明，直接像真正的游戏角色一样回复简短自然的对话（1~3句话为佳）。\n\n',
}

export type ModelPoolMap = Record<string, string[]>

export const MODEL_POOL_STORAGE_KEY = 'ag_ai_model_pool_v1'

export function getDefaultModelPool(): ModelPoolMap {
  const pool: ModelPoolMap = {}
  for (const preset of PROVIDER_PRESETS) {
    pool[preset.id] = [...preset.candidateModels]
  }
  return pool
}

export function loadStoredModelPool(): ModelPoolMap {
  const defaults = getDefaultModelPool()
  try {
    const raw = localStorage.getItem(MODEL_POOL_STORAGE_KEY)
    if (!raw) return defaults
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return defaults
    const next: ModelPoolMap = { ...defaults }
    for (const [key, value] of Object.entries(parsed)) {
      if (Array.isArray(value)) {
        const cleaned = Array.from(
          new Set(value.filter((v): v is string => typeof v === 'string' && v.trim().length > 0).map((v) => v.trim())),
        )
        next[key] = cleaned
      }
    }
    return next
  } catch {
    return defaults
  }
}

export function saveStoredModelPool(pool: ModelPoolMap): void {
  try {
    localStorage.setItem(MODEL_POOL_STORAGE_KEY, JSON.stringify(pool))
  } catch {
    // 忽略本地存储配额限制
  }
}

export function mergeModelsIntoPool(pool: ModelPoolMap, provider: string, models: string[]): ModelPoolMap {
  const key = provider || 'custom'
  const current = pool[key] || []
  const additions = models
    .map((m) => (typeof m === 'string' ? m.trim() : ''))
    .filter((m) => m.length > 0 && !current.includes(m))
  if (additions.length === 0) return pool
  return {
    ...pool,
    [key]: [...additions, ...current],
  }
}

export function CharacterAvatar({
  src,
  name,
  size = 'md',
  className = '',
}: {
  src?: string
  name: string
  size?: 'xs' | 'sm' | 'md' | 'lg'
  className?: string
}) {
  const sizeClasses = {
    xs: 'size-6',
    sm: 'size-8',
    md: 'size-10',
    lg: 'size-12',
  }[size]

  const resolvedSrc = src ? resolveAssetUrl(src) : undefined

  return (
    <Avatar
      size={size === 'xs' || size === 'sm' ? 'sm' : 'md'}
      color="accent"
      className={`rounded-full shrink-0 border border-separator/80 bg-surface shadow-xs select-none ${sizeClasses} ${className}`}
    >
      {resolvedSrc && (
        <Avatar.Image
          src={resolvedSrc}
          alt={name}
          className="size-full object-cover rounded-full"
        />
      )}
      <Avatar.Fallback className="rounded-full bg-accent-soft text-accent font-semibold text-xs">
        {name ? name.slice(0, 1) : '修'}
      </Avatar.Fallback>
    </Avatar>
  )
}

export function AdminAvatar({ size = 'sm', className = '' }: { size?: 'xs' | 'sm' | 'md'; className?: string }) {
  const sizeClasses = {
    xs: 'size-6 text-[10px]',
    sm: 'size-8 text-xs',
    md: 'size-10 text-sm',
  }[size]

  return (
    <Avatar
      size="sm"
      color="accent"
      className={`rounded-full shrink-0 border border-accent/40 bg-accent text-accent-foreground font-semibold shadow-xs select-none ${sizeClasses} ${className}`}
    >
      <Avatar.Fallback className="rounded-full bg-accent text-accent-foreground font-bold">
        管
      </Avatar.Fallback>
    </Avatar>
  )
}

const HEAVENLY_STEMS = ['甲', '乙', '丙', '丁', '戊', '己', '庚', '辛', '壬', '癸'] as const
const EARTHLY_BRANCHES = ['子', '丑', '寅', '卯', '辰', '巳', '午', '未', '申', '酉', '戌', '亥'] as const
const LUNAR_MONTH_NAMES = ['正', '二', '三', '四', '五', '六', '七', '八', '九', '十', '冬', '腊'] as const
const LUNAR_DIGITS = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九'] as const

const SOLAR_TERMS_21C: ReadonlyArray<readonly [string, number, number]> = [
  ['小寒', 1, 5.4055], ['大寒', 1, 20.12],
  ['立春', 2, 3.87], ['雨水', 2, 18.73],
  ['惊蛰', 3, 5.63], ['春分', 3, 20.646],
  ['清明', 4, 4.81], ['谷雨', 4, 20.1],
  ['立夏', 5, 5.52], ['小满', 5, 21.04],
  ['芒种', 6, 5.678], ['夏至', 6, 21.37],
  ['小暑', 7, 7.108], ['大暑', 7, 22.83],
  ['立秋', 8, 7.5], ['处暑', 8, 23.13],
  ['白露', 9, 7.646], ['秋分', 9, 23.042],
  ['寒露', 10, 8.318], ['霜降', 10, 23.438],
  ['立冬', 11, 7.438], ['小雪', 11, 22.36],
  ['大雪', 12, 7.18], ['冬至', 12, 21.94],
]

function formatLunarDayText(day: number): string {
  if (day >= 1 && day <= 9) return `初${LUNAR_DIGITS[day]}`
  if (day === 10) return '初十'
  if (day >= 11 && day <= 19) return `十${LUNAR_DIGITS[day - 10]}`
  if (day === 20) return '二十'
  if (day >= 21 && day <= 29) return `廿${LUNAR_DIGITS[day - 20]}`
  if (day === 30) return '三十'
  return `${day}`
}

function getYearGanZhiLabel(lunarYear: number): string {
  const stem = HEAVENLY_STEMS[((lunarYear - 4) % 10 + 10) % 10]
  const branch = EARTHLY_BRANCHES[((lunarYear - 4) % 12 + 12) % 12]
  return `${stem}${branch}年`
}

function parseSolarYmd(solarDateStr?: string | null): { year: number; month: number; day: number } | null {
  if (!solarDateStr) return null
  const m = solarDateStr.trim().match(/^(\d{4})-(\d{1,2})-(\d{1,2})/)
  if (!m) return null
  return { year: Number(m[1]), month: Number(m[2]), day: Number(m[3]) }
}

/** 将后端返回的 `农历YYYY年[闰]M月D日` 或简洁农历转为传统干支记法（如 `丙午年十月廿一日`） */
export function formatTraditionalLunarDate(rawLunar?: string | null, solarDateStr?: string | null): string {
  const cleaned = (rawLunar || '').trim().replace(/^农历\s*/, '')
  const numericMatch = cleaned.match(/^(\d{4})年(闰?)(\d{1,2})月(\d{1,2})日?$/)
  if (numericMatch) {
    const lunarYear = Number(numericMatch[1])
    const leapPrefix = numericMatch[2] || ''
    const month = Number(numericMatch[3])
    const day = Number(numericMatch[4])
    const monthName = `${leapPrefix}${LUNAR_MONTH_NAMES[month - 1] || `${month}`}月`
    return `${getYearGanZhiLabel(lunarYear)}${monthName}${formatLunarDayText(day)}日`
  }

  if (cleaned && !cleaned.includes('年')) {
    const ymd = parseSolarYmd(solarDateStr)
    if (ymd) {
      try {
        const formatted = new Intl.DateTimeFormat('zh-CN-u-ca-chinese', { year: 'numeric' }).format(
          new Date(Date.UTC(ymd.year, ymd.month - 1, ymd.day, 12)),
        )
        const gzMatch = formatted.match(/([甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥]年)/)
        if (gzMatch) {
          return `${gzMatch[1]}${cleaned.endsWith('日') ? cleaned : `${cleaned}日`}`
        }
      } catch {
        // 忽略环境缺少 ICU 中文历法支持的异常，回退干支估算
      }
      return `${getYearGanZhiLabel(ymd.year)}${cleaned.endsWith('日') ? cleaned : `${cleaned}日`}`
    }
  }

  return cleaned || '丙午年十月廿一日'
}

/** 根据公历日期与服务端当期节气，格式化为 `今日大雪` 或 `距下一节气（大雪）8天` */
export function formatSolarTermBadge(solarDateStr?: string | null, liveSolarTerm?: string | null): string {
  const live = (liveSolarTerm || '').trim()
  if (live && live !== '非交节期' && live !== '无' && live !== '-') {
    return `今日${live}`
  }

  const parsed = parseSolarYmd(solarDateStr)
  const now = new Date()
  const year = parsed ? parsed.year : now.getFullYear()
  const month = parsed ? parsed.month : now.getMonth() + 1
  const day = parsed ? parsed.day : now.getDate()
  const targetUtc = Date.UTC(year, month - 1, day)

  for (const yr of [year, year + 1]) {
    const y = yr % 100
    const leapAdjust = Math.floor((y - 1) / 4)
    for (const [name, termMonth, c] of SOLAR_TERMS_21C) {
      const termDay = Math.floor(y * 0.2422 + c) - leapAdjust
      const termUtc = Date.UTC(yr, termMonth - 1, termDay)
      const diffDays = Math.round((termUtc - targetUtc) / 86_400_000)
      if (diffDays === 0) return `今日${name}`
      if (diffDays > 0) return `距下一节气（${name}）${diffDays}天`
    }
  }

  return '非交节期'
}
