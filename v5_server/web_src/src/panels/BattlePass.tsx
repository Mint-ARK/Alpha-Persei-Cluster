import { useState, useEffect, useCallback } from 'react'
import {
  CreditCard,
  Award,
  Sparkles,
  ShieldAlert,
  RotateCw,
} from 'lucide-react'
import {
  Button,
  Card,
  Description,
  Label,
  ListBox,
  Select,
  cn,
} from '@heroui/react'
import { PageHeader, PlainSwitch, Section } from '../components/kit'
import { confirmAction } from '../components/ConfirmDialog'
import { useServer } from '../lib/serverContext'
import { toast } from '../lib/toast'
import {
  fetchRechargeStatus,
  resetRechargeScope,
  updatePaidRights,
  type PaidRightsPatch,
  type RechargeStatusData,
  type RechargeResetScope,
} from '../lib/api'

export default function BattlePassPanel() {
  const { activeUid } = useServer()

  const showToast = (tone: 'success' | 'warning' | 'danger' | 'info', text: string) => {
    toast.show(text, tone)
  }

  const [rechargeData, setRechargeData] = useState<RechargeStatusData | null>(null)
  const [rechargeLoading, setRechargeLoading] = useState(false)
  const [resettingScope, setResettingScope] = useState<string | null>(null)
  const [rightsSaving, setRightsSaving] = useState(false)

  const displayDeadline = (ts: number | undefined) =>
    ts ? new Date(ts * 1000).toLocaleString('zh-CN', { hour12: false }) : '未购买'

  const loadRechargeStatus = useCallback(async () => {
    if (!activeUid) return
    setRechargeLoading(true)
    try {
      const res = await fetchRechargeStatus(activeUid)
      if (res && res.code === 0 && res.data) {
        setRechargeData(res.data)
      }
    } catch {
      // 离线时不打断主流程
    } finally {
      setRechargeLoading(false)
    }
  }, [activeUid])

  useEffect(() => {
    loadRechargeStatus()
  }, [loadRechargeStatus])

  const changeRights = async (changes: PaidRightsPatch) => {
    if (!activeUid || rightsSaving) return
    setRightsSaving(true)
    try {
      const res = await updatePaidRights(changes, activeUid)
      if (res.code !== 0) throw new Error(res.msg || '权益保存失败')
      await loadRechargeStatus()
      showToast('success', '权益状态已保存')
    } catch (e: any) {
      showToast('danger', e?.message || '权益保存失败')
    } finally {
      setRightsSaving(false)
    }
  }

  const handleResetRecharge = async (scope: RechargeResetScope, label: string) => {
    const confirmed = await confirmAction({
      title: `重置【${label}】确认`,
      message: (
        <>
          确定要对当前账号（UID {activeUid}）执行【<strong>{label}</strong>】重置操作吗？
        </>
      ),
      detail:
        scope === 'all'
          ? '将原子清空战令进度、首充双倍状态、新手福利与累充额度记录，建议先退出游戏客户端再执行。'
          : `将重置所选存档的【${label}】记录，操作写入数据库后不可撤销。`,
      confirmText: scope === 'all' ? '确认全部重置' : '确认重置',
      tone: 'danger',
    })
    if (!confirmed) return
    setResettingScope(scope)
    try {
      const res = await resetRechargeScope(scope, activeUid)
      if (res && res.code === 0) {
        showToast('success', `已成功重置【${label}】数据`)
        await loadRechargeStatus()
      } else {
        showToast('danger', res?.msg || `重置【${label}】失败`)
      }
    } catch (e: any) {
      showToast('danger', e?.message || '重置网络请求异常')
    } finally {
      setResettingScope(null)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="战令信息"
        description="针对当前活跃账号的付费状态、战令档位、月卡权益、首充双倍及新手福利查看与原子重置。"
        actions={
          <Button
            size="sm"
            variant="secondary"
            className="gap-1.5"
            isDisabled={rechargeLoading}
            onPress={loadRechargeStatus}
          >
            <RotateCw className={cn('size-3.5', rechargeLoading && 'animate-spin')} />
            刷新状态
          </Button>
        }
      />

      <Section
        title="战令与充值状态管理"
        description={`目标玩家 UID: ${activeUid || 10001}`}
      >
        <Card className="flex flex-col justify-between p-5">
          <Card.Content className="space-y-4">
            <div className="flex items-center justify-between border-b border-separator pb-3">
              <div className="flex items-center gap-2">
                <CreditCard className="size-4 text-accent" />
                <span className="text-sm font-semibold">目标玩家 UID:</span>
                <span className="font-mono text-sm font-bold text-accent">{activeUid || 10001}</span>
              </div>
              <Button
                size="sm"
                variant="ghost"
                className="h-7 gap-1 px-2 text-xs"
                isDisabled={rechargeLoading}
                onPress={loadRechargeStatus}
              >
                <RotateCw className={cn('size-3.5', rechargeLoading && 'animate-spin')} />
                刷新状态
              </Button>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-separator bg-default/40 p-3">
                <div className="text-xs text-muted">战令开通状态</div>
                <div className="mt-1 flex items-center gap-1.5 font-semibold">
                  <Award className="size-4 text-warning" />
                  <span>
                    {rechargeData?.battlepass?.pay_level === 0
                      ? '未开通'
                      : rechargeData?.battlepass?.pay_level === 201
                        ? '进阶合约'
                        : rechargeData?.battlepass?.pay_level === 202
                          ? '深度合约'
                          : '未就绪'}
                  </span>
                </div>
                <div className="mt-1 font-mono text-[11px] text-muted">
                  经验(ID:14): {rechargeData?.battlepass?.exp_14 ?? 0}
                </div>
              </div>

              <div className="rounded-xl border border-separator bg-default/40 p-3">
                <div className="text-xs text-muted">累充总金额</div>
                <div className="mt-1 font-mono text-base font-bold text-success">
                  ¥{rechargeData?.total_recharge_yuan?.toFixed(2) ?? '0.00'}
                </div>
                <div className="mt-1 text-[11px] text-muted">
                  累计 {rechargeData?.total_recharge_num ?? 0} 积分 (元)
                </div>
              </div>

              <div className="col-span-2 rounded-xl border border-separator bg-default/40 p-3 sm:col-span-1">
                <div className="text-xs text-muted">首充双倍状态</div>
                <div className="mt-1 flex items-center gap-1.5 font-semibold">
                  <Sparkles className="size-4 text-cyan-400" />
                  <span>已充 {rechargeData?.first_recharge_ids?.length ?? 0} 档</span>
                </div>
                <div className="mt-1 text-[11px] text-muted">
                  {rechargeData?.first_recharge_ids && rechargeData.first_recharge_ids.length > 0
                    ? `已消ID: ${rechargeData.first_recharge_ids.slice(0, 3).join(',')}${
                        rechargeData.first_recharge_ids.length > 3 ? '...' : ''
                      }`
                    : '各档位首充双倍均保留'}
                </div>
              </div>
            </div>

            <div className="rounded-xl border border-separator/80 bg-default/20 p-3 text-xs">
              <div className="mb-2 font-medium text-muted">附加福利与货币状态:</div>
              <div className="grid grid-cols-2 gap-2 font-mono text-[11px] sm:grid-cols-4">
                <div>首充领奖1: {rechargeData?.noob_welfare?.fr_first_gear ? '已领' : '未领'}</div>
                <div>首充领奖2: {rechargeData?.noob_welfare?.fr_second_gear ? '已领' : '未领'}</div>
                <div>18元签到天数: {rechargeData?.noob_welfare?.fr_now_sign ?? 0} 天</div>
                <div>月卡新手福利标记: {rechargeData?.noob_welfare?.mc_flag ? '已开启' : '未开启'}</div>
              </div>
            </div>

            <div className="space-y-4 rounded-xl border border-separator p-4">
              <Select
                fullWidth
                selectedKey={String(rechargeData?.battlepass?.pay_level ?? 0)}
                isDisabled={!rechargeData || rightsSaving || rechargeLoading || resettingScope !== null}
                onSelectionChange={(key) => {
                  const tier = Number(key)
                  if ([0, 201, 202].includes(tier)) changeRights({ pay_level: tier as 0 | 201 | 202 })
                }}
              >
                <Label>本期战令档位</Label>
                <Select.Trigger>
                  <Select.Value />
                  <Select.Indicator />
                </Select.Trigger>
                <Select.Popover>
                  <ListBox>
                    <ListBox.Item id="0">免费合约</ListBox.Item>
                    <ListBox.Item id="201">进阶合约</ListBox.Item>
                    <ListBox.Item id="202">深度合约</ListBox.Item>
                  </ListBox>
                </Select.Popover>
                <Description>每周一05:00换期，保留档位；深度赠礼每期一封，切换不会重复发。</Description>
              </Select>
              <div className="text-xs text-muted">
                本期结束：{displayDeadline(rechargeData?.battlepass?.cycle_end)} · 深度赠礼：
                {rechargeData?.battlepass?.premium_gift_issued ? '本期已发' : '本期待发'}
              </div>
              <div className="flex items-center justify-between gap-4 border-t border-separator pt-3">
                <div className="min-w-0 space-y-1">
                  <div className="text-sm font-medium">恒定观测 · 长期权益</div>
                  <div className="text-xs text-muted">每日90移转之辉，关闭长期权益后已购余期仍有效。</div>
                  <div className="text-xs text-muted">
                    {rechargeData?.small_month_card?.active ? '生效中' : '未生效'} ·
                    今日{rechargeData?.small_month_card?.signed_today ? '已领取' : '未领取'}
                  </div>
                  <div className="break-words text-xs text-muted">
                    已购到期：{displayDeadline(rechargeData?.small_month_card?.paid_until)}
                  </div>
                </div>
                <PlainSwitch
                  label="恒定观测长期权益"
                  isSelected={!!rechargeData?.small_month_card?.long_term}
                  isDisabled={!rechargeData || rightsSaving || rechargeLoading || resettingScope !== null}
                  onChange={(value) => changeRights({ small_long_term: value })}
                />
              </div>
              <div className="flex items-center justify-between gap-4 border-t border-separator pt-3">
                <div className="min-w-0 space-y-1">
                  <div className="text-sm font-medium">百宝囊 · 自动续期</div>
                  <div className="text-xs text-muted">每30天自然轮换；关闭续期保留当前有效期，遗漏奖励通过邮件补发。</div>
                  <div className="text-xs text-muted">
                    {rechargeData?.big_month_card?.active ? '生效中' : '未生效'} ·
                    本期已结算{rechargeData?.big_month_card?.sign_days ?? 0}天 ·
                    今日{rechargeData?.big_month_card?.signed_today ? '已领取' : '未领取'}
                  </div>
                  <div className="break-words text-xs text-muted">
                    本期结束：{displayDeadline(rechargeData?.big_month_card?.cycle_end)}
                  </div>
                </div>
                <PlainSwitch
                  label="百宝囊自动续期"
                  isSelected={!!rechargeData?.big_month_card?.auto_renew}
                  isDisabled={!rechargeData || rightsSaving || rechargeLoading || resettingScope !== null}
                  onChange={(value) => changeRights({ big_auto_renew: value })}
                />
              </div>
              <p className="text-xs leading-relaxed text-muted">
                周补给25,000经验；日活前三档追加4,000／5,000／6,000，周活前三档追加10,000／12,000／16,000。新增经验不占战令任务周额度。权益开关不计累充，游戏购买照常计入。
              </p>
            </div>
          </Card.Content>

          <Card.Footer className="flex flex-wrap items-center justify-between gap-2 border-t border-separator pt-4">
            <div className="flex flex-wrap gap-2">
              <Button
                size="sm"
                variant="secondary"
                isDisabled={resettingScope !== null}
                onPress={() => handleResetRecharge('battlepass', '战令与领奖状态')}
              >
                {resettingScope === 'battlepass' && <RotateCw className="size-3.5 animate-spin" />}
                重设战令
              </Button>
              <Button
                size="sm"
                variant="secondary"
                isDisabled={resettingScope !== null}
                onPress={() => handleResetRecharge('first_recharge', '首充双倍')}
              >
                {resettingScope === 'first_recharge' && <RotateCw className="size-3.5 animate-spin" />}
                重设首充双倍
              </Button>
              <Button
                size="sm"
                variant="secondary"
                isDisabled={resettingScope !== null}
                onPress={() => handleResetRecharge('noob_welfare', '新手福利')}
              >
                {resettingScope === 'noob_welfare' && <RotateCw className="size-3.5 animate-spin" />}
                重设新手福利
              </Button>
              <Button
                size="sm"
                variant="secondary"
                isDisabled={resettingScope !== null}
                onPress={() => handleResetRecharge('total_recharge', '累充总额')}
              >
                {resettingScope === 'total_recharge' && <RotateCw className="size-3.5 animate-spin" />}
                重设累充额度
              </Button>
            </div>

            <Button
              size="sm"
              variant="danger"
              className="gap-1.5"
              isDisabled={resettingScope !== null}
              onPress={() => handleResetRecharge('all', '全部付费数据')}
            >
              {resettingScope === 'all' ? (
                <RotateCw className="size-3.5 animate-spin" />
              ) : (
                <ShieldAlert className="size-3.5" />
              )}
              全部付费重置
            </Button>
          </Card.Footer>
        </Card>
      </Section>
    </div>
  )
}
