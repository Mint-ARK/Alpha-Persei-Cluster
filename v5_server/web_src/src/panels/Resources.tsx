import { useEffect, useState } from 'react'
import { Download, FileStack, RefreshCw, ServerOff, SlidersHorizontal } from 'lucide-react'
import { Button, Card, Tabs } from '@heroui/react'
import { PageHeader } from '../components/kit'
import { useServer } from '../lib/serverContext'
import {
  fetchResourceDistribution,
  type EnqueuedDownload,
  type ResourceDistributionData,
  type ResourcePlatform,
} from '../lib/api'
import ResourceManifestManager from './ResourceManifestManager'
import ResourceDownloadQueue, { type DownloadPrefillRequest } from './ResourceDownloadQueue'
import ResourceStorage from './ResourceStorage'

type ResourceTabKey = 'channels' | 'downloads' | 'manifests'

export default function ResourcesPanel() {
  const { isOnline, resVersionInfo } = useServer()
  const [activeTab, setActiveTab] = useState<ResourceTabKey>('channels')
  const [distribution, setDistribution] = useState<ResourceDistributionData | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [queuedManifest, setQueuedManifest] = useState<EnqueuedDownload | null>(null)
  const [downloadPrefill, setDownloadPrefill] = useState<DownloadPrefillRequest | null>(null)

  const load = async () => {
    setLoading(true)
    setError('')
    try {
      const result = await fetchResourceDistribution()
      if (result.code !== 0) throw new Error(result.msg)
      setDistribution(result.data)
    } catch (e: any) {
      setError(e.message || '读取资源分发配置失败')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (isOnline) {
      void load()
    }
  }, [isOnline, resVersionInfo?.current_version])

  const handleQuickDownload = (platform: ResourcePlatform, profileId: string) => {
    setDownloadPrefill({
      platform,
      sourceKey: `p:${profileId}`,
      nonce: Date.now(),
    })
    setActiveTab('downloads')
  }

  const handleQueuedOfficial = (queued: EnqueuedDownload) => {
    setQueuedManifest(queued)
    setActiveTab('downloads')
  }

  const standbyFallback = (
    <Card className="p-8 border border-separator/60 text-center space-y-3">
      <p className="text-sm font-medium text-foreground">
        {!isOnline
          ? '本地服务未启动，启动后将自动读取各平台资源方案'
          : loading
            ? '正在读取资源分发配置…'
            : '尚未获取到资源配置'}
      </p>
      <p className="text-xs text-muted">
        {!isOnline
          ? '请先前往「状态总览」启动本地 Python 内核。'
          : '如加载异常，可点击右上角「刷新配置」重试。'}
      </p>
      {!isOnline && (
        <div className="pt-1">
          <Button
            size="sm"
            variant="primary"
            onPress={() => window.dispatchEvent(new CustomEvent('nav-to-tab', { detail: 'overview' }))}
          >
            前往状态总览
          </Button>
        </div>
      )}
    </Card>
  )

  return (
    <div className="space-y-5">
      <PageHeader
        title="资源分发"
        description="统一配置三端下发给游戏的资源版本、下载游戏资产包，以及检测官方更新与管理自定义兼容版本（对全部存档生效）。"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <ResourceStorage online={isOnline} />
            <Button variant="secondary" isDisabled={!isOnline || loading} onPress={load}>
              <RefreshCw className={`size-4 ${loading ? 'animate-spin' : ''}`} />
              刷新配置
            </Button>
          </div>
        }
      />

      {!isOnline && (
        <Card className="border border-accent/30 bg-accent-soft/20 px-4 py-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 text-xs text-foreground">
              <ServerOff className="size-4 text-accent shrink-0" />
              <span>当前处于离线待命状态：启动本地服务后即可读取分发配置、检测官方更新或开始队列下载。</span>
            </div>
            <Button
              size="sm"
              variant="secondary"
              onPress={() => window.dispatchEvent(new CustomEvent('nav-to-tab', { detail: 'overview' }))}
            >
              打开状态总览
            </Button>
          </div>
        </Card>
      )}

      {error && (
        <Card className="border border-danger/30 bg-danger-soft/20 px-4 py-3">
          <p role="alert" className="text-xs text-danger">
            {error}
          </p>
        </Card>
      )}

      <Tabs
        selectedKey={activeTab}
        onSelectionChange={(k) => setActiveTab(String(k) as ResourceTabKey)}
        className="w-full"
      >
        <Tabs.ListContainer className="w-full">
          <Tabs.List aria-label="资源分发工作区" className="w-full flex-wrap sm:flex-nowrap">
            <Tabs.Tab id="channels" className="flex-1 justify-center gap-2 py-2">
              <Tabs.Indicator />
              <SlidersHorizontal className="size-4" />
              <span>渠道分发</span>
            </Tabs.Tab>
            <Tabs.Tab id="downloads" className="flex-1 justify-center gap-2 py-2">
              <Tabs.Indicator />
              <Download className="size-4" />
              <span>资源下载</span>
            </Tabs.Tab>
            <Tabs.Tab id="manifests" className="flex-1 justify-center gap-2 py-2">
              <Tabs.Indicator />
              <FileStack className="size-4" />
              <span>清单与更新</span>
            </Tabs.Tab>
          </Tabs.List>
        </Tabs.ListContainer>

        <Tabs.Panel id="channels" className="pt-5">
          {distribution ? (
            <ResourceManifestManager
              activeSection="channels"
              data={distribution}
              onSaved={setDistribution}
              onQuickDownload={handleQuickDownload}
              disabled={!isOnline}
            />
          ) : (
            standbyFallback
          )}
        </Tabs.Panel>

        <Tabs.Panel id="downloads" className="pt-5">
          <ResourceDownloadQueue
            online={isOnline}
            distribution={distribution}
            queuedManifest={queuedManifest}
            prefillRequest={downloadPrefill}
            onCatalogueChanged={load}
          />
        </Tabs.Panel>

        <Tabs.Panel id="manifests" className="pt-5">
          {distribution ? (
            <ResourceManifestManager
              activeSection="manifests"
              data={distribution}
              onSaved={setDistribution}
              onQuickDownload={handleQuickDownload}
              onQueuedOfficial={handleQueuedOfficial}
              disabled={!isOnline}
            />
          ) : (
            standbyFallback
          )}
        </Tabs.Panel>
      </Tabs>
    </div>
  )
}
