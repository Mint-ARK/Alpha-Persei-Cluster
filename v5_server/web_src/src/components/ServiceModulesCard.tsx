import { useEffect, useMemo, useRef, useState } from 'react'
import { Layers } from 'lucide-react'
import { Chip, SearchField, cn } from '@heroui/react'
import { Section, StatusDot } from './kit'
import type { ModuleMountStatus, ModuleRuntime } from '../lib/api'

export type ModuleLayerKey =
  | 'all'
  | 'gateway'
  | 'core_data'
  | 'economy'
  | 'gameplay'
  | 'activities'
  | 'ai_suite'

export interface CatalogModuleItem extends ModuleMountStatus {
  layer: Exclude<ModuleLayerKey, 'all'>
}

const LAYER_LABELS: { key: ModuleLayerKey; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'gateway', label: '网关与分发' },
  { key: 'core_data', label: '中枢与存档' },
  { key: 'economy', label: '养成与经济' },
  { key: 'gameplay', label: '主线与挑战' },
  { key: 'activities', label: '活动与沙盘' },
  { key: 'ai_suite', label: 'AI 与成就' },
]

export const EXPANDED_SERVER_MODULES: CatalogModuleItem[] = [
  // 1. 网关与分发链路 (19)
  { id: 'server_net', name: 'server_net', code: '8102 网关与客户端握手分流', status: '就绪', desc: '8102 端口 · 客户端分流与握手', tone: 'success', layer: 'gateway' },
  { id: 'core', name: 'core', code: '8105 TCP 主循环与网络中枢', status: '运行中', desc: '8105 TCP · 核心网络驱动与长连接', tone: 'success', layer: 'gateway' },
  { id: 'login', name: 'login', code: '登录洪流与会话管线 (LoginPipeline)', status: '已挂载', desc: '10043/10001/10011 登录洪流突发调度', tone: 'success', layer: 'gateway' },
  { id: 'battle_server', name: 'battle_server', code: '6105 UDP 物理战斗服 (KCP)', status: '已就绪', desc: '20B 对称无 conv · 局内同步与战毕结算', tone: 'success', layer: 'gateway' },
  { id: 'https_sdk', name: 'https_sdk', code: '443 HTTPS 原生 SDK 直通鉴权', status: '已就绪', desc: '免密直通/区服列表/适龄提示/公告接管', tone: 'success', layer: 'gateway' },
  { id: 'cdn_proxy', name: 'cdn_proxy', code: '官方 CDN 智能穿透抓包网关', status: '本地模式', desc: '双向流式零内存代理落盘', tone: 'default', layer: 'gateway' },
  { id: 'dns_server', name: 'dns_server', code: '本地轻量 UDP:53 DNS 服务', status: '本地拦截', desc: '局域网域名解析与无感劫持', tone: 'default', layer: 'gateway' },
  { id: 'server_daemon', name: 'server_daemon', code: '双进程守护与崩溃自愈巡检', status: '已就绪', desc: '心跳保活/异常捕获/崩溃自愈重启机制', tone: 'success', layer: 'gateway' },
  { id: 'resource_distribution', name: 'resource_distribution', code: '多端资源分发控制与基线门面', status: '已挂载', desc: 'PC/Android/iOS 独立分发策略路由', tone: 'success', layer: 'gateway' },
  { id: 'resource_manifests', name: 'resource_manifests', code: '原生清单仓库与派生副本管理', status: '已挂载', desc: 'BASE 原生信任目录与派生清单生成', tone: 'success', layer: 'gateway' },
  { id: 'resource_storage', name: 'resource_storage', code: '服务器共享资源根目录存储引擎', status: '已就绪', desc: '动态存储根切换与历史只读兼容', tone: 'success', layer: 'gateway' },
  { id: 'cdn_download_queue', name: 'cdn_download_queue', code: '全局持久下载队列与去重执行组', status: '已挂载', desc: '跨存档共享对象池与队列调度', tone: 'success', layer: 'gateway' },
  { id: 'cdn_active_downloads', name: 'cdn_active_downloads', code: '主动下载并发调度与带宽限速控制', status: '已就绪', desc: '动态并发窗口与总限速令牌控制', tone: 'success', layer: 'gateway' },
  { id: 'cdn_download_index', name: 'cdn_download_index', code: '资源与语音预检索引校验', status: '已挂载', desc: '不可变资源计划与本地库存预检', tone: 'success', layer: 'gateway' },
  { id: 'cdn_integrity', name: 'cdn_integrity', code: 'CDN 分片完整性校验与原子发布', status: '已挂载', desc: '校验回读与 .part 原子落盘保护', tone: 'success', layer: 'gateway' },
  { id: 'cdn_transfer_control', name: 'cdn_transfer_control', code: '被动回源优先锁与传输协同', status: '已就绪', desc: '客户端被动回源抢占与进程锁协调', tone: 'success', layer: 'gateway' },
  { id: 'client_version', name: 'client_version', code: '客户端底包与资源版本协商', status: '已挂载', desc: '版本对齐与协议兼容性检查', tone: 'success', layer: 'gateway' },
  { id: 'res_version_manager', name: 'res_version_manager', code: '渠道资源版本与兼容基线调度', status: '已挂载', desc: 'Theme 43/44 热切换与版本约束', tone: 'success', layer: 'gateway' },
  { id: 'http_streaming', name: 'http_streaming', code: '大文件流式 HTTP 传输支撑', status: '已就绪', desc: '断点续传与流式分块转发支持', tone: 'success', layer: 'gateway' },

  // 2. 中枢引擎与存档数据 (15)
  { id: 'generator', name: 'generator', code: '全协议响应生成器与动态组帧引擎', status: '运行中', desc: '业务查库/动态序列化/响应帧装配调度', tone: 'success', layer: 'core_data' },
  { id: 'codec', name: 'codec', code: '协议编解码中枢 (Protobuf/结构体)', status: '运行中', desc: '200+ 协议双向序列化与动态逆向组包', tone: 'success', layer: 'core_data' },
  { id: 'account_db', name: 'account_db', code: 'SQLite 核心数据层 (原子事务库)', status: '就绪', desc: '每线程独立连接/事务管控/原子持久化', tone: 'success', layer: 'core_data' },
  { id: 'operations', name: 'operations', code: 'CS 协议操作码与业务逻辑分发', status: '已挂载', desc: '操作类注册/协议分发/逻辑落库调度', tone: 'success', layer: 'core_data' },
  { id: 'middleware', name: 'middleware', code: '会话状态拦截与通用中间件管线', status: '已挂载', desc: '上下文保存点管理与响应后置钩子', tone: 'success', layer: 'core_data' },
  { id: 'save_slot_manager', name: 'save_slot_manager', code: '多存档槽位与游戏内选服状态机', status: '已挂载', desc: '存档切换/选服入口映射与安全锁控制', tone: 'success', layer: 'core_data' },
  { id: 'save_generator', name: 'save_generator', code: '标准与自定义开局存档构建器', status: '已就绪', desc: '初始账号资产生成与数据库初始化', tone: 'success', layer: 'core_data' },
  { id: 'save_presets', name: 'save_presets', code: '预设存档模板库与快速建档配置', status: '已就绪', desc: 'SDK 选服新建存档模板集合', tone: 'success', layer: 'core_data' },
  { id: 'gm_api', name: 'gm_api', code: 'Web 控制面板 REST 接口网关', status: '运行中', desc: '控制台全量管理 API 与鉴权路由', tone: 'success', layer: 'core_data' },
  { id: 'gm_reader', name: 'gm_reader', code: '只读多维视图聚合与状态读取器', status: '运行中', desc: '总览/背包/角色/存档状态无损投影', tone: 'success', layer: 'core_data' },
  { id: 'event_bus', name: 'event_bus', code: '全局事件总线引擎 (EventBus)', status: '运行中', desc: 'STAGE_PASS/HERO_UP/ITEM_CHANGE 核心广播', tone: 'success', layer: 'core_data' },
  { id: 'task_listener', name: 'task_listener', code: '日常与周常任务驱动监听器', status: '已挂载', desc: '任务目标判定/进度更新/数据监听', tone: 'success', layer: 'core_data' },
  { id: 'illustrated_listener', name: 'illustrated_listener', code: '图鉴全量解锁与动态索引体系', status: '已挂载', desc: '自机立绘/怪物/神系情报实时穿透', tone: 'success', layer: 'core_data' },
  { id: 'lazy_timer', name: 'lazy_timer', code: '跨日刷新与周期惰性定时引擎', status: '运行中', desc: '自然日刷新判定/心跳脉冲/跨周重置', tone: 'success', layer: 'core_data' },
  { id: 'timer_listeners', name: 'timer_listeners', code: '周期事件触发与定时回调总线', status: '已挂载', desc: '定时重置任务调度与周期事件分发', tone: 'success', layer: 'core_data' },

  // 3. 养成、背包与经济系统 (17)
  { id: 'hero_service', name: 'hero_service', code: '修正者养成与神格重构系统', status: '已挂载', desc: '全星级/等级/突破/跃迁状态驱动', tone: 'success', layer: 'economy' },
  { id: 'equip_service', name: 'equip_service', code: '刻印赋能与专属钥从同调', status: '已挂载', desc: '专属刻印/品阶/神系重构与套装词条', tone: 'success', layer: 'economy' },
  { id: 'servant_service', name: 'servant_service', code: '钥从觉醒与沉睡之子召唤系统', status: '已挂载', desc: '沉睡之子唤醒/神系专属钥从超越', tone: 'success', layer: 'economy' },
  { id: 'chip_service', name: 'chip_service', code: '修正者神格芯片管理系统', status: '已挂载', desc: '芯片插槽/方案配置/词条自检', tone: 'success', layer: 'economy' },
  { id: 'cooperation_skill_server', name: 'cooperation_skill', code: '连携奥义与组合技能中枢', status: '已挂载', desc: '连携出场计量/熟练度进度/奥义组合', tone: 'success', layer: 'economy' },
  { id: 'team_server', name: 'team_server', code: '预设编队与助战派遣服务', status: '已挂载', desc: '编队增量记录/关卡推荐阵容持久化', tone: 'success', layer: 'economy' },
  { id: 'cultivate_hero_service', name: 'cultivate_hero_service', code: '修正者限期委培进度与领奖服务', status: '已挂载', desc: '分存档限期委培阶段还原与结算', tone: 'success', layer: 'economy' },
  { id: 'inventory_service', name: 'inventory_service', code: '背包物资与全道具资产管理', status: '已挂载', desc: '全量纯净资产/自选箱/原子差量更新', tone: 'success', layer: 'economy' },
  { id: 'shop_service', name: 'shop_service', code: '采购商城与计费货架交易系统', status: '已挂载', desc: '官方货架/限购管控与周期重置', tone: 'success', layer: 'economy' },
  { id: 'recharge_service', name: 'recharge_service', code: '充值发货与累计充值服务中枢', status: '已挂载', desc: '计费档位验证/首充双倍与累充结算', tone: 'success', layer: 'economy' },
  { id: 'paid_entitlement_service', name: 'paid_entitlement_service', code: '付费权益、周卡战令与漏签补发', status: '已挂载', desc: '分存档权益策略/月卡与战令游标维护', tone: 'success', layer: 'economy' },
  { id: 'mail_service', name: 'mail_service', code: '全服邮件与系统奖励分发', status: '已挂载', desc: '补偿/附件/全局邮件分发通道', tone: 'success', layer: 'economy' },
  { id: 'fatigue_service', name: 'fatigue_service', code: '体力自然恢复与消耗结算服务', status: '已挂载', desc: '360 秒滴答递增/药剂核销/溢出暂存', tone: 'success', layer: 'economy' },
  { id: 'periodic_gift_service', name: 'periodic_gift_service', code: '周期连续时间礼包与月卡', status: '已挂载', desc: '7 日/14 日/月卡周期订阅管理', tone: 'success', layer: 'economy' },
  { id: 'sign_service', name: 'sign_service', code: '常规签到与累计登录弹窗资格', status: '已挂载', desc: '签到表驱动奖励与累计登录判定', tone: 'success', layer: 'economy' },
  { id: 'birthday_service', name: 'birthday_service', code: '年度生日邮件、纪念物与档案补录', status: '已挂载', desc: '生日触发邮件派发与纪念道具补回', tone: 'success', layer: 'economy' },
  { id: 'support_cosmetic_service', name: 'support_cosmetic_service', code: '应援邮件装扮附件分发服务', status: '已挂载', desc: '按版本增量下发应援外观附件', tone: 'success', layer: 'economy' },

  // 4. 抽卡、主线与常驻挑战 (21)
  { id: 'draw_service', name: 'draw_service', code: '4 大保底抽卡与防歪机制', status: '已挂载', desc: '全量卡池清单/软保底线性递增', tone: 'success', layer: 'gameplay' },
  { id: 'skin_draw_service', name: 'skin_draw_service', code: '有限皮肤与场景扭蛋池引擎', status: '已挂载', desc: '分层卡池进度追踪与登录态快照', tone: 'success', layer: 'gameplay' },
  { id: 'stage_service', name: 'stage_service', code: '关卡章节与挑战进度预设', status: '已挂载', desc: '主线/困难/支线三表体系/进度检视', tone: 'success', layer: 'gameplay' },
  { id: 'chapter_v2_map_service', name: 'chapter_v2_map_service', code: '章节探索地图进度与回放游标', status: '已挂载', desc: '关卡/线索推进映射与临时回放隔离', tone: 'success', layer: 'gameplay' },
  { id: 'chapter_star_reward_service', name: 'chapter_star_reward', code: '章节星级宝箱事务级发奖', status: '已挂载', desc: '章节宝箱领取回执与出站状态原子同步', tone: 'success', layer: 'gameplay' },
  { id: 'chapter19_service', name: 'chapter19_service', code: '第 19 章探测器、档案与观测状态', status: '已挂载', desc: '探测器信号与独立观测档案管理', tone: 'success', layer: 'gameplay' },
  { id: 'plot_progress_service', name: 'plot_progress_service', code: '章节剧情完成统计映射服务', status: '已挂载', desc: '持久化通关驱动剧情进度计数', tone: 'success', layer: 'gameplay' },
  { id: 'teach_service', name: 'teach_service', code: '教学关卡结算与进度记录', status: '已挂载', desc: '复用章节持久化记录维护教学通关态', tone: 'success', layer: 'gameplay' },
  { id: 'polyhedron_service', name: 'polyhedron_service', code: '多维变量 (肉鸽玩法) 状态机', status: '已挂载', desc: '信标选择/终端强化/记忆宝藏探索', tone: 'success', layer: 'gameplay' },
  { id: 'rogueteam_service', name: 'rogueteam_service', code: '虚构推演 (肉鸽小队/88xxx) 状态机', status: '已挂载', desc: '科技树/分支地图生成与多维掉落', tone: 'success', layer: 'gameplay' },
  { id: 'weekly_challenge_service', name: 'weekly_challenge', code: '历战轮回与黑区净化周常中枢', status: '已挂载', desc: '梦境再构/黑区异变/周期积分结算', tone: 'success', layer: 'gameplay' },
  { id: 'boss_challenge_cycle', name: 'boss_challenge_cycle', code: '梦境挑战周期时钟、队锁与重置', status: '已挂载', desc: '东八区周四刷新时钟与原生错误恢复', tone: 'success', layer: 'gameplay' },
  { id: 'mythic_normal_service', name: 'mythic_normal_service', code: '常规黑区条件星与半周轮换领奖', status: '已挂载', desc: '条件星校验与同轮跨难度共享领奖', tone: 'success', layer: 'gameplay' },
  { id: 'mythic_final_service', name: 'mythic_final_service', code: '失序深区配置队列与挑战代次', status: '已挂载', desc: '深区词缀队列与开战身份锁定', tone: 'success', layer: 'gameplay' },
  { id: 'hodur_service', name: 'hodur_service', code: '霍德尔常规探索与任务状态快照', status: '已挂载', desc: '探索增量持久化与任务进度投影', tone: 'success', layer: 'gameplay' },
  { id: 'hodur_challenge', name: 'hodur_challenge', code: '霍德尔四首领连战与评分计算', status: '已挂载', desc: '原生血量继承与校准积分结算', tone: 'success', layer: 'gameplay' },
  { id: 'enchantment_challenge', name: 'enchantment_challenge', code: '联合特训三组关卡刷新与持久化', status: '已挂载', desc: '42xxx 联训关卡组词条抽取与刷新', tone: 'success', layer: 'gameplay' },
  { id: 'core_special_challenge', name: 'core_special_challenge', code: '迭代特训版本轮换挑战调度', status: '已挂载', desc: '面向原版客户端的活动期轮换计算', tone: 'success', layer: 'gameplay' },
  { id: 'core_mode4_reward_service', name: 'core_mode4_reward', code: '迭代特训 Mode4 奖励护栏', status: '已挂载', desc: '有界奖励校验与每队积分模型衔接', tone: 'success', layer: 'gameplay' },
  { id: 'enemy_kill_service', name: 'enemy_kill_service', code: '战斗记录分类击杀统计服务', status: '已挂载', desc: '从客户端战报计数器汇聚分类击杀', tone: 'success', layer: 'gameplay' },
  { id: 'ash_service', name: 'ash_service', code: '灰烬射击首通胶片与永久进度', status: '已挂载', desc: '原生关卡增量与永久收集统计', tone: 'success', layer: 'gameplay' },

  // 5. 活动玩法、沙盘与休闲社交 (26)
  { id: 'activity_content_service', name: 'activity_content_service', code: '原生精选活动内容与档案状态隔离', status: '已挂载', desc: '官方活动结构加载与存档进度隔离', tone: 'success', layer: 'activities' },
  { id: 'activity_lottery', name: 'activity_lottery', code: '限时活动扭蛋与抽奖奖池引擎', status: '已挂载', desc: '活动代币消耗/分级奖池与大奖轮换', tone: 'success', layer: 'activities' },
  { id: 'autochess_service', name: 'autochess_service', code: '决斗王自走棋 PVE/PVP 对弈', status: '已挂载', desc: '自走棋对弈状态机与羁绊结算', tone: 'success', layer: 'activities' },
  { id: 'minigame_service', name: 'minigame_service', code: '常驻小游戏与活动玩法调度', status: '已挂载', desc: '浮光绎曲音乐会/鸣律探微等调度', tone: 'success', layer: 'activities' },
  { id: 'minigame_point_service', name: 'minigame_point_service', code: '活动积分奖励统一领奖契约', status: '已挂载', desc: 'ActivityPointReward 原生领奖统一实现', tone: 'success', layer: 'activities' },
  { id: 'warchess_service', name: 'warchess_service', code: 'p49 战棋探索格点与事件队列', status: '已挂载', desc: '格点状态确认与确定性事件执行校验', tone: 'success', layer: 'activities' },
  { id: 'summer_board_service', name: 'summer_board_service', code: '夏日棋盘探索、奇遇与 NPC 路由', status: '已挂载', desc: '六边形步进、奇遇触发与服务端 NPC 规划', tone: 'success', layer: 'activities' },
  { id: 'summer_pub_service', name: 'summer_pub_service', code: '夏日酒馆经营进度同步中枢', status: '已挂载', desc: '酒馆经营事实落库与客户端回调对齐', tone: 'success', layer: 'activities' },
  { id: 'quanzhou_service', name: 'quanzhou_service', code: '刺桐沙盘航行探索与图鉴收集', status: '已挂载', desc: '船员解锁、支线写真与 84/85 专战处理', tone: 'success', layer: 'activities' },
  { id: 'osiris_service', name: 'osiris_service', code: '欧西里斯研究沙盘与增量任务', status: '已挂载', desc: '研究进度增量与保存点事务一致性', tone: 'success', layer: 'activities' },
  { id: 'skuld_service', name: 'skuld_service', code: '诗蔻蒂节点追踪与标记变更', status: '已挂载', desc: '在线节点变更校验与剧情记忆锚点维护', tone: 'success', layer: 'activities' },
  { id: 'pinball_service', name: 'pinball_service', code: '海拉常驻弹珠台与关卡桥接', status: '已挂载', desc: '常驻弹珠台进度与战斗阶段联动', tone: 'success', layer: 'activities' },
  { id: 'rogue_card_service', name: 'rogue_card_service', code: '卡牌肉鸽生命周期状态服务', status: '已挂载', desc: '前端驱动牌局的后端生命周期管理', tone: 'success', layer: 'activities' },
  { id: 'pt_scroll_service', name: 'pt_scroll_service', code: '联防协议战斗奖励与积分进度', status: '已挂载', desc: '联防协议关卡战利品与账号累积进度', tone: 'success', layer: 'activities' },
  { id: 'sphero_battle_service', name: 'sphero_battle_service', code: 'SP Hero 关卡、日常休闲与委托', status: '已挂载', desc: '每日战利额度/小游戏与定时委托调度', tone: 'success', layer: 'activities' },
  { id: 'vehicle_ball_service', name: 'vehicle_ball_service', code: '乌洛载体球进度与图鉴奖励', status: '已挂载', desc: '载体球任务语义解析与图鉴收藏发放', tone: 'success', layer: 'activities' },
  { id: 'admin_cat_explore_service', name: 'admin_cat_explore', code: '弥弥尔猫咪远征探索与日志投影', status: '已挂载', desc: '观察站派遣、远征事件审计与叙事日志', tone: 'success', layer: 'activities' },
  { id: 'kadas_race_service', name: 'kadas_race_service', code: '卡达斯竞速状态与奖励隔离', status: '已挂载', desc: '局外竞速配置与常驻/活动奖励隔离', tone: 'success', layer: 'activities' },
  { id: 'new_player_service', name: 'new_player_service', code: '新手引导与累计/等级/签到奖励', status: '已挂载', desc: '实验性新档引导与普通档新手阶段领奖', tone: 'success', layer: 'activities' },
  { id: 'backhome_service', name: 'backhome_service', code: '游园街委托与后宅烹饪经营', status: '已挂载', desc: '游园街委托/全菜谱研发/后宅好感度', tone: 'success', layer: 'activities' },
  { id: 'trust_service', name: 'trust_service', code: '修正者好感度与心境羁绊系统', status: '已挂载', desc: '信物交互/心境物语/剧情语音解锁', tone: 'success', layer: 'activities' },
  { id: 'oath_service', name: 'oath_service', code: '修正者誓约系统、婚书与权益', status: '已挂载', desc: '纯爱信物交付/誓约仪式/婚书与装扮落盘', tone: 'success', layer: 'activities' },
  { id: 'peripheral_service', name: 'peripheral_service', code: '外围系统与个性化偏好配置', status: '已挂载', desc: '大厅场景/音乐切换/名片装扮', tone: 'success', layer: 'activities' },
  { id: 'archive_service', name: 'archive_service', code: '图鉴档案与剧情画廊收集系统', status: '已挂载', desc: '敌兵图鉴/插画原画/音乐唱片收藏', tone: 'success', layer: 'activities' },
  { id: 'resident_music_service', name: 'resident_music_service', code: '常驻音游完成度与任务映射', status: '已挂载', desc: '音游曲目完成事实校验与历史补发', tone: 'success', layer: 'activities' },
  { id: 'worldview_service', name: 'worldview_service', code: '世界观词条目录与安全下发', status: '已挂载', desc: '默认开放世界观图鉴与客户端投影', tone: 'success', layer: 'activities' },

  // 6. AI 智能中枢与成就 (7)
  { id: 'ai_bot_service', name: 'ai_bot_service', code: 'AI 修正者大语言对话中枢', status: '已挂载', desc: '多模型大语言交互与人设拟真', tone: 'success', layer: 'ai_suite' },
  { id: 'ai_api_profiles', name: 'ai_api_profiles', code: '分存档隔离的 AI 模型配置档案', status: '已就绪', desc: '独立凭据托管与接口档位切换', tone: 'success', layer: 'ai_suite' },
  { id: 'ai_calendar', name: 'ai_calendar', code: '本地万年历与节日/节气/生日引擎', status: '已就绪', desc: '公农历节气解算与修正者生日联动', tone: 'success', layer: 'ai_suite' },
  { id: 'ai_translator', name: 'ai_translator', code: '多线程节日与生日问候转译调度', status: '已就绪', desc: '异步邮件问候文案生成与推送队列', tone: 'success', layer: 'ai_suite' },
  { id: 'ai_proactive_service', name: 'ai_proactive_service', code: '每日登录主动问候与触发器', status: '已挂载', desc: '登录触发修正者私信主动问候推送', tone: 'success', layer: 'ai_suite' },
  { id: 'ai_history_manager', name: 'ai_history_manager', code: '客户端会话日志只读解析与补全', status: '已就绪', desc: '优先对齐客户端 friend 会话日志文件', tone: 'success', layer: 'ai_suite' },
  { id: 'achievement_service', name: 'achievement_service', code: '成就动态自愈引擎中枢', status: '已挂载', desc: '全量成就实时驱动与弹窗推送', tone: 'success', layer: 'ai_suite' },
]

const ITEM_HEIGHT = 72
const ROW_GAP = 8
const ROW_STRIDE = ITEM_HEIGHT + ROW_GAP
const VIEWPORT_HEIGHT = 336
const OVERSCAN_ROWS = 3

interface ServiceModulesCardProps {
  isOnline: boolean
  liveModules?: ModuleMountStatus[]
  moduleRuntime?: ModuleRuntime
  className?: string
}

export default function ServiceModulesCard({
  isOnline,
  liveModules,
  moduleRuntime,
  className,
}: ServiceModulesCardProps) {
  const [layerFilter, setLayerFilter] = useState<ModuleLayerKey>('all')
  const [query, setQuery] = useState('')
  const [scrollTop, setScrollTop] = useState(0)
  const [containerWidth, setContainerWidth] = useState(640)
  const scrollContainerRef = useRef<HTMLDivElement>(null)

  // 合并后端实时下发状态与全量扩展服务注册表
  const allModules = useMemo<CatalogModuleItem[]>(() => {
    const liveMap = new Map<string, ModuleMountStatus>()
    if (liveModules?.length) {
      for (const m of liveModules) {
        liveMap.set(m.id, m)
      }
    }

    const knownIds = new Set<string>()
    const available = new Set(moduleRuntime?.available)
    const loaded = new Set(moduleRuntime?.loaded)
    const badge = (id: string, state?: ModuleMountStatus['runtime_state']): Pick<ModuleMountStatus, 'status' | 'tone'> => {
      if (!isOnline) return { status: '未启动', tone: 'accent' }
      const runtimeState = state ?? (loaded.has(id) ? 'loaded' : available.has(id) ? 'available' : 'unknown')
      if (runtimeState === 'serving') return { status: '监听就绪', tone: 'success' }
      if (runtimeState === 'error') return { status: '监听失败', tone: 'danger' }
      if (runtimeState === 'disabled') return { status: '已关闭', tone: 'default' }
      if (runtimeState === 'loaded') return { status: '已加载', tone: 'success' }
      if (runtimeState === 'available') return { status: '待加载', tone: 'default' }
      return { status: '状态未上报', tone: 'default' }
    }
    const merged: CatalogModuleItem[] = EXPANDED_SERVER_MODULES.map((base) => {
      knownIds.add(base.id)
      const live = liveMap.get(base.id)
      return { ...base, ...live, ...badge(base.id, live?.runtime_state), layer: base.layer }
    })

    // 若后端新增了未预置在前端目录中的模块，自动追加展示
    if (liveModules?.length) {
      for (const extra of liveModules) {
        if (!knownIds.has(extra.id)) {
          merged.push({
            ...extra,
            ...badge(extra.id, extra.runtime_state),
            layer: 'core_data',
          })
        }
      }
    }

    return merged
  }, [liveModules, isOnline, moduleRuntime])

  // 各分组计数
  const layerCounts = useMemo(() => {
    const counts: Record<ModuleLayerKey, number> = {
      all: allModules.length,
      gateway: 0,
      core_data: 0,
      economy: 0,
      gameplay: 0,
      activities: 0,
      ai_suite: 0,
    }
    for (const m of allModules) {
      counts[m.layer] = (counts[m.layer] || 0) + 1
    }
    return counts
  }, [allModules])

  // 按分层 + 搜索关键词过滤
  const filteredModules = useMemo(() => {
    const q = query.trim().toLowerCase()
    return allModules.filter((m) => {
      if (layerFilter !== 'all' && m.layer !== layerFilter) return false
      if (!q) return true
      return (
        m.name.toLowerCase().includes(q) ||
        m.code.toLowerCase().includes(q) ||
        m.desc.toLowerCase().includes(q)
      )
    })
  }, [allModules, layerFilter, query])

  // 监测滚动容器宽度以决定 1 列或 2 列虚拟布局
  useEffect(() => {
    const el = scrollContainerRef.current
    if (!el) return
    const updateWidth = () => {
      setContainerWidth(el.clientWidth || 640)
    }
    updateWidth()
    const observer = new ResizeObserver(updateWidth)
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  // 筛选或搜索变化时重置滚动条
  useEffect(() => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = 0
    }
    setScrollTop(0)
  }, [layerFilter, query])

  const columns = containerWidth >= 520 ? 2 : 1
  const rowCount = Math.ceil(filteredModules.length / columns)
  const totalHeight = rowCount === 0 ? 0 : rowCount * ITEM_HEIGHT + (rowCount - 1) * ROW_GAP
  const startRow = Math.max(0, Math.floor(scrollTop / ROW_STRIDE) - OVERSCAN_ROWS)
  const endRow = Math.min(
    Math.max(0, rowCount - 1),
    Math.ceil((scrollTop + VIEWPORT_HEIGHT) / ROW_STRIDE) + OVERSCAN_ROWS,
  )

  const visibleItems = useMemo(() => {
    if (rowCount === 0) return []
    const startIndex = startRow * columns
    const endIndex = Math.min(filteredModules.length, (endRow + 1) * columns)
    return filteredModules.slice(startIndex, endIndex)
  }, [filteredModules, rowCount, startRow, endRow, columns])

  return (
    <Section
      title="服务模块运行挂载状态"
      description="V5 离线单机全领域子系统挂载矩阵（虚拟滚动）"
      className={className}
      actions={
        <div className="flex items-center gap-2">
          <Chip size="sm" variant="soft" color="default">
            <Layers className="size-3.5" />
            <Chip.Label className="font-mono text-xs">{allModules.length} 模块</Chip.Label>
          </Chip>
          <Chip size="sm" variant="soft" color={isOnline ? 'success' : 'accent'}>
            <Chip.Label>
              {isOnline ? `全量挂载 (${allModules.length})` : '未启动'}
            </Chip.Label>
          </Chip>
        </div>
      }
    >
      <div className="h-full rounded-2xl border border-separator/70 bg-surface p-4 shadow-xs flex flex-col gap-3">
        {/* 顶部工具条：快速搜索 + 领域分组胶囊 */}
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-2">
            <SearchField
              value={query}
              onChange={setQuery}
              aria-label="筛选服务模块"
              className="flex-1 min-w-[180px]"
            >
              <SearchField.Group className="h-8">
                <SearchField.SearchIcon />
                <SearchField.Input
                  placeholder={`搜索 ${allModules.length} 个服务模块（如 rogueteam、summer、ai）…`}
                  className="text-xs"
                />
                <SearchField.ClearButton />
              </SearchField.Group>
            </SearchField>
            {(query || layerFilter !== 'all') && (
              <span className="font-mono text-[11px] text-muted shrink-0">
                匹配 {filteredModules.length} / {allModules.length}
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1">
            {LAYER_LABELS.map((tab) => {
              const active = layerFilter === tab.key
              return (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setLayerFilter(tab.key)}
                  className={cn(
                    'inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[11px] font-medium transition-colors cursor-pointer',
                    active
                      ? 'bg-accent text-accent-foreground shadow-2xs'
                      : 'bg-surface-secondary/60 text-muted hover:bg-surface-secondary hover:text-foreground',
                  )}
                >
                  <span>{tab.label}</span>
                  <span className={cn('font-mono text-[10px]', active ? 'opacity-85' : 'opacity-65')}>
                    {layerCounts[tab.key]}
                  </span>
                </button>
              )
            })}
          </div>
        </div>

        {/* 虚拟滚动窗口 */}
        <div
          ref={scrollContainerRef}
          onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)}
          className="relative overflow-y-auto pr-1 cp-scroll"
          style={{ height: `${VIEWPORT_HEIGHT}px` }}
        >
          {filteredModules.length === 0 ? (
            <div className="flex h-full flex-col items-center justify-center gap-1.5 text-center text-muted">
              <p className="text-xs font-medium">未匹配到符合条件的服务模块</p>
              <button
                type="button"
                onClick={() => {
                  setQuery('')
                  setLayerFilter('all')
                }}
                className="text-[11px] text-accent hover:underline cursor-pointer"
              >
                重置筛选条件
              </button>
            </div>
          ) : (
            <div style={{ height: `${totalHeight}px`, position: 'relative' }}>
              <div
                className={cn('grid gap-2', columns === 2 ? 'grid-cols-2' : 'grid-cols-1')}
                style={{
                  position: 'absolute',
                  top: 0,
                  left: 0,
                  right: 0,
                  transform: `translateY(${startRow * ROW_STRIDE}px)`,
                }}
              >
                {visibleItems.map((mod) => (
                  <div
                    key={mod.id}
                    title={`${mod.name}\n${mod.code}\n${mod.desc}`}
                    className="group flex h-[72px] flex-col justify-between rounded-xl border border-separator/60 bg-surface-secondary/35 px-3 py-2 transition-colors hover:border-separator hover:bg-surface-secondary/75"
                  >
                    <div className="flex items-center justify-between gap-2 min-w-0">
                      <div className="flex items-center gap-2 min-w-0">
                        <StatusDot tone={mod.tone} pulse={isOnline && mod.tone === 'success'} />
                        <span className="truncate font-mono text-xs font-semibold text-foreground">
                          {mod.name}
                        </span>
                      </div>
                      <Chip size="sm" variant="soft" color={mod.tone} className="shrink-0 h-5">
                        <Chip.Label className="text-[10px]">{mod.status}</Chip.Label>
                      </Chip>
                    </div>

                    <div className="min-w-0">
                      <p className="truncate text-[11px] font-medium text-foreground/80">
                        {mod.code}
                      </p>
                      <p className="truncate text-[10px] text-muted/80">
                        {mod.desc}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </Section>
  )
}
