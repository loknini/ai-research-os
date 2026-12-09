import { Edit3, Sparkles, Trash2 } from 'lucide-react'
import { ChatSidebar } from './components/ChatSidebar'
import { ChatHeader } from './components/ChatHeader'
import { ChatMessageList } from './components/ChatMessageList'
import { ChatComposer } from './components/ChatComposer'
import { useChatController } from './hooks/useChatController'

export default function ChatHub() {
  const {
    ConfirmDialogComponent, conversations, currentConversation, isLoading, onExpertSaved,
    currentConversationId, setCurrentConversationId, input, setInput, attachments,
    selectedSkill, setSelectedSkill,
    isGenerating, genPhase, genElapsed, streamingContent, editingId, setEditingId,
    editTitle, setEditTitle, contextMenu, setContextMenu, copiedId, editingMessageId,
    setEditingMessageId, editBuffer, setEditBuffer, sidebarCollapsed, setSidebarCollapsed,
    drawerOpen, setDrawerOpen, activeMenuId, setActiveMenuId, sidebarWidth,
    isResizingSidebar, startResizeSidebar, resetSidebarWidth, contextInfo, ctxExpanded,
    setCtxExpanded, reasoningSteps, streamPanelOpen, setStreamPanelOpen,
    streamingRagSources, scope, saveScope, scrollRef, inputRef,
    createNewConversation, deleteConversation, startEditTitle, saveTitle, summarizeConversationTitle, sendMessage,
    handleCancel, startEditMessage, regenerate, editMessage, switchBranch, routeChoice, setRouteChoice, resolveRoute,
    handleKeyDown, copyMessage, branchTip
  } = useChatController()

  return (
    <div className="flex h-full min-h-0 min-w-0 w-full bg-background relative">
      <ChatSidebar
        drawerOpen={drawerOpen}
        onDrawerClose={() => setDrawerOpen(false)}
        sidebarCollapsed={sidebarCollapsed}
        isResizing={isResizingSidebar}
        width={sidebarWidth}
        onResizeStart={startResizeSidebar}
        onResetWidth={resetSidebarWidth}
        conversations={conversations}
        currentConversationId={currentConversationId}
        isLoading={isLoading}
        editingId={editingId}
        editTitle={editTitle}
        activeMenuId={activeMenuId}
        onNewConversation={() => void createNewConversation()}
        onSelectConversation={setCurrentConversationId}
        onContextMenu={setContextMenu}
        onActiveMenuChange={setActiveMenuId}
        onEditTitleChange={setEditTitle}
        onSaveTitle={saveTitle}
        onStartEditTitle={startEditTitle}
        onSummarizeTitle={summarizeConversationTitle}
        onDeleteConversation={deleteConversation}
        onCancelEdit={() => setEditingId(null)}
      />
      {/* 右键菜单兜底 */}
      {contextMenu && (
        <div
          id="chat-conv-context-menu"
          style={{ left: contextMenu.x, top: contextMenu.y }}
          className="fixed z-[100] min-w-[160px] rounded-lg border border-border/60 bg-popover text-popover-foreground shadow-lg overflow-hidden py-1"
        >
          <button
            onClick={() => {
              startEditTitle(contextMenu.conv)
              setContextMenu(null)
            }}
            className="w-full px-3 py-2 text-sm flex items-center gap-2 transition-colors text-left text-black dark:text-white hover:bg-accent focus-visible:bg-accent"
          >
            <Edit3 className="w-3.5 h-3.5 flex-shrink-0 text-black dark:text-white" />
            <span className="text-black dark:text-white">重命名</span>
          </button>
          <button onClick={() => {
            void summarizeConversationTitle(contextMenu.conv.id)
            setContextMenu(null)
          }} className="w-full px-3 py-2 text-sm flex items-center gap-2 transition-colors text-left hover:bg-accent">
            <Sparkles className="w-3.5 h-3.5 flex-shrink-0" />
            <span>提炼标题</span>
          </button>
          <button
            onClick={() => {
              deleteConversation(contextMenu.conv.id)
              setContextMenu(null)
            }}
            className="w-full px-3 py-2 text-sm flex items-center gap-2 transition-colors text-left text-destructive hover:bg-destructive/10 focus-visible:bg-destructive/10"
          >
            <Trash2 className="w-3.5 h-3.5 flex-shrink-0" />
            <span>删除</span>
          </button>
        </div>
      )}

      {/* 右侧聊天区域 */}
      <div className="flex-1 flex flex-col min-h-0 min-w-0">
        <ChatHeader
          drawerOpen={drawerOpen}
          onToggleDrawer={() => setDrawerOpen((value) => !value)}
          sidebarCollapsed={sidebarCollapsed}
          onToggleSidebar={() => setSidebarCollapsed((value) => !value)}
          conversationTitle={currentConversation?.title}
          conversationId={currentConversation?.id}
          expertSnapshot={currentConversation?.metadata?.expert}
          isGenerating={isGenerating}
          onExpertSaved={onExpertSaved}
          hasConversation={Boolean(currentConversation)}
          onNewConversation={() => {
            void createNewConversation().then(() => inputRef.current?.focus())
          }}
          branchTip={branchTip}
          contextInfo={contextInfo}
          contextExpanded={ctxExpanded}
          onToggleContext={() => setCtxExpanded((value) => !value)}
          scope={scope}
          onSaveScope={saveScope}
        />

        <ChatMessageList
          onResolveRoute={resolveRoute}
          scrollRef={scrollRef}
          conversation={currentConversation}
          onSuggestedPrompt={(prompt) => {
            void createNewConversation()
            setInput(prompt)
          }}
          editingMessageId={editingMessageId}
          editBuffer={editBuffer}
          onEditBufferChange={setEditBuffer}
          onCancelEdit={() => setEditingMessageId(null)}
          onEditMessage={editMessage}
          isGenerating={isGenerating}
          onSwitchBranch={switchBranch}
          onStartEditMessage={startEditMessage}
          onRegenerate={regenerate}
          copiedId={copiedId}
          onCopyMessage={copyMessage}
          reasoningSteps={reasoningSteps}
          streamPanelOpen={streamPanelOpen}
          onToggleStreamPanel={() => setStreamPanelOpen((value) => !value)}
          streamingContent={streamingContent}
          streamingRagSources={streamingRagSources}
          generationPhase={genPhase}
          generationElapsed={genElapsed}
        />
        <ChatComposer
          routeChoice={routeChoice}
          onRouteChoice={setRouteChoice}
          selectedSkill={selectedSkill}
          onSkillChange={setSelectedSkill}
          conversationId={currentConversationId}
          expertSignature={JSON.stringify(currentConversation?.metadata?.expert)}
          inputRef={inputRef}
          input={input}
          onInputChange={setInput}
          attachments={attachments}
          onKeyDown={handleKeyDown}
          hasConversation={Boolean(currentConversation)}
          isGenerating={isGenerating || attachments.processing}
          onSend={sendMessage}
          onCancel={handleCancel}
        />
      </div>
      <ConfirmDialogComponent />
    </div>
  )
}
