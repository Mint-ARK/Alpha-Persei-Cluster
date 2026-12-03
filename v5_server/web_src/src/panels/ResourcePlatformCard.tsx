import { useState } from 'react'
import { ChevronDown, ChevronUp, Copy, Check, Download, FilePlus2 } from 'lucide-react'
import { Button, Card, Chip, Label, ListBox, Select } from '@heroui/react'
import type { ChannelManifestSelection, ResourceDistributionData, ResourcePlatform } from '../lib/api'
import { toast } from '../lib/toast'

export const platformNames = { pc: 'PC · Windows', android: 'Android 官服', ios: 'iPhone / iPad' }
export const platformChannels = { pc: '9', android: '7', ios: '7' }

export function formatOriginBadge(origin: 'native' | 'derived'): string {
  return origin === 'native' ? '官方' : '自定义'
}

export function formatManifestLabel(label: string, stripOriginPrefix = false): string {
  const normalized = (label || '').trim().replace(/^原生\s+/, '官方 ')
  if (!stripOriginPrefix) return normalized
  return normalized.replace(/^(?:官方|原生)\s+/, '')
}

export function formatLooseManifestName(filename: string): string {
  const m = (filename || '').trim().match(/^assethash_(\d+)_(\d+)_[0-9a-f]*([0-9a-f]{8})\.bytes$/i)
  if (!m) return filename
  return `${m[1]}/${m[2]} · ${m[3]}`
}

export default function ResourcePlatformCard({
  platform,
  data,
  value,
  onChange,
  disabled,
  onQuickDownload,
  onCreateCustom,
}: {
  platform: ResourcePlatform
  data: ResourceDistributionData
  value: ChannelManifestSelection
  onChange: (value: ChannelManifestSelection) => void
  disabled: boolean
  onQuickDownload?: (platform: ResourcePlatform, profileId: string) => void
  onCreateCustom?: (platform: ResourcePlatform, baseId: string) => void
}) {
  const [advancedOpen, setAdvancedOpen] = useState(false)
  const [copied, setCopied] = useState(false)

  const row = data.platforms[platform]
  const available = data.profiles.filter((p) => p.platform === platform && p.ready && !p.removed)
  const officials = available.filter((p) => p.origin === 'native')
  const pending = value.selected_id === 'auto' ? null : available.find((p) => p.id === value.selected_id)

  const defaultAppVer = platform === 'pc' ? '307' : '308'
  const currentAppVer = value.app_version || defaultAppVer
  const basePlatform = platform === 'pc' ? 'Windows' : platformNames[platform]
  const baseAppOptions = [
    { id: 'auto', label: '自动跟随客户端' },
    { id: '307', label: `Build 307 (${basePlatform})` },
    { id: '308', label: `Build 308 (${basePlatform})` },
  ]
  const appOptions = baseAppOptions.some((o) => o.id === currentAppVer)
    ? baseAppOptions
    : [...baseAppOptions, { id: currentAppVer, label: `Build ${currentAppVer} (自定义)` }]

  const hasPendingChange =
    value.selected_id !== row.selected_id ||
    value.fallback_id !== row.fallback_id ||
    (value.app_version || defaultAppVer) !== (row.app_version || defaultAppVer)

  const effectiveTargetId = row.effective_id || officials[0]?.id || ''
  const customBaseId =
    row.effective.origin === 'native'
      ? row.effective.id
      : row.effective.base_id || row.latest_native_id || officials[0]?.id || ''

  const handleCopyHash = () => {
    if (!row.effective.assethash) return
    void navigator.clipboard.writeText(row.effective.assethash).then(() => {
      setCopied(true)
      toast.success(`已复制 ${platformNames[platform]} 当前清单文件名`)
      setTimeout(() => setCopied(false), 1500)
    })
  }

  return (
    <Card className="min-w-0 flex flex-col justify-between gap-4 p-5 border border-separator/60">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <h3 className="font-semibold text-foreground truncate">{platformNames[platform]}</h3>
            {hasPendingChange && (
              <Chip size="sm" variant="soft" color="warning">
                <Chip.Label>待应用</Chip.Label>
              </Chip>
            )}
          </div>
          <Chip size="sm" variant="soft">渠道 {row.channel_id}</Chip>
        </div>

        {/* 当前正在下发给客户端的状态卡片 */}
        <div className="space-y-1.5 rounded-xl border border-separator/50 bg-surface-secondary/50 p-3 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-foreground truncate" title={formatManifestLabel(row.effective.label)}>
              当前生效：{formatManifestLabel(row.effective.label, true)}
            </span>
            <div className="flex items-center gap-1 shrink-0">
              <Chip
                size="sm"
                variant="soft"
                color={row.effective.origin === 'native' ? 'success' : 'accent'}
              >
                <Chip.Label>{formatOriginBadge(row.effective.origin)}</Chip.Label>
              </Chip>
              <Chip size="sm" variant="soft" color="default">
                Build {row.effective.base_resource_version || row.effective.resource_version}
              </Chip>
            </div>
          </div>
          <p className="text-muted">
            客户端安装包：{row.app_version === 'auto' ? '自动跟随客户端' : `Build ${row.app_version || defaultAppVer}`}
            {' · '}
            {row.effective.origin === 'derived' ? `源自官方：${formatManifestLabel(row.effective.base_label)}` : '已校验官方资源目录'}
          </p>
        </div>

        {/* 主配置 1：下发资源版本 */}
        <Select
          aria-label={`${platformNames[platform]}分发清单`}
          selectedKey={value.selected_id}
          onSelectionChange={(key) => {
            if (key) onChange({ ...value, selected_id: String(key) })
          }}
          isDisabled={disabled}
        >
          <Label>下发给客户端的资源清单</Label>
          <Select.Trigger>
            <Select.Value />
            <Select.Indicator />
          </Select.Trigger>
          <Select.Popover>
            <ListBox>
              {row.asset_auto_available && (
                <ListBox.Item id="auto" textValue="自动匹配本地官方清单">
                  自动匹配本地官方清单
                </ListBox.Item>
              )}
              {available.map((p) => {
                const display = formatManifestLabel(p.label, true)
                return (
                  <ListBox.Item key={p.id} id={p.id} textValue={`${formatOriginBadge(p.origin)} · ${display}`}>
                    <div className="flex items-center justify-between gap-2 min-w-0">
                      <span className="truncate">{display}</span>
                      <span className="shrink-0 text-[10px] font-medium text-muted">
                        {formatOriginBadge(p.origin)}
                      </span>
                    </div>
                  </ListBox.Item>
                )
              })}
            </ListBox>
          </Select.Popover>
        </Select>

        {/* 主配置 2：客户端安装包版本 */}
        <Select
          aria-label={`${platformNames[platform]}客户端安装包版本`}
          selectedKey={currentAppVer}
          onSelectionChange={(key) => {
            if (key) onChange({ ...value, app_version: String(key) })
          }}
          isDisabled={disabled}
        >
          <Label>客户端安装包版本（用于版本检测对齐）</Label>
          <Select.Trigger>
            <Select.Value />
            <Select.Indicator />
          </Select.Trigger>
          <Select.Popover>
            <ListBox>
              {appOptions.map((o) => (
                <ListBox.Item key={o.id} id={o.id} textValue={o.label}>
                  {o.label}
                </ListBox.Item>
              ))}
            </ListBox>
          </Select.Popover>
        </Select>

        {pending && pending.id !== row.effective_id && (
          <p className="text-xs text-accent">
            待应用清单：[{formatOriginBadge(pending.origin)}] {formatManifestLabel(pending.label, true)}
          </p>
        )}
        {value.app_version && value.app_version !== row.app_version && (
          <p className="text-xs text-accent">
            待应用安装包：{value.app_version === 'auto' ? '自动跟随客户端' : `Build ${value.app_version}`}
          </p>
        )}
        {row.notice && <p className="text-xs text-warning">{row.notice}</p>}

        {/* 高级兼容设置折叠区 */}
        <div className="border-t border-separator/50 pt-2">
          <button
            type="button"
            onClick={() => setAdvancedOpen((v) => !v)}
            className="flex w-full cursor-pointer items-center justify-between py-1 text-xs font-medium text-muted transition-colors hover:text-foreground"
          >
            <span>备用官方清单与底层校验信息</span>
            {advancedOpen ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
          </button>

          {advancedOpen && (
            <div className="mt-2.5 space-y-3 rounded-xl border border-separator/50 bg-surface-secondary/35 p-3">
              <Select
                aria-label={`${platformNames[platform]}备用官方清单`}
                selectedKey={value.fallback_id}
                onSelectionChange={(key) => {
                  if (key) onChange({ ...value, fallback_id: String(key) })
                }}
                isDisabled={disabled}
              >
                <Label>备用官方清单（自定义清单异常时自动切回）</Label>
                <Select.Trigger>
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    {officials.map((p) => (
                      <ListBox.Item key={p.id} id={p.id} textValue={formatManifestLabel(p.label)}>
                        {formatManifestLabel(p.label)}
                      </ListBox.Item>
                    ))}
                  </ListBox>
                </Select.Popover>
              </Select>

              <div className="space-y-1">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] text-muted">当前生效清单文件</span>
                  <button
                    type="button"
                    onClick={handleCopyHash}
                    className="inline-flex cursor-pointer items-center gap-1 text-[11px] text-accent hover:underline"
                  >
                    {copied ? <Check className="size-3" /> : <Copy className="size-3" />}
                    {copied ? '已复制' : '复制'}
                  </button>
                </div>
                <p className="break-all font-mono text-[11px] text-muted/90 select-all">
                  {row.effective.assethash}
                </p>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* 卡片快捷联动按钮 */}
      {(onQuickDownload || onCreateCustom) && (
        <div className="flex flex-wrap items-center gap-2 border-t border-separator/50 pt-3">
          {onQuickDownload && effectiveTargetId && (
            <Button
              size="sm"
              variant="secondary"
              className="flex-1 h-8 gap-1.5 text-xs"
              isDisabled={disabled}
              onPress={() => onQuickDownload(platform, effectiveTargetId)}
            >
              <Download className="size-3.5" />
              下载此版本
            </Button>
          )}
          {onCreateCustom && customBaseId && (
            <Button
              size="sm"
              variant="ghost"
              className="flex-1 h-8 gap-1.5 text-xs"
              isDisabled={disabled}
              onPress={() => onCreateCustom(platform, customBaseId)}
            >
              <FilePlus2 className="size-3.5" />
              新建自定义版
            </Button>
          )}
        </div>
      )}
    </Card>
  )
}
