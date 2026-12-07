import type { Dispatch, KeyboardEventHandler, RefObject, SetStateAction } from 'react'
import { Send, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/utils'
import type { ChatSkill } from '../types'
import type { useChatAttachments } from '../hooks/useChatAttachments'
import { AttachmentDrafts, ChatFilePicker, FileDropZone } from './ChatAttachments'
import { useSlashCommands } from '../hooks/useSlashCommands'
import { SlashCommandMenu } from './SlashCommandMenu'
import { SkillTag } from './SkillTag'
import { TaskRoutingControls } from './TaskRouting'
import type { RouteChoice } from '../services/taskRouting'

interface ChatComposerProps {
  routeChoice: RouteChoice
  onRouteChoice: (choice: RouteChoice) => void
  inputRef: RefObject<HTMLTextAreaElement>
  input: string
  onInputChange: Dispatch<SetStateAction<string>>
  attachments: ReturnType<typeof useChatAttachments>
  onKeyDown: KeyboardEventHandler<HTMLTextAreaElement>
  hasConversation: boolean
  isGenerating: boolean
  onSend: () => void
  onCancel: () => void
  conversationId?: string | null
  expertSignature?: string
  selectedSkill?: ChatSkill | null
  onSkillChange?: (skill: ChatSkill | null) => void
}

export function ChatComposer({
  routeChoice, onRouteChoice,
  inputRef,
  input,
  onInputChange,
  attachments,
  onKeyDown,
  hasConversation,
  isGenerating,
  onSend,
  onCancel,
  conversationId,
  expertSignature,
  selectedSkill,
  onSkillChange,
}: ChatComposerProps) {
  const slash = useSlashCommands({ input, setInput: onInputChange, inputRef, conversationId, expertSignature, disabled: isGenerating,
    selectedSkill, setSelectedSkill: onSkillChange })
  return (
    <>
        {/* 输入区域 */}
        <div className="chat-fluid-container border-t py-4 shrink-0">
          <div className="w-full min-w-0">
            <FileDropZone disabled={isGenerating} onFiles={attachments.add}>
            <AttachmentDrafts drafts={attachments.drafts} error={attachments.error} disabled={isGenerating} onRemove={attachments.remove} />
            <div className="relative flex items-center gap-2 rounded-xl border bg-card px-4 py-3 focus-within:ring-2 focus-within:ring-primary/20 focus-within:border-primary">
              <SlashCommandMenu {...slash} />
              <ChatFilePicker disabled={isGenerating} onFiles={attachments.add} />
              <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
              {slash.selectedSkill && <SkillTag skill={slash.selectedSkill} onRemove={slash.removeSkill} disabled={isGenerating} />}
              <textarea
                ref={inputRef}
                value={input}
                {...slash.inputAttributes}
                onFocus={slash.onFocus}
                onBlur={slash.onBlur}
                onChange={(e) => onInputChange(e.target.value)}
                onKeyDown={(event) => {
                  if (event.nativeEvent.isComposing || event.keyCode === 229) return
                  if (!slash.onKeyDown(event)) onKeyDown(event)
                }}
                placeholder={
                  slash.placeholder ?? (hasConversation
                    ? '输入消息，/ 查看命令（Shift+Enter 换行）'
                    : '输入消息创建对话，/ 查看命令')
                }
                disabled={isGenerating}
                rows={1}
                className={cn(
                  'flex-1 min-w-0 resize-none bg-transparent px-0 py-0 text-sm leading-[1.6]',
                  'focus:outline-none focus:ring-0',
                  'disabled:opacity-50 disabled:cursor-not-allowed',
                  'min-h-[40px] max-h-[200px]'
                )}
                style={{ height: 'auto' }}
                onInput={(e) => {
                  const target = e.target as HTMLTextAreaElement
                  target.style.height = 'auto'
                  target.style.height = Math.min(target.scrollHeight, 200) + 'px'
                }}
              />
              </div>
              <Button
                onClick={isGenerating ? onCancel : onSend}
                disabled={!isGenerating && ((!input.trim() && attachments.drafts.length === 0) || slash.needsArgument)}
                size="icon"
                className="h-8 w-8 flex-shrink-0"
                title={isGenerating ? '停止生成' : '发送'}
              >
                {isGenerating ? (
                  <Square className="w-4 h-4" />
                ) : (
                  <Send className="w-4 h-4" />
                )}
              </Button>
            </div>
            </FileDropZone>
            <TaskRoutingControls choice={routeChoice} onChange={onRouteChoice} disabled={isGenerating} />
            <p className="text-xs text-muted-foreground text-center mt-2">
              AI 助手可能会产生不准确的信息，请验证重要信息。
            </p>
          </div>
        </div>
    </>
  )
}
