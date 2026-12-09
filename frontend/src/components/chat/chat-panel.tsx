import { apiRequest } from '@/services/api'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { Bot, ChevronDown, Command, ExternalLink, Loader2, MessageSquare, Send, Settings, Sparkles, User, X } from 'lucide-react'
import { useAppStore } from '@/stores/appStore'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { ScrollArea } from '@/components/ui/scroll-area'
import { cn } from '@/utils'
import {
  createConversationAPI, fetchConversationDetail, updateConversationAPI
} from '@/hubs/chat/services/chatApi'
import { chatGenerationManager } from '@/hubs/chat/services/chatGenerationManager'
import { onTitleUpdated, reconcileTitle, repairOpenedTitle, titleSnapshot } from '@/hubs/chat/services/conversationTitles'
import { useChatSubmission } from '@/hubs/chat/hooks/useChatSubmission'
import { useFollowOutput } from '@/hubs/chat/hooks/useFollowOutput'
import { useChatAttachments } from '@/hubs/chat/hooks/useChatAttachments'
import { AttachmentDrafts, ChatFilePicker, FileDropZone, MessageAttachments } from '@/hubs/chat/components/ChatAttachments'
import { useSlashCommands } from '@/hubs/chat/hooks/useSlashCommands'
import { SlashCommandMenu } from '@/hubs/chat/components/SlashCommandMenu'
import { SkillTag } from '@/hubs/chat/components/SkillTag'
import { TaskRoutingControls, TaskRoutingReceipt } from '@/hubs/chat/components/TaskRouting'
import type { RouteChoice } from '@/hubs/chat/services/taskRouting'
import { messageSkill } from '@/hubs/chat/utils/skillSelection'
import type { ChatContextInfo, ChatSkill, Conversation, Message } from '@/hubs/chat/types'
import {
  addTokenUsage,
  appendFinalMessage,
  stripAssistantLeadingBreaks,
} from '@/hubs/chat/messageUtils'

const QUICK_PROMPTS = [
  { label: '研读论文', prompt: '请帮我设计一份论文研读计划，并说明需要我提供哪些论文。', icon: '✨' },
  { label: '梳理任务', prompt: '请查看并帮我梳理当前任务，指出优先级和下一步。', icon: '📋' },
  { label: '创建任务', prompt: '我想创建一个任务，请先询问我缺少的必要信息。', icon: '✅' },
  { label: '知识综合', prompt: '请帮我把现有研究材料综合成结构化知识，并告诉我需要选择哪些笔记。', icon: '📚' }
]

const CompactAssistantBody = lazy(() => import('@/hubs/chat/components/AssistantMessageBody')
  .then(module => ({ default: module.AssistantMessageBody })))

function contentText(content: Message['content']): string {
  if (typeof content === 'string') return content
  return content.filter(part => part.type === 'text').map(part => part.text || '').join('\n') || '[图片消息]'
}

export function ChatPanel() {
  const navigate = useNavigate()
  const location = useLocation()
  const onChatHub = location.pathname === '/chat'
  const conversationId = useAppStore(state => state.chatConversationId)
  const setConversationId = useAppStore(state => state.setChatConversationId)
  const [isOpen, setIsOpen] = useState(false)
  const closePanel = useCallback(() => setIsOpen(false), [])
  const [input, setInput] = useState('')
  const [selectedSkill, setSelectedSkill] = useState<ChatSkill | null>(null)
  const [routeChoice, setRouteChoice] = useState<RouteChoice>({ mode: 'auto' })
  useEffect(() => setRouteChoice({ mode: 'auto' }), [conversationId])
  const [showPrompts, setShowPrompts] = useState(false)
  const [conversation, setConversation] = useState<Conversation | null>(null)
  const [streaming, setStreaming] = useState('')
  const { submit, submitting } = useChatSubmission(conversationId, conversation)
  const [generationRunning, setIsGenerating] = useState(false)
  const isGenerating = generationRunning || submitting
  const [configured, setConfigured] = useState<boolean | null>(null)
  const [error, setError] = useState('')
  const attachments = useChatAttachments(conversationId)
  const scrollRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  const slash = useSlashCommands({ input, setInput, inputRef, conversationId,
    selectedSkill, setSelectedSkill,
    expertSignature: JSON.stringify(conversation?.metadata?.expert), disabled: isGenerating || !isOpen })
  const conversationRef = useRef<Conversation | null>(null)
  const detailRequest = useRef(0)
  conversationRef.current = conversation
  useEffect(() => onTitleUpdated((id, title) => {
    setConversation(current => current?.id === id ? { ...current, title } : current)
  }), [])

  const load = useCallback(async (id: string, repairTitle = true) => {
    if (useAppStore.getState().chatConversationId !== id) return
    const request = ++detailRequest.current
    const before = titleSnapshot()
    const detail = await fetchConversationDetail(id)
    if (request !== detailRequest.current || useAppStore.getState().chatConversationId !== id || before.spaceKey !== titleSnapshot().spaceKey) return
    if (detail) {
      const current = reconcileTitle(detail, before)
      setConversation(current)
      if (repairTitle) repairOpenedTitle(current, before)
    } else {
      setConversation(null)
      if (useAppStore.getState().chatConversationId === id) setConversationId(null)
    }
  }, [setConversationId])

  useEffect(() => {
    if (!isOpen) return
    apiRequest('/api/llm/status').then(response => response.json()).then(data =>
      setConfigured(data.configured === true)).catch(() => setConfigured(false))
    if (conversationId) void load(conversationId)
    else setConversation(null)
  }, [conversationId, isOpen, load])

  useEffect(() => {
    if (!conversationId) { setIsGenerating(false); setStreaming(''); return }
    let flushing = false
    const sync = async () => {
      const generation = chatGenerationManager.getActive(conversationId)
      if (!generation) { setIsGenerating(false); return }
      const isRunning = generation.status === 'running'
      if (isRunning) setIsGenerating(true)
      setStreaming(generation.streamingContent)
      if (!isRunning && !flushing) {
        flushing = true
        const previous = conversationRef.current
        const previousContext = previous?.metadata?.context as ChatContextInfo | undefined
        const nextContext = generation.contextInfo
          ? { ...previousContext, ...generation.contextInfo }
          : previousContext
        const contextWithUsage: ChatContextInfo | undefined = generation.usage && nextContext
          ? {
              ...nextContext,
              last_usage: generation.usage,
              cumulative_usage: addTokenUsage(
                previousContext?.cumulative_usage,
                generation.usage
              ),
            }
          : nextContext
        let metadataToPersist: Record<string, any> | null = null
        if (previous && contextWithUsage) {
          const metadata = { ...(previous.metadata || {}), context: contextWithUsage }
          metadataToPersist = { context: contextWithUsage }
          conversationRef.current = { ...previous, metadata }
          setConversation(current => current?.id === conversationId
            ? { ...current, metadata }
            : current)
        }
        if (generation.finalMessage) {
          setConversation(current =>
            appendFinalMessage(current, generation.finalMessage!, conversationId)
          )
        }
        // 与完整聊天页保持同样的原子交接：历史消息出现和流式气泡消失
        // 在同一批更新中完成，后台详情刷新不参与首屏呈现。
        setStreaming('')
        setIsGenerating(false)
        if (metadataToPersist) {
          try {
            await updateConversationAPI(conversationId, { metadata: metadataToPersist })
          } catch (caught) {
            console.error('Failed to persist compact chat token usage:', caught)
          }
        }
        try {
          await load(conversationId, false)
        } finally {
          chatGenerationManager.clear(conversationId, generation)
          flushing = false
        }
      }
    }
    const unsubscribe = chatGenerationManager.subscribe(conversationId, () => void sync())
    void sync()
    return unsubscribe
  }, [conversationId, load])

  useFollowOutput(scrollRef, conversationId, conversation?.messages, streaming, isOpen)
  useEffect(() => { if (onChatHub) setIsOpen(false) }, [onChatHub])
  useEffect(() => { if (isOpen) inputRef.current?.focus() }, [isOpen])

  const createConversation = async (signal: AbortSignal) => {
    const created = await createConversationAPI()
    if (!created) throw new Error('创建会话失败')
    if (signal.aborted || useAppStore.getState().chatConversationId !== conversationId) return null
    setConversationId(created.id)
    setConversation(created)
    return created
  }

  const send = async () => {
    if ((!input.trim() && !attachments.drafts.length) || isGenerating || attachments.processing) return
    setError('')
    setShowPrompts(false)
    try {
      await submit(createConversation, {
        draft: { text: input, skill: selectedSkill, prepareAttachments: attachments.prepare },
        choice: routeChoice,
        onSaved: updated => {
          detailRequest.current++
          setConversation(updated)
          setInput('')
          setRouteChoice({ mode: 'auto' })
          attachments.clear()
          setSelectedSkill(null)
        },
      })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '发送失败')
    }
  }

  const resolveRoute = async (resumeId: string, choice: RouteChoice) => {
    if (isGenerating) return
    setError('')
    try {
      await submit(createConversation, { draft: { resumeId }, choice, onSaved: updated => {
        detailRequest.current++
        setConversation(updated)
      } })
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '处理任务失败')
    }
  }

  const visibleMessages = (conversation?.messages || []).filter(message => message.role !== 'system').slice(-10)

  return <>
    <button aria-label="打开 AI 助手" onClick={() => setIsOpen(true)} className={cn(
      'fixed bottom-6 right-6 z-50 flex h-14 w-14 items-center justify-center rounded-full bg-primary text-primary-foreground shadow-lg transition-all hover:shadow-xl',
      isOpen || onChatHub ? 'pointer-events-none scale-0 opacity-0' : 'scale-100 opacity-100')}>
      <MessageSquare className="h-6 w-6" />
    </button>
    <div className={cn(
      'fixed bottom-4 right-4 sm:bottom-6 sm:right-6 z-50 flex h-[min(620px,calc(100dvh-2rem))] w-[min(384px,calc(100vw-2rem))] flex-col rounded-2xl border bg-card shadow-2xl transition-all',
      isOpen ? 'scale-100 opacity-100' : 'pointer-events-none scale-0 opacity-0')}>
      <div className="flex items-center justify-between rounded-t-2xl border-b bg-primary/5 p-4">
        <div className="flex items-center gap-2"><div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary"><Bot className="h-5 w-5 text-primary-foreground" /></div>
          <div><h3 className="text-sm font-semibold">AI 助手</h3><p className="text-xs text-muted-foreground">与 Chat Hub 共享真实 LLM 会话</p></div></div>
        <div className="flex gap-1"><Button variant="ghost" size="sm" title="展开完整对话" onClick={() => navigate(conversationId ? `/chat?conv=${conversationId}` : '/chat')}><ExternalLink className="h-4 w-4" /></Button>
          <Button variant="ghost" size="sm" onClick={() => setIsOpen(false)}><X className="h-4 w-4" /></Button></div>
      </div>
      {configured === false && <div className="m-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs">
        尚未配置 LLM，消息无法生成回答。<Button className="ml-1 h-auto p-0" variant="link" onClick={() => navigate('/settings')}><Settings className="mr-1 h-3 w-3" />去设置</Button>
      </div>}
      <ScrollArea ref={scrollRef} className="flex-1 p-4">
        {visibleMessages.length === 0 && !streaming ? <div className="flex h-full flex-col items-center justify-center space-y-3 text-center text-muted-foreground">
          <div className="flex h-16 w-16 items-center justify-center rounded-full bg-primary/10"><Sparkles className="h-8 w-8 text-primary" /></div>
          <div><p className="font-medium">真实 LLM 研究助手</p><p className="mt-1 text-sm">这里的消息、工具结果和完整 Chat 页面保持一致。</p></div>
        </div> : <div className="space-y-4">
          {visibleMessages.map(message => <div key={message.id} className={cn('flex gap-3', message.role === 'user' && 'flex-row-reverse')}>
            <div className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-lg', message.role === 'user' ? 'bg-primary' : 'bg-muted')}>
              {message.role === 'user' ? <User className="h-4 w-4 text-primary-foreground" /> : <Bot className="h-4 w-4" />}
            </div><div className={cn('max-w-[80%] whitespace-pre-wrap rounded-2xl px-4 py-2 text-sm', message.role === 'user' ? 'bg-primary text-primary-foreground' : 'bg-muted')}>
              {messageSkill(message) && <div className="mb-2"><SkillTag skill={messageSkill(message)!} /></div>}
              <MessageAttachments attachments={message.metadata?.attachments} conversationId={conversationId || undefined} />
              {Array.isArray(message.content) && message.content.filter(part => part.type === 'image_url').map((part, i) =>
                <img key={i} src={part.image_url?.url} alt="用户上传图片" className="mb-2 max-w-full rounded" />)}
              {message.role === 'assistant'
                ? <Suspense fallback={contentText(message.content)}><CompactAssistantBody content={message.content} sources={message.metadata?.ragSources} reasoning={message.metadata?.reasoning} retrieval={message.metadata?.ragRetrieval}
                    conversationId={conversation?.id} workspaceRefs={message.metadata?.workspaceRefs}
                    onOpenReference={closePanel} /></Suspense>
                : contentText(message.content)}
              <TaskRoutingReceipt message={message} conversationId={conversation?.id} leaf={conversation?.currentLeafId === message.id}
                busy={isGenerating} onChoose={resolveRoute} onOpen={closePanel} />
            </div>
          </div>)}
          {(isGenerating || streaming) && <div className="flex gap-3"><div className="flex h-8 w-8 items-center justify-center rounded-lg bg-muted"><Bot className="h-4 w-4" /></div>
            <div className="max-w-[80%] whitespace-pre-wrap rounded-2xl bg-muted px-4 py-2 text-sm">{stripAssistantLeadingBreaks(streaming) || <Loader2 className="h-4 w-4 animate-spin" />}</div></div>}
        </div>}
      </ScrollArea>
      {error && <div className="px-4 text-xs text-destructive">{error}</div>}
      {showPrompts && <div className="grid grid-cols-2 gap-2 border-t bg-muted/30 p-2">
        {QUICK_PROMPTS.map(item => <button key={item.label} onClick={() => { setInput(item.prompt); setShowPrompts(false); inputRef.current?.focus() }}
          className="flex items-center gap-2 rounded-lg bg-background px-3 py-2 text-left text-sm hover:bg-muted"><span>{item.icon}</span><span>{item.label}</span></button>)}
      </div>}
      <div className="space-y-2 border-t p-4"><Button variant="ghost" size="sm" className="text-muted-foreground" onClick={() => setShowPrompts(value => !value)}>
        <Command className="mr-1 h-4 w-4" />提示词<ChevronDown className={cn('ml-1 h-3 w-3 transition-transform', showPrompts && 'rotate-180')} /></Button>
        <TaskRoutingControls choice={routeChoice} onChange={setRouteChoice} disabled={isGenerating} />
        <FileDropZone disabled={isGenerating || attachments.processing} onFiles={attachments.add}>
        <AttachmentDrafts drafts={attachments.drafts} error={attachments.error} disabled={isGenerating || attachments.processing} onRemove={attachments.remove} />
        <div className="relative flex items-center gap-2"><SlashCommandMenu {...slash} />
          <ChatFilePicker disabled={isGenerating || attachments.processing} onFiles={attachments.add} />
          <div className="min-w-0 flex-1 rounded-lg border bg-background px-2 py-1 focus-within:ring-2 focus-within:ring-primary/20">
          {slash.selectedSkill && <SkillTag skill={slash.selectedSkill} onRemove={slash.removeSkill} disabled={isGenerating} />}
          <Input className="h-8 border-0 px-1 shadow-none focus-visible:ring-0" ref={inputRef} value={input} disabled={submitting} onChange={event => setInput(event.target.value)}
          {...slash.inputAttributes} onFocus={slash.onFocus} onBlur={slash.onBlur}
          onKeyDown={event => { if (slash.onKeyDown(event) || event.nativeEvent.isComposing || event.keyCode === 229) return
            if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); void send() } }} placeholder={slash.placeholder ?? '输入消息，/ 查看命令'} /></div>
          <Button size="icon" disabled={(!input.trim() && !attachments.drafts.length) || slash.needsArgument || isGenerating || attachments.processing} onClick={() => void send()}>{isGenerating || attachments.processing ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}</Button></div>
        </FileDropZone>
      </div>
    </div>
  </>
}
