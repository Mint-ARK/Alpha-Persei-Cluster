import { useState } from 'react'
import { Button, Card, Checkbox, Description, Input, Label, ListBox, Modal, NumberField, Select, TextField } from '@heroui/react'
import { Database, Pencil, Plus, Radio, RefreshCw, Trash2 } from 'lucide-react'
import { createSave, deleteSave, getSelectedSave, renameSave, setSelectedSave, type SaveEntry, type SaveOptions } from '../lib/api'
import { useDesktopHost } from '../lib/desktopHost'
import { useServer } from '../lib/serverContext'
import { toast } from '../lib/toast'
import { applySavePreset, changeSaveOptions, matchSavePreset, saveFormError, saveFormPayload,
  saveNameLength, acceptUidInput, UID_MAX_DIGITS, SAVE_NAME_MAX_CHARS } from '../lib/saveForm'

const initial: SaveOptions = { level: 1, skip_intro: false, skip_feature_guides: false,
  clear_through: null, noob_tasks_ready: false, support_mail: true }

export default function SavesPanel() {
  const { isDesktopHost } = useDesktopHost()
  const { saves, selectedSave, selectSave, refreshSaves, savePresets: presets, saveCatalogLoading } = useServer()
  const [options, setOptions] = useState<SaveOptions>(initial)
  const [name, setName] = useState('')
  const [explicitCustom, setExplicitCustom] = useState(false)
  const [busy, setBusy] = useState(false)
  const [preview, setPreview] = useState<any>(null)
  const [removing, setRemoving] = useState<SaveEntry | null>(null)
  const [deleting, setDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState('')
  const [renamingSave, setRenamingSave] = useState<SaveEntry | null>(null)
  const [renameDraft, setRenameDraft] = useState('')
  const [renaming, setRenaming] = useState(false)
  const [renameError, setRenameError] = useState('')
  const preset = matchSavePreset(options, presets, explicitCustom)
  const customEditing = preset === 'custom'
  const formError = saveFormError(options, name)
  const change = (patch: Partial<SaveOptions>) => { setOptions(o => changeSaveOptions(o, patch, customEditing)); setPreview(null) }
  const submit = async (isPreview: boolean) => {
    if (busy || formError) return
    setBusy(true)
    try {
      const res = await createSave(saveFormPayload(name, options, isPreview, customEditing))
      if (isPreview) setPreview(res.data)
      else {
        toast.success(`已创建 ${res.data.filename}，UID ${res.data.uid}。可在游戏选区列表进入。`)
        await refreshSaves()
      }
    } catch (e: any) { toast.danger(e.message || '创建存档失败') }
    finally { setBusy(false) }
  }
  const remove = async () => {
    if (!removing || deleting) return
    setDeleting(true)
    setDeleteError('')
    try {
      const { data } = await deleteSave(removing)
      const targetName = removing.name
      setRemoving(null)
      toast.success(`已备份「${targetName}」并移入${data.destination}。`)
      await refreshSaves().catch(() => undefined)
    } catch (error) {
      const errMsg = error instanceof Error ? error.message : '存档回收失败'
      setDeleteError(errMsg)
      toast.danger(errMsg)
    } finally {
      setDeleting(false)
    }
  }
  const cleanRenameStem = renameDraft.trim().replace(/\.db$/i, '').trim()
  const renameValidationError = !renamingSave
    ? ''
    : !cleanRenameStem
      ? '请输入新的存档名称'
      : /[\\/:*?"<>|]/.test(cleanRenameStem)
        ? '存档名称不能包含 \\ / : * ? " < > | 等特殊字符'
        : saveNameLength(cleanRenameStem) > SAVE_NAME_MAX_CHARS
          ? `存档名称最多 ${SAVE_NAME_MAX_CHARS} 个字符（不含 .db 后缀）`
          : cleanRenameStem === renamingSave.name.replace(/\.db$/i, '')
            ? '新名称与当前名称相同'
            : ''
  const openRenameModal = (save: SaveEntry) => {
    setRenameError('')
    setRenameDraft(save.name.replace(/\.db$/i, ''))
    setRenamingSave(save)
  }
  const confirmRename = async () => {
    if (!renamingSave || renaming || renameValidationError) return
    setRenaming(true)
    setRenameError('')
    try {
      const { data } = await renameSave({
        filename: renamingSave.filename,
        uid: renamingSave.uid,
        new_name: cleanRenameStem,
      })
      const nextFilename = data?.filename || `${cleanRenameStem}.db`
      const nextDisplayName = data?.name || cleanRenameStem
      const oldName = renamingSave.name
      setRenamingSave(null)
      if (getSelectedSave() === renamingSave.filename) {
        setSelectedSave(nextFilename)
      }
      toast.success(`已将「${oldName}」重命名为「${nextDisplayName}」。`)
      await refreshSaves().catch(() => undefined)
    } catch (error: any) {
      if (error?.status === 404) {
        const msg = '当前服务端尚未启用重命名接口 (/api/gm/saves/rename)，请联系后端补充后重试。'
        setRenameError(msg)
        toast.warning(msg)
      } else {
        const msg = error instanceof Error ? error.message : '存档重命名失败'
        setRenameError(msg)
        toast.danger(msg)
      }
    } finally {
      setRenaming(false)
    }
  }
  return <div className="space-y-5">
    <div className="flex flex-wrap items-center justify-between gap-2"><h1 className="flex items-center gap-2 text-xl font-bold"><Database />存档管理</h1>
      <div className="flex flex-wrap items-center gap-2">
        {isDesktopHost && (
          <Button variant="secondary" onPress={() => window.dispatchEvent(new CustomEvent('nav-to-tab', { detail: 'capture' }))}>
            <Radio className="size-4" />从官服抓包导入
          </Button>
        )}
        <Button isDisabled={saveCatalogLoading} onPress={() => refreshSaves().catch(e => toast.danger(e.message || '刷新失败'))}><RefreshCw className="size-4" />刷新</Button>
      </div>
    </div>
    <p className="text-sm text-muted">选择存档后，控制面板各页与 API 配置跟随切换。进入游戏时，在选区界面选择对应存档。</p>
    <div className="grid gap-3 lg:grid-cols-2">
      {saves.map(save => {
        const protectedSave = save.filename.toLowerCase() === 'account.db'
        return <Card key={save.filename} className={`p-4 ${selectedSave === save.filename ? 'ring-2 ring-accent' : ''}`}>
          <div className="flex flex-wrap items-center justify-between gap-3"><div className="min-w-0"><h2 className="break-all font-semibold">{save.name}</h2>
            <p className="text-sm text-muted">{save.nick} · Lv.{save.level} · UID {save.uid}</p>
            <p className="text-xs text-muted">{protectedSave ? '默认主存档 · ' : ''}{save.mounted ? '游戏当前挂载 · ' : ''}{save.port ? `网关 ${save.port}` : '等待选区扫描登记'}</p></div>
            <div className="flex flex-wrap gap-2">
              <Button isDisabled={selectedSave === save.filename} onPress={() => selectSave(save.filename)}>
                {selectedSave === save.filename ? '已选择' : '选择'}
              </Button>
              <Button
                variant="secondary"
                isDisabled={protectedSave || save.mounted || busy || deleting || renaming || saveCatalogLoading}
                aria-label={`重命名存档 ${save.name}`}
                onPress={() => openRenameModal(save)}
              >
                <Pencil className="size-4" />重命名
              </Button>
              <Button variant="danger-soft" isDisabled={protectedSave || save.mounted || busy || deleting || renaming || saveCatalogLoading}
                aria-label={`删除存档 ${save.name}`} onPress={() => { setDeleteError(''); setRemoving(save) }}>
                <Trash2 className="size-4" />删除
              </Button>
            </div>
          </div>
        </Card>
      })}
    </div>
    <Modal.Root isOpen={!!renamingSave} onOpenChange={open => { if (!open && !renaming) setRenamingSave(null) }}>
      <Modal.Backdrop isDismissable={!renaming} isKeyboardDismissDisabled={renaming}>
        <Modal.Container><Modal.Dialog className="max-w-lg p-5">
          <Modal.Header><Modal.Heading>重命名存档</Modal.Heading></Modal.Header>
          <Modal.Body className="space-y-3 py-4">
            <p className="break-all text-xs text-muted">
              当前文件：{renamingSave?.filename} · UID {renamingSave?.uid}
            </p>
            <TextField
              fullWidth
              value={renameDraft}
              isDisabled={renaming}
              onChange={setRenameDraft}
            >
              <Label>新存档名称</Label>
              <Input
                autoFocus
                maxLength={(SAVE_NAME_MAX_CHARS + 3) * 2}
                placeholder="输入新的存档名称（不含 .db 后缀）"
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !renameValidationError && !renaming) {
                    e.preventDefault()
                    void confirmRename()
                  }
                }}
              />
              <Description>
                {saveNameLength(cleanRenameStem)}/{SAVE_NAME_MAX_CHARS} 字符，将自动同步保留 .db 后缀与对应索引
              </Description>
            </TextField>
            {renameValidationError && cleanRenameStem !== renamingSave?.name.replace(/\.db$/i, '') && (
              <p role="alert" className="text-xs text-warning">{renameValidationError}</p>
            )}
            {renameError && <p role="alert" className="text-sm text-danger">{renameError}</p>}
          </Modal.Body>
          <Modal.Footer>
            <Button variant="secondary" isDisabled={renaming} onPress={() => setRenamingSave(null)}>取消</Button>
            <Button
              variant="primary"
              isDisabled={renaming || !!renameValidationError}
              onPress={confirmRename}
            >
              {renaming ? '正在重命名…' : '确认重命名'}
            </Button>
          </Modal.Footer>
        </Modal.Dialog></Modal.Container>
      </Modal.Backdrop>
    </Modal.Root>
    <Modal.Root isOpen={!!removing} onOpenChange={open => { if (!open && !deleting) setRemoving(null) }}>
      <Modal.Backdrop isDismissable={!deleting} isKeyboardDismissDisabled={deleting}>
        <Modal.Container><Modal.Dialog className="max-w-lg p-5">
          <Modal.Header><Modal.Heading>删除存档</Modal.Heading></Modal.Header>
          <Modal.Body className="space-y-3 py-4">
            <p className="break-all font-medium">{removing?.filename} · UID {removing?.uid}</p>
            <p className="text-sm text-muted">服务器会先备份存档，再移入回收区。完成后，此存档会从面板和游戏选区列表中移除。</p>
            {deleteError && <p role="alert" className="text-sm text-danger">{deleteError}</p>}
          </Modal.Body>
          <Modal.Footer>
            <Button autoFocus variant="secondary" isDisabled={deleting} onPress={() => setRemoving(null)}>取消</Button>
            <Button variant="danger" isDisabled={deleting} onPress={remove}>{deleting ? '正在回收…' : '确认删除'}</Button>
          </Modal.Footer>
        </Modal.Dialog></Modal.Container>
      </Modal.Backdrop>
    </Modal.Root>
    <Card className="space-y-4 p-5"><h2 className="flex items-center gap-2 font-semibold"><Plus className="size-4" />生成新存档</h2>
      <div className="grid gap-4 md:grid-cols-2">
        <Select fullWidth selectedKey={preset} isDisabled={busy} onSelectionChange={key => {
          if (key === 'custom') { setExplicitCustom(true); return }
          const p = presets.find(row => row.key === String(key))
          if (p) { setExplicitCustom(false); setOptions(current => applySavePreset(current, p.options)); setPreview(null) }
        }}><Label>预设方案</Label><Select.Trigger><Select.Value /><Select.Indicator /></Select.Trigger>
          <Select.Popover><ListBox>{[...presets.map(p => ({ id: p.key, title: p.title })), { id: 'custom', title: '自定义' }].map(p =>
            <ListBox.Item key={p.id} id={p.id}>{p.title}</ListBox.Item>)}</ListBox></Select.Popover>
          <Description>{explicitCustom ? '自定义编辑中，保留当前配置；选择其他方案可恢复预设。' : '选择方案会更新下方控件；也可选择自定义，保留当前搭配自由编辑。'}</Description>
        </Select>
        <TextField fullWidth value={name} isDisabled={busy} onChange={setName}><Label>存档名称</Label><Input maxLength={(SAVE_NAME_MAX_CHARS + 3) * 2} placeholder="留空自动命名：新存档_01" />
          <Description>{saveNameLength(name)}/{SAVE_NAME_MAX_CHARS}字符，不含自动添加的.db后缀</Description>
        </TextField>
        <TextField fullWidth value={options.uid || ''} isDisabled={busy} onChange={value => {
          if (acceptUidInput(value)) change({ uid: value || null })
        }}><Label>UID</Label><Input inputMode="numeric" pattern="[0-9]*" maxLength={UID_MAX_DIGITS}
          autoComplete="off" spellCheck={false} placeholder="留空自动生成；创建后固定"
          onBeforeInput={event => {
            const text = (event.nativeEvent as InputEvent).data
            if (text && /[^0-9]/.test(text)) event.preventDefault()
          }}
          onPaste={event => {
            const input = event.currentTarget
            const text = event.clipboardData.getData('text')
            const candidate = input.value.slice(0, input.selectionStart ?? 0) + text
              + input.value.slice(input.selectionEnd ?? input.value.length)
            if (!acceptUidInput(candidate)) event.preventDefault()
          }} />
          <Description>最多{UID_MAX_DIGITS}位正整数，不能以0开头</Description>
        </TextField>
        <NumberField fullWidth minValue={1} maxValue={100} step={1} value={options.level} isDisabled={busy} onChange={level => change({ level })}>
          <Label>初始等级</Label><NumberField.Group><NumberField.DecrementButton /><NumberField.Input /><NumberField.IncrementButton /></NumberField.Group>
        </NumberField>
        <TextField fullWidth value={options.nick || ''} isDisabled={busy || (!customEditing && !options.skip_intro)} onChange={nick => change({ nick: nick || null })}><Label>初始昵称</Label><Input maxLength={16} placeholder={options.skip_intro ? '留空为管理员' : customEditing ? '可先填写，跳过501时使用' : '保留501：在剧情中取名'} />
          {!options.skip_intro && <Description>保留501剧情时，进入游戏后仍会在剧情中取名。</Description>}
        </TextField>
        <Select fullWidth selectedKey={options.clear_through === null ? 'none' : String(options.clear_through)} isDisabled={busy || (!customEditing && !options.skip_intro)} onSelectionChange={key => {
          if (key === null) return
          const n = String(key) === 'none' ? null : Number(key)
          change({ clear_through: n })
        }}><Label>主线预通关</Label><Select.Trigger><Select.Value /><Select.Indicator /></Select.Trigger>
          <Select.Popover><ListBox>{[{ id: 'none', title: '不预通关' }, ...[0,1,2,3,4,5].map(n => ({ id: String(n), title: n ? `至第${n}章` : '序章' }))].map(p =>
            <ListBox.Item key={p.id} id={p.id}>{p.title}</ListBox.Item>)}</ListBox></Select.Popover>
          {!options.skip_intro && <Description>{customEditing ? '预通关包含序章，生成前须同时勾选跳过501。' : '开启“跳过501首次剧情”后可设置预通关。'}</Description>}
        </Select>
      </div>
      <div className="flex flex-wrap gap-5 text-sm">
        {([['skip_intro', '跳过501首次剧情'], ['skip_feature_guides', '跳过功能引导'], ['noob_tasks_ready', '新手任务待领奖'], ['support_mail', '发放助力邮件']] as const).map(([key, label]) =>
          <Checkbox key={key} isSelected={options[key]} isDisabled={busy} onChange={selected => change({ [key]: selected })}>
            <Checkbox.Content><Checkbox.Control><Checkbox.Indicator /></Checkbox.Control><Label>{label}</Label></Checkbox.Content>
          </Checkbox>)}
      </div>
      <p className="text-xs text-muted">等级自动匹配经验；主线预通关补首通奖励，直接入存档。API 密钥和聊天记录不复制到新档。</p>
      {formError && <p role="alert" className="text-sm text-danger">{formError}</p>}
      {preview && <p className="text-sm">预览：Lv.{preview.level}，累计经验 {preview.total_exp}，预通关 {preview.cleared_stages_count} 关，首通奖励 {preview.first_clear_rewards.length} 类，助力邮件 {preview.support_mail_count} 封。</p>}
      <div className="flex gap-3"><Button isDisabled={busy || !!formError} onPress={() => submit(true)}>预览配置</Button><Button variant="primary" isDisabled={busy || !!formError} onPress={() => submit(false)}>{busy ? '处理中…' : '创建存档'}</Button></div>
    </Card>
  </div>
}
