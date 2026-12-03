import { useEffect, useState } from 'react'
import { CloudDownload, Plus, RefreshCw, X } from 'lucide-react'
import { Button, Card, Checkbox, Chip, Label, ListBox, Modal, Select } from '@heroui/react'
import { Section } from '../components/kit'
import {
  checkOfficialUpdate,
  enqueueOfficialManifest,
  type CheckUpdateData,
  type EnqueuedDownload,
  type ResourcePlatform,
  type VoiceLanguage,
} from '../lib/api'
import { platformNames, platformChannels } from './ResourcePlatformCard'
import { toast } from '../lib/toast'

export default function OfficialResourceProbe({
  online,
  onQueued,
  platform: syncedPlatform,
  variant = 'section',
}: {
  online: boolean
  onQueued: (result: EnqueuedDownload) => void
  platform?: ResourcePlatform
  variant?: 'section' | 'trigger'
}) {
  const [platform, setPlatform] = useState<ResourcePlatform>(syncedPlatform || 'pc')
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)
  const [voiceLanguages, setVoiceLanguages] = useState<VoiceLanguage[]>(['zh', 'ja'])
  const [result, setResult] = useState<CheckUpdateData | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (syncedPlatform && syncedPlatform !== platform) {
      setPlatform(syncedPlatform)
      setResult(null)
    }
  }, [syncedPlatform])

  const check = async () => {
    setOpen(true)
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const response = await checkOfficialUpdate(platform)
      if (response.code !== 0) throw new Error(response.msg)
      setResult(response.data)
    } catch (e: any) {
      const msg = e.message || '检查官方更新失败'
      setError(msg)
      toast.danger(msg)
    } finally {
      setBusy(false)
    }
  }

  const addManifest = async () => {
    if (!result?.remote_assethash || result.platform !== platform || busy || adding) return
    setAdding(true)
    setError('')
    try {
      const response = await enqueueOfficialManifest(platform, result.remote_assethash, voiceLanguages)
      if (response.code !== 0) throw new Error(response.msg)
      setOpen(false)
      onQueued(response.data)
      toast.success(`已将 ${platformNames[platform]} 最新官方清单加入下载队列`)
    } catch (e: any) {
      const errMsg = e.message || '加入队列失败'
      setError(errMsg)
      toast.danger(errMsg)
    } finally {
      setAdding(false)
    }
  }

  return (
    <>
      {variant === 'trigger' ? (
        <Button size="sm" variant="secondary" className="gap-1.5" isDisabled={!online || busy || adding} onPress={check}>
          <CloudDownload className="size-4" />
          检查并拉取官方清单
        </Button>
      ) : (
        <Section
          title="官方资源更新检测"
          description="联网对比官方最新版本与本地已有资源差异，可一键将最新的官方清单（含语音索引）拉取到本地。"
        >
          <Card className="grid gap-5 p-5 border border-separator/60 md:grid-cols-[minmax(0,1fr)_20rem] md:items-center">
            <div className="flex items-start gap-3">
              <span className="grid size-11 shrink-0 place-items-center rounded-2xl bg-accent/10 text-accent">
                <CloudDownload className="size-5" />
              </span>
              <div className="space-y-1.5">
                <h3 className="font-semibold text-foreground">检查官方最新版本</h3>
                <p className="text-xs leading-relaxed text-muted">
                  只读取官方接口与本地清单对比差异，不会直接下载游戏安装包或占用大量硬盘空间；检测到新版本后可按需入队拉取。
                </p>
                <div className="pt-1 flex flex-wrap gap-2">
                  <Chip size="sm" variant="soft">{platformNames[platform]}</Chip>
                  <Chip size="sm" variant="soft" color={result?.has_update ? 'warning' : 'default'}>
                    {result ? `官方 ${result.remote_app_version || '未知'} / ${result.remote_version}` : '尚未检测'}
                  </Chip>
                </div>
              </div>
            </div>
            <div className="space-y-3">
              <Select
                aria-label="更新检测平台"
                selectedKey={platform}
                isDisabled={busy || adding}
                onSelectionChange={(key) => {
                  if (key) {
                    setPlatform(key as ResourcePlatform)
                    setResult(null)
                  }
                }}
              >
                <Label>检测目标平台（渠道 {platformChannels[platform]}）</Label>
                <Select.Trigger>
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    {(['pc', 'android', 'ios'] as const).map((p) => (
                      <ListBox.Item key={p} id={p} textValue={platformNames[p]}>
                        {platformNames[p]}
                      </ListBox.Item>
                    ))}
                  </ListBox>
                </Select.Popover>
              </Select>
              <Button className="w-full gap-1.5" variant="primary" isDisabled={!online || busy || adding} onPress={check}>
                <CloudDownload className="size-4" />
                检查官方更新
              </Button>
            </div>
          </Card>
        </Section>
      )}

      <Modal.Root isOpen={open} onOpenChange={setOpen}>
        <Modal.Backdrop className="fixed inset-0 z-50 flex items-center justify-center bg-black/55 backdrop-blur-xs p-4">
          <Modal.Container className="w-full max-w-2xl pointer-events-none">
            <Modal.Dialog className="flex max-h-[88vh] w-full flex-col pointer-events-auto rounded-2xl border border-separator bg-surface p-5 shadow-2xl">
              <Modal.Header className="flex flex-row items-start justify-between gap-3 border-b border-separator pb-3">
                <div>
                  <Modal.Heading className="text-base font-semibold">官方更新对比</Modal.Heading>
                  <p className="mt-1 text-xs text-muted">
                    {platformNames[platform]} · 渠道 {platformChannels[platform]}
                  </p>
                </div>
                <Button isIconOnly size="sm" variant="ghost" aria-label="关闭官方检测" onPress={() => setOpen(false)}>
                  <X className="size-4" />
                </Button>
              </Modal.Header>

              <Modal.Body className="min-h-0 space-y-4 overflow-y-auto py-4 cp-scroll">
                {busy && (
                  <p className="flex items-center gap-2 py-8 text-sm text-muted">
                    <RefreshCw className="size-4 animate-spin" />
                    正在连接官方服务器获取最新版本信息…
                  </p>
                )}
                {error && <p role="alert" className="text-sm text-danger">{error}</p>}
                {result && (
                  <>
                    <div className="grid gap-3 rounded-xl bg-surface-secondary p-4 sm:grid-cols-3">
                      {[
                        ['本地当前版本', `${result.local_app_version || '未知'} / ${result.local_version}`, result.local_version_name],
                        ['官方当前版本', `${result.remote_app_version || '未知'} / ${result.remote_version}`, result.remote_version_name],
                        ['官方最新安装包', result.remote_install_version || '未返回', 'install 条目'],
                      ].map(([title, value, description]) => (
                        <div key={title}>
                          <p className="text-xs text-muted">{title}</p>
                          <p className="my-1 font-mono text-lg font-semibold">{value}</p>
                          <p className="text-xs text-muted">{description}</p>
                        </div>
                      ))}
                    </div>

                    <div className="space-y-3 rounded-xl bg-surface-secondary p-3.5 text-xs select-text">
                      <p className="font-medium text-foreground">
                        当前渠道：{(platformNames as Record<string, string>)[result.platform] || result.platform}（渠道 {result.channel_id}）
                      </p>
                      <div>
                        <p className="text-muted">本地完整清单文件名</p>
                        <p className="break-all font-mono mt-0.5">{result.local_assethash || '暂无'}</p>
                      </div>
                      <div>
                        <p className="text-muted">官方完整清单文件名</p>
                        <p className="break-all font-mono mt-0.5">{result.remote_assethash}</p>
                      </div>
                      <p className={result.remote_manifest_present && result.remote_manifest_valid ? 'text-success font-medium' : 'text-muted'}>
                        {result.remote_manifest_present
                          ? result.remote_manifest_valid
                            ? '这份官方清单已经保存到本地，你可以直接去「资源下载」里下载它的游戏资产。'
                            : '本地已有同名文件但校验未通过，建议重新拉取一次。'
                          : '本地尚未保存这份清单，点击右下角即可加入队列拉取。'}
                      </p>
                    </div>

                    {!!result.remote_candidates?.length && (
                      <div className="space-y-2">
                        <h3 className="text-xs font-semibold text-muted">官方返回的版本条目</h3>
                        {result.remote_candidates.map((row, i) => (
                          <div className="space-y-1 rounded-xl border border-separator/70 p-3 text-xs" key={i}>
                            <p className="font-medium">
                              {row.type} · {row.app_version ? `${row.app_version} / ` : ''}
                              {row.version} · {row.version_name} · 渠道 {row.channel_id}
                            </p>
                            {row.assethash && <p className="break-all font-mono text-muted">{row.assethash}</p>}
                          </div>
                        ))}
                      </div>
                    )}

                    {result.diff_ready === false ? (
                      <p className="text-sm text-warning">{result.diff_error}</p>
                    ) : (
                      <div className="space-y-3 rounded-xl border border-separator/60 p-3.5">
                        <Chip variant="soft" size="sm" color={result.has_update ? 'accent' : 'success'}>
                          {result.has_update ? '检测到与本地存在资源差异' : '本地清单与官方完全一致'}
                        </Chip>
                        <div className="grid grid-cols-3 gap-3 text-center text-sm">
                          <p>
                            新增 / 移除<br />
                            <strong>+{result.diff_summary.added_count} / -{result.diff_summary.removed_count}</strong>
                          </p>
                          <p>
                            变更文件数<br />
                            <strong>{result.diff_summary.modified_count}</strong>
                          </p>
                          <p>
                            差量总大小<br />
                            <strong>{result.diff_summary.total_download_mb} MB</strong>
                          </p>
                        </div>
                        <p className="text-xs text-muted">
                          共比对 {result.total_remote_assets.toLocaleString()} 个资源文件。即使清单一致，若怀疑本地文件损坏缺失，也可以去「资源下载」重新校检。
                        </p>
                      </div>
                    )}

                    <fieldset className="space-y-2 rounded-xl border border-separator/60 p-3">
                      <legend className="px-1 text-xs font-medium text-muted">拉取时顺便准备对应的语音索引</legend>
                      <p className="text-[11px] text-muted">
                        同时勾选中文与日语语音并拉取完成后，将按「套」自动封存记录为只读的「官方」清单，防止被误改或混用。
                      </p>
                      <div className="flex flex-wrap gap-5">
                        {([['zh', '中文语音'], ['ja', '日语语音']] as const).map(([lang, label]) => (
                          <Checkbox
                            key={lang}
                            isSelected={voiceLanguages.includes(lang)}
                            isDisabled={busy || adding}
                            onChange={(checked) =>
                              setVoiceLanguages((cur) =>
                                checked ? [...cur, lang] : cur.filter((x) => x !== lang),
                              )
                            }
                          >
                            <Checkbox.Content>
                              <Checkbox.Control>
                                <Checkbox.Indicator />
                              </Checkbox.Control>
                              <Label className="text-xs cursor-pointer">{label}</Label>
                            </Checkbox.Content>
                          </Checkbox>
                        ))}
                      </div>
                    </fieldset>
                  </>
                )}
              </Modal.Body>

              <Modal.Footer className="flex flex-wrap justify-between gap-2 border-t border-separator pt-3">
                <Button size="sm" variant="secondary" onPress={() => setOpen(false)}>关闭</Button>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="ghost" isDisabled={!online || busy || adding} onPress={check}>
                    重新检测
                  </Button>
                  <Button
                    size="sm"
                    variant="primary"
                    className="gap-1.5"
                    isDisabled={!online || busy || adding || !result?.remote_assethash}
                    onPress={addManifest}
                  >
                    <Plus className="size-4" />
                    {adding ? '正在加入…' : '拉取该官方清单'}
                  </Button>
                </div>
              </Modal.Footer>
            </Modal.Dialog>
          </Modal.Container>
        </Modal.Backdrop>
      </Modal.Root>
    </>
  )
}
