import { useState, type DragEvent, type ReactNode } from 'react'
import { FileText, Loader2, Paperclip, X } from 'lucide-react'
import type { AttachmentDraft } from '../hooks/useChatAttachments'
import type { ChatAttachment } from '../types'
import { RagOriginalButton } from '@/components/RagProvenance'

export function ChatFilePicker({ disabled, onFiles }: { disabled: boolean; onFiles: (files: File[]) => void }) {
  return <label className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground ${disabled ? 'opacity-50' : 'cursor-pointer hover:bg-accent'}`}
    title="添加图片或 PDF（也可拖拽到输入框）">
    <Paperclip className="h-4 w-4" />
    <input type="file" accept="image/*,.pdf,application/pdf" multiple disabled={disabled} className="hidden" aria-label="添加图片或 PDF"
      onChange={event => { onFiles(Array.from(event.target.files || [])); event.target.value = '' }} />
  </label>
}

export function AttachmentDrafts({ drafts, error, disabled, onRemove }: {
  drafts: AttachmentDraft[]; error: string; disabled: boolean; onRemove: (id: string) => void
}) {
  return <>
    {!!drafts.length && <div className="flex flex-wrap gap-2 pb-2">
      {drafts.map(draft => <div key={draft.id} className="flex max-w-full min-w-0 items-center gap-2 rounded-lg border bg-muted/40 px-2 py-1.5 text-xs">
        {draft.preview ? <img src={draft.preview} alt={draft.file.name} className="h-9 w-9 shrink-0 rounded object-cover" /> : <FileText className="h-5 w-5 shrink-0 text-primary" />}
        <div className="min-w-0"><p className="max-w-48 truncate" title={draft.file.name}>{draft.file.name}</p>
          <p className="flex items-center gap-1 text-muted-foreground" role="status">
            {draft.status === 'processing' && <Loader2 className="h-3 w-3 animate-spin" />}
            {draft.status === 'processing' ? '正在上传并解析…' : draft.status === 'error' ? draft.error : draft.attachment ? `${draft.attachment.pageCount} 页 · 仅当前对话` : '待发送'}
          </p></div>
        <button type="button" disabled={disabled} aria-label={`移除 ${draft.file.name}`} onClick={() => onRemove(draft.id)} className="shrink-0 rounded p-1 hover:bg-accent disabled:opacity-50"><X className="h-3 w-3" /></button>
      </div>)}
    </div>}
    {error && <p role="alert" className="pb-2 text-xs text-destructive">{error}</p>}
  </>
}

export function FileDropZone({ disabled, onFiles, children }: { disabled: boolean; onFiles: (files: File[]) => void; children: ReactNode }) {
  const [dragging, setDragging] = useState(false)
  const isFiles = (event: DragEvent) => Array.from(event.dataTransfer.types).includes('Files')
  return <div className={`relative min-w-0 ${dragging ? 'rounded-xl ring-2 ring-primary' : ''}`}
    onDragOver={event => { if (isFiles(event)) { event.preventDefault(); event.dataTransfer.dropEffect = disabled ? 'none' : 'copy'; setDragging(!disabled) } }}
    onDragLeave={event => { if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false) }}
    onDrop={event => { if (isFiles(event)) { event.preventDefault(); event.stopPropagation(); setDragging(false); if (!disabled) onFiles(Array.from(event.dataTransfer.files)) } }}>
    {children}
    {dragging && <div className="pointer-events-none absolute inset-0 z-40 flex items-center justify-center rounded-xl bg-background/95 text-sm text-primary">松开以添加图片或 PDF</div>}
  </div>
}

export function MessageAttachments({ attachments, conversationId }: { attachments?: ChatAttachment[]; conversationId?: string }) {
  if (!attachments?.length || !conversationId) return null
  return <div className="mb-2 flex flex-wrap gap-2">
    {attachments.map(item => <div key={item.id} className="max-w-full rounded-lg border bg-background/90 p-2 text-xs text-foreground">
      <p className="flex items-center gap-1"><FileText className="h-3.5 w-3.5 shrink-0" /><span className="truncate" title={item.fileName}>{item.fileName}</span><span className="shrink-0 text-muted-foreground">{item.pageCount} 页</span></p>
      <RagOriginalButton attachmentId={item.id} conversationId={conversationId} fileType="pdf" pageStart={1} />
    </div>)}
  </div>
}
