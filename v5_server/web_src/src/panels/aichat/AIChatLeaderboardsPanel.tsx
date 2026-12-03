import { useState } from 'react'
import {
  AlertTriangle,
  BookOpen,
  Brain,
  Drama,
  ExternalLink,
  Gauge,
  RefreshCw,
  Scroll,
  Sparkles,
  Swords,
  Trophy,
  Zap,
} from 'lucide-react'
import { Button, Card, Chip, SearchField, cn } from '@heroui/react'
import type { LeaderboardItem, LeaderboardsData } from '../../lib/api'
import { ProviderLogo } from '../../components/ProviderLogo'

interface AIChatLeaderboardsPanelProps {
  leaderboardsData: LeaderboardsData | null
  activeSourceId: string
  setActiveSourceId: (id: string) => void
  isRefreshing: boolean
  errors: string[]
  editModel: string
  onRefresh: () => void
  onApplyModel: (item: LeaderboardItem) => void
}

export default function AIChatLeaderboardsPanel({
  leaderboardsData,
  activeSourceId,
  setActiveSourceId,
  isRefreshing,
  errors,
  editModel,
  onRefresh,
  onApplyModel,
}: AIChatLeaderboardsPanelProps) {
  const [providerFilter, setProviderFilter] = useState('all')
  const [search, setSearch] = useState('')

  const currSrc = (leaderboardsData?.sources || []).find((s) => s.id === activeSourceId)
  const isComposite = currSrc?.id === 'composite_average'

  const filteredItems = (currSrc?.items || []).filter((it) => {
    if (providerFilter !== 'all') {
      if (providerFilter === 'glm') {
        const isGlm =
          it.provider === 'glm' ||
          it.model.toLowerCase().includes('glm') ||
          it.model.toLowerCase().includes('ox-alpha')
        if (!isGlm) return false
      } else if (it.provider !== providerFilter) {
        return false
      }
    }
    if (search.trim()) {
      const q = search.trim().toLowerCase()
      const matchName = it.model.toLowerCase().includes(q)
      const matchTag = (it.tags || []).some((t) => t.toLowerCase().includes(q))
      const matchOxAlias =
        it.model.toLowerCase().includes('ox-alpha') &&
        ('glm 5.3 flash'.includes(q) || '智谱'.includes(q) || 'glm'.includes(q))
      if (!matchName && !matchTag && !matchOxAlias) return false
    }
    return true
  })

  const maxScore = Math.max(...(currSrc?.items || []).map((i) => i.score || 0), 100)

  return (
    <Card className="flex flex-col overflow-hidden rounded-2xl border border-separator/70 bg-surface p-6 shadow-none space-y-5">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between border-b border-separator/60 pb-4">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="grid size-8 place-items-center rounded-xl bg-amber-500/15 text-amber-500">
              <Trophy className="size-4" />
            </span>
            <h3 className="text-base font-bold tracking-tight text-foreground">公开模型评测与目录</h3>
            <Chip size="sm" variant="soft" color="default">
              <Chip.Label className="text-[11px]">公开数据源</Chip.Label>
            </Chip>
          </div>
          <p className="text-xs text-muted leading-relaxed">
            聚合 EQ-Bench、LMSYS Arena、Artificial Analysis 与 OpenRouter 角色扮演模型目录，可直接一键填入 API 配置。
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {leaderboardsData?.updated_at && (
            <span className="text-[11px] font-mono text-muted">
              最近更新：{leaderboardsData.updated_at}
            </span>
          )}
          {currSrc?.url && (
            <a
              href={currSrc.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-xs text-accent hover:underline px-2.5 py-1.5 rounded-lg bg-accent/10 border border-accent/20"
            >
              <ExternalLink className="size-3" />
              来源网站
            </a>
          )}
          <Button
            size="sm"
            variant="secondary"
            className="h-8 gap-1.5 text-xs"
            onPress={onRefresh}
            isDisabled={isRefreshing}
          >
            <RefreshCw className={cn('size-3.5', isRefreshing && 'animate-spin')} />
            {isRefreshing ? '同步中…' : '重新同步数据'}
          </Button>
        </div>
      </div>

      {errors.length > 0 && (
        <div role="status" className="text-xs text-warning space-y-1">
          {errors.map((message, index) => (
            <p key={index}>{message}</p>
          ))}
        </div>
      )}

      {!leaderboardsData?.sources?.length ? (
        <div className="py-12 text-center text-xs text-muted">
          尚未拉取榜单数据，启动服务并点击右上角「重新同步数据」即可查看公开评测榜单。
        </div>
      ) : (
        <div className="space-y-4">
          {/* 数据源切换胶囊 */}
          <div className="flex flex-wrap items-center gap-1.5 p-1 bg-surface-secondary/50 rounded-xl border border-separator/70">
            {leaderboardsData.sources.map((src) => {
              const isSelected = activeSourceId === src.id
              const composite = src.id === 'composite_average'
              return (
                <button
                  key={src.id}
                  type="button"
                  onClick={() => {
                    setActiveSourceId(src.id)
                    setSearch('')
                  }}
                  className={cn(
                    'px-3 py-1.5 text-xs rounded-lg font-medium transition-all cursor-pointer flex items-center gap-1.5',
                    isSelected
                      ? composite
                        ? 'bg-amber-600 text-white shadow-xs font-semibold'
                        : 'bg-accent text-accent-foreground shadow-xs font-semibold'
                      : composite
                        ? 'text-amber-600 dark:text-amber-400 hover:bg-amber-500/10 font-semibold'
                        : 'text-muted hover:text-foreground hover:bg-surface/80',
                  )}
                >
                  {src.id === 'eqbench_creative' && <BookOpen className="size-3.5" />}
                  {src.id === 'eqbench_longform' && <Scroll className="size-3.5" />}
                  {src.id === 'lmsys_arena' && <Swords className="size-3.5" />}
                  {src.id === 'artificial_analysis' && <Zap className="size-3.5" />}
                  {src.id === 'aa_quality' && <Brain className="size-3.5" />}
                  {src.id === 'aa_speed' && <Gauge className="size-3.5" />}
                  {src.id === 'openrouter_rp' && <Drama className="size-3.5" />}
                  {src.id === 'composite_average' && <Sparkles className="size-3.5" />}
                  <span>{src.name}</span>
                  <span
                    className={cn(
                      'text-[10px] px-1 rounded-full font-mono',
                      isSelected ? 'bg-white/20 text-white' : 'bg-muted/20 text-muted',
                    )}
                  >
                    {src.items?.length || 0}
                  </span>
                </button>
              )
            })}
          </div>

          {currSrc && (
            isComposite ? (
              <div className="flex items-start gap-3 p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-300 text-xs leading-relaxed">
                <AlertTriangle className="size-5 shrink-0 text-amber-500 mt-0.5" />
                <div className="space-y-1">
                  <div className="font-bold text-sm flex items-center gap-2">
                    <span>综合平均天梯（娱乐参考）</span>
                    <Chip size="sm" variant="soft" color="warning">
                      <Chip.Label className="text-[10px]">非官方加权</Chip.Label>
                    </Chip>
                  </div>
                  <p>
                    汇总 EQ-Bench 与 Arena 中的 {currSrc.items?.length || 0} 款模型，未上榜按第 46 名折算平均名次。
                  </p>
                </div>
              </div>
            ) : (
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl bg-surface-secondary/40 border border-separator/50 text-xs">
                <div>
                  <span className="font-semibold text-foreground mr-2">【{currSrc.name}】</span>
                  <span className="text-muted">{currSrc.description}</span>
                  <p className="text-[11px] text-muted mt-1">
                    {currSrc.updated_at ? `数据时间：${currSrc.updated_at}` : '尚无数据'}
                    {currSrc.status === 'cached' && ' · 本地缓存'}
                    {currSrc.error && ` · ${currSrc.error}`}
                  </p>
                </div>
                <span className="font-mono text-[11px] text-accent shrink-0 font-medium">
                  核心指标：{currSrc.metric_name}
                </span>
              </div>
            )
          )}

          {/* 厂商过滤与搜索 */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-1">
              {[
                { id: 'all', label: '全部' },
                { id: 'openai', label: 'OpenAI' },
                { id: 'anthropic', label: 'Claude' },
                { id: 'gemini', label: 'Gemini' },
                { id: 'deepseek', label: 'DeepSeek' },
                { id: 'glm', label: '智谱/GLM' },
                { id: 'ollama', label: '开源/本地' },
              ].map((f) => (
                <Button
                  key={f.id}
                  size="sm"
                  variant={providerFilter === f.id ? 'secondary' : 'ghost'}
                  className="h-7 px-2.5 text-xs"
                  onPress={() => setProviderFilter(f.id)}
                >
                  {f.label}
                </Button>
              ))}
            </div>

            <SearchField value={search} onChange={setSearch} aria-label="搜索榜单模型" className="w-full sm:w-64">
              <SearchField.Group className="h-8">
                <SearchField.SearchIcon />
                <SearchField.Input placeholder="搜索模型名称 / 标签…" className="text-xs font-mono" />
                <SearchField.ClearButton />
              </SearchField.Group>
            </SearchField>
          </div>

          {/* 表格 */}
          <div className="border border-separator/80 rounded-xl overflow-hidden bg-background/40">
            <div className="overflow-x-auto cp-scroll">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-separator/80 bg-surface-secondary/70 text-muted font-medium text-[11px]">
                    <th className="py-2.5 px-3 w-14 text-center">
                      {isComposite ? '综合' : currSrc?.id === 'openrouter_rp' ? '序号' : '排名'}
                    </th>
                    <th className="py-2.5 px-3">模型名称</th>
                    <th className="py-2.5 px-3 w-24">服务厂商</th>
                    <th className="py-2.5 px-3 w-40">{isComposite ? '平均名次' : currSrc?.metric_name}</th>
                    <th className="py-2.5 px-3">专项指标 / 标签</th>
                    <th className="py-2.5 px-3 w-28 text-right">快捷装配</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-separator/40">
                  {filteredItems.map((item) => {
                    const isCurrent =
                      editModel.toLowerCase() === item.model.toLowerCase() ||
                      (editModel.toLowerCase() === 'glm-5.3-flash' && item.model.toLowerCase() === 'ox-alpha')

                    return (
                      <tr
                        key={item.model}
                        className={cn(
                          'transition-colors hover:bg-surface-secondary/40',
                          isCurrent && 'bg-accent/5 font-medium',
                        )}
                      >
                        <td className="py-2.5 px-3 text-center font-mono text-muted">
                          {item.rank <= 3 ? (
                            <span className="inline-flex size-6 items-center justify-center rounded-full bg-amber-500/15 text-amber-600 dark:text-amber-400 font-bold text-xs">
                              {item.rank}
                            </span>
                          ) : (
                            <span>{item.rank}</span>
                          )}
                        </td>
                        <td className="py-2.5 px-3 font-mono font-medium text-foreground">
                          <div className="flex items-center gap-2 flex-wrap">
                            <ProviderLogo provider={item.provider} model={item.model} />
                            <span className="font-semibold">{item.model}</span>
                          </div>
                        </td>
                        <td className="py-2.5 px-3">
                          <Chip size="sm" variant="soft" color="default">
                            <Chip.Label className="font-mono text-[10px] uppercase">{item.provider}</Chip.Label>
                          </Chip>
                        </td>
                        <td className="py-2.5 px-3">
                          <div className="space-y-1">
                            <div className="flex justify-between items-center text-[11px] font-mono">
                              <span className="font-bold text-foreground">{item.metric_val}</span>
                              {item.sub_score && item.sub_score !== item.metric_val && (
                                <span className="text-[10px] text-muted">{item.sub_score}</span>
                              )}
                            </div>
                            {item.score != null && (
                              <div className="h-1.5 w-full bg-separator/50 rounded-full overflow-hidden">
                                <div
                                  className={cn(
                                    'h-full rounded-full',
                                    item.rank <= 3 ? 'bg-amber-500' : item.rank <= 10 ? 'bg-accent' : 'bg-muted/80',
                                  )}
                                  style={{ width: `${Math.min(100, Math.max(15, (item.score / maxScore) * 100))}%` }}
                                />
                              </div>
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 px-3">
                          <div className="flex flex-wrap items-center gap-1">
                            {item.details?.ttft && (
                              <span className="text-[10px] font-mono bg-surface-secondary px-1.5 py-0.5 rounded text-muted">
                                TTFT: {item.details.ttft}
                              </span>
                            )}
                            {item.details?.tps && (
                              <span className="text-[10px] font-mono bg-surface-secondary px-1.5 py-0.5 rounded text-muted">
                                TPS: {item.details.tps}
                              </span>
                            )}
                            {item.details?.price && (
                              <span className="text-[10px] font-mono bg-surface-secondary px-1.5 py-0.5 rounded text-muted">
                                {item.details.price}
                              </span>
                            )}
                            {(item.tags || []).slice(0, 4).map((tag) => (
                              <span
                                key={tag}
                                className="text-[10px] px-1.5 py-0.5 rounded bg-accent/10 text-accent"
                              >
                                {tag}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td className="py-2.5 px-3 text-right">
                          <Button
                            size="sm"
                            variant={isCurrent ? 'secondary' : 'primary'}
                            className="h-7 px-2.5 text-[11px]"
                            onPress={() => onApplyModel(item)}
                          >
                            {isCurrent ? '已选用' : '填入配置'}
                          </Button>
                        </td>
                      </tr>
                    )
                  })}
                  {filteredItems.length === 0 && (
                    <tr>
                      <td colSpan={6} className="py-8 text-center text-xs text-muted">
                        未找到符合当前筛选条件的模型
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </Card>
  )
}
