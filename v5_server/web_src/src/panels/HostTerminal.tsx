import { useEffect, useMemo, useRef, useState } from 'react'
import { Button, Card, Chip, SearchField } from '@heroui/react'
import { ArrowDown, Check, Copy, Trash2 } from 'lucide-react'
import { PageHeader, PlainSwitch, StatusDot } from '../components/kit'
import { useDesktopHost } from '../lib/desktopHost'

type LevelFilter = 'ALL' | 'ERROR' | 'WARN' | 'STDERR'

export default function HostTerminalPanel() {
  const { isDesktopHost, hostState, logs, clearLogs, copyLogs } = useDesktopHost()
  const [keyword, setKeyword] = useState('')
  const [level, setLevel] = useState<LevelFilter>('ALL')
  const [autoScroll, setAutoScroll] = useState(true)
  const [copied, setCopied] = useState(false)
  const [hasNewBelow, setHasNewBelow] = useState(false)

  const scrollBoxRef = useRef<HTMLDivElement>(null)
  const atBottomRef = useRef(true)

  const filteredLogs = useMemo(() => {
    const q = keyword.trim().toLowerCase()
    return logs.filter((line) => {
      if (level === 'ERROR' && !line.includes('ERROR') && !line.includes('FAIL') && !line.includes('Traceback')) {
        return false
      }
      if (level === 'WARN' && !line.includes('WARN')) {
        return false
      }
      if (level === 'STDERR' && !line.includes('[STDERR]')) {
        return false
      }
      if (q && !line.toLowerCase().includes(q)) {
        return false
      }
      return true
    })
  }, [logs, keyword, level])

  const handleScroll = () => {
    const el = scrollBoxRef.current
    if (!el) return
    const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 36
    atBottomRef.current = atBottom
    if (atBottom) setHasNewBelow(false)
  }

  const scrollToBottom = () => {
    const el = scrollBoxRef.current
    if (!el) return
    el.scrollTo({ top: el.scrollHeight, behavior: 'smooth' })
    atBottomRef.current = true
    setHasNewBelow(false)
  }

  useEffect(() => {
    const el = scrollBoxRef.current
    if (!el) return
    if (autoScroll && atBottomRef.current) {
      el.scrollTop = el.scrollHeight
    } else if (!atBottomRef.current && filteredLogs.length > 0) {
      setHasNewBelow(true)
    }
  }, [filteredLogs, autoScroll])

  const handleCopy = async () => {
    if (isDesktopHost) {
      await copyLogs()
    } else {
      await navigator.clipboard.writeText(filteredLogs.join('\n'))
    }
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="运行日志监视器"
        description="由桌面宿主直接捕获的 Python 进程 stdout / stderr 与证书、端口、HOSTS 运维流水（服务未就绪或异常崩溃时依然完整保留）。"
        actions={
          <div className="flex items-center gap-2">
            <Chip size="sm" variant="soft" color={hostState?.serverRunning ? 'success' : 'default'}>
              <StatusDot tone={hostState?.serverRunning ? 'success' : 'default'} pulse={Boolean(hostState?.serverRunning)} />
              <Chip.Label className="ms-1.5 font-mono">
                缓冲 {logs.length} / 2500 行
              </Chip.Label>
            </Chip>
            <Button size="sm" variant="secondary" className="gap-1.5" onPress={() => void handleCopy()}>
              {copied ? <Check className="size-3.5 text-success" /> : <Copy className="size-3.5" />}
              {copied ? '已复制' : '复制全部'}
            </Button>
            <Button
              size="sm"
              variant="ghost"
              className="gap-1.5 text-danger"
              onPress={() => void clearLogs()}
            >
              <Trash2 className="size-3.5" />
              清空缓冲
            </Button>
          </div>
        }
      />

      <Card className="p-4 space-y-3">
        {/* 过滤控制条 */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            {(['ALL', 'ERROR', 'WARN', 'STDERR'] as const).map((lv) => (
              <Button
                key={lv}
                size="sm"
                variant={level === lv ? 'primary' : 'secondary'}
                className="h-7 px-2.5 text-xs font-mono"
                onPress={() => setLevel(lv)}
              >
                {lv === 'ALL' ? '全部' : lv}
              </Button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-3 flex-1 justify-end min-w-[260px]">
            <SearchField
              aria-label="过滤日志"
              className="w-full max-w-xs"
              value={keyword}
              onChange={setKeyword}
            >
              <SearchField.Group>
                <SearchField.SearchIcon />
                <SearchField.Input placeholder="过滤关键词 (如 ERROR, CertManager, CS_)..." />
                <SearchField.ClearButton onPress={() => setKeyword('')} />
              </SearchField.Group>
            </SearchField>

            <div className="flex items-center gap-2 shrink-0">
              <span className="text-xs text-muted">自动滚屏</span>
              <PlainSwitch
                label="自动滚屏"
                isSelected={autoScroll}
                onChange={(val) => {
                  setAutoScroll(val)
                  if (val) scrollToBottom()
                }}
              />
            </div>
          </div>
        </div>

        {/* 暗色终端输出区 */}
        <div className="relative">
          <div
            ref={scrollBoxRef}
            onScroll={handleScroll}
            className="h-[calc(100vh-290px)] min-h-[380px] overflow-y-auto rounded-xl border border-slate-800/80 bg-[#0B0F19] p-3.5 font-mono text-xs leading-relaxed text-sky-300 select-text cp-scroll space-y-0.5"
          >
            {filteredLogs.length === 0 ? (
              <div className="flex h-full items-center justify-center text-slate-500">
                {logs.length === 0 ? '暂无输出日志，启动服务端后将在此实时显示…' : '没有匹配当前筛选条件的日志'}
              </div>
            ) : (
              filteredLogs.map((line, idx) => {
                const isErr = line.includes('ERROR') || line.includes('FAIL') || line.includes('[STDERR]') || line.includes('Traceback')
                const isWarn = line.includes('WARNING') || line.includes('[WARN]')
                const isSuccess = line.includes('SUCCESS') || line.includes('就绪')
                const isSystem = line.startsWith('[')

                let tone = 'text-slate-200'
                if (isErr) tone = 'text-rose-400'
                else if (isWarn) tone = 'text-amber-300'
                else if (isSuccess) tone = 'text-emerald-400'
                else if (isSystem) tone = 'text-sky-300'

                return (
                  <div key={idx} className="flex items-start gap-3 rounded px-1.5 py-0.5 hover:bg-white/5">
                    <span className="w-10 shrink-0 text-right text-[10px] text-slate-600 select-none tabular-nums">
                      {idx + 1}
                    </span>
                    <span className={`break-all whitespace-pre-wrap ${tone}`}>{line}</span>
                  </div>
                )
              })
            )}
          </div>

          {hasNewBelow && (
            <Button
              size="sm"
              variant="primary"
              className="absolute bottom-4 right-5 shadow-lg gap-1"
              onPress={scrollToBottom}
            >
              <ArrowDown className="size-3.5" />
              回到底部
            </Button>
          )}
        </div>
      </Card>
    </div>
  )
}
