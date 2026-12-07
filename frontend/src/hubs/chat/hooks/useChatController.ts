import type { RagRetrieval } from '@/types/rag'
import { apiRequest } from '@/services/api'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { useToast } from '@/components/ui/toast'
import { useConfirmDialog } from '@/components/ui/confirm-dialog'
import type {
  ChatSkill,
  ChatContextInfo,
  Conversation,
  ExpertSnapshot,
  Message,
  RagSource,
  ReasoningStep,
} from '../types'
import {
  createConversationAPI,
  deleteConversationAPI,
  fetchConversationDetail,
  fetchConversations,
  switchBranchAPI,
  updateConversationAPI,
  summarizeConversationTitleAPI,
} from '../services/chatApi'
import { chatGenerationManager } from '../services/chatGenerationManager'
import { isChatSubmissionPending, useChatSubmission } from './useChatSubmission'
import type { RouteChoice } from '../services/taskRouting'
import { useFollowOutput } from './useFollowOutput'
import { useChatAttachments } from './useChatAttachments'
import type { GenPhase } from '../services/chatGenerationManager'
import {
  addTokenUsage,
  appendFinalMessage,
  estimateTokensLocal,
  extractTextFromContent,
} from '../messageUtils'
import { useAppStore } from '@/stores/appStore'

const EMPTY_SOURCES: RagSource[] = []

export function useChatController() {
  const { showToast } = useToast()
  const titleRequestsRef = useRef(new Set<string>())
  const { showConfirm, ConfirmDialogComponent } = useConfirmDialog()
  const navigate = useNavigate()
  const scrollRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)

  // 跨 Hub 切换时持久化当前会话 ID
  const currentConversationId = useAppStore((state) => state.chatConversationId)
  const setCurrentConversationId = useAppStore((state) => state.setChatConversationId)

  // 会话列表（仅从列表 API 获取基本信息）
  const [conversations, setConversations] = useState<Conversation[]>([])

  // 当前会话详情（包含完整消息）
  const [currentConversation, setCurrentConversation] = useState<Conversation | null>(null)

  // 加载状态
  const [isLoading, setIsLoading] = useState(true)

  const detailRequest = useRef(0)

  // 始终指向最新 currentConversation 的 ref（persist 回调里读取，避免闭包拿到旧值）
  const currentConvRef = useRef<Conversation | null>(null)
  currentConvRef.current = currentConversation
  const onExpertSaved = useCallback((id: string, snapshot: ExpertSnapshot) => {
    setCurrentConversation((previous) => previous?.id === id
      ? { ...previous, metadata: { ...previous.metadata, expert: snapshot } } : previous)
    setConversations((previous) => previous.map((conversation) => conversation.id === id
      ? { ...conversation, metadata: { ...conversation.metadata, expert: snapshot } } : conversation))
  }, [])
  // 最近已加载/写回的 RAG 设置；专家或上下文变更不应重置用户选择。
  const lastRagSync = useRef<{ id: string; signature: string } | null>(null)

  // URL 中的 ?conv=<id>：由「后台完成提醒」的「查看」跳转而来，进入时自动打开对应会话
  const [searchParams, setSearchParams] = useSearchParams()
  useEffect(() => {
    const convId = searchParams.get('conv')
    if (convId && convId !== currentConversationId && conversations.some((c) => c.id === convId)) {
      setCurrentConversationId(convId)
      setSearchParams({}, { replace: true }) // 清除参数，避免反复触发
    }
  }, [searchParams, conversations, currentConversationId, setSearchParams, setCurrentConversationId])

  // 输入内容
  const [input, setInput] = useState('')
  const [selectedSkill, setSelectedSkill] = useState<ChatSkill | null>(null)
  const [routeChoice, setRouteChoice] = useState<RouteChoice>({ mode: 'auto' })
  useEffect(() => setRouteChoice({ mode: 'auto' }), [currentConversationId])
  const attachments = useChatAttachments(currentConversationId)

  // 是否正在生成回复
  const { submit, submitting, cancelSubmission } = useChatSubmission(currentConversationId, currentConversation)
  const [generationRunning, setIsGenerating] = useState(false)
  const isGenerating = generationRunning || submitting

  // 生成阶段（retrieving/working/writing）+ 已耗时秒数：解决"长检索无声像卡死"
  const [genPhase, setGenPhase] = useState<GenPhase | null>(null)
  const [genElapsed, setGenElapsed] = useState(0)
  const genStartRef = useRef<number>(0)

  // 生成开始/结束时起停计时器（1s 一跳；unmount/结束即清）
  useEffect(() => {
    if (!isGenerating) {
      setGenElapsed(0)
      return
    }
    genStartRef.current = Date.now()
    setGenElapsed(0)
    const t = setInterval(() => {
      setGenElapsed(Math.floor((Date.now() - genStartRef.current) / 1000))
    }, 1000)
    return () => clearInterval(t)
  }, [isGenerating])

  // 当前流式内容
  const [streamingContent, setStreamingContent] = useState('')

  // 编辑中的会话标题
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')

  // 右键菜单（作为三点按钮的兜底）
  const [contextMenu, setContextMenu] = useState<{
    x: number
    y: number
    conv: Conversation
  } | null>(null)

  // 复制状态
  const [copiedId, setCopiedId] = useState<string | null>(null)

  // 正在内联编辑的消息 ID 与编辑缓冲（用于「编辑最新提问」）
  const [editingMessageId, setEditingMessageId] = useState<string | null>(null)
  const [editBuffer, setEditBuffer] = useState('')

  // 侧边栏折叠（移动端）
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [activeMenuId, setActiveMenuId] = useState<string | null>(null)

  // 侧边栏可拖拽宽度（桌面端）：持久化到 localStorage，双击手柄复位
  const SIDEBAR_MIN_WIDTH = 220
  const SIDEBAR_DEFAULT_WIDTH = 256
  const SIDEBAR_MAX_WIDTH = 520
  const [sidebarWidth, setSidebarWidth] = useState(() => {
    try {
      const saved = Number(localStorage.getItem('chatSidebarWidth'))
      if (Number.isFinite(saved) && saved >= SIDEBAR_MIN_WIDTH && saved <= SIDEBAR_MAX_WIDTH) {
        return saved
      }
    } catch {
      /* localStorage 不可用时用默认值 */
    }
    return SIDEBAR_DEFAULT_WIDTH
  })
  const [isResizingSidebar, setIsResizingSidebar] = useState(false)
  const resizeSidebarRef = useRef<{ startX: number; startWidth: number } | null>(null)

  // 开始拖拽：监听全局 pointermove / pointerup，宽度 clamp 到 [min, max]
  const startResizeSidebar = useCallback(
    (e: React.PointerEvent) => {
      e.preventDefault()
      e.stopPropagation()
      resizeSidebarRef.current = { startX: e.clientX, startWidth: sidebarWidth }
      setIsResizingSidebar(true)
      let lastWidth = sidebarWidth
      const onMove = (ev: PointerEvent) => {
        const st = resizeSidebarRef.current
        if (!st) return
        const delta = ev.clientX - st.startX
        lastWidth = Math.min(
          SIDEBAR_MAX_WIDTH,
          Math.max(SIDEBAR_MIN_WIDTH, st.startWidth + delta)
        )
        setSidebarWidth(lastWidth)
      }
      const onUp = () => {
        resizeSidebarRef.current = null
        setIsResizingSidebar(false)
        window.removeEventListener('pointermove', onMove)
        window.removeEventListener('pointerup', onUp)
        document.body.style.cursor = ''
        document.body.style.userSelect = ''
        try {
          localStorage.setItem('chatSidebarWidth', String(lastWidth))
        } catch {
          /* 忽略持久化失败 */
        }
      }
      window.addEventListener('pointermove', onMove)
      window.addEventListener('pointerup', onUp)
      document.body.style.cursor = 'col-resize'
      document.body.style.userSelect = 'none'
    },
    [sidebarWidth]
  )

  // 双击手柄：复位到默认宽度
  const resetSidebarWidth = useCallback(() => {
    setSidebarWidth(SIDEBAR_DEFAULT_WIDTH)
    try {
      localStorage.setItem('chatSidebarWidth', String(SIDEBAR_DEFAULT_WIDTH))
    } catch {
      /* 忽略持久化失败 */
    }
  }, [])

  // 上下文窗口用量（后端每轮回传的 context 事件）
  const [contextInfo, setContextInfo] = useState<ChatContextInfo | null>(null)
  const contextInfoRef = useRef<ChatContextInfo | null>(null)
  contextInfoRef.current = contextInfo
  const [ctxExpanded, setCtxExpanded] = useState(false)

  // 思考过程步骤（用于「思考过程」可折叠面板）
  const [reasoningSteps, setReasoningSteps] = useState<ReasoningStep[]>([])
  // 流式思考面板的展开状态（生成中默认展开，用户可手动折叠）
  const [streamPanelOpen, setStreamPanelOpen] = useState(true)

  // 流式生成期间已返回的 RAG 来源（用于实时在正文中渲染引用角标）
  const [streamingRagSources, setStreamingRagSources] = useState<RagSource[]>([])
  const [streamingRagRetrieval, setStreamingRagRetrieval] = useState<RagRetrieval | undefined>()

  // 知识增强（原 RAG 文档检索）：按会话持久化（存 conversation.metadata.rag 兼容旧键，显示为“知识增强”）
  const [ragEnabled, setRagEnabled] = useState(false)
  const [ragSourceIds, setRagSourceIds] = useState<string[]>([])
  const [ragSourcesList, setRagSourcesList] = useState<{ id: string; name: string; kind?: string }[]>([])
  const [ragPickerOpen, setRagPickerOpen] = useState(false)

  // 切换知识增强开关（持久化由 persist effect 自动处理）
  const toggleRag = useCallback((next: boolean) => {
    setRagEnabled(next)
    if (!next) setRagPickerOpen(false)
  }, [])

  // 知识增强开启时拉取当前空间已索引源列表（无论由用户 toggle 还是会话同步触发）
  useEffect(() => {
    if (!ragEnabled) {
      setRagPickerOpen(false)
      return
    }
    let current = true
    apiRequest('/api/rag/sources')
      .then((res) => res.json())
      .then((data) => {
        if (!current) return
        const list = (data.sources || []).map((s: any) => ({ id: s.id, name: s.name, kind: s.kind || 'local' }))
        setRagSourcesList(list)
        // 迁移旧数据：空数组曾表示“全选”，新逻辑空=零选，自动转为全选显式列表
        if (list.length > 0) {
          setRagSourceIds((prev) => (prev.length === 0 ? list.map((s: any) => s.id) : prev))
        }
      })
      .catch(() => {
        /* 拉取失败不阻断开启 */
      })
    return () => { current = false }
  }, [ragEnabled, currentConversationId])

  // 来源筛选弹层：点击外部关闭
  useEffect(() => {
    if (!ragPickerOpen) return
    const handle = (e: MouseEvent) => {
      const el = document.getElementById('rag-source-picker')
      if (el && !el.contains(e.target as Node)) setRagPickerOpen(false)
    }
    document.addEventListener('mousedown', handle)
    return () => document.removeEventListener('mousedown', handle)
  }, [ragPickerOpen])

  // 上下文圆环展开：点击外部关闭
  useEffect(() => {
    if (!ctxExpanded) return
    const handle = (e: MouseEvent) => {
      const el = document.getElementById('context-ring')
      if (el && !el.contains(e.target as Node)) setCtxExpanded(false)
    }
    document.addEventListener('mousedown', handle)
    return () => document.removeEventListener('mousedown', handle)
  }, [ctxExpanded])

  // 加载会话列表 — 直达最近且活跃（60min内）的对话，否则停留四宫格（真发送才建库）
  const loadConversations = useCallback(async () => {
    setIsLoading(true)
    const selected = useAppStore.getState().chatConversationId
    try {
      const list = await fetchConversations()
      setConversations(list)
      const ACTIVE_TTL = 60 * 60 * 1000
      const savedId = useAppStore.getState().chatConversationId
      if (savedId !== selected) return
      if (savedId && !list.some((c) => c.id === savedId)) {
        setCurrentConversationId(null)
      }
      // 无选中时，60min内有活跃会话则直达最近一条，否则停留四宫格且收抽屉
      const current = useAppStore.getState().chatConversationId
      if (!current && list.length > 0) {
        const recent = list[0]
        if (Date.now() - (recent.updatedAt || 0) < ACTIVE_TTL) {
          setCurrentConversationId(recent.id)
          setDrawerOpen(false)
        } else {
          setDrawerOpen(false)
        }
      } else if (!current && list.length === 0) {
        setDrawerOpen(false)
      }
    } catch (error) {
      console.error('Failed to load conversations:', error)
      showToast('加载对话列表失败', 'error')
    } finally {
      setIsLoading(false)
    }
  }, [setCurrentConversationId, showToast])

  // 加载会话详情
  const loadConversationDetail = useCallback(async (id: string) => {
    if (useAppStore.getState().chatConversationId !== id) return
    const request = ++detailRequest.current
    try {
      const detail = await fetchConversationDetail(id)
      if (detail && request === detailRequest.current && useAppStore.getState().chatConversationId === id) {
        setCurrentConversation(detail)
      }
    } catch (error) {
      console.error('Failed to load conversation detail:', error)
      showToast('加载对话详情失败', 'error')
    }
  }, [showToast])

  // 初始加载会话列表
  useEffect(() => {
    const onTitleUpdated = (event: Event) => {
      const { conversationId, title } = (event as CustomEvent<{ conversationId: string; title: string }>).detail
      setConversations((previous) => previous.map((conversation) =>
        conversation.id === conversationId ? { ...conversation, title } : conversation))
      setCurrentConversation((previous) => previous?.id === conversationId ? { ...previous, title } : previous)
    }
    window.addEventListener('chat-title-updated', onTitleUpdated)
    return () => window.removeEventListener('chat-title-updated', onTitleUpdated)
  }, [])

  useEffect(() => {
    void loadConversations()
  }, [loadConversations])

  // 右键菜单：点击外部或 Esc 关闭
  useEffect(() => {
    if (!contextMenu) return
    const handleMouseDown = (e: MouseEvent) => {
      const target = e.target as Node
      const menu = document.getElementById('chat-conv-context-menu')
      if (menu && !menu.contains(target)) {
        setContextMenu(null)
      }
    }
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setContextMenu(null)
    }
    document.addEventListener('mousedown', handleMouseDown)
    document.addEventListener('keydown', handleKey)
    return () => {
      document.removeEventListener('mousedown', handleMouseDown)
      document.removeEventListener('keydown', handleKey)
    }
  }, [contextMenu])

  // 三点菜单：点击外部关闭
  useEffect(() => {
    if (!activeMenuId) return
    const handle = (e: MouseEvent) => {
      const el = document.getElementById(`conv-menu-${activeMenuId}`)
      if (el && !el.contains(e.target as Node)) setActiveMenuId(null)
    }
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setActiveMenuId(null)
    }
    document.addEventListener('mousedown', handle)
    document.addEventListener('keydown', handleKey)
    return () => {
      document.removeEventListener('mousedown', handle)
      document.removeEventListener('keydown', handleKey)
    }
  }, [activeMenuId])

  // 当切换会话时，加载会话详情；并接管该会话可能正在后台跑的生成
  useEffect(() => {
    setEditingMessageId(null)
    setReasoningSteps([])
    setStreamingContent('')
    setStreamingRagSources([])
    setStreamingRagRetrieval(undefined)
    setStreamPanelOpen(true)

    if (!currentConversationId) {
      setCurrentConversation(null)
      return
    }

    loadConversationDetail(currentConversationId)

    // 订阅「聊天生成管理器」：生成可能在后台跑（用户切走又切回），
    // 这里把实时流式状态映射到本地 UI；终态时刷新详情并清理。
    let flushing = false
    const sync = async () => {
      const g = chatGenerationManager.getActive(currentConversationId)
      if (!g) {
        setIsGenerating(false)
        setGenPhase(null)
        return
      }
      const isRunning = g.status === 'running'
      if (isRunning) {
        setIsGenerating(true)
        setGenPhase(g.phase)
      }
      setStreamingContent(g.streamingContent)
      setReasoningSteps(g.reasoningSteps)
      setStreamingRagSources(g.ragSources || EMPTY_SOURCES)
      setStreamingRagRetrieval(g.ragRetrieval)
      if (g.contextInfo) {
        const nextContext = { ...contextInfoRef.current, ...g.contextInfo }
        if (JSON.stringify(nextContext) !== JSON.stringify(contextInfoRef.current)) {
          contextInfoRef.current = nextContext
          setContextInfo(nextContext)
        }
      }
      if (!isRunning && !flushing) {
        flushing = true

        // addMessageAPI 已在 manager 中成功返回。先在同一个 React 批次里把
        // 流式气泡替换为最终消息，避免先卸载气泡、等待详情请求后再显示消息
        // 所造成的完成瞬间闪烁。详情请求仍用于补齐 sibling 等分支元数据。
        if (g.finalMessage) {
          setCurrentConversation((conversation) =>
            appendFinalMessage(conversation, g.finalMessage!, currentConversationId)
          )
        }
        setStreamingContent('')
        setReasoningSteps([])
        setIsGenerating(false)
        setGenPhase(null)
        setStreamPanelOpen(true)

        if (g.usage) {
          const previousContext = contextInfoRef.current
          const nextContext: ChatContextInfo = {
            estimated_tokens: g.contextInfo?.estimated_tokens
              ?? previousContext?.estimated_tokens
              ?? 0,
            limit: g.contextInfo?.limit ?? previousContext?.limit ?? 512000,
            compressed: g.contextInfo?.compressed ?? previousContext?.compressed ?? false,
            last_usage: g.usage,
            cumulative_usage: addTokenUsage(previousContext?.cumulative_usage, g.usage),
          }
          contextInfoRef.current = nextContext
          setContextInfo(nextContext)
        }

        // Persist usage before reloading detail; otherwise a fast GET can
        // restore the old metadata while the effect's PUT is still pending.
        if (contextInfoRef.current) {
          try {
            await updateConversationAPI(currentConversationId, {
              metadata: { context: contextInfoRef.current },
            })
          } catch (err) {
            console.error('Failed to persist token usage:', err)
          }
        }
        try {
          await loadConversationDetail(currentConversationId)
        } catch (err) {
          console.error('Failed to reload conversation after generation:', err)
        } finally {
          chatGenerationManager.clear(currentConversationId, g)
          flushing = false
        }
      }
    }
    const unsub = chatGenerationManager.subscribe(currentConversationId, () => {
      void sync()
    })
    void sync() // 立即接管（若挂载时生成已在跑）
    return unsub
  }, [currentConversationId, loadConversationDetail])

  // 切换会话时，从会话 metadata 恢复 RAG/上下文设置；本地即时估算兜底
  useEffect(() => {
    if (!currentConversation) {
      lastRagSync.current = null
      contextInfoRef.current = null
      setContextInfo(null)
      return
    }
    const ragMeta = currentConversation.metadata?.rag
    const enabled = ragMeta?.enabled ?? false
    const sourceIds = ragMeta?.sourceIds ?? []
    const signature = JSON.stringify({ enabled, sourceIds })
    if (lastRagSync.current?.id !== currentConversation.id || lastRagSync.current.signature !== signature) {
      lastRagSync.current = { id: currentConversation.id, signature }
      setRagEnabled(enabled)
      setRagSourceIds(sourceIds)
    }
    const ctxMeta = (currentConversation.metadata as any)?.context
    if (ctxMeta?.estimated_tokens) {
      contextInfoRef.current = ctxMeta
      setContextInfo(ctxMeta)
    } else {
      const est = estimateTokensLocal(currentConversation.messages as any)
      const fallback = est > 0
        ? { estimated_tokens: est, limit: 512000, compressed: false }
        : null
      contextInfoRef.current = fallback
      setContextInfo(fallback)
    }
  }, [currentConversation])

  // RAG 设置变更时持久化到会话 metadata（跳过同步触发的变更以避免循环）
  useEffect(() => {
    const convId = useAppStore.getState().chatConversationId
    if (!convId || currentConvRef.current?.id !== convId || lastRagSync.current?.id !== convId) return
    const rag = { enabled: ragEnabled, sourceIds: ragSourceIds }
    const signature = JSON.stringify(rag)
    if (lastRagSync.current.signature === signature) return
    lastRagSync.current = { id: convId, signature }
    // 同步本地会话元数据，后续应用专家快照时继续保留刚选择的来源。
    setCurrentConversation((previous) => previous?.id === convId
      ? { ...previous, metadata: { ...previous.metadata, rag } } : previous)
    // 用户操作触发的变更，写回会话 metadata
    updateConversationAPI(convId, {
      metadata: {
        rag,
      },
    })
  }, [ragEnabled, ragSourceIds])

  // 流式上下文只更新界面；生成完成时由上面的 sync 一次持久化后再加载详情。

  // 自动滚动到底部
  useFollowOutput(scrollRef, currentConversationId, currentConversation?.messages, streamingContent)

  useEffect(() => {
    if (inputRef.current && !isGenerating) {
      inputRef.current.focus()
    }
  }, [currentConversationId, isGenerating])

  // 创建新会话
  const createNewConversation = useCallback(async (signal?: AbortSignal) => {
    const previousId = useAppStore.getState().chatConversationId
    const created = await createConversationAPI()
    if (created) {
      setConversations((prev) => [created, ...prev])
      if (signal?.aborted || useAppStore.getState().chatConversationId !== previousId) return null
      setCurrentConversationId(created.id)
      setCurrentConversation(created)
      let initialized = created
      // 知识增强默认开启：同步等待源列表，确保首条消息即带增强（否则四宫格首发无RAG）
      try {
        const res = await apiRequest('/api/rag/sources').then((r) => r.json())
        const sources = res.sources || []
        if (signal?.aborted || useAppStore.getState().chatConversationId !== created.id) return null
        if (sources.length > 0) {
          const allIds = sources.map((s: any) => s.id)
          setRagEnabled(true)
          setRagSourceIds(allIds)
          const rag = { enabled: true, sourceIds: allIds }
          detailRequest.current++
          setCurrentConversation(previous => previous?.id === created.id
            ? { ...previous, metadata: { ...previous.metadata, rag } } : previous)
          initialized = { ...created, metadata: { ...created.metadata, rag } }
          await updateConversationAPI(created.id, { metadata: { rag } })
        }
      } catch (_e) {
        void _e
      }
      return initialized
    } else {
      showToast('创建对话失败', 'error')
      return null
    }
  }, [showToast, setCurrentConversationId])

  // 删除会话（二次确认；按钮外层已阻止冒泡，此处无需 event）
  const deleteConversation = useCallback(
    (id: string) => {
      const conv = conversations.find((c) => c.id === id)
      showConfirm({
        title: '删除对话',
        message: `确定要删除 "${conv?.title || '该对话'}" 吗？此操作无法撤销。`,
        variant: 'danger',
        onConfirm: async () => {
          const success = await deleteConversationAPI(id)
          if (success) {
            setConversations((prev) => prev.filter((c) => c.id !== id))
            if (currentConversationId === id) {
              setCurrentConversationId(null)
              setCurrentConversation(null)
            }
            showToast('会话已删除', 'success')
          } else {
            showToast('删除对话失败', 'error')
          }
        },
      })
    },
    [conversations, currentConversationId, showConfirm, showToast, setCurrentConversationId]
  )

  // 开始编辑标题（按钮外层已阻止冒泡，此处无需 event）
  const startEditTitle = useCallback((conv: Conversation) => {
    setEditingId(conv.id)
    setEditTitle(conv.title)
  }, [])

  // 保存标题
  const saveTitle = useCallback(
    async (id: string) => {
      if (editTitle.trim()) {
        const success = await updateConversationAPI(id, { title: editTitle.trim() })
        if (success) {
          setConversations((prev) =>
            prev.map((c) => (c.id === id ? { ...c, title: editTitle.trim() } : c))
          )
          if (currentConversation?.id === id) {
            setCurrentConversation((prev) => prev ? { ...prev, title: editTitle.trim() } : null)
          }
        } else {
          showToast('更新标题失败', 'error')
        }
      }
      setEditingId(null)
    },
    [editTitle, currentConversation?.id, showToast]
  )

  const applySavedMessages = useCallback((updated: Conversation) => {
    detailRequest.current++
    setCurrentConversation(previous => previous?.id === updated.id
      ? { ...previous, messages: updated.messages, currentLeafId: updated.currentLeafId } : updated)
  }, [])

  const sendMessage = useCallback(async () => {
    if ((!input.trim() && !attachments.drafts.length) || isGenerating || attachments.processing) return
    try {
      await submit(createNewConversation, {
        draft: { text: input, skill: selectedSkill, prepareAttachments: attachments.prepare },
        choice: routeChoice,
        rag: currentConversationId && currentConversation?.id === currentConversationId
          ? { enabled: ragEnabled, sourceIds: ragSourceIds } : undefined,
        onSaved: updated => {
          applySavedMessages(updated)
          setInput('')
          setRouteChoice({ mode: 'auto' })
          setSelectedSkill(null)
          attachments.clear()
        },
      })
    } catch (error) {
      showToast(error instanceof Error ? error.message : '发送失败', 'error')
    }
  }, [input, selectedSkill, routeChoice, attachments, isGenerating, submit, createNewConversation, currentConversationId,
    currentConversation?.id, ragEnabled, ragSourceIds, applySavedMessages, showToast])

  const resolveRoute = async (resumeId: string, choice: RouteChoice) => {
    if (isGenerating) return
    try {
      await submit(createNewConversation, {
        draft: { resumeId }, choice, rag: { enabled: ragEnabled, sourceIds: ragSourceIds }, onSaved: applySavedMessages,
      })
    } catch (error) {
      showToast(error instanceof Error ? error.message : '处理任务失败', 'error')
    }
  }

  const handleCancel = useCallback(() => {
    cancelSubmission()
    attachments.cancel()
    if (currentConversationId) chatGenerationManager.cancel(currentConversationId)
  }, [currentConversationId, cancelSubmission, attachments])

  // 进入/退出某条消息的内联编辑态（仅用于「编辑最新提问」）
  const startEditMessage = useCallback((message: Message) => {
    setEditingMessageId(message.id)
    setEditBuffer(extractTextFromContent(message.content))
  }, [])

  // 重新生成（分叉模式）：创建同级新分支，不删除旧回复
  const regenerate = useCallback(async (messageId: string) => {
    if (isGenerating || !currentConversationId || !currentConversation || isChatSubmissionPending(currentConversationId)) return
    const messages = currentConversation.messages
    const idx = messages.findIndex((m) => m.id === messageId)
    if (idx < 0) return
    const target = messages[idx]
    if (target.role !== 'assistant') return

    // 取到该 assistant 之前的所有消息（含触发它的 user 消息）作为 LLM 输入
    const messagesForLLM = messages.slice(0, idx)
    if (messagesForLLM.length === 0) return

    // 本地先移除旧 assistant（后端仍保留为分支）
    setCurrentConversation((prev) => (prev ? { ...prev, messages: messagesForLLM } : null))

    // 生成完成后显式用后端最新路径刷新（双保险：即使订阅者已失效也能替换旧回复）
    const rag = ragEnabled ? { enabled: true, sourceIds: ragSourceIds } : undefined
    await chatGenerationManager.start(messagesForLLM, currentConversationId, rag)
    loadConversationDetail(currentConversationId)
  }, [isGenerating, currentConversationId, currentConversation, ragEnabled, ragSourceIds, loadConversationDetail])

  // 编辑提问（分叉模式）：创建同级新 user 分支 + 重新回答
  const editMessage = useCallback(async (messageId: string, rawContent: string) => {
    if (isGenerating || !currentConversationId || !currentConversation) return
    const trimmedContent = rawContent.trim()
    if (!trimmedContent) return

    const target = currentConversation.messages.find(message => message.id === messageId)
    if (target?.role !== 'user') return
    try {
      await submit(createNewConversation, {
        draft: { text: trimmedContent, edit: target },
        rag: { enabled: ragEnabled, sourceIds: ragSourceIds },
        onSaved: updated => {
          applySavedMessages(updated)
          setEditingMessageId(null)
        },
      })
    } catch (error) {
      showToast(error instanceof Error ? error.message : '保存编辑失败', 'error')
    }
  }, [isGenerating, currentConversationId, currentConversation, submit, createNewConversation, ragEnabled, ragSourceIds, applySavedMessages, showToast])

  // 切换分支：导航到同一 parent 下的不同兄弟
  const switchBranch = useCallback(async (targetMessageId: string) => {
    if (!currentConversationId || isGenerating || isChatSubmissionPending(currentConversationId)) return
    const updated = await switchBranchAPI(currentConversationId, targetMessageId)
    if (updated && useAppStore.getState().chatConversationId === currentConversationId) {
      setCurrentConversation(updated)
    }
  }, [currentConversationId, isGenerating])

  // 处理键盘事件
  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        sendMessage()
      }
    },
    [sendMessage]
  )

  // 复制消息内容
  const copyMessage = useCallback(
    async (content: string, id: string) => {
      try {
        await navigator.clipboard.writeText(content)
        setCopiedId(id)
        setTimeout(() => setCopiedId(null), 2000)
      } catch {
        showToast('复制失败', 'error')
      }
    },
    [showToast]
  )

  const summarizeConversationTitle = useCallback(async (id: string) => {
    if (titleRequestsRef.current.has(id)) return
    titleRequestsRef.current.add(id)
    try {
      const title = await summarizeConversationTitleAPI(id, true)
      if (title) {
        window.dispatchEvent(new CustomEvent('chat-title-updated', { detail: { conversationId: id, title } }))
        showToast('对话标题已提炼', 'success')
      } else {
        showToast('会话内容或标题已变化，请重新提炼', 'error')
      }
    } catch (error) {
      showToast(error instanceof Error ? error.message : '标题提炼失败，请稍后重试', 'error')
    } finally {
      titleRequestsRef.current.delete(id)
    }
  }, [showToast])

  // 派生：当前对话最新分支点的版本提示（用于顶部栏显示"第 X / N 个版本"）
  const branchTip = useMemo(() => {
    const msgs = currentConversation?.messages || []
    // 从后往前找第一条有兄弟的消息，作为"最新分支点"
    for (let i = msgs.length - 1; i >= 0; i--) {
      const m = msgs[i]
      if ((m.siblingCount ?? 1) > 1) {
        return {
          index: (m.siblingIndex ?? 0) + 1,
          count: m.siblingCount ?? 1,
          role: m.role,
        }
      }
    }
    return null
  }, [currentConversation?.messages])

  return {
    showConfirm, ConfirmDialogComponent, conversations, currentConversation, isLoading, onExpertSaved,
    currentConversationId, setCurrentConversationId, input, setInput, attachments,
    selectedSkill, setSelectedSkill,
    isGenerating, genPhase, genElapsed, streamingContent, editingId, setEditingId,
    editTitle, setEditTitle, contextMenu, setContextMenu, copiedId, editingMessageId,
    setEditingMessageId, editBuffer, setEditBuffer, sidebarCollapsed, setSidebarCollapsed,
    drawerOpen, setDrawerOpen, activeMenuId, setActiveMenuId, sidebarWidth,
    isResizingSidebar, startResizeSidebar, resetSidebarWidth, contextInfo, ctxExpanded,
    setCtxExpanded, reasoningSteps, streamPanelOpen, setStreamPanelOpen,
    streamingRagSources, streamingRagRetrieval, ragEnabled, ragSourceIds, setRagSourceIds, ragSourcesList,
    ragPickerOpen, setRagPickerOpen, scrollRef, inputRef, toggleRag,
    createNewConversation, deleteConversation, startEditTitle, saveTitle, summarizeConversationTitle, sendMessage,
    handleCancel, startEditMessage, regenerate, editMessage, switchBranch, routeChoice, setRouteChoice, resolveRoute,
    handleKeyDown, copyMessage, branchTip, navigate
  }
}
